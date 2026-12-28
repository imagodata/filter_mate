"""Keep the catalogue evidence for resources that QGIS actually opens."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import OrderedDict
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from ...core.agent.bathymetry import GMRT_PRODUCTS
from ...core.agent.library_products import DECLARATIONS
from ...core.agent.open_data import (EXTENT_NOTES, FOOTPRINT_NOTES, KIND_CKAN, KIND_DATAGOUV, KIND_ELEVATION, KIND_OPENDATASOFT,
                                     KIND_POPULATION, KIND_STAC, KIND_WFS, KIND_WMS, KIND_WMTS, RASTER_GRID_NOTES,
                                     RASTER_RESOLUTION_NOTE, _metadata, _text, extent_note, extent_relation,
                                     geographic_bounds, global_bounds, raster_metadata, source_problem)
from .processing_checks import raster_pixel_coverage

LAYER_PROPERTY = "filtermate/source_metadata"
# Keep the persisted key used by earlier projects for STAC band bindings.
ACQUIRED_SOURCE_PROPERTY = "filtermate/stac_asset_source"
LINEAGE_SOURCE_PROPERTY = "filtermate/lineage_source"
_SOURCE_BINDINGS = (ACQUIRED_SOURCE_PROPERTY, LINEAGE_SOURCE_PROPERTY)
MAX_CANDIDATES = 256
MAX_SOURCES = 24
MAX_VECTOR_FIELDS = 64
HTTPS_FILE = "https_file"
_CATALOGUES = {KIND_CKAN, KIND_DATAGOUV, KIND_OPENDATASOFT, KIND_WFS, KIND_WMS, KIND_WMTS}
_FILE_CATALOGUES = {KIND_CKAN, KIND_DATAGOUV, KIND_OPENDATASOFT}
_candidates = OrderedDict()
_catalogue_datasets = OrderedDict()
_file_previews = OrderedDict()
_project = None


def _catalogue_link(value):
    if not isinstance(value, str) or not value.lower().startswith("https://") or source_problem(value, True):
        return ""
    url = urlsplit(value)
    return urlunsplit((url.scheme, url.netloc, url.path, "", ""))


def declared_licences(row):
    platform = row.get("platform")
    product = row.get("grid_product") if platform == "gmrt_bathymetry" else row.get("collection_id")
    identifier = product if isinstance(product, str) else row.get("id")
    if not isinstance(platform, str) or not isinstance(identifier, str):
        return ()
    return tuple((url, fields["licence"]) for url, fields in DECLARATIONS.get((platform, identifier), ())
                 if fields.get("licence"))


def _source(row):
    fields = ("id", "title", "publisher", "platform", "service", "format", "accessed", "collection_id")
    metadata = row.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    clean = {key: _text(row[key]) for key in fields if isinstance(row.get(key), str) and row[key].strip()}
    page = _catalogue_link(row.get("page"))
    if page:
        clean["page"] = page
    if row.get("file_access") in ("download", "remote"):
        clean["file_access"] = row["file_access"]
    extras = _metadata(metadata.get("licence"), metadata.get("updated"), metadata.get("start"),
                       metadata.get("end"), metadata.get("bbox"), metadata.get("resolution_metres"),
                       metadata.get("requested_bbox"), temporal_coverage=metadata.get("temporal_coverage"))
    if licence_reference := _catalogue_link(metadata.get("licence_reference")):
        extras["licence_reference"] = licence_reference
    footprint = metadata.get("footprint_relation")
    if extras.get("requested_bbox") and isinstance(footprint, str) and (footprint in FOOTPRINT_NOTES or footprint == "unknown"):
        extras["footprint_relation"] = footprint
    for url, declared in declared_licences({**clean, "grid_product": row.get("grid_product")}):
        if extras.setdefault("licence", declared) == declared:
            extras["licence_reference"] = url
            break
    if extras:
        clean["metadata"] = extras
    raster = raster_metadata(row.get("raster"))
    if raster:
        clean["raster"] = raster
    transfer = row.get("vector_observation")
    if clean.get("service") == KIND_WFS and isinstance(transfer, dict):
        observation = vector_observation(transfer)
        if observation:
            clean["vector_observation"] = observation
    if clean.get("platform") == "gmrt_bathymetry" and row.get("grid_product") in GMRT_PRODUCTS:
        clean["grid_product"] = row["grid_product"]
        clean["vertical_datum"] = "unknown"
        # GridServer's COARDS NetCDF declares the same altitude grid in metres. The GeoTIFF lacks this tag.
        clean["value_unit"] = "m"
    if (clean.get("service") in (KIND_STAC, KIND_ELEVATION, KIND_POPULATION)
            or "grid_product" in clean or "file_access" in clean):
        observed = _grid_observation(row.get("grid_observation"), extras.get("requested_bbox"))
        if observed:
            clean["grid_observation"] = observed
    if clean.get("service") == KIND_STAC:
        fallback = imagery_fallback(row.get("imagery_fallback"))
        if fallback:
            clean["imagery_fallback"] = fallback
    elif clean.get("service") in _CATALOGUES:
        schema = _vector_schema(row.get("vector_schema")) if clean.get("file_access") else {}
        if schema:
            clean["vector_schema"] = schema
        if comparison := catalogue_comparison(row.get("catalogue_fallback"), extras, clean.get("vector_observation"),
                                               grid=clean.get("grid_observation"), schema=schema):
            clean["catalogue_fallback"] = comparison
    return clean


def _catalogue_citation(value):
    """Public identity and comparable declarations of an earlier catalogue product."""
    identifier, platform = value.get("id"), value.get("platform")
    if not isinstance(identifier, str) or not identifier.strip() or not isinstance(platform, str) or not platform.strip():
        return {}
    # Configured platforms can use qualified endpoints. A provenance label needs only the public host.
    if any(character in platform for character in "/?#@"):
        address = platform if "://" in platform else "https://" + platform
        try:
            platform = urlsplit(address).hostname or ""
        except ValueError:
            return {}
    if not platform:
        return {}
    citation = {"id": _text(identifier), "platform": _text(platform)}
    for key in ("title", "service"):
        if isinstance(value.get(key), str) and value[key].strip():
            citation[key] = _text(value[key])
    if page := _catalogue_link(value.get("page")):
        citation["page"] = page
    metadata = value.get("metadata")
    if isinstance(metadata, dict):
        declarations = _metadata(metadata.get("licence"), metadata.get("updated"), metadata.get("start"),
                                 metadata.get("end"), metadata.get("bbox"), metadata.get("resolution_metres"),
                                 temporal_coverage=metadata.get("temporal_coverage"))
        if declarations:
            citation["metadata"] = declarations
    if citation.get("service") == KIND_WFS and (preview := _wfs_preview(value.get("wfs_preview"))):
        citation["wfs_preview"] = preview
    elif citation.get("service") in _FILE_CATALOGUES:
        if preview := _raster_preview(value.get("raster_preview")):
            citation["raster_preview"] = preview
        if preview := _vector_preview(value.get("vector_preview")):
            citation["vector_preview"] = preview
    return citation


def _wfs_preview(value):
    if not isinstance(value, dict) or not (area := geographic_bounds(value.get("bbox"))):
        return {}
    checked_at = value.get("checked_at")
    if not isinstance(checked_at, str) or not checked_at:
        return {}
    result = {"bbox": area, "checked_at": _text(checked_at)}
    status = value.get("status")
    if status in ("response_verified", "empty_in_scope", "empty_reported", "sample_readable", "unverified"):
        result["status"] = status
    if value.get("encoding") == "geojson" and status in ("response_verified", "empty_in_scope"):
        result["encoding"] = "geojson"
    for key in ("server_count", "features_read"):
        if (count := _feature_count(value.get(key))) is not None:
            result[key] = count
    if scope := _wfs_count_scope(value.get("count_scope")):
        result["count_scope"] = scope
    return result


def _wfs_count_scope(value):
    if not isinstance(value, dict):
        return {}
    crs, bbox = value.get("crs"), value.get("bbox")
    if not isinstance(crs, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,20}:[A-Za-z0-9_.-]{1,40}", crs):
        return {}
    if (not isinstance(bbox, list) or len(bbox) != 4
            or not all(type(coord) in (int, float) and -1e15 < coord < 1e15 for coord in bbox)
            or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]):
        return {}
    return {"crs": crs, "bbox": bbox}


def _feature_count(value):
    return value if type(value) is int and 0 <= value <= 2**63 - 1 else None


def _compare_wfs_counts(preview, acquired, area, observation):
    reference_count = preview.get("server_count")
    observation = observation if isinstance(observation, dict) else {}
    acquired_count = _feature_count(observation.get("server_count"))
    if reference_count is None or acquired_count is None:
        return {"status": "unverified"}
    if preview["bbox"] != area or acquired.get("requested_bbox") != area:
        return {"status": "different_area"}
    if observation.get("attribute_filter_applied") is True:
        return {"status": "filtered"}
    if observation.get("attribute_filter_applied") is not False:
        return {"status": "unverified"}
    if preview.get("encoding") != observation.get("encoding"):
        return {"status": "different_method"}
    reference_scope = preview.get("count_scope")
    acquired_scope = _wfs_count_scope(observation.get("count_scope"))
    if not reference_scope or not acquired_scope:
        return {"status": "unverified"}
    if reference_scope != acquired_scope:
        return {"status": "different_area"}
    return {"status": "equal" if reference_count == acquired_count else "different",
            "reference_count": reference_count, "acquired_count": acquired_count}


def _file_preview(value):
    if not isinstance(value, dict):
        return {}
    asset_id, checked_at = value.get("asset_id"), value.get("checked_at")
    if (not isinstance(asset_id, str) or not re.fullmatch(r"file:[0-9a-f]{24}", asset_id)
            or not isinstance(checked_at, str) or not checked_at):
        return {}
    if not (bbox := geographic_bounds(value.get("bbox"))):
        return {}
    return {"asset_id": asset_id, "checked_at": _text(checked_at), "bbox": bbox}


def _raster_preview(value):
    if (preview := _file_preview(value)) and (grid := _grid_observation(value.get("grid"))):
        return dict(preview, grid=grid)
    return {}


def _vector_preview(value):
    if (preview := _file_preview(value)) and (schema := _vector_schema(value.get("schema"))):
        return dict(preview, schema=schema)
    return {}


def _vector_schema(value):
    if not isinstance(value, dict):
        return {}
    geometry, fields = value.get("geometry"), value.get("fields")
    if (not isinstance(geometry, str) or not re.fullmatch(r"[A-Za-z0-9 ]{1,40}", geometry)
            or geometry == "Unknown" or not isinstance(fields, dict) or len(fields) > MAX_VECTOR_FIELDS):
        return {}
    if not all(isinstance(name, str) and re.fullmatch(r"[\w][\w .-]{0,99}", name)
               and type(kind) is int and kind > 0 for name, kind in fields.items()):
        return {}
    return {"geometry": geometry, "fields": dict(sorted(fields.items()))}


def vector_file_schema(layer):
    """Record geometry and attribute definitions without reading any attribute values."""
    from qgis.core import QgsWkbTypes

    fields = layer.fields()
    if fields.count() > MAX_VECTOR_FIELDS:
        return {}
    return _vector_schema({"geometry": QgsWkbTypes.displayString(layer.wkbType()),
                           "fields": {field.name(): int(field.type()) for field in fields}})


def _compare_vector_schemas(reference, acquired):
    if not (acquired := _vector_schema(acquired)):
        return {"status": "unverified"}
    earlier, current = reference["fields"], acquired["fields"]
    return {"status": "equal" if reference == acquired else "different",
            "reference_geometry": reference["geometry"], "acquired_geometry": acquired["geometry"],
            "fields_added": sorted(current.keys() - earlier.keys()),
            "fields_removed": sorted(earlier.keys() - current.keys()),
            "field_types_changed": sorted(name for name in current.keys() & earlier.keys()
                                          if earlier[name] != current[name])}


def _compare_raster_grids(reference, acquired, area):
    result = {"resolution": "unverified"}
    if acquired := _grid_observation(acquired):
        if all(grid["crs"] and grid["map_unit"] for grid in (reference, acquired)):
            if reference["crs"] != acquired["crs"] or reference["map_unit"] != acquired["map_unit"]:
                result["resolution"] = "different_crs"
            else:
                equal = all(math.isclose(left, right, rel_tol=1e-6)
                            for left, right in zip(reference["pixel_size"], acquired["pixel_size"]))
                result["resolution"] = "equal" if equal else "different"
        result["coverage"] = {"reference": extent_relation(reference.get("bbox"), area),
                              "acquired": extent_relation(acquired.get("bbox"), area)}
    return result


def catalogue_comparison(value, acquired, observation=None, *, grid=None, schema=None):
    """Compare catalogue declarations and observations on the files or services."""
    if not isinstance(value, dict) or not isinstance(value.get("reference"), dict):
        return {}
    reference = _catalogue_citation(value["reference"])
    if not reference:
        return {}
    previous = reference.get("metadata", {})
    acquired = acquired if isinstance(acquired, dict) else {}
    acquired = _metadata(acquired.get("licence"), acquired.get("updated"), acquired.get("start"), acquired.get("end"),
                         acquired.get("bbox"), acquired.get("resolution_metres"), acquired.get("requested_bbox"))
    fields = ("start", "end", "updated", "resolution_metres", "licence", "bbox")
    changes = {field: {"reference": previous.get(field), "acquired": acquired.get(field)}
               for field in fields if previous.get(field) != acquired.get(field)}
    result = {"reference": reference, "differences": changes}
    raster = reference.get("raster_preview", {})
    vector = reference.get("vector_preview", {})
    area = geographic_bounds(value.get("bbox")) or acquired.get("requested_bbox") or raster.get("bbox") or vector.get("bbox")
    if area:
        result["bbox"] = area
        result["coverage"] = {}
        for key, metadata in (("reference", previous), ("acquired", acquired)):
            bounds = metadata.get("bbox")
            result["coverage"][key] = "unknown" if global_bounds(bounds) else extent_relation(bounds, area)
    if preview := reference.get("wfs_preview"):
        result["wfs_counts"] = _compare_wfs_counts(preview, acquired, area, observation)
    if raster:
        result["raster_grid"] = _compare_raster_grids(raster["grid"], grid, area)
    if vector:
        result["vector_schema"] = _compare_vector_schemas(vector["schema"], schema)
    return result


def _catalogue_key(platform, identifier):
    # Platform spellings accepted by resolve_platform refer to a single catalogue. Dataset ids are case sensitive.
    platform = platform.strip().lower()
    for scheme in ("https://", "http://"):
        if platform.startswith(scheme):
            platform = platform[len(scheme):]
    return platform.rstrip("/"), identifier.strip()


def _file_preview_id(resource_url):
    return f"file:{_source_digest(resource_url.split('#', 1)[0])[:24]}"


def catalogue_file_preview(selected, resource_url, kind):
    """Return the cached check of this exact replacement file and layer kind."""
    key = (*_catalogue_key(selected["platform"], selected["id"]), _file_preview_id(resource_url))
    return _file_previews.get(key, {}).get(kind, {})


def remember_file_preview(platform, dataset, resource_url):
    """Retain checks by file and the latest observation of each kind for a dataset citation."""
    key = _catalogue_key(platform, dataset["id"])
    row = _catalogue_datasets.get(key)
    if row is None:
        return
    availability = dataset["availability"]
    asset_id = _file_preview_id(resource_url)
    common = {"asset_id": asset_id, "checked_at": availability.get("checked_at"),
              "bbox": dataset["metadata"].get("requested_bbox")}
    updated = dict(row)
    previews = {"raster": _raster_preview(dict(common, grid=availability.get("grid_observation"))),
                "vector": _vector_preview(dict(common, schema=availability.get("vector_schema")))}
    for kind, preview in previews.items():
        field = f"{kind}_preview"
        if preview:
            updated[field] = preview
        elif row.get(field, {}).get("asset_id") == asset_id:
            updated.pop(field, None)
    _catalogue_datasets[key] = updated
    _catalogue_datasets.move_to_end(key)
    file_key = (*key, asset_id)
    _file_previews.pop(file_key, None)
    if any(previews.values()):
        _file_previews[file_key] = previews
        if len(_file_previews) > MAX_CANDIDATES:
            _file_previews.popitem(last=False)


def prepare_catalogue_fallback(selected_key, reference):
    """Validate an explicit replacement against the current project's catalogue results, before acquisition."""
    if reference is None:
        return None
    selected = candidate(selected_key)
    if not selected or selected.get("service") not in _CATALOGUES or not selected.get("id") or not selected.get("platform"):
        raise ValueError("Search the enabled catalogue for the exact resource to acquire before recording a fallback.")
    if not isinstance(reference, dict) or not all(isinstance(reference.get(key), str) and reference[key].strip()
                                                   for key in ("platform", "id")):
        raise ValueError("Give the platform and exact dataset identifier of the earlier catalogue result.")
    reference_key = _catalogue_key(reference["platform"], reference["id"])
    if reference_key == _catalogue_key(selected["platform"], selected["id"]):
        raise ValueError("Choose a different catalogue dataset for the replacement.")
    previous = _catalogue_datasets.get(reference_key)
    if not previous:
        raise ValueError("Search the catalogue for the exact earlier dataset first.")
    bbox_value = reference.get("bbox")
    bbox = geographic_bounds(bbox_value)
    if bbox_value is not None and (not bbox or bbox[1] >= bbox[3] or bbox[0] == bbox[2] or (bbox[0], bbox[2]) == (180, -180)):
        raise ValueError("Give the comparison area as [west, south, east, north] in degrees.")
    return selected, {"reference": previous, **({"bbox": bbox} if bbox else {})}


