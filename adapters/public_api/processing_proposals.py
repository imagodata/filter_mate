"""Verify Processing proposals without creating outputs."""
from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from uuid import uuid4

from ...core.agent.processing_policy import (INTERPOLATION_TYPES, LAYER_DESTINATIONS, LAYER_INPUTS,
                                              MAX_PROPOSAL_STEPS, MULTI_LAYER_INPUTS, SERVICE_AREA)
from . import processing_tools as tools
from .processing_catalogue import catalogue

NDVI_ASSUMPTION = "Use bands from the same acquisition. Apply only the scale and offset still needed for the values QGIS reads."
_STEP_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}\Z")
_VECTOR_SHAPES = {"vector", "point", "line", "polygon", "table"}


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


def layer_geometry(layer):
    from qgis.core import QgsRasterLayer, QgsVectorLayer, QgsWkbTypes

    if isinstance(layer, QgsVectorLayer):
        return QgsWkbTypes.geometryDisplayString(layer.geometryType()).lower()
    return "raster" if isinstance(layer, QgsRasterLayer) else ""


def missing_role_fields(layer, role):
    required = role.get("fields", ())
    return [name for name in required if layer.fields().indexFromName(name) < 0] if required else []


def validate_roles(roles, inputs):
    from qgis.PyQt.QtCore import QCoreApplication
    from qgis.core import QgsProject

    project = QgsProject.instance()
    for role in roles:
        parameter = role["parameter"]
        label = QCoreApplication.translate("AgentPanel", role["label"])
        bindings = [item["layer"] for item in inputs if item["parameter"] == parameter]
        layer = project.mapLayer(bindings[0]) if len(bindings) == 1 else None
        if layer is None or not layer.isValid() or layer_geometry(layer) != role["geometry"]:
            message = QCoreApplication.translate("AgentPanel", "{} requires one layer of the expected geometry ({}).")
            raise ValueError(message.format(label, parameter))
        missing = missing_role_fields(layer, role)
        if missing:
            message = QCoreApplication.translate("AgentPanel", "{} layer '{}' is missing required fields · {}")
            raise ValueError(message.format(label, layer.name(), ", ".join(missing)))


def available_layout_name(name, project):
    base, index = name, 2
    while name and project.layoutManager().layoutByName(name) is not None:
        ending = f" ({index})"
        name = base[:100 - len(ending)] + ending
        index += 1
    return name


def prepare(algorithm_id, parameters=None, names=None, *, objective="", assumptions=(), units=None, network=None,
            layout_name="", linked=None, roles=()):
    from qgis.core import QgsProcessing, QgsProcessingContext, QgsProject
    from ..agent.source_metadata import combined_coverage_notes, sources_of
    from .layouts import MAX_NAME_CHARS, _check_text

    algorithm = tools._algorithm(algorithm_id)
    given = dict(parameters or {})
    linked = linked or {}
    values, destinations = tools._resolve_parameters(algorithm, given, deferred=linked)
    definitions = {parameter.name(): parameter for parameter in algorithm.parameterDefinitions()}
    schema = tools.describe_algorithm(algorithm.id())
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    portable, fields = {}, []
    for field in schema["parameters"]:
        name, kind = field["name"], field["type"]
        definition = definitions[name]
        if name in linked:
            portable[name] = linked[name]
            fields.append(field)
            continue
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
    index = catalogue()
    outputs = [row for row in index.detail(algorithm.id())["outputs"]
               if row["name"] in chosen or row["name"] not in definitions]
    layout_name = tools._plain(layout_name, MAX_NAME_CHARS)[:MAX_NAME_CHARS]
    if layout_name:
        if len(chosen) != 1:
            raise ValueError("A map needs exactly one Processing output layer")
        _check_text(layout_name)
        if QgsProject.instance().layoutManager().layoutByName(layout_name) is not None:
            raise ValueError("This project already has a layout with that name")
    bound = dict(values)
    for name, value in linked.items():
        if isinstance(value, list):
            bound[name] = [layer for layer in value if isinstance(layer, str)]
    links = bindings(definitions, bound)
    project = context.project()
    sources = {layer_id: rows for layer_id in dict.fromkeys(row["layer"] for row in links)
               if (rows := sources_of(project.mapLayer(layer_id)))}
    source_notes = {layer_id: notes for layer_id, rows in sources.items() if (notes := combined_coverage_notes(rows))}
    if roles:
        validate_roles(roles, links)
    if algorithm.id() == SERVICE_AREA and "INPUT" in values and "START_POINT" in values:
        legacy = "POINT_TOLERANCE" not in definitions
        tolerance = (network or {}).get("snap_metres") if legacy else values.get("POINT_TOLERANCE")
        if tolerance is not None and float(tolerance) > 0:
            _check_network_origin(_portable_value(values["INPUT"]), values["START_POINT"], float(tolerance), legacy=legacy)
    if algorithm.id() == "filtermate:ndvi":
        if not linked:
            valid, reason = algorithm.checkParameterValues(dict(values, OUTPUT=QgsProcessing.TEMPORARY_OUTPUT), context)
            if not valid:
                raise ValueError(reason)
        if NDVI_ASSUMPTION not in assumptions:
            assumptions = (*assumptions, NDVI_ASSUMPTION)
    provider_revision = index.provider_revision(schema["provider"])
    signature = _fingerprint([algorithm.id(), provider_revision, fields, outputs, portable, links, sources, layout_name])
    return {
        "algorithm_id": algorithm.id(), "name": schema["name"], "provider": schema["provider"],
        "provider_revision": provider_revision,
        "objective": tools._plain(objective, 250), "parameters": portable, "names": names, "fields": fields,
        "inputs": links, "outputs": outputs, "signature": signature,
        "source_notes": source_notes,
        "assumptions": list(assumptions), "units": dict(units or {}),
        "roles": list(roles),
        "network": deepcopy(network), "layout_name": layout_name, "layout_output": next(iter(chosen), "") if layout_name else "",
        "verification": "linked_inputs_pending" if linked else "inputs_checked",
        "deferred": "QGIS will validate the algorithm and any staged inputs at execution.",
    }


