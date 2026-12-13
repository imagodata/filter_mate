# -*- coding: utf-8 -*-
"""Which Processing algorithms a model may run, and how each of their parameters may be given.

Plain Python: the caller reads the registry of QGIS and passes what it found. The rule is a list of what is
accepted, not of what is refused:

- registered algorithms, including installed providers and models (whose children the adapter checks);
- an algorithm that makes at least one layer, stored by FilterMate and added to the project
  (undoing the turn removes it), or one of a few that only answer values (statistics). What acts on the project or
  on a data source in place (selection, style, projection, index, truncation, import into a database, upload,
  download) makes no layer, and is left out by this rule alone;
- only parameters of a type known here: layers of the project, an extent, a point, a CRS, a formula, an option, the
  rows of an interpolation (each a layer of the project), and plain values. Any other type (a file or a folder, a
  database connection, a layout, a map theme, a PROJ operation, which names a grid by path or URL, or a type this
  list does not know) is refused when required and stays unset when optional. Outputs use managed storage;
- the few algorithms that make a layer from code or SQL a model would write, or send data out, are refused by name;
- a parameter that would write the sources of the layers in the output is set by FilterMate, never by the model.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

from .json_schema import coerced, validate

# The providers whose algorithms run inside QGIS, in code FilterMate knows: QGIS itself, and FilterMate. A model runs
# through its steps, each checked as its own algorithm. Every other provider (GDAL, GRASS, SAGA, OTB, PDAL, R, the
# scripts of the user, the provider of another plugin) hands its parameters to a command line, a shell script or code
# nobody read here: a text written by a model would be part of that command. Seen in QGIS 3.44 (audit of 2026-11-30):
# grass:v.extract writes "where" between double quotes in a /bin/sh script, unescaped; gdal:contour splits FIELD_NAME
# into arguments; gdal:buffervectors puts GEOMETRY in a -sql.
IN_PROCESS_PROVIDERS = frozenset({"native", "qgis", "3d", "filtermate"})
MODEL_PROVIDERS = frozenset({"model", "project"})  # the models of the profile, and those kept in the project
# What may be handed to a program outside QGIS besides a number and a flag: a simple name. No space (an argument of
# its own), no quote, no $ ` \ % & | ; < > ( ), and never a leading "-" (an option).
_INERT = re.compile(r"[A-Za-z0-9_#][A-Za-z0-9_.:+#-]{0,127}\Z")
OUTSIDE_TEXT = ("it would be handed to a program outside QGIS, which takes only a number, true or false, or a simple "
                "name there (letters, digits and _ . : + - #, no space). Prepare the data inside QGIS first: a filter, "
                "or a native algorithm such as native:extractbyexpression")
# Known in-process raster writers. Other providers' vector memory capability is read from their provider flag.
MEMORY_PROVIDERS = frozenset({"native", "qgis"})
# What makes a layer: FilterMate gives each a managed destination, never a path from the model.
LAYER_DESTINATIONS = frozenset({"sink", "vectorDestination", "rasterDestination", "pointCloudDestination"})
REQUIRED_LAYER_DESTINATION_NOTE = "Required layer. Omit this parameter to let FilterMate create the layer in managed storage."
_DISPLAY_NAME = re.compile(r"[^\W\d_][\w -]{0,199}")
MAX_PROPOSAL_STEPS = 6
PROCESSING_REPORT_NOTE = (
    "This recorded run can be exported with all of its checks, including discrepancies. "
    "Follow this run's Processing details link and choose Export report to save Markdown or JSON. "
    "The save dialog lets the user choose the format, filename and destination. QGIS writes the report at that path."
)
SERVICE_AREA = "native:serviceareafrompoint"
SERVICE_AREA_SCHEMA = {'type': 'object', 'properties': {
    'network': {'type': 'string', 'maxLength': 300, 'minLength': 1},
    'origin': {'type': 'object', 'properties': {'x': {'type': 'number'}, 'y': {'type': 'number'},
                                              'crs': {'type': 'string', 'maxLength': 64}},
               'required': ['x', 'y', 'crs'], 'additionalProperties': False},
    'minutes': {'type': 'number', 'minimum': 0.001},
    'speed_kmh': {'type': 'number', 'minimum': 0.001},
    'snap_metres': {'type': 'number', 'minimum': 0.001, 'default': 100},
    'boundary': {'type': 'boolean', 'default': False},
    'speed_field': {'type': 'string', 'maxLength': 200, 'default': ''},
    'direction_field': {'type': 'string', 'maxLength': 200, 'default': ''},
    'forward': {'type': 'string', 'maxLength': 200, 'default': ''},
    'backward': {'type': 'string', 'maxLength': 200, 'default': ''},
    'both': {'type': 'string', 'maxLength': 200, 'default': ''},
    'default_direction': {'type': 'string', 'enum': ['forward', 'backward', 'both'], 'default': 'both'}},
    'required': ['network', 'origin', 'minutes', 'speed_kmh'], 'additionalProperties': False}
SERVICE_AREA_REQUEST_POINT = "request_point"
SERVICE_AREA_REQUEST_SCHEMA = {**SERVICE_AREA_SCHEMA, 'properties': {
    **SERVICE_AREA_SCHEMA['properties'],
    'origin': {'anyOf': [SERVICE_AREA_SCHEMA['properties']['origin'],
                         {'type': 'string', 'enum': [SERVICE_AREA_REQUEST_POINT]}],
               'description': 'Use request_point for the single x,y [CRS] point in the current request, or give x, y and crs.'},
}}
_POINT_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_REQUEST_POINT = re.compile(
    rf"(?<![\w.,+-])({_POINT_NUMBER})[ \t]*,[ \t]*({_POINT_NUMBER})[ \t]*\[([A-Za-z]+:[A-Za-z0-9_.]+)\]"
)
_LONGER_POINT_LIST = re.compile(r"[0-9][ \t]*,[ \t]*$")


def layer_destination_choice(value):
    """Treat an empty layer destination as the managed default."""
    return None if value == "" else value


def layer_destination_problem(name, choice, *, optional):
    if choice is False and not optional:
        return f"{name} is a required output: it cannot be skipped"
    if choice is None or isinstance(choice, bool):
        return ""
    default = ("Optional layer. Omit it for managed storage, pass true to create it or false to skip it."
               if optional else REQUIRED_LAYER_DESTINATION_NOTE)
    return f"{name}: {default} Use names.{name} for the display name."


def named_layer_destinations(parameters, names, destination_keys):
    """Resolve plain output labels before QGIS receives the managed destinations."""
    given = dict(parameters or {})
    titles = dict(names or {})
    for key in destination_keys:
        value = given.get(key)
        if not isinstance(value, str):
            continue
        label = value.strip(" ")
        if label.casefold() == "temporary_output" or not _DISPLAY_NAME.fullmatch(label):
            continue
        if previous := titles.get(key):
            if not isinstance(previous, str) or previous.strip() != label:
                raise ValueError(f"{key}: the destination label conflicts with names.{key}. Give one display name.")
        titles[key] = label
        given[key] = True
    return given, titles


def processing_run_reference(record):
    """Point layer readers at the execution journal for the recorded checks."""
    return {
        "run_id": record["run_id"],
        "algorithm_id": record["algorithm_id"],
        "status": record["status"],
        "details": "Call processing_history with this run_id to read the recorded checks and sources.",
    }


def processing_run_findings(result):
    """Relay the identifiers and measured coverage from one recorded Processing run."""
    if not isinstance(result, dict):
        return []
    if result.get("status") == "no_recorded_run":
        return ["There is no recorded Processing run for the requested layer.",
                "A Processing report for this layer is unavailable. Ask the user for one reference to the existing "
                "report: the original output layer of a recorded run, its run ID or a previously exported report. "
                "Recomputing would create a new run. Exporting the imported layer cannot recover the old report."]
    if not result.get("run_id"):
        return []
    findings = []
    sources = result.get("sources")
    if isinstance(sources, list):
        source_pages = {}
        for row in sources:
            identifier = row.get("id") if isinstance(row, dict) else None
            if isinstance(identifier, str) and _INERT.fullmatch(identifier):
                page = row.get("page")
                source_pages[identifier] = source_pages.get(identifier, False) or (
                    isinstance(page, str) and page.lower().startswith("https://"))
        if source_pages:
            findings.append(f"Recorded source identifiers: {', '.join(source_pages)}.")
        unlinked = [f"`{identifier}`" for identifier, has_page in source_pages.items() if not has_page]
        if unlinked:
            findings.append(f"Cite these identifiers as inline code: {', '.join(unlinked)}. "
                            "Their source records have no page to link.")
    checks = result.get("checks")
    algorithm = result.get("algorithm_id")
    if algorithm == ZONAL_STATISTICS and isinstance(checks, list):
        for check in checks:
            if isinstance(check, dict) and check.get("rule") == "zonal_raster_coverage":
                findings.extend(_zonal_coverage_findings(check.get("observed")))
    elif algorithm == "filtermate:ndvi" and isinstance(checks, list):
        for check in checks:
            if not isinstance(check, dict) or check.get("rule") != "ndvi_valid_pixels":
                continue
            measured = check.get("observed")
            if not isinstance(measured, dict):
                continue
            count, checked = measured.get("valid_pixels"), measured.get("checked_pixels")
            if type(count) is int and type(checked) is int and 0 <= count <= checked and checked > 0:
                findings.append(f"Valid NDVI pixels observed: {count} among {checked} checked.")
                if measured.get("method") == "sampled":
                    findings.append("The check counted a sample of output pixels.")
                elif measured.get("method") == "exact" and measured.get("total_pixels") == checked:
                    findings.append("The check counted all output pixels.")
                if check.get("status") == "mismatch":
                    findings.append("The trace records a discrepancy in the NDVI pixel check.")
                if count < checked:
                    findings.append("This check does not diagnose why pixels are invalid. Report the cause as unknown "
                                    "unless another recorded observation establishes it.")
    if result.get("report_export"):
        findings.append("If asked how to share or export this report, end with these steps for the requested format. "
                        + PROCESSING_REPORT_NOTE)
    return findings


def local_catalogue_scope(result, *, geometry="", other_matches=()):
    result["scope"] = "registered Processing algorithms in this QGIS session"
    if geometry:
        result["requested_output_geometry"] = geometry
    if not result["total"]:
        result["summary"] = "No registered algorithm matches these filters."
        other_outputs = [{key: row[key] for key in ("id", "name", "status", "geometries")}
                         for row in other_matches if row["geometries"]]
        if other_outputs:
            result["matches_with_other_outputs"] = other_outputs
            result["output_note"] = ("These algorithms match the search words and other filters. "
                                     "Their declared outputs do not match the requested geometry.")
    return result


def local_catalogue_findings(result):
    """Keep a negative lookup within the limits of the checked registry and filters."""
    if not isinstance(result, dict):
        return []
    if result.get("status") == "not_registered":
        lines = ["The local QGIS Processing registry has no algorithm with the identifier supplied to this tool."]
        if result.get("provider_registered") is False:
            lines.append("The provider named by that identifier is absent from the local registry.")
        return lines
    if type(result.get("total")) is not int or result["total"] != 0:
        return []
    geometry = result.get("requested_output_geometry")
    if not isinstance(geometry, str) or not geometry:
        return []
    return [f"No algorithm in the local QGIS Processing catalogue matches this search for {geometry} output."]


def local_diagnosis_findings(result):
    if not isinstance(result, dict):
        return []
    findings = local_catalogue_findings(result.get("algorithm"))
    plugin = result.get("plugin")
    if isinstance(plugin, dict) and plugin.get("listed") is False and plugin.get("loaded") is False:
        findings.append("The requested plugin is absent from the local plugin list and is not loaded. "
                        "This check left its algorithm signatures and output geometries unverified.")
    return findings


def local_plugin_diagnosis(result, *, search_offered):
    if "plugin" in result:
        result["scope"] = "local QGIS session"
        if search_offered:
            result["official_plugin_search"] = {
                "tool": "search_processing_extensions",
                "source": "qgis_plugins",
                "note": "Use this tool with public task keywords when the user requests official repository candidates.",
            }
    return result


def unknown_parameter_problem(given, known):
    unknown = sorted(set(given) - set(known))
    if not unknown:
        return ""
    names = ", ".join(unknown)
    if len(known) <= 10:
        return f"unknown parameter(s) {names}. Use the exact parameter names: {', '.join(known)}"
    return f"unknown parameter(s) {names}. Use the exact parameter names from describe_algorithm"


def _single_step_proposal(arguments, step):
    fields = ("algorithm_id", "parameters", "names")
    if not isinstance(step, dict) or set(step) - {*fields, "id"}:
        raise ValueError("A Processing step takes id, algorithm_id, parameters and names.")
    if not isinstance(step.get("algorithm_id"), str) or not step["algorithm_id"].strip():
        raise ValueError("Give the Processing algorithm_id in the step and use top-level layout_name for its map.")
    if any(key in step and not isinstance(step[key], dict) for key in ("parameters", "names")):
        raise ValueError("The step's parameters and names must be objects.")
    if arguments.get("service_area"):
        raise ValueError("Choose either a Processing step or top-level service_area for one proposal.")
    if conflicts := [key for key in fields if arguments.get(key) and step.get(key) and arguments[key] != step[key]]:
        raise ValueError(f"The Processing step conflicts with these top-level fields: {', '.join(conflicts)}.")
    proposal = {key: value for key, value in arguments.items() if key != "steps"}
    for key in fields:
        if key in step and not proposal.get(key):
            proposal[key] = step[key]
    return proposal


def _origin_from_request(text):
    candidates = set()
    for match in _REQUEST_POINT.finditer(text):
        if _LONGER_POINT_LIST.search(text[:match.start()]):
            continue
        x, y, crs = match.groups()
        x, y = float(x), float(y)
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("request_point requires finite coordinates.")
        authority, code = crs.split(":", 1)
        candidates.add((x, y, f"{authority.upper()}:{code}"))
    if len(candidates) != 1:
        raise ValueError("request_point requires one unambiguous x,y [CRS] point in the current request. "
                         "Give origin with x, y and crs if another point is needed.")
    x, y, crs = candidates.pop()
    return {"x": x, "y": y, "crs": crs}


def _service_area_inputs(sources, resolve_network, request_text):
    fields = SERVICE_AREA_SCHEMA["properties"]
    origin_fields = fields["origin"]["properties"]
    inputs, origin = {}, {}

    def merge(values, definitions, key, value, path=""):
        if key not in definitions:
            raise ValueError(f"Unknown service-area field {path}{key}. Put the service-area inputs in top-level "
                             "service_area and remove parameters.")
        value = coerced(value, definitions[key])
        if errors := validate(value, definitions[key]):
            raise ValueError(f"Invalid service-area field {path}{key}. {errors[0]}")
        if key in values:
            previous = values[key]
            if key == "network":
                same = previous == value
                if resolve_network is not None:
                    identity = resolve_network(previous)
                    same = bool(identity and identity == resolve_network(value))
                if not same:
                    raise ValueError("input_layer and service_area.network must identify the same unique project layer. "
                                     "Use the layer ID in top-level service_area.network and remove parameters.")
            elif previous != value:
                raise ValueError(f"The service-area inputs disagree on {path}{key}. Give one value in service_area.")
        values[key] = value

    aliases = {"input_layer": "network", "snap_tolerance_m": "snap_metres", "snap_tolerance_metres": "snap_metres"}
    for source in sources:
        for key, value in source.items():
            if key == "origin" and value == SERVICE_AREA_REQUEST_POINT:
                value = _origin_from_request(request_text)
            if key in ("origin_x", "origin_y"):
                merge(origin, origin_fields, key[-1], value, "origin.")
            elif key == "origin" and isinstance(value, dict):
                for axis, coordinate in value.items():
                    merge(origin, origin_fields, axis, coordinate, "origin.")
            else:
                merge(inputs, fields, aliases.get(key, key), value)
    if origin:
        inputs["origin"] = origin
    return inputs


def normalize_proposal(arguments, *, resolve_network=None, request_text=""):
    """Validate the proposal envelope and normalize single steps and service areas."""
    if arguments.get("steps") == []:
        arguments = {key: value for key, value in arguments.items() if key != "steps"}
    if "steps" in arguments:
        repeated = {key: arguments[key] for key in ("algorithm_id", "parameters", "names") if arguments.get(key)}
        steps = arguments["steps"]
        if isinstance(steps, list) and any(
                isinstance(step, dict) and str(step.get("algorithm_id")).casefold() in
                {"create_layout", "qgis:create_layout", "qgis_interface:create_layout"} for step in steps):
            raise ValueError("Set layout_name at the top level and remove the create_layout step. "
                             "For one algorithm and its map, use algorithm_id, parameters and layout_name without steps.")
        if isinstance(steps, list) and len(steps) == 1:
            return normalize_proposal(_single_step_proposal(arguments, steps[0]), resolve_network=resolve_network,
                                      request_text=request_text)
        first = steps[0] if isinstance(steps, list) and steps and isinstance(steps[0], dict) else {}
        conflicts = [key for key, value in repeated.items() if first.get(key) != value]
        if arguments.get("service_area"):
            conflicts.append("service_area")
        if conflicts:
            raise ValueError(f"For a Processing chain, remove these top-level fields: {', '.join(conflicts)}. "
                             'Set algorithm_id and parameters inside each step. Put an output link such as '
                             '"INPUT": {"step":"earlier_id","output":"OUTPUT"} in the later step\'s parameters. '
                             "Use names inside a step only for the display names of its outputs.")
        return {key: value for key, value in arguments.items() if key not in repeated}
    parameters = arguments.get("parameters") or {}
    algorithm = arguments.get("algorithm_id")
    service_area = arguments.get("service_area")
    if not isinstance(parameters, dict) or (service_area and not isinstance(service_area, dict)):
        raise ValueError("Supply the Processing inputs as an object.")
    nested = "service_area" in parameters
    uses_service_parameters = nested or (
        algorithm == SERVICE_AREA and any(key in parameters for key in SERVICE_AREA_SCHEMA["required"]))
    if not service_area and not uses_service_parameters:
        if not algorithm:
            raise ValueError("Give algorithm_id, steps or a complete top-level service_area for the Processing proposal.")
        return arguments
    if algorithm and algorithm != SERVICE_AREA:
        raise ValueError("A service area cannot also name a different Processing algorithm.")
    if nested and (extra := sorted(set(parameters) - {"service_area", "input_layer"})):
        raise ValueError(f"Unknown fields beside service_area in parameters: {', '.join(extra)}. "
                         "Put service_area at the top level and remove parameters.")
    given = parameters["service_area"] if nested else parameters
    if not isinstance(given, dict):
        raise ValueError("Supply the service-area inputs as an object.")
    companion = {"input_layer": parameters["input_layer"]} if nested and "input_layer" in parameters else {}
    inputs = _service_area_inputs((companion, given, service_area or {}), resolve_network, request_text)
    if errors := validate(inputs, SERVICE_AREA_SCHEMA):
        raise ValueError(f"Supply a complete service_area, including the origin CRS. {errors[0]} "
                         "Use network, origin {x, y, crs}, minutes, speed_kmh and snap_metres.")
    proposal = dict(arguments)
    proposal.pop("algorithm_id", None)
    proposal.pop("parameters", None)
    proposal["service_area"] = inputs
    return proposal


def is_output_reference(value):
    return isinstance(value, dict) and set(value) == {"step", "output"}


def decode_output_reference(value):
    """Recover a Processing link a model encoded as JSON text."""
    if not isinstance(value, str) or len(value) > 400 or not value.lstrip().startswith("{"):
        return value
    try:
        reference = json.loads(value)
    except (ValueError, RecursionError):
        return value
    if is_output_reference(reference) and all(isinstance(key, str) and key for key in reference.values()):
        return reference
    return value


def chain_parameter_value(kind, value, has_project_layer):
    """Normalize linked inputs using the parameter type and the project's layer names."""
    if kind in LAYER_INPUTS and isinstance(value, list) and len(value) == 1:
        reference = value[0]
        if isinstance(reference, str) and has_project_layer(reference):
            return reference
    multiple = isinstance(value, list)
    members = value if multiple else [value]
    permitted = MULTI_LAYER_INPUTS if multiple else LAYER_INPUTS | {"extent", "crs"}
    if kind not in permitted:
        if any(is_output_reference(member) for member in members):
            raise ValueError("this parameter cannot take a Processing layer reference in that form")
        return value
    normalized = []
    for member in members:
        decoded = decode_output_reference(member)
        normalized.append(member if decoded is not member and has_project_layer(member) else decoded)
    return normalized if multiple else normalized[0]


