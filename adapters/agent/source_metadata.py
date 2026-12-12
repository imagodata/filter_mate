"""Keep the catalogue evidence for resources that QGIS actually opens."""
from __future__ import annotations

import json
import math
from collections import OrderedDict
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from ...core.agent.bathymetry import GMRT_PRODUCTS
from ...core.agent.library_products import DECLARATIONS
from ...core.agent.open_data import FOOTPRINT_NOTES, KIND_WFS, _metadata, _text, raster_metadata, source_problem
from .processing_checks import raster_pixel_coverage

LAYER_PROPERTY = "filtermate/source_metadata"
MAX_CANDIDATES = 256
MAX_SOURCES = 24
_candidates = OrderedDict()
_project = None


def _catalogue_link(value):
    if not isinstance(value, str) or not value.lower().startswith("https://") or source_problem(value, True):
        return ""
    url = urlsplit(value)
    return urlunsplit((url.scheme, url.netloc, url.path, "", ""))


def _source(row):
    fields = ("id", "title", "publisher", "platform", "service", "format", "accessed", "collection_id")
    metadata = row.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    clean = {key: _text(row[key]) for key in fields if isinstance(row.get(key), str) and row[key].strip()}
    page = _catalogue_link(row.get("page"))
    if page:
        clean["page"] = page
    extras = _metadata(metadata.get("licence"), metadata.get("updated"), metadata.get("start"),
                       metadata.get("end"), metadata.get("bbox"), metadata.get("resolution_metres"),
                       metadata.get("requested_bbox"))
    footprint = metadata.get("footprint_relation")
    if extras.get("requested_bbox") and isinstance(footprint, str) and (footprint in FOOTPRINT_NOTES or footprint == "unknown"):
        extras["footprint_relation"] = footprint
    product = row.get("grid_product") if clean.get("platform") == "gmrt_bathymetry" else clean.get("collection_id")
    key = clean.get("platform"), product if isinstance(product, str) else clean.get("id")
    for url, facts in DECLARATIONS.get(key, ()):
        declared = facts.get("licence")
        if declared and extras.setdefault("licence", declared) == declared:
            extras["licence_reference"] = url
            break
    if extras:
        clean["metadata"] = extras
    raster = raster_metadata(row.get("raster"))
    if raster:
        clean["raster"] = raster
    transfer = row.get("vector_observation")
    if clean.get("service") == KIND_WFS and isinstance(transfer, dict):
        observation = _vector_observation(transfer)
        if observation:
            clean["vector_observation"] = observation
    if clean.get("platform") == "gmrt_bathymetry" and row.get("grid_product") in GMRT_PRODUCTS:
        clean["grid_product"] = row["grid_product"]
        clean["vertical_datum"] = "unknown"
        # GridServer's COARDS NetCDF declares the same altitude grid in metres. The GeoTIFF lacks this tag.
        clean["value_unit"] = "m"
        observed = _grid_observation(row.get("grid_observation"))
        if observed:
            clean["grid_observation"] = observed
    return clean


def _vector_observation(value):
    mode = value.get("mode")
    if mode not in ("copy", "stream", "unknown"):
        return {}
    result = {"mode": mode}
    for key in ("area_filter_applied", "copy_complete"):
        if type(value.get(key)) is bool:
            result[key] = value[key]
    for key in ("server_count", "copied_count"):
        count = value.get(key)
        if type(count) is int and 0 <= count <= 2**63 - 1:
            result[key] = count
    return result


def _grid_observation(value):
    if not isinstance(value, dict):
        return {}
    pixels = value.get("pixel_size")
    if (not isinstance(pixels, list) or len(pixels) != 2
            or not all(type(size) in (float, int) and 0 < size < 1e15 for size in pixels)):
        return {}
    result = {"pixel_size": pixels, "crs": _text(value.get("crs")), "map_unit": _text(value.get("map_unit"))}
    coverage = value.get("coverage")
    if not isinstance(coverage, dict) or coverage.get("method") not in ("exact", "sampled"):
        return result
    keys = ("valid_pixels", "checked_pixels", "total_pixels")
    counts = [coverage.get(key) for key in keys]
    if not all(type(count) is int for count in counts) or not 0 <= counts[0] <= counts[1] <= counts[2]:
        return result
    result["coverage"] = dict(zip(keys, counts), method=coverage["method"])
    limits = coverage.get("value_range")
    if (isinstance(limits, list) and len(limits) == 2
            and all(type(value) in (int, float) and -1e20 < value < 1e20 for value in limits)):
        result["coverage"]["value_range"] = limits
    return result


def _cache():
    from qgis.core import QgsProject

    global _project
    project = QgsProject.instance()
    if _project is not project:
        if _project is not None:
            for name in ("cleared", "readProject"):
                try:
                    getattr(_project, name).disconnect(_candidates.clear)
                except (RuntimeError, TypeError):
                    pass
        _candidates.clear()
        _project = project
        project.cleared.connect(_candidates.clear)
        project.readProject.connect(_candidates.clear)
    return _candidates


def remember(platform, base, kind, datasets):
    """Index returned URLs and exact service layer names until the project changes."""
    cache = None
    for dataset in datasets:
        for resource in dataset.get("resources", ()):
            url, typename = resource.get("url"), resource.get("typename")
            if not url and not typename:
                continue
            if cache is None:
                cache = _cache()
            key = (base, typename) if typename else url
            row = _source(dict(dataset, platform=platform, service=kind, format=resource.get("format"),
                               raster=resource.get("raster"), page=dataset.get("page") or (base if typename else "")))
            cache[key] = row
            cache.move_to_end(key)
            if len(cache) > MAX_CANDIDATES:
                cache.popitem(last=False)


def attach(layer, key, *, fallback=None, requested_bbox=None):
    row = _cache().get(key) if _candidates else None
    if not row and not fallback:
        return {}
    evidence = {**(fallback or {}), **(row or {})}
    metadata = {**(fallback or {}).get("metadata", {}), **evidence.get("metadata", {})}
    if requested_bbox is not None:
        metadata["requested_bbox"] = requested_bbox
    source = _source(dict(evidence, metadata=metadata, accessed=datetime.now(timezone.utc).isoformat()))
    keep(layer, [source])
    return source


def keep(layer, sources):
    if sources:
        layer.setCustomProperty(LAYER_PROPERTY, json.dumps(sources[:MAX_SOURCES], ensure_ascii=False))


def observe_gmrt_grid(layer, source):
    """Record the loaded asset's pixel size and coverage. Finite pixels in topo may be background data."""
    from qgis.core import QgsUnitTypes

    sizes = [layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()]
    if not all(math.isfinite(value) and value > 0 for value in sizes):
        return
    crs = layer.crs()
    observed = {"pixel_size": sizes, "crs": crs.authid(), "map_unit": QgsUnitTypes.toString(crs.mapUnits()),
                "coverage": raster_pixel_coverage(layer, include_value_range=True)}
    keep(layer, [_source(dict(source, grid_observation=observed))])


def sources_of(layer):
    if layer is None or not hasattr(layer, "customProperty"):
        return []
    raw = layer.customProperty(LAYER_PROPERTY, "")
    if not isinstance(raw, str) or not raw or len(raw) > 48_000:
        return []
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    cleaned = [_source(row) for row in rows[:MAX_SOURCES] if isinstance(row, dict)]
    return [row for row in cleaned if row.get("id")]