def _output_ref(value):
    return isinstance(value, dict) and set(value) == {"step", "output"}


def _layer_outputs(step):
    destinations = {row["name"] for row in step["fields"] if row["type"] in LAYER_DESTINATIONS}
    return [row for row in step["outputs"] if row["name"] in destinations]


def _chain_parameters(algorithm, parameters, outputs):
    fields = {row["name"]: row for row in catalogue().detail(algorithm.id())["inputs"]}
    plain, linked = {}, {}
    for name, value in parameters.items():
        members = value if isinstance(value, list) else [value]
        if not any(_output_ref(member) for member in members):
            plain[name] = value
            continue
        field = fields.get(name, {})
        kind = field.get("type", "")
        permitted = MULTI_LAYER_INPUTS if isinstance(value, list) else LAYER_INPUTS | {"extent", "crs"}
        if kind not in permitted:
            raise ValueError(f"{name}: this parameter cannot take a Processing layer reference in that form")
        resolved = []
        for member in members:
            if not _output_ref(member):
                resolved.append(tools._project_layer(member, name).id())
                continue
            step, output = member["step"], member["output"]
            source = outputs.get((step, output)) if isinstance(step, str) and isinstance(output, str) else None
            if source is None:
                raise ValueError(f"{name}: refer to an enabled layer output of an earlier Processing step")
            shape = source["geometry"]
            expected = set(field["geometries"])
            if shape and expected and shape not in expected and not _compatible_vector_shape(shape, expected):
                raise ValueError(f"{name}: {step}.{output} produces {shape}; expected {', '.join(sorted(expected))}")
            resolved.append(member)
        linked[name] = resolved if isinstance(value, list) else resolved[0]
    return plain, linked


def _compatible_vector_shape(shape, expected):
    # A provider may only declare a generic vector result. QGIS checks the real geometry when it exists.
    return (shape == "vector" and bool(expected & _VECTOR_SHAPES)
            or shape in _VECTOR_SHAPES and "vector" in expected)


def prepare_chain(steps, objective="", *, layout_name=""):
    """Verify a short sequence without creating any of its outputs."""
    if not isinstance(steps, list) or not 2 <= len(steps) <= MAX_PROPOSAL_STEPS:
        raise ValueError(f"A Processing chain needs 2 to {MAX_PROPOSAL_STEPS} steps")
    plans, outputs, ids = [], {}, set()
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict) or set(step) - {"id", "algorithm_id", "parameters", "names"}:
            raise ValueError("A Processing step takes id, algorithm_id, parameters and names")
        key = step.get("id")
        if not isinstance(key, str) or not _STEP_ID.fullmatch(key) or key in ids:
            raise ValueError("Each Processing step needs a distinct id starting with a letter")
        ids.add(key)
        parameters, names = step.get("parameters", {}), step.get("names", {})
        if not isinstance(parameters, dict) or not isinstance(names, dict):
            raise ValueError(f"{key}: parameters and names must be objects")
        try:
            algorithm = tools._algorithm(step.get("algorithm_id"))
            plain, linked = _chain_parameters(algorithm, parameters, outputs)
            plan = prepare(algorithm.id(), plain, names, linked=linked,
                           layout_name=layout_name if index == len(steps) else "")
            if set(parameters) - {field["name"] for field in plan["fields"]}:
                raise ValueError("Every supplied parameter must be available in the Processing review")
        except ValueError as exc:
            raise ValueError(f"{key}: {exc}") from None
        plans.append(dict(plan, id=key))
        outputs.update({(key, row["name"]): row for row in _layer_outputs(plan)})
    plan = {"steps": plans, "objective": tools._plain(objective, 250),
            "signature": _fingerprint([(step["id"], step["signature"]) for step in plans])}
    if plans[-1]["layout_name"]:
        plan["layout_name"] = plans[-1]["layout_name"]
    return plan


