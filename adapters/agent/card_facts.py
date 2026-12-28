# -*- coding: utf-8 -*-
"""What the project and the disk say about a call the user is asked about (2026-11-29): the facts its card words.

Read only, on the main thread, before the question. Nothing here raises for a layer that is not found or a folder
that cannot be read: the card is asked all the same, with less to say.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("FilterMate.agent")


def default_of(arguments: Mapping[str, Any], schema: Optional[Mapping[str, Any]], name: str) -> Any:
    """The value of an argument, or the default of the schema of its tool (the call runs with it)."""
    if arguments.get(name) is not None:
        return arguments[name]
    properties = (schema or {}).get("properties", {}) if isinstance(schema, Mapping) else {}
    return (properties.get(name) or {}).get("default")


def _wfs_request_bounds(kind, base, arguments):
    from ...core.agent.open_data import KIND_WFS
    from ..public_api.project_control import _held_service_layer, _service_zone

    if kind != KIND_WFS or _held_service_layer(base, arguments["typename"]) is not None:
        return None
    zone = _service_zone(arguments.get("area"), "", "")
    try:
        return zone.degrees() if zone is not None else None
    except ValueError:
        return None


def service_request_bounds(arguments, aliases, domains):
    """Resolve the current WFS work area for the confirmation without contacting the service."""
    from ...core.agent.open_data import resolve_platform

    platform = arguments["platform"]
    kind, base = resolve_platform(aliases.get(platform.lower(), platform), domains)
    return _wfs_request_bounds(kind, base, arguments)


def work_area_bounds(arguments):
    """Use the acquisition tools' work area resolver before a request is sent."""
    from ..public_api.terrain import _area_in_degrees

    try:
        return _area_in_degrees(arguments.get('extent_wkt') or '', arguments.get('crs') or '', arguments.get('area'))
    except (ValueError, TypeError):
        return None  # The acquisition gives the validation error if run.


def catalogue_replacement_facts(tool: str, arguments: Mapping[str, Any], aliases: Mapping[str, str],
                                domains: str) -> Dict[str, Any]:
    """Catalogue declarations and file inspections available before any acquisition."""
    from ...core.agent.open_data import KIND_WFS, resolve_platform
    from .source_metadata import catalogue_file_preview, prepare_catalogue_fallback

    reference = arguments["fallback_from"]
    earlier = reference.get("platform", "")
    reference = dict(reference, platform=aliases.get(earlier.lower(), earlier))
    service_kind = None
    if tool == "add_service_layer":
        platform = arguments["platform"]
        try:
            service_kind, base = resolve_platform(aliases.get(platform.lower(), platform), domains)
        except ValueError:
            raise ValueError("Choose a known service platform for the replacement.") from None
        key = (base, arguments["typename"])
    else:
        key = arguments["source"]
    selected, comparison = prepare_catalogue_fallback(key, reference)
    metadata = dict(selected.get("metadata", {}))
    if service_kind == KIND_WFS:
        metadata.pop("requested_bbox", None)
        if bounds := _wfs_request_bounds(service_kind, base, arguments):
            metadata["requested_bbox"] = bounds
    facts = dict(selected, metadata=metadata, catalogue_fallback=comparison)
    if tool == "add_layer":
        preview = catalogue_file_preview(selected, key, arguments.get("kind") or "vector")
        if preview:
            facts["replacement_preview"] = preview
    return facts


def removal_facts(references: Sequence[Any]) -> Tuple[List[str], List[str], int]:
    """``(layers held in memory only, layers with unsaved edits, layers that will be removed)`` for a removal.

    A layer in memory has no source to bring it back from: Undo cannot restore it (turn_effects keeps no definition
    for it). A layer with unsaved edits is not removed (project_control.remove_layers refuses it: its edit buffer
    would not come back). Layers are counted once, whatever the number of ways they are named by."""
    memory: List[str] = []
    unsaved: List[str] = []
    removed = set()
    try:
        from qgis.core import QgsVectorLayer
        from ...adapters.public_api.operations import resolve_layer
        from . import layer_names
    except ImportError:  # no project to read here: the card says less
        logger.debug("Agent card: layers not readable", exc_info=True)
        return memory, unsaved, 0
    memory_ids = set()
    for reference in references or ():
        try:
            layer = resolve_layer(str(reference))
            if layer is None:
                continue
            if isinstance(layer, QgsVectorLayer) and layer.isEditable() and layer.isModified():
                if (name := layer_names.told_apart(layer)) not in unsaved:
                    unsaved.append(name)
                continue
            removed.add(layer.id())
            if layer.providerType() == "memory" and layer.id() not in memory_ids:
                memory_ids.add(layer.id())
                memory.append(layer_names.told_apart(layer))
        except Exception:  # a layer going away under the question: the card says less
            logger.debug("Agent card: layer not read", exc_info=True)
    return memory, unsaved, len(removed)


