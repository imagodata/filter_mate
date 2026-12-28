"""Project-scoped journal of Processing runs and the layers they actually created."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
from datetime import datetime, timezone
from uuid import uuid4

from qgis.core import Qgis, QgsProcessingParameters, QgsProject, QgsWkbTypes

from ...core.agent.processing_policy import FILE_DESTINATIONS, LAYER_DESTINATIONS, ZONAL_STATISTICS, layer_destination_choice
from ..public_api import processing_tools as tools
from ..public_api.processing_catalogue import _outputs, _source_shapes
from ..public_api.processing_proposals import _portable_value, bindings
from . import processing_checks, source_metadata
from .recipes_store import SCOPE

KEY = "processing_journal"
LAYER_PROPERTY = "filtermate/processing_run"
SCHEMA = 1
KEEP_ORPHANED = 200
SERVICE_AREAS = frozenset({"native:serviceareafrompoint", "native:serviceareafromlayer"})
_TRACE_ID = re.compile(r"[0-9a-f]{32}\Z")
_SECRET = re.compile(r"password|passwd|secret|credential|(?:api|access)[_-]?key|token|authcfg", re.I)
_LOCATION = re.compile(r"://|(?:^|[\s\"'=])(?:/|[A-Za-z]:[\\/]|\.\.[\\/])|\|layername=", re.I)
logger = logging.getLogger("FilterMate.Processing")


def _safe(value):
    if isinstance(value, str):
        if _LOCATION.search(value) or _SECRET.search(value) or len(value) > 1600:
            return None
        return value
    if isinstance(value, list):
        rows = [_safe(item) for item in value]
        return None if any(item is None for item in rows) else rows
    if isinstance(value, dict):
        source = _safe(value.get("layer"))
        if source and set(value) <= {"layer", "selected_only"}:
            return {"layer": source, "selected_only": bool(value.get("selected_only"))}
        return None
    return value


def _messages(lines):
    return [cleaned for line in list(lines)[-12:] if (cleaned := _safe(tools._plain(line, 350)))]


def _check(output, rule, observed=None, expected=None, status="unverified"):
    return {"output": output, "rule": rule, "status": status, "observed": observed, "expected": expected}


def _extent_bounds(extent):
    return [extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()]


def output_checks(row, layer, expected_geometry):
    """Facts read from an opened result, independent of the model's report."""
    output = row["output"]
    kind = row["layer_kind"]
    geometry = kind.replace("_", "")
    if kind == "vector":
        geometry = (QgsWkbTypes.geometryDisplayString(layer.geometryType()).lower()
                    if layer.isSpatial() else "table")
    matches = expected_geometry in (geometry, kind)
    checks = [_check(output, "output", True, True, "passed"),
              _check(output, "geometry", geometry, expected_geometry or None,
                     ("passed" if matches else "mismatch") if expected_geometry else "unverified")]
    if geometry != "table":
        crs = layer.crs()
        observed_crs = (crs.authid() or "custom") if crs.isValid() else None
        checks.append(_check(output, "crs", observed_crs, "valid", "passed" if observed_crs else "mismatch"))
        bounds = _extent_bounds(layer.extent())
        if (row.get("feature_count") == 0 or not all(math.isfinite(value) for value in bounds)
                or bounds[0] > bounds[2] or bounds[1] > bounds[3]):
            bounds = None
        checks.append(_check(output, "extent", bounds, "finite bounds", "passed" if bounds else "unverified"))
    count = row.get("feature_count")
    if isinstance(count, int) and count >= 0:
        checks.append(_check(output, "feature_count", count, status="passed"))
    if kind == "raster":
        pixel_size = [layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()]
        if all(math.isfinite(value) and value > 0 for value in pixel_size):
            checks.append(_check(output, "pixel_size", pixel_size, status="passed"))
        provider = layer.dataProvider()
        if layer.bandCount() == 1 and provider is not None:
            has_nodata = provider.sourceHasNoDataValue(1)
            value = provider.sourceNoDataValue(1) if has_nodata else None
            if has_nodata and not math.isfinite(value):
                value = str(value)
            checks.append(_check(output, "nodata", value, status="passed" if has_nodata else "unverified"))
    return checks