def imagery_fallback(value):
    """The primary catalogue and its scene references when a band came from a fallback search."""
    if not isinstance(value, dict):
        return {}
    platform, reason = value.get("primary_platform"), value.get("reason")
    if not isinstance(platform, str) or not platform.strip() or reason not in ("no_compatible_assets", "no_matches"):
        return {}
    result = {"primary_platform": _text(platform), "reason": reason}
    references = value.get("references")
    if isinstance(references, list):
        result["references"] = []
        for scene in references[:5]:
            if not isinstance(scene, dict) or not isinstance(scene.get("id"), str) or not scene["id"].strip():
                continue
            metadata = scene.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            observed = _metadata(start=metadata.get("start"), end=metadata.get("end"),
                                 resolution=metadata.get("resolution_metres"))
            result["references"].append({"id": _text(scene["id"]), "metadata": observed})
    return result


def vector_observation(value):
    mode = value.get("mode")
    if mode not in ("copy", "stream", "unknown"):
        return {}
    result = {"mode": mode}
    for key in ("area_filter_applied", "attribute_filter_applied", "copy_complete"):
        if type(value.get(key)) is bool:
            result[key] = value[key]
    for key in ("server_count", "copied_count"):
        if (count := _feature_count(value.get(key))) is not None:
            result[key] = count
    if scope := _wfs_count_scope(value.get("count_scope")):
        result["count_scope"] = scope
    if mode == "copy" and value.get("encoding") == "geojson":
        result["encoding"] = "geojson"
        outside = value.get("outside_count")
        if type(outside) is int and 0 <= outside <= result.get("server_count", -1):
            result["outside_count"] = outside
    if mode == "copy" and copy_count_differs(result):
        result["copy_complete"] = False
    return result