def export_folder(root, subfolder: str) -> Optional[str]:
    """The folder an export writes into, when it can be told without asking anything: the export folder the user
    chose, and the sub-folder if it is valid. None when no export folder is chosen yet (it is asked at the first
    export) or the sub-folder is invalid."""
    if root is None:
        return None
    try:
        from ...filtermate_api.export_root import resolve_export_folder
        return str(resolve_export_folder(root, subfolder))
    except (ValueError, OSError, RuntimeError):
        return None


def export_layers_facts(arguments: Mapping[str, Any], schema: Optional[Mapping[str, Any]], root) -> Dict[str, Any]:
    """``_export_layers_facts``, that never raises: what cannot be read is left unsaid (the card still asks)."""
    try:
        return _export_layers_facts(arguments, schema, root)
    except Exception:
        logger.debug("Agent card: export not read", exc_info=True)
        return {"folder": None, "subfolder": "export", "zipped": False, "existing": [], "predicted": False,
                "vector": "GPKG", "raster": None, "cloud": None, "package": "", "single": "", "styles": ""}


def _export_layers_facts(arguments: Mapping[str, Any], schema: Optional[Mapping[str, Any]], root) -> Dict[str, Any]:
    """The folder, the formats and the files an export of layers would replace.

    ``existing``: files of the folder the export would overwrite (``replaced_files``); ``predicted``: whether they
    could be told: without an export folder chosen, the card says the rule."""
    from ...adapters.public_api.operations import _NO_STYLE_FORMATS, _package_stem, layer_kind, resolve_layer
    try:
        from ...filtermate_core.domain.layer_kind import LayerKind
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.layer_kind import LayerKind

    def arg(name):
        return default_of(arguments, schema, name)

    subfolder = str(arg("subfolder") or "export")
    folder = export_folder(root, subfolder)
    vector_format, raster_format, cloud_format = (str(arg("vector_format") or "GPKG"), str(arg("raster_format") or "COG"),
                                                   str(arg("point_cloud_format") or "LAZ"))
    zipped, single = bool(arg("zip")), bool(arg("single_file"))
    styles = str(arg("styles") or "none")
    kinds = set()
    for reference in arguments.get("layers") or ():
        layer = None
        try:
            layer = resolve_layer(str(reference))
        except Exception:
            logger.debug("Agent card: layer not read", exc_info=True)
        if layer is None:
            kinds.add(LayerKind.VECTOR)  # not found: the format of a vector layer is the one told
            continue
        kind = layer_kind(layer)
        if kind is LayerKind.RASTER and _skipped_raster(layer):
            continue  # a web basemap is not exported (operations.export_layers skips it)
        kinds.add(kind)
    replaced = replaced_files(arguments, schema, root)
    # The style files are written beside vector layers (not CSV, XLSX, nor a single GeoPackage, which holds them) and
    # as a .qml beside rasters.
    styled = ""
    if styles != "none":
        if (LayerKind.VECTOR in kinds and vector_format not in _NO_STYLE_FORMATS and not single) or (
                LayerKind.RASTER in kinds and styles == "qml"):
            styled = styles
    package = _package_stem(str(arg("package_name") or "export"))
    return {"folder": folder, "subfolder": subfolder, "zipped": zipped,
            "existing": [os.path.basename(path) for path in replaced or ()], "predicted": replaced is not None,
            "vector": vector_format if LayerKind.VECTOR in kinds else None,
            "raster": raster_format if LayerKind.RASTER in kinds else None,
            "cloud": cloud_format if LayerKind.POINT_CLOUD in kinds else None,
            "package": package if zipped else "", "single": package if single and not zipped else "",
            "styles": styled}