def resolve_output_reference(parameter, reference, outputs):
    """Resolve a link by its Processing output key and give a usable correction for a broken link."""
    step, output = reference["step"], reference["output"]
    if isinstance(step, str) and isinstance(output, str):
        source = outputs.get((step, output))
        if source is not None:
            return source
    available = [{"step": owner, "output": name} for owner, name in outputs if owner == step]
    if not available:
        available = [{"step": owner, "output": name} for owner, name in outputs]
    example = f" Use one of {json.dumps(available[:8])}." if available else ""
    raise ValueError(f"{parameter}: refer to an enabled layer output of an earlier Processing step. "
                     f"Use the exact Processing output key.{example}")


# What writes a file or a folder of the model's choosing: refused when required, left unset when optional.
FILE_DESTINATIONS = frozenset({"fileDestination", "folderDestination", "vectorTileDestination"})
# Parameters that take layers: only layers of the project, by id or name, never a path or a URL.
LAYER_INPUTS = frozenset({"source", "vector", "raster", "layer", "pointcloud", "mesh"})
MULTI_LAYER_INPUTS = frozenset({"multilayer"})
# The inputs of an interpolation (IDW, TIN): rows "source::~::value source::~::field index::~::source type" joined by
# "::|::". QGIS opens each source from its text, a path or a URL included: FilterMate writes each row again, its source
# a vector layer of the project given by its id, the rest integers.
INTERPOLATION_DATA = "idw_interpolation_data"
# QGIS 4.3 moved the interpolations to its own algorithms, their inputs under another type name, written the same.
INTERPOLATION_TYPES = frozenset({INTERPOLATION_DATA, "interpolationdata"})
# Read by FilterMate before QGIS sees them.
CHECKED_TYPES = LAYER_INPUTS | MULTI_LAYER_INPUTS | INTERPOLATION_TYPES | frozenset({"extent", "point", "crs",
                                                                                    "expression", "enum"})