def copy_count_differs(observation):
    server, copied = observation.get("server_count"), observation.get("copied_count")
    return server is not None and copied is not None and server - observation.get("outside_count", 0) != copied


def _grid_observation(value, requested=None):
    if not isinstance(value, dict):
        return {}
    pixels = value.get("pixel_size")
    if (not isinstance(pixels, list) or len(pixels) != 2
            or not all(type(size) in (float, int) and 0 < size < 1e15 for size in pixels)):
        return {}
    result = {"pixel_size": pixels, "crs": _text(value.get("crs")), "map_unit": _text(value.get("map_unit"))}
    if bounds := geographic_bounds(value.get("bbox")):
        result["bbox"] = bounds
    if requested:
        result["extent_relation"] = extent_relation(result.get("bbox"), requested)
    if value.get("resolution_differs") is True:
        result["resolution_differs"] = True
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


def _clear_candidates(*_):
    _candidates.clear()
    _catalogue_datasets.clear()
    _file_previews.clear()


def _cache():
    from qgis.core import QgsProject

    global _project
    project = QgsProject.instance()
    if _project is not project:
        if _project is not None:
            for name in ("cleared", "readProject"):
                try:
                    getattr(_project, name).disconnect(_clear_candidates)
                except (RuntimeError, TypeError):
                    pass
        _clear_candidates()
        _project = project
        project.cleared.connect(_clear_candidates)
        project.readProject.connect(_clear_candidates)
    return _candidates