def intersection_checks(row, layer):
    """Count identical geometries and sum feature areas without interpreting coverage as a union."""
    from qgis.core import QgsFeatureRequest
    from ..public_api import measures

    output = row["output"]
    crs = layer.crs()
    metric = crs.isValid() and not measures.needs_metric_crs(crs)
    limit = 2_000
    skipped = [_check(output, "duplicate_geometries", expected=0), _check(output, "planar_area_m2")]
    if row.get("feature_count", -1) > limit:
        return skipped
    request = QgsFeatureRequest().setNoAttributes().setLimit(limit + 1)
    areas, geometries, duplicates = [], set(), 0
    for index, feature in enumerate(layer.getFeatures(request)):
        if index == limit:
            return skipped
        geometry = feature.geometry()
        if geometry.isEmpty():
            continue
        digest = hashlib.sha256(geometry.asWkb()).digest()
        duplicates += int(digest in geometries)
        geometries.add(digest)
        if metric:
            areas.append(geometry.area())
    area = math.fsum(areas)
    return [_check(output, "duplicate_geometries", duplicates, 0, "mismatch" if duplicates else "passed"),
            _check(output, "planar_area_m2", area, status="passed")
            if metric and math.isfinite(area) else skipped[1]]


def service_area_check(row, layer):
    output = row["output"]
    if output == "OUTPUT_LINES":
        observed = processing_checks.service_area_connectivity(layer)
        status = "unverified"
        if observed["disconnected_areas"]:
            status = "mismatch"
        elif observed["complete"] and observed["areas_checked"] and not observed["empty_areas"]:
            status = "passed"
        return _check(output, "service_area_connectivity", observed, "Connected lines for each start point", status)
    if output == "OUTPUT_NON_ROUTABLE":
        count = row.get("feature_count", -1)
        return _check(output, "service_area_non_routable", count if count >= 0 else None, 0,
                      "passed" if count == 0 else "mismatch" if count > 0 else "unverified")
    count = processing_checks.service_area_reached_points(layer)
    return _check(output, "service_area_reached_points", count, status="passed" if count is not None else "unverified")


def ndvi_checks(row, layer, requested_extent):
    output = row["output"]
    observed = processing_checks.raster_pixel_coverage(layer)
    status = "unverified"
    if observed and observed["method"] == "exact":
        status = "passed" if observed["valid_pixels"] else "mismatch"
    checks = [_check(output, "ndvi_valid_pixels", observed, "At least one valid pixel", status)]
    if requested_extent is not None and not requested_extent.isEmpty():
        extent = layer.extent()
        # Rounding at an exact pixel edge can vary with the provider's extent precision.
        tolerance = min(layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()) * 1e-8
        covered = (extent.xMinimum() <= requested_extent.xMinimum() + tolerance
                   and extent.yMinimum() <= requested_extent.yMinimum() + tolerance
                   and extent.xMaximum() >= requested_extent.xMaximum() - tolerance
                   and extent.yMaximum() >= requested_extent.yMaximum() - tolerance)
        checks.append(_check(output, "ndvi_requested_extent", _extent_bounds(extent), _extent_bounds(requested_extent),
                             "passed" if covered else "mismatch"))
    return checks


def _report_value(value):
    if isinstance(value, dict):
        return {key: _report_value(item) for key, item in value.items() if isinstance(key, str) and _safe(key)}
    if isinstance(value, list):
        return [_report_value(item) for item in value]
    if isinstance(value, str):
        safe = _safe(value)
        return safe if safe is not None else "[redacted]"
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def report_sources(rows):
    """Share the catalogue evidence without private locations or source fingerprints."""
    sources = []
    for row in rows:
        clean = _report_value(row)
        page = source_metadata._catalogue_link(row.get("page"))
        if page:
            clean["page"] = page
        metadata = row.get("metadata", {})
        if "licence_reference" in metadata:
            licence_reference = source_metadata._catalogue_link(metadata["licence_reference"])
            if licence_reference:
                clean["metadata"]["licence_reference"] = licence_reference
                licence = metadata.get("licence")
                # The public declaration can contain the bilingual separator " / ", which resembles a local path.
                if (licence_reference, licence) in source_metadata.declared_licences(row):
                    clean["metadata"]["licence"] = licence
            else:
                clean["metadata"].pop("licence_reference", None)
        if comparison := source_metadata.catalogue_comparison(row.get("catalogue_fallback"), metadata,
                                                               row.get("vector_observation"),
                                                               grid=row.get("grid_observation"),
                                                               schema=row.get("vector_schema")):
            clean["catalogue_fallback"] = _report_value(comparison)
            if reference_page := comparison["reference"].get("page"):
                clean["catalogue_fallback"]["reference"]["page"] = reference_page
        else:
            clean.pop("catalogue_fallback", None)
        sources.append(clean)
    return sources