# Plain values QGIS takes as they are: numbers, texts, field names, flags, tables of values, colours, dates, ranges,
# a geometry as WKT, the bands or dataset groups of an input. Nothing that names a file, a URL or a layer.
PLAIN_TYPES = frozenset({
    "number", "distance", "area", "volume", "scale", "duration", "band", "field", "string", "boolean", "matrix",
    "color", "datetime", "range", "geometry", "raster_calc_expression", "relief_colors", "meshdatasetgroups",
    "meshdatasettime",
    "attribute", "pointcloudattribute",  # an attribute of a point cloud input, by name
    # The size of a pixel, a number: a type of its own for the heatmap since QGIS 4.2 and for the interpolations since
    # 4.3 (2026-11-14: unknown here, these algorithms were refused there while the instructions name them).
    "heatmappixelsize", "interpolationpixelsize",
})
# What a model may give; any other parameter is refused when required, left unset when optional.
GIVEN_TYPES = CHECKED_TYPES | PLAIN_TYPES
# Algorithms that only answer values, and make no layer.
VALUE_ALGORITHMS = frozenset({
    "native:basicstatisticsforfields", "qgis:basicstatisticsforfields", "native:rasterlayerstatistics",
    "qgis:rasterlayerstatistics", "native:rasterlayerproperties", "native:rasterlayeruniquevaluesreport",
    "native:listuniquevalues", "qgis:listuniquevalues", "native:rastersurfacevolume",
})
_CODE = "it runs code or SQL written by the model"
_NETWORK = "it sends a request out of this machine, to an address or with data the model chose"
_SOURCES = ("it writes the source of each layer (a path of this machine, the host and the user of a database) in a "
            "layer the model would then read")