def remember(platform, base, kind, datasets):
    """Index returned URLs and exact service layer names until the project changes."""
    cache = None
    for dataset in datasets:
        if kind in _CATALOGUES and dataset.get("id"):
            if cache is None:
                cache = _cache()
            citation = _catalogue_citation(dict(dataset, platform=platform, service=kind))
            if citation:
                reference_key = _catalogue_key(platform, citation["id"])
                previous = _catalogue_datasets.get(reference_key, {})
                if previous.get("service") == kind:
                    for field in ("wfs_preview", "raster_preview", "vector_preview"):
                        if field in previous:
                            citation.setdefault(field, previous[field])
                _catalogue_datasets[reference_key] = citation
                _catalogue_datasets.move_to_end(reference_key)
                if len(_catalogue_datasets) > MAX_CANDIDATES:
                    _catalogue_datasets.popitem(last=False)
        for resource in dataset.get("resources", ()):
            url, typename = resource.get("url"), resource.get("typename")
            if not url and not typename:
                continue
            if cache is None:
                cache = _cache()
            key = (base, typename) if typename else url
            row = _source(dict(dataset, platform=platform, service=kind, format=resource.get("format"),
                               raster=resource.get("raster"), page=dataset.get("page") or (base if typename else "")))
            if kind == KIND_STAC and key in cache:
                previous = cache[key]
                identity = ("platform", "collection_id", "id", "format")
                if previous is None or any(previous.get(field) != row.get(field) for field in identity):
                    # The URL alone cannot identify a band when several catalogue entries use it.
                    row = None
            cache[key] = row
            cache.move_to_end(key)
            if len(cache) > MAX_CANDIDATES:
                cache.popitem(last=False)