def report_payload(record):
    """The shareable details of a run. Project references and source fingerprints stay in its journal."""
    fields = ("run_id", "algorithm_id", "name", "started", "qgis_version", "provider", "provider_version", "project_crs",
              "status", "elapsed_ms", "error", "measures", "warnings", "messages", "omitted", "not_made", "model_steps",
              "checks", "units", "enum_selections")
    payload = {key: record[key] for key in fields if key in record}
    payload["schema"] = SCHEMA
    payload["inputs"] = [{key: row.get(key) for key in ("parameter", "name", "crs", "selected_only", "selected_count")}
                         for row in record.get("inputs", ())]
    payload["layers"] = [{key: row.get(key) for key in ("output", "name", "layer_kind")}
                         for row in record.get("layers", ())]
    bindings_by_parameter = {}
    for row in payload["inputs"]:
        bindings_by_parameter.setdefault(row["parameter"], []).append(row["name"])
    for key in ("parameters", "defaults"):
        payload[key] = {name: bindings_by_parameter.get(name, value) for name, value in record.get(key, {}).items()}
    report = _report_value(payload)
    if sources := report_sources(record.get("sources", ())):
        report["sources"] = sources
    references = []
    for row in record.get("references", ()):
        clean = _report_value(row)
        link = source_metadata._catalogue_link(row.get("url"))
        if link:
            clean["url"] = link
            references.append(clean)
    if references:
        report["references"] = references
    return report


def _record_is_valid(item):
    if not isinstance(item, dict) or not _TRACE_ID.fullmatch(str(item.get("run_id", ""))):
        return False
    for key in ("parameters", "defaults", "measures", "names", "units"):
        if key in item and not isinstance(item[key], dict):
            return False
    enums = item.get("enum_selections", {})
    if not isinstance(enums, dict) or not all(
            isinstance(key, str) and isinstance(rows, list) and all(
                isinstance(row, dict) and type(row.get("index")) is int
                and "label" in row and (row["label"] is None or isinstance(row["label"], str)) for row in rows)
            for key, rows in enums.items()):
        return False
    for key in ("messages", "warnings", "omitted", "not_made"):
        if key in item and (not isinstance(item[key], list) or not all(isinstance(value, str) for value in item[key])):
            return False
    for key, fields in (("inputs", {"parameter", "layer", "name", "crs", "selected_count", "selected_only", "fingerprint"}),
                        ("layers", {"output", "layer_id", "name", "layer_kind"}),
                        ("model_steps", {"step", "algorithm_id"}),
                        ("checks", {"output", "rule", "observed", "expected", "status"}),
                        ("sources", {"id"}), ("references", {"title", "url", "kind"})):
        if key in item and (not isinstance(item[key], list)
                            or not all(isinstance(row, dict) and fields <= row.keys() for row in item[key])):
            return False
    checks = item.get("checks", ())
    return (all(isinstance(row[field], str) for row in checks for field in ("output", "rule", "status"))
            and all(isinstance(row["layer"], str) for row in item.get("inputs", ()))
            and all(isinstance(row.get("metadata", {}), dict) for row in item.get("sources", ()))
            and isinstance(item.get("algorithm_id"), str) and isinstance(item.get("elapsed_ms", 0), (int, float)))


def read(project=None):
    project = QgsProject.instance() if project is None else project
    raw, found = project.readEntry(SCOPE, KEY, "")
    if not found or len(raw) > 32_000_000:
        return []
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA or not isinstance(payload.get("runs"), list):
        return []
    return [item for item in payload["runs"] if _record_is_valid(item)]


def find(run_id, project=None):
    return next((row for row in reversed(read(project)) if row["run_id"] == run_id), None)


def for_layer(layer):
    run_id = str(layer.customProperty(LAYER_PROPERTY, "")) if layer is not None else ""
    return find(run_id) if _TRACE_ID.fullmatch(run_id) else None


def attach_reference(run_id, value, project):
    from ...core.agent.library import MAX_ENTRIES, reference

    rows = read(project)
    run = next((row for row in rows if row["run_id"] == run_id), None)
    if run is None:
        raise ValueError("The Processing run is unavailable in this project")
    item = reference(value, include_review=True)
    references = [row for row in run.get("references", ()) if row["url"] != item["url"]]
    if len(references) >= MAX_ENTRIES:
        raise ValueError("This Processing run has reached its reference limit")
    run["references"] = [*references, item]
    project.writeEntry(SCOPE, KEY, json.dumps({"schema": SCHEMA, "runs": rows}, ensure_ascii=False))