ZONAL_STATISTICS = "native:zonalstatisticsfb"


def enum_parameter_details(options: Sequence[str], multiple: bool) -> Dict[str, Any]:
    """Describe the labels and numeric values accepted for a Processing enum."""
    choice = "an exact option label or its zero-based index from options_by_index"
    return {"options": list(options), "multiple": multiple,
            "options_by_index": {str(index): label for index, label in enumerate(options)},
            "value": f"a list of choices, each {choice}" if multiple else choice}


def restore_enum_parameters(values, selections, definitions):
    """Replay recorded choices by label, keeping an index only if it still names the same option."""
    restored, unavailable = dict(values), []
    for name, selected in selections.items():
        if name not in values:
            continue
        options, multiple = definitions.get(name, ((), False))
        indices = []
        for choice in selected:
            previous, label = choice["index"], choice["label"]
            if label and 0 <= previous < len(options) and options[previous] == label:
                indices.append(previous)
                continue
            matches = [index for index, option in enumerate(options) if label and option == label]
            if len(matches) != 1:
                break
            indices.append(matches[0])
        if len(indices) == len(selected) and (multiple or len(indices) == 1):
            restored[name] = indices if multiple else indices[0]
        else:
            restored.pop(name)
            unavailable.append(name)
    return restored, unavailable