def attach(layer, key, *, fallback=None, requested_bbox=None, catalogue_fallback=None):
    if catalogue_fallback:
        row, comparison = catalogue_fallback
    else:
        row, comparison = candidate(key), None
    if not row and not fallback:
        return {}
    evidence = {**(fallback or {}), **(row or {})}
    metadata = {**(fallback or {}).get("metadata", {}), **evidence.get("metadata", {})}
    if requested_bbox is not None:
        metadata["requested_bbox"] = requested_bbox
    source = dict(evidence, metadata=metadata)
    if comparison:
        source["catalogue_fallback"] = comparison
    from qgis.core import QgsRasterLayer, QgsVectorLayer

    raster_layer = isinstance(layer, QgsRasterLayer) and layer.isValid()
    stac_raster = source.get("service") == KIND_STAC and raster_layer
    if raster_layer and (stac_raster or source.get("file_access")):
        declared = raster_metadata(source.get("raster")).get("spatial_resolution")
        source["grid_observation"] = grid_observation(layer, include_bounds=True, declared_metres=declared)
    if source.get("file_access") and comparison and comparison["reference"].get("vector_preview"):
        if isinstance(layer, QgsVectorLayer) and layer.isValid():
            source["vector_schema"] = vector_file_schema(layer)
    source = acquired(source)
    if (source.get("file_access") or source.get("service") in (KIND_WFS, KIND_WMS, KIND_WMTS)
            or (stac_raster and source.get("collection_id") and source.get("id"))):
        keep_acquisition(layer, source)
    else:
        keep(layer, [source])
    return source


