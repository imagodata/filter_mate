"""Verify Processing proposals without creating outputs."""
from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from uuid import uuid4

from ...core.agent.processing_policy import INTERPOLATION_TYPES, LAYER_DESTINATIONS, LAYER_INPUTS, MULTI_LAYER_INPUTS
from . import processing_tools as tools
from .processing_catalogue import catalogue

SERVICE_AREA = "native:serviceareafrompoint"
NDVI_ASSUMPTION = "Use bands from the same acquisition with a common reflectance scale and zero effective offset."


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _input_references(kind, value):
    if kind == "source" and isinstance(value, dict):
        return [(value["layer"], bool(value.get("selected_only")))]
    if kind in LAYER_INPUTS:
        return [(value, False)]
    if kind in MULTI_LAYER_INPUTS:
        return [(item, False) for item in value]
    if kind in INTERPOLATION_TYPES:
        return [(row.split(tools._FIELD, 1)[0], False) for row in value.split(tools._ROW)]
    if kind in ("extent", "crs") and isinstance(value, str) and tools.resolve_layer(value) is not None:
        return [(value, False)]
    return []


def _portable_value(value):
    from qgis.core import QgsProcessingFeatureSourceDefinition

    if isinstance(value, QgsProcessingFeatureSourceDefinition):
        return {"layer": value.source.staticValue(), "selected_only": bool(value.selectedFeaturesOnly)}
    return tools._json(value)


def layer_fingerprint(layer, selected_ids=()):
    return _fingerprint([layer.source(), layer.crs().authid(), getattr(layer, "subsetString", lambda: "")(),
                         list(selected_ids)])


def bindings(definitions, values):
    """Resolve layers and remember the visible subset and selection without storing provider URIs."""
    rows = []
    for name, value in values.items():
        kind = definitions[name].type()
        if value is None or kind in LAYER_DESTINATIONS:
            continue
        for reference, selected in _input_references(kind, _portable_value(value)):
            layer = tools._project_layer(reference, name)
            if not layer.isValid():
                raise ValueError(f"{name}: '{layer.name()}' is not a valid layer")
            selected_ids = sorted(layer.selectedFeatureIds()) if selected else []
            crs = layer.crs().authid()
            rows.append({"parameter": name, "layer": layer.id(), "name": layer.name(), "crs": crs,
                         "selected_only": selected, "selected_count": len(selected_ids),
                         "filtered": bool(getattr(layer, "subsetString", lambda: "")()),
                         "fingerprint": layer_fingerprint(layer, selected_ids)})
    return rows


def prepare(algorithm_id, parameters=None, names=None, *, objective="", assumptions=(), units=None, network=None,
            layout_name=""):
    from qgis.core import QgsProcessingContext, QgsProject

    algorithm = tools._algorithm(algorithm_id)
    given = dict(parameters or {})
    values, destinations = tools._resolve_parameters(algorithm, given)
    definitions = {parameter.name(): parameter for parameter in algorithm.parameterDefinitions()}
    schema = tools.describe_algorithm(algorithm.id())
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    portable, fields = {}, []
    for field in schema["parameters"]:
        name, kind = field["name"], field["type"]
        definition = definitions[name]
        if kind in LAYER_DESTINATIONS:
            if name in given:
                portable[name] = given[name]
            fields.append(field)
            continue
        value = values.get(name, definition.defaultValue())
        if not (field["optional"] and value in (None, '', [])):
            if not definition.checkValueIsAcceptable(value, context):
                raise ValueError(f"{name}: provide a valid {definition.description()}")
        if name in values:
            portable[name] = _portable_value(values[name])
        elif name in given:
            portable[name] = tools._json(given[name])
        fields.append(field)
    chosen = {definition.name() for definition in destinations}
    names = {key: str(value).strip()[:200] for key, value in (names or {}).items() if key in chosen and str(value).strip()}
    outputs = [row for row in catalogue().detail(algorithm.id())["outputs"]
               if row["name"] in chosen or row["name"] not in definitions]
    layout_name = tools._plain(layout_name, 100)
    if layout_name:
        if len(chosen) != 1:
            raise ValueError("A map needs exactly one Processing output layer")
        if QgsProject.instance().layoutManager().layoutByName(layout_name) is not None:
            raise ValueError("This project already has a layout with that name")
    links = bindings(definitions, values)
    if network and "POINT_TOLERANCE" not in definitions:
        _check_legacy_origin(values["INPUT"], values["START_POINT"], network["snap_metres"])
    if algorithm.id() == "filtermate:ndvi" and NDVI_ASSUMPTION not in assumptions:
        assumptions = (*assumptions, NDVI_ASSUMPTION)
    signature = _fingerprint([algorithm.id(), fields, outputs, portable, links, layout_name])
    return {
        "algorithm_id": algorithm.id(), "name": schema["name"], "provider": schema["provider"],
        "objective": tools._plain(objective, 250), "parameters": portable, "names": names, "fields": fields,
        "inputs": links, "outputs": outputs, "signature": signature,
        "assumptions": list(assumptions), "units": dict(units or {}),
        "network": deepcopy(network), "layout_name": layout_name, "layout_output": next(iter(chosen), "") if layout_name else "",
        "verification": "inputs_checked",
        "deferred": "QGIS will validate the algorithm and any staged inputs at execution.",
    }