def zonal_raster_problem(provider: str, *, rendered_map_copy: bool = False) -> str:
    if provider == "wms" or rendered_map_copy:  # QGIS uses wms for WMS, WMTS and XYZ images.
        return ("A rendered WMS, WMTS or XYZ map and its local copy supply colours. "
                "Zonal statistics need a numeric raster such as a DEM.")
    return ""


def zonal_result_findings(result):
    """Facts available immediately after QGIS checks the output of zonal statistics."""
    if not isinstance(result, dict) or result.get("algorithm") != ZONAL_STATISTICS:
        return []
    layers = result.get("layers")
    if not isinstance(layers, list) or len(layers) != 1 or not isinstance(layers[0], dict):
        return []
    return _zonal_coverage_findings(layers[0].get("zonal_coverage"))


def _zonal_coverage_findings(coverage):
    if not isinstance(coverage, dict):
        return []
    checked, missing = coverage.get("zones_checked"), coverage.get("zones_without_values")
    if type(checked) is not int or type(missing) is not int or not 0 <= missing <= checked:
        return []
    findings = [f"QGIS checked {checked} output zones. Zones without a usable result among those checked: {missing}."]
    if coverage.get("complete") is False:
        findings.append("The recorded check covered only part of the output zones.")
    if missing:
        findings.append("The counts describe the checked zones. This check does not diagnose why values are missing.")
    return findings