def attach_file(layer, requested_url, resolved_url, filename, *, downloaded, catalogue_fallback=None):
    """Keep the catalogue citation when known, or cite the host that served the file."""
    location = urlsplit(resolved_url)
    # Uncatalogued URLs can contain access credentials in the path as well as in the query.
    origin = urlunsplit((location.scheme, location.netloc, "/", "", ""))
    identity = urlunsplit((location.scheme, location.netloc, location.path, location.query, ""))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    inner_name = filename[:-3] if filename.endswith(".gz") else filename
    fallback = {
        "id": f"file:{digest[:24]}", "title": layer.name(), "platform": location.hostname, "service": HTTPS_FILE,
        "page": origin, "format": inner_name.rpartition(".")[2],
        "file_access": "download" if downloaded else "remote",
    }
    return attach(layer, requested_url, fallback=fallback, catalogue_fallback=catalogue_fallback)


def served_from(layer) -> str:
    """The server a layer copied or read from a web file came from (``attach_file``), "" for any other layer. A file
    cited by its catalogue keeps the page of the catalogue, not the server: not told."""
    try:
        records = json.loads(layer.customProperty(LAYER_PROPERTY, "") or "[]")
        return next((record.get("page") or "" for record in records if record.get("service") == HTTPS_FILE), "")
    except (ValueError, TypeError, AttributeError, RuntimeError):
        return ""