def revise(plan, parameters=None, names=None, layout_name=None):
    return prepare(plan["algorithm_id"], plan["parameters"] if parameters is None else parameters,
                   plan["names"] if names is None else names, objective=plan["objective"],
                   assumptions=plan["assumptions"], units=plan["units"], network=plan["network"],
                   layout_name=plan.get("layout_name", "") if layout_name is None else layout_name)


def recipe_steps(plan):
    step = {"tool": "run_algorithm", "label": plan["name"],
            "arguments": {key: plan[key] for key in ("algorithm_id", "parameters", "names")}}
    name = plan.get("layout_name")
    if not name:
        return [step]
    key = uuid4().hex
    output_name = plan["names"].get(plan["layout_output"]) or plan["name"]
    step["made"] = [{"id": key, "name": output_name}]
    return [step, {"tool": "create_layout", "label": name,
                   "arguments": {"name": name, "title": name, "layers": [key], "extent_layer": key}}]


def console_command(plan):
    """Recreate the reviewed inputs in QGIS, using QGIS's own temporary destinations."""
    selected, parameters = {}, {}
    destinations = {row["name"] for row in plan["fields"] if row["type"] in LAYER_DESTINATIONS}
    outputs = [row["name"] for row in plan["outputs"] if row["name"] in destinations]
    for key, value in plan["parameters"].items():
        if key in destinations:
            continue
        if isinstance(value, dict) and value.get("selected_only"):
            selected[key] = value["layer"]
        else:
            parameters[key] = value
    raw = json.dumps(parameters, ensure_ascii=False, allow_nan=False)
    lines = ["import json", "import processing",
             "from qgis.core import QgsProcessing, QgsProcessingContext, QgsProcessingFeatureSourceDefinition, QgsProject",
             "", "context = QgsProcessingContext()", "context.setProject(QgsProject.instance())", f"parameters = json.loads({raw!r})"]
    lines.extend(f"parameters[{key!r}] = QgsProcessingFeatureSourceDefinition({layer!r}, True)" for key, layer in selected.items())
    lines.extend(f"parameters[{key!r}] = QgsProcessing.TEMPORARY_OUTPUT" for key in outputs)
    lines.append(f"processing.runAndLoadResults({plan['algorithm_id']!r}, parameters, context=context)")
    return "\n".join(lines) + "\n"


def reviewed(plan):
    current = revise(plan)
    if current["signature"] != plan["signature"]:
        raise ValueError("The Processing algorithm, project layers or selection changed. Review the proposal again.")
    return current


def _point(origin):
    from qgis.core import QgsCoordinateReferenceSystem

    x, y = origin["x"], origin["y"]
    crs = origin["crs"]
    if not all(math.isfinite(value) for value in (x, y)) or not tools._AUTHID.fullmatch(crs):
        raise ValueError("Provide finite coordinates and a QGIS CRS identifier.")
    if not QgsCoordinateReferenceSystem(crs).isValid():
        raise ValueError(f"Unknown CRS {crs}.")
    return f"{x},{y} [{crs}]"