# Refused by name, each with what it does: they make a layer from SQL or Python written by the model, or from a
# database or a web server, or send data out.
DENIED: Dict[str, str] = {
    "qgis:executesql": _CODE, "native:executesql": _CODE, "qgis:advancedpythonfieldcalculator": _CODE,
    "qgis:postgisexecuteandloadsql": _CODE, "native:postgisexecuteandloadsql": _CODE,
    "native:httprequest": _NETWORK, "native:filedownloader": _NETWORK, "native:downloadvectortiles": _NETWORK,
    "native:batchnominatimgeocoder": _NETWORK,  # the addresses of a layer, to the Nominatim server of OpenStreetMap
    # It makes no layer, refused by name all the same.
    "native:openurl": "it hands a URL or a file to the system",
    "native:zonalstatistics": "it adds fields to the source of its input, in place",
    "native:exportlayersinformation": _SOURCES,  # audit of 12/11/2026
    "gdal:executesql": _CODE, "gdal:rastercalculator": _CODE,
}
# Command-line escape hatches are not plain text parameters. The provider still chooses all its normal options.
COMMAND_PARAMETERS = frozenset({"EXTRA", "OPTIONS", "ADDITIONAL_OPTIONS", "COMMAND", "COMMAND_LINE", "SQL"})
# Set by FilterMate whatever the model gives, and not offered to it. An algorithm is refused where QGIS has no such
# parameter. native:mergevectorlayers adds "layer" and "path" (the source of each layer) to its output unless
# ADD_SOURCE_FIELDS is off (seen in QGIS 3.44 on 13/11/2026; older versions always add them).
FORCED: Dict[str, Dict[str, Any]] = {
    "native:mergevectorlayers": {"ADD_SOURCE_FIELDS": False},
}