def revise_chain(plan, steps=None, *, layout_name=None):
    if steps is None:
        steps = [{key: step[key] for key in ("id", "algorithm_id", "parameters", "names")} for step in plan["steps"]]
    return prepare_chain(steps, objective=plan["objective"],
                         layout_name=plan.get("layout_name", "") if layout_name is None else layout_name)


def revise(plan, parameters=None, names=None, layout_name=None):
    return prepare(plan["algorithm_id"], plan["parameters"] if parameters is None else parameters,
                   plan["names"] if names is None else names, objective=plan["objective"],
                   assumptions=plan["assumptions"], units=plan["units"], network=plan["network"],
                   layout_name=plan.get("layout_name", "") if layout_name is None else layout_name,
                   roles=plan.get("roles", ()))


def recipe_steps(plan):
    chain = plan.get("steps")
    if chain:
        steps = _chain_recipe_steps(chain)
    else:
        steps = [{"tool": "run_algorithm", "label": plan["name"],
                  "arguments": {key: plan[key] for key in ("algorithm_id", "parameters", "names")}}]
    name = plan.get("layout_name")
    if not name:
        return steps
    last = steps[-1]
    if chain:
        output = next(row for row in last["made"] if row["output"] == chain[-1]["layout_output"])
    else:
        output = {"id": uuid4().hex, "name": plan["names"].get(plan["layout_output"]) or plan["name"],
                  "output": plan["layout_output"]}
        last["made"] = [output]
    layer = output["id"]
    steps.append({"tool": "create_layout", "label": name,
                  "arguments": {"name": name, "title": name, "layers": [layer], "extent_layer": layer}})
    return steps


def _chain_recipe_steps(steps):
    layers, recipe = {}, []

    def reference(value):
        return layers[value["step"], value["output"]] if _output_ref(value) else value

    for step in steps:
        arguments = {key: step[key] for key in ("algorithm_id", "names")}
        arguments["parameters"] = {key: [reference(item) for item in value] if isinstance(value, list)
                                   else reference(value) for key, value in step["parameters"].items()}
        made = []
        for row in _layer_outputs(step):
            output = row["name"]
            layer_id = uuid4().hex
            layers[step["id"], output] = layer_id
            made.append({"id": layer_id, "output": output, "name": step["names"].get(output) or output})
        recipe.append({"tool": "run_algorithm", "label": f"{step['id']} · {step['name']}", "arguments": arguments,
                       "made": made})
    return recipe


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
    from qgis.PyQt.QtCore import QCoreApplication

    current = revise_chain(plan) if "steps" in plan else revise(plan)
    if current["signature"] != plan["signature"]:
        raise ValueError(QCoreApplication.translate(
            "AgentPanel", "The Processing algorithm, project layers, selection or source information changed. Review the proposal again."))
    return current


def _check_network_origin(reference, origin, distance, *, legacy=False):
    """Check a local network before review, including the selected subset if requested."""
    from qgis.core import (QgsCoordinateTransform, QgsCsException, QgsFeatureRequest, QgsGeometry, QgsPointXY,
                           QgsProcessingContext, QgsProcessingParameters, QgsProject, QgsRectangle)

    selected = isinstance(reference, dict) and reference.get("selected_only")
    layer = tools._project_layer(reference["layer"] if isinstance(reference, dict) else reference, "INPUT")
    if not legacy:
        from .introspection import _is_web_service

        if _is_web_service(layer):
            return  # the provider will apply POINT_TOLERANCE when the approved run reads the service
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
        if selected:
            request.setFilterFids(layer.selectedFeatureIds())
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
    raise ValueError(f"No line of '{layer.name()}' is within the requested snap tolerance of {distance:g} m "
                     f"from {origin}. Check the start coordinates and their CRS.")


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
    values = {"INPUT": layer.id(), "START_POINT": tools.point_text(origin), "STRATEGY": 1, cost: minutes / 60,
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