def replaced_files(arguments: Mapping[str, Any], schema: Optional[Mapping[str, Any]], root) -> Optional[List[str]]:
    """The files an export of layers would write over, named as ``operations.export_layers`` names them (style files and
    the single GeoPackage too); [] for a zip, which replaces nothing, and without those the export refuses to replace
    (the data of a layer of the project). None when no export folder is chosen yet: what it holds cannot be told."""
    from ..public_api.operations import _NO_STYLE_FORMATS, _output_file, _package_stem, _unique_path, _unique_table, \
        layer_kind, resolve_layer
    from ..qgis.coverage_layers.exporters import POINT_CLOUD_FORMATS, export_sources, output_path
    from ...core.domain.api_requests import VECTOR_EXPORT_FORMATS
    try:
        from ...filtermate_core.domain.layer_kind import LayerKind
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.layer_kind import LayerKind

    if default_of(arguments, schema, "zip"):
        return []
    folder = export_folder(root, str(default_of(arguments, schema, "subfolder") or "export"))
    if folder is None:
        return None
    vector_format = str(default_of(arguments, schema, "vector_format") or "GPKG")
    extension = VECTOR_EXPORT_FORMATS[vector_format][1]
    cloud_extension = POINT_CLOUD_FORMATS[str(default_of(arguments, schema, "point_cloud_format") or "LAZ")]
    styles = str(default_of(arguments, schema, "styles") or "none")
    vector_style = styles if styles != "none" and vector_format not in _NO_STYLE_FORMATS else ""
    used: set = set()
    written: List[List[str]] = []  # for each file of the export, itself then what is written with it

    def write(name: str, ending: str, style: str = "") -> None:
        path = _unique_path(output_path(folder, name, ending), used, sidecar=f".{style}" if style else "")
        stem = os.path.splitext(path)[0]
        written.append([path, *([f"{stem}.{style}"] if style else [])])
        if ending == ".shp" and not os.path.lexists(path):
            written[-1].append(f"{stem}.dbf")  # a table of its own, that the Shapefile would take

    layers = [layer for layer in (resolve_layer(str(reference)) for reference in arguments.get("layers") or ())
              if layer is not None]  # not found: skipped by the export
    single = bool(default_of(arguments, schema, "single_file"))
    if single and vector_format != "GPKG":
        return []  # refused by the export
    if single:
        write(_package_stem(str(default_of(arguments, schema, "package_name") or "export")), ".gpkg")
    tables: List[str] = []
    taken: set = set()
    for layer in layers:
        kind = layer_kind(layer)
        if kind is LayerKind.VECTOR and single:
            tables.append(_unique_table(layer.name(), taken))
        elif kind is LayerKind.VECTOR:
            write(layer.name(), extension, vector_style)
        elif kind is LayerKind.RASTER and not _skipped_raster(layer):
            write(layer.name(), ".tif", "qml" if styles == "qml" else "")
        elif kind is LayerKind.POINT_CLOUD:
            write(layer.name(), cloud_extension)
    for table in tables if styles == "sld" else ():
        written[0].append(_unique_path(output_path(folder, table, ".sld"), used))
    replaced = [[path for path in files if os.path.lexists(path)] for files in written]
    if single and not tables:
        replaced[0] = []  # no layer goes in the GeoPackage: it is not written
    if not any(replaced):
        return []  # the sources of the project are not read for an export that replaces nothing
    sources, found = export_sources(layers), []
    for files, there in zip(written, replaced):
        try:
            _output_file(files[0], sources)
        except ValueError:  # refused by the export: this file, or all of it for the single GeoPackage
            if single and files is written[0]:
                return []
            continue
        found.extend(there)
    return found


def _skipped_raster(layer) -> bool:
    """A raster the export skips: a web basemap, a rendered image that holds no data."""
    try:
        from ...adapters.qgis.point_cloud_capability import is_non_analysis_raster
        return bool(is_non_analysis_raster(layer))
    except Exception:
        return False


def export_layout_facts(arguments: Mapping[str, Any], schema: Optional[Mapping[str, Any]], root) -> Dict[str, Any]:
    """The folder, the format and whether the pages of an atlas are written, for an export of a layout."""
    subfolder = str(default_of(arguments, schema, "subfolder") or "layouts")
    return {"folder": export_folder(root, subfolder), "subfolder": subfolder,
            "format": str(default_of(arguments, schema, "format") or "pdf").upper(),
            "atlas": bool(default_of(arguments, schema, "atlas"))}


_COUNTS: Dict[Tuple[str, str, bool], Tuple[float, int]] = {}
_COUNT_VALID_SECONDS = 5.0  # the card comes right after the check that counted


def _count_key(arguments: Mapping[str, Any]) -> Tuple[str, str, bool]:
    return (str(arguments.get("layer") or ""), str(arguments.get("expression") or ""), bool(arguments.get("selected_only")))


def remember_count(arguments: Mapping[str, Any], count: int) -> None:
    """The check before the question has just counted: the card says that number, once, instead of counting again
    (the layer is walked with the expression: seconds on a service)."""
    _COUNTS[_count_key(arguments)] = (time.monotonic(), count)


def matching_count(arguments: Mapping[str, Any]) -> Optional[int]:
    """How many features a deletion would delete, None when it cannot be counted (the call would be refused, and the
    card then says nothing of a count)."""
    counted = _COUNTS.pop(_count_key(arguments), None)
    if counted is not None and time.monotonic() - counted[0] <= _COUNT_VALID_SECONDS:
        return counted[1]
    try:
        from ...adapters.public_api.feature_edits import count_to_delete
        return count_to_delete(str(arguments.get("layer") or ""), str(arguments.get("expression") or ""),
                               bool(arguments.get("selected_only")))
    except ValueError:
        return None
    except Exception:  # a layer going away under the question
        logger.debug("Agent card: features not counted", exc_info=True)
        return None