Parameter = Tuple[str, str, bool]  # name, type, optional


def refusal(algorithm_id: str, provider_id: str, parameters: Sequence[Parameter], deprecated: bool = False) -> str:
    """Why a model may not run this algorithm; "" when it may."""
    if not provider_id:
        return "it has no registered Processing provider"
    if algorithm_id in DENIED:
        return DENIED[algorithm_id]
    if any(name not in {given for given, _, _ in parameters} for name in forced_values(algorithm_id)):
        return f"in this version of QGIS {_SOURCES}"
    if deprecated:
        return "it is deprecated in this version of QGIS"
    forbidden = sorted({kind for _, kind, optional in parameters if not optional and kind not in GIVEN_TYPES
                        and kind not in LAYER_DESTINATIONS and kind not in FILE_DESTINATIONS})
    if forbidden:
        return f"it needs {', '.join(forbidden)} parameters, which are not given by a model"
    files = sorted({kind for _, kind, optional in parameters if kind in FILE_DESTINATIONS and not optional})
    if files:
        return "it writes a file or a folder of its own; only layers can be made"
    if not any(kind in LAYER_DESTINATIONS for _, kind, _ in parameters) and algorithm_id not in VALUE_ALGORITHMS:
        return "it makes no layer: it acts on the project or on a data source in place"
    return ""