def _check_legacy_origin(layer_id, origin, distance):
    """Apply a bounded nearest-line check when this QGIS has no POINT_TOLERANCE."""
    from qgis.core import (QgsCoordinateTransform, QgsCsException, QgsFeatureRequest, QgsGeometry, QgsPointXY,
                           QgsProcessingContext, QgsProcessingParameters, QgsProject, QgsRectangle)

    layer = tools._project_layer(layer_id, "INPUT")
    project = QgsProject.instance()
    context = QgsProcessingContext()
    context.setProject(project)
    definition = tools._algorithm(SERVICE_AREA).parameterDefinition("START_POINT")
    target = tools.measures.metric_crs_for(layer)
    if target is None:
        raise ValueError("A metric CRS is needed to check the start point against this network.")
    transform = QgsCoordinateTransform(layer.crs(), target, project)
    reverse = QgsCoordinateTransform(target, layer.crs(), project)
    try:
        start = QgsProcessingParameters.parameterAsPoint(definition, {"START_POINT": origin}, context, layer.crs())
        point = transform.transform(start)
        area = reverse.transformBoundingBox(QgsRectangle(point.x() - distance, point.y() - distance,
                                                         point.x() + distance, point.y() + distance))
        request = QgsFeatureRequest().setFilterRect(area).setNoAttributes().setLimit(10001)
        start_geometry = QgsGeometry.fromPointXY(QgsPointXY(point))
        for count, feature in enumerate(layer.getFeatures(request), 1):
            if count > 10000:
                raise ValueError("Too many nearby lines to check the start point. Use a smaller snap tolerance.")
            geometry = feature.geometry()
            if not geometry.isEmpty():
                geometry.transform(transform)
                gap = geometry.distance(start_geometry)
                if 0 <= gap <= distance:
                    return
    except QgsCsException:
        raise ValueError("The start point or network coordinates could not be transformed.") from None
    raise ValueError("No line of the network is within the requested snap tolerance.")


def service_area(network, origin, minutes, speed_kmh, snap_metres=100, boundary=False, speed_field="",
                 direction_field="", forward="", backward="", both="", default_direction="both"):
    """Prepare a timed service area. The QGIS schema determines the parameter names."""
    if not all(math.isfinite(value) and value > 0 for value in (minutes, speed_kmh, snap_metres)):
        raise ValueError("Duration, speed and snap tolerance must be positive finite numbers.")
    layer = tools._project_layer(network, "INPUT")
    algorithm = tools._algorithm(SERVICE_AREA)
    definitions = {row.name(): row for row in algorithm.parameterDefinitions() if not tools._hidden(row)}
    cost = next((name for name in ("TRAVEL_COST2", "TRAVEL_COST") if name in definitions), None)
    if cost is None or len(definitions["STRATEGY"].options()) != 2:
        raise ValueError("This QGIS version has an unknown service area parameter schema.")
    if default_direction not in ("forward", "backward", "both"):
        raise ValueError("Default direction must be forward, backward or both.")
    values = {"INPUT": layer.id(), "START_POINT": _point(origin), "STRATEGY": 1, cost: minutes / 60,
              "DEFAULT_SPEED": speed_kmh, "OUTPUT_LINES": True, "OUTPUT": boundary}
    if "POINT_TOLERANCE" in definitions:
        values["POINT_TOLERANCE"] = snap_metres
    if speed_field:
        values["SPEED_FIELD"] = speed_field
    values["DEFAULT_DIRECTION"] = {"forward": 0, "backward": 1, "both": 2}[default_direction]
    if direction_field:
        values.update(DIRECTION_FIELD=direction_field, VALUE_FORWARD=forward, VALUE_BACKWARD=backward, VALUE_BOTH=both)
    return prepare(
        SERVICE_AREA, values, objective="Reachable segments on the supplied network",
        assumptions=("The network layer represents the routes allowed for the selected travel mode.",),
        units={cost: "h", "DEFAULT_SPEED": "km/h", "POINT_TOLERANCE": "m", "TOLERANCE": "m"},
        network={"minutes": minutes, "snap_metres": snap_metres},
    )