def _append(project, record):
    runs = read(project)
    pinned = {layer.customProperty(LAYER_PROPERTY, "") for layer in project.mapLayers().values()}
    orphans = {row["run_id"] for row in [item for item in runs if item["run_id"] not in pinned][-KEEP_ORPHANED:]}
    runs = [row for row in runs if row["run_id"] in pinned or row["run_id"] in orphans]
    runs.append(record)
    project.writeEntry(SCOPE, KEY, json.dumps({"schema": SCHEMA, "runs": runs}, ensure_ascii=False))


class ProcessingAttempt:
    def __init__(self, algorithm_id):
        self.project = QgsProject.instance()
        self.started = time.monotonic()
        self.project_changed = False
        self.output_types = {}
        self.requested_ndvi_extent = None
        self.zonal_statistics = ()
        self.record = {
            "run_id": uuid4().hex, "algorithm_id": tools._plain(algorithm_id, 200),
            "started": datetime.now(timezone.utc).isoformat(), "qgis_version": Qgis.QGIS_VERSION,
            "project_crs": self.project.crs().authid(), "status": "failed", "layers": [], "checks": [],
        }

    @property
    def id(self):
        return self.record["run_id"]

    def __enter__(self):
        self.project.cleared.connect(self._project_changed)
        self.project.readProject.connect(self._project_changed)
        return self

    def _project_changed(self, *_):
        self.project_changed = True

    def ensure_project(self):
        if self.project_changed:
            raise ValueError("The project changed during Processing. The result could not be added.")

    def identify(self, algorithm):
        provider = algorithm.provider()
        self.record.update(algorithm_id=algorithm.id(), name=algorithm.displayName(),
                           provider=provider.id() if provider is not None else "")
        self.output_types = {row["name"]: row["geometry"] for row in _outputs(algorithm, _source_shapes())}
        version = getattr(provider, "versionInfo", None)
        if callable(version):
            try:
                self.record["provider_version"] = _safe(tools._plain(str(version() or ""), 140)) or ""
            except Exception:
                logger.debug("Processing provider version unavailable", exc_info=True)
        if tools._is_model(algorithm):
            self.record["model_steps"] = [
                {"step": key, "algorithm_id": child.algorithmId()}
                for key, child in list(tools._children(algorithm).items())[:100]
            ]

    def resolved(self, algorithm, values, names, given, context):
        definitions = {parameter.name(): parameter for parameter in algorithm.parameterDefinitions()}
        self.record["inputs"] = bindings(definitions, values)
        sources = {}
        for layer_id in dict.fromkeys(row["layer"] for row in self.record["inputs"]):
            for source in source_metadata.sources_of(self.project.mapLayer(layer_id)):
                requested = source.get("metadata", {}).get("requested_bbox", ())
                key = (source.get("platform"), source["id"], source.get("format"), source.get("accessed"), tuple(requested))
                if key not in sources and len(sources) < source_metadata.MAX_SOURCES:
                    sources[key] = source
        if sources:
            self.record["sources"] = list(sources.values())
        parameters, defaults, masked, enums = {}, {}, [], {}
        for key, item in definitions.items():
            if item.type() in LAYER_DESTINATIONS:
                if key in given:
                    parameters[key] = layer_destination_choice(given[key])
                continue
            if item.type() in FILE_DESTINATIONS or (tools._hidden(item) and key not in values):
                continue
            value = _portable_value(values[key]) if key in values else tools._json(item.defaultValue())
            if value is None:
                continue
            safe = None if _SECRET.search(key) else _safe(value)
            if safe is None:
                masked.append(key)
            elif key in values:
                parameters[key] = safe
            else:
                defaults[key] = safe
            if safe is not None and item.type() == "enum":
                try:
                    options = item.options()
                    selected = (QgsProcessingParameters.parameterAsEnums(item, values, context) if item.allowMultiple()
                                else [QgsProcessingParameters.parameterAsEnum(item, values, context)])
                    if all(type(index) is int and 0 <= index < len(options) for index in selected):
                        enums[key] = [{"index": index, "label": _safe(str(options[index]))} for index in selected]
                except (ValueError, RuntimeError, TypeError):
                    logger.debug("Could not record Processing choices for %s", key, exc_info=True)
        self.record.update(parameters=parameters, defaults=defaults, omitted=masked,
                           names={key: tools._plain(str(value), 200) for key, value in (names or {}).items()
                                  if key in definitions and definitions[key].type() in LAYER_DESTINATIONS})
        if enums:
            self.record["enum_selections"] = enums
        if algorithm.id() in SERVICE_AREAS:
            units = {"DEFAULT_SPEED": "km/h", "POINT_TOLERANCE": "m", "TOLERANCE": "m"}
            if parameters.get("STRATEGY", defaults.get("STRATEGY")) == 1:
                units.update(TRAVEL_COST2="h", TRAVEL_COST="h")
            self.record["units"] = {key: unit for key, unit in units.items() if key in parameters or key in defaults}
        elif algorithm.id() == ZONAL_STATISTICS:
            self.zonal_statistics = QgsProcessingParameters.parameterAsEnums(definitions["STATISTICS"], values, context)
        elif algorithm.id() == "filtermate:ndvi" and values.get("EXTENT"):
            red = self.project.mapLayer(values.get("RED", ""))
            if red is not None:
                try:
                    self.requested_ndvi_extent = QgsProcessingParameters.parameterAsExtent(
                        definitions["EXTENT"], values, context, red.crs())
                except (ValueError, RuntimeError, TypeError):
                    logger.debug("Could not record requested NDVI extent", exc_info=True)

    def layer(self, row, layer):
        self.record["layers"].append({key: row[key] for key in ("output", "layer_id", "name", "layer_kind")})
        source_metadata.keep_lineage(layer, self.record.get("sources", []))
        output = row["output"]
        try:
            checks = output_checks(row, layer, self.output_types.get(output))
        except (ValueError, RuntimeError, TypeError):
            logger.debug("Could not inspect Processing output %s", output, exc_info=True)
            checks = [_check(output, "output", True, True, "passed"), _check(output, "inspection")]
        algorithm = self.record["algorithm_id"]
        try:
            if (algorithm == "native:intersection" and row["layer_kind"] == "vector"
                    and QgsWkbTypes.geometryDisplayString(layer.geometryType()).lower() == "polygon"):
                checks.extend(intersection_checks(row, layer))
            elif algorithm in SERVICE_AREAS and row["layer_kind"] == "vector":
                checks.append(service_area_check(row, layer))
            elif algorithm == "filtermate:ndvi" and row["layer_kind"] == "raster":
                checks.extend(ndvi_checks(row, layer, self.requested_ndvi_extent))
            elif algorithm == ZONAL_STATISTICS and row["layer_kind"] == "vector":
                observed = processing_checks.zonal_result_coverage(layer, self.zonal_statistics)
                status = "unverified"
                if observed and observed["zones_without_values"]:
                    status = "mismatch"
                elif observed and observed["complete"] and observed["zones_checked"]:
                    status = "passed"
                checks.append(_check(output, "zonal_raster_coverage", observed, 0, status))
                row["zonal_coverage"] = dict(observed or {}, status=status)
        except (ValueError, RuntimeError, TypeError):
            logger.debug("Could not inspect Processing result %s for %s", output, algorithm, exc_info=True)
            if not any(item["rule"] == "inspection" for item in checks):
                checks.append(_check(output, "inspection"))
        self.record["checks"].extend(checks)

    def finish(self, result, feedback):
        self.record["status"] = "succeeded"
        self.record["messages"] = _messages(feedback)
        self.record["not_made"] = result.get("not_made", [])
        self.record["checks"].extend(_check(output, "output", False, True, "mismatch")
                                    for output in self.record["not_made"])
        self.record["measures"] = result.get("measures", {})
        self.record["warnings"] = _messages(result.get("warnings", []))

    def __exit__(self, exc_type, exc, traceback):
        for signal in (self.project.cleared, self.project.readProject):
            try:
                signal.disconnect(self._project_changed)
            except (TypeError, RuntimeError):
                pass
        if self.project_changed:
            return
        self.record["elapsed_ms"] = round((time.monotonic() - self.started) * 1000)
        if exc is not None:
            self.record["status"] = "cancelled" if str(exc) == "stopped" else "failed"
            from ...infrastructure.logging.redaction import mask_sensitive_text
            said = tools._plain(mask_sensitive_text(str(exc)), 350)
            self.record["error"] = _safe(said) or "Processing failed."
        try:
            _append(self.project, self.record)
        except Exception:
            logger.exception("Could not save Processing provenance")