def runs_outside(provider_id: str) -> bool:
    """Whether the algorithms of this provider run outside the code of QGIS and FilterMate. A model does not, as a
    provider: its steps are asked one by one."""
    return provider_id not in IN_PROCESS_PROVIDERS and provider_id not in MODEL_PROVIDERS


def outside_value_problem(value: Any) -> str:
    """Why ``value`` cannot be given to an algorithm that runs outside QGIS; "" when it can.

    A number, a flag, nothing, a simple name, or a list of those (the rows of a matrix, several fields, a range).
    """
    if value is None or isinstance(value, (bool, int, float)):
        return ""
    if isinstance(value, str):
        return "" if value == "" or _INERT.match(value) else OUTSIDE_TEXT
    if isinstance(value, (list, tuple)):
        return next((problem for problem in map(outside_value_problem, value) if problem), "")
    return OUTSIDE_TEXT


def forced_values(algorithm_id: str) -> Dict[str, Any]:
    """The parameters of ``algorithm_id`` FilterMate sets itself, with their values; {} for most algorithms."""
    return dict(FORCED.get(algorithm_id, {}))


def matches(query: str, texts: Iterable[Optional[str]]) -> bool:
    """Every word of ``query`` is in one of ``texts``, case and accents aside (a plain lower case here)."""
    haystack = " ".join(text for text in texts if text).casefold()
    return all(word in haystack for word in query.casefold().split())