def acquired(record):
    """Stamp evidence once for an acquisition."""
    return _source(dict(record, accessed=datetime.now(timezone.utc).isoformat()))


def candidate(resource):
    """The catalogue evidence for a resource returned in the current project."""
    return _cache().get(resource) if _candidates else None


def keep(layer, sources, *, keep_binding=False):
    if sources:
        if not keep_binding:
            for key in _SOURCE_BINDINGS:
                if layer.customProperty(key, ""):
                    layer.removeCustomProperty(key)
        layer.setCustomProperty(LAYER_PROPERTY, json.dumps(sources[:MAX_SOURCES], ensure_ascii=False))


def keep_acquisition(layer, source):
    """Record the provenance of the resource a newly acquired layer actually uses."""
    _keep_bound(layer, [source], ACQUIRED_SOURCE_PROPERTY)


def keep_lineage(layer, sources):
    """Record the sources of a produced dataset without identifying it as an original asset."""
    _keep_bound(layer, sources, LINEAGE_SOURCE_PROPERTY)


def _keep_bound(layer, sources, key):
    if sources:
        keep(layer, sources)
        project = layer.project()
        _bind_source(layer, key, _provenance_source(layer), project.fileName() if project else "")


def _source_digest(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _asset_source_digest(source):
    # OGR can carry the layer's current subset at the end of its URI. Filtering leaves its source file intact.
    return _source_digest(source.partition("|subset=")[0])


def _relative_asset_digest(source, project_file):
    if not project_file:
        return ""
    from qgis.core import QgsPathResolver

    path, separator, options = source.partition("|")
    relative = QgsPathResolver(project_file).writePath(path)
    # Saved copies live beside the project, even when GDAL opens a member of an archive.
    if relative.startswith(("./", "/vsizip/./", "/vsigzip/./")):
        return _asset_source_digest(relative + separator + options)
    return ""


def _bind_source(layer, key, source, project_file):
    absolute, relative = _asset_source_digest(source), _relative_asset_digest(source, project_file)
    # Keep the absolute match for Save As when the project still refers to these files in their old folder.
    layer.setCustomProperty(key, f"{absolute}:{relative}" if relative else absolute)


def _source_matches_binding(source, binding, project_file):
    absolute, _, relative = binding.partition(":")
    return (absolute == _asset_source_digest(source)
            or bool(relative and relative == _relative_asset_digest(source, project_file)))


def relocate_source_binding(layer, previous_source, project_file, *, original_sources=()):
    """Move the provenance binding when FilterMate copies its file into durable storage."""
    project = layer.project()
    previous_project = project.fileName() if project else ""
    for key in _SOURCE_BINDINGS:
        binding = layer.customProperty(key, "")
        if not isinstance(binding, str) or not binding:
            continue
        if _source_matches_binding(previous_source, binding, previous_project):
            _bind_source(layer, key, layer.source(), project_file)
        elif original_sources and _source_matches_binding(original_sources[0], binding, previous_project):
            _bind_source(layer, key, original_sources[1], project_file)


def _provenance_source(layer):
    from ..qgis.stream_copy import record_of, stream_base

    if copy := record_of(layer):
        return stream_base(copy.stream_source, copy.stream_provider)
    return stream_base(layer.source(), layer.providerType())


def _matches_asset_binding(layer, binding):
    if not isinstance(binding, str):
        return False
    project = layer.project()
    project_file = project.fileName() if project else ""
    if _source_matches_binding(_provenance_source(layer), binding, project_file):
        return True
    from ..qgis.coverage_layers.snapshots import registry
    from ..qgis.stream_copy import saved_record, stream_base

    derived = registry().get(layer.id())
    if derived is None or derived.source != layer.source():
        return False
    if copy := saved_record(layer):
        return _source_matches_binding(stream_base(copy.stream_source, copy.stream_provider), binding, project_file)
    return _source_matches_binding(stream_base(derived.base_source, derived.base_provider), binding, project_file)


def stac_asset(layer):
    """Return a single identified asset when the loaded source still matches the recorded acquisition."""
    if not layer.customProperty(ACQUIRED_SOURCE_PROPERTY, ""):
        return {}
    rows = sources_of(layer)
    return rows[0] if len(rows) == 1 and rows[0].get("service") == KIND_STAC else {}


def grid_observation(layer, *, include_bounds=False, declared_metres=None):
    """Read the QGIS grid geometry without sampling any pixels."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsProject, QgsUnitTypes

    sizes = [layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()]
    if not all(math.isfinite(value) and value > 0 for value in sizes):
        return {}
    crs = layer.crs()
    grid = {"pixel_size": sizes, "crs": crs.authid(), "map_unit": QgsUnitTypes.toString(crs.mapUnits())}
    if declared_metres and declared_metres > 0 and crs.mapUnits() == QgsUnitTypes.DistanceMeters:
        if any(not math.isclose(size, declared_metres, rel_tol=1e-6) for size in sizes):
            grid["resolution_differs"] = True
    if include_bounds and crs.isValid() and not layer.extent().isEmpty():
        transform = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
        try:
            extent = transform.transformBoundingBox(layer.extent(), handle180Crossover=True)
            grid["bbox"] = [extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()]
        except QgsCsException:
            pass
    return grid


def observe_gmrt_grid(layer, source):
    """Record the loaded asset's pixel size and coverage. Finite pixels in topo may be background data."""
    if grid := grid_observation(layer):
        grid["coverage"] = raster_pixel_coverage(layer, include_value_range=True)
        keep(layer, [_source(dict(source, grid_observation=grid))])


def coverage_notes(source):
    """Coverage and resolution concerns to show when choosing an acquired input."""
    metadata = source.get("metadata", {})
    notes = []
    declared = extent_note(metadata)
    if declared and declared not in (EXTENT_NOTES["within"], FOOTPRINT_NOTES["within"]):
        notes.append(declared)
    grid = source.get("grid_observation", {})
    observed = grid.get("extent_relation")
    if observed and observed != "within":
        notes.append(RASTER_GRID_NOTES[observed])
    if grid.get("resolution_differs"):
        notes.append(RASTER_RESOLUTION_NOTE)
    transfer = source.get("vector_observation", {})
    if transfer.get("mode") == "copy" and copy_count_differs(transfer):
        notes.append("The copy count differs from the service count for that request.")
    elif transfer.get("copy_complete") is False:
        notes.append("Incomplete copy at acquisition")
    if transfer.get("area_filter_applied") is False:
        notes.append("Requested area filter unconfirmed")
    return notes


def layer_coverage_notes(layer):
    return combined_coverage_notes(sources_of(layer))


def combined_coverage_notes(sources):
    return list(dict.fromkeys(note for source in sources for note in coverage_notes(source)))


def sources_of(layer):
    if layer is None or not hasattr(layer, "customProperty"):
        return []
    for key in _SOURCE_BINDINGS:
        digest = layer.customProperty(key, "")
        if digest and not _matches_asset_binding(layer, digest):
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
