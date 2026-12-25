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

    ``existing``: files of the folder the export would overwrite; ``predicted``: whether the names could be told
    exactly (the layers are found and of distinct names, no zip, no single GeoPackage, no style file, no point cloud,
    nothing skipped): otherwise the card says the rule, not a list that may be incomplete."""
    from ...adapters.public_api.operations import _NO_STYLE_FORMATS, _package_stem, layer_kind, resolve_layer
    from ...adapters.qgis.coverage_layers.exporters import output_path
    from ...core.domain.api_requests import VECTOR_EXPORT_FORMATS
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
    names: List[Tuple[str, str]] = []
    complete = True
    for reference in arguments.get("layers") or ():
        layer = None
        try:
            layer = resolve_layer(str(reference))
        except Exception:
            logger.debug("Agent card: layer not read", exc_info=True)
        if layer is None:
            complete = False
            kinds.add(LayerKind.VECTOR)  # not found: the format of a vector layer is the one told
            continue
        kind = layer_kind(layer)
        if kind is LayerKind.RASTER and _skipped_raster(layer):
            complete = False  # a web basemap is not exported (operations.export_layers skips it)
            continue
        kinds.add(kind)
        if kind is LayerKind.VECTOR:
            names.append((layer.name(), VECTOR_EXPORT_FORMATS.get(vector_format, ("", ""))[1]))
        elif kind is LayerKind.RASTER:
            names.append((layer.name(), ".tif"))
        else:
            complete = False
    stems = [os.path.basename(output_path("", name, extension)).lower() for name, extension in names]
    predicted = (bool(folder) and complete and not zipped and not single and bool(names) and styles == "none"
                 and len(set(stems)) == len(stems))
    existing: List[str] = []
    if folder and predicted:
        candidates = [os.path.basename(output_path(folder, name, extension)) for name, extension in names]
        existing = [name for name in dict.fromkeys(candidates) if os.path.exists(os.path.join(folder, name))]
    # The style files are written beside vector layers (not CSV, XLSX, nor a single GeoPackage, which holds them) and
    # as a .qml beside rasters.
    styled = ""
    if styles != "none":
        if (LayerKind.VECTOR in kinds and vector_format not in _NO_STYLE_FORMATS and not single) or (
                LayerKind.RASTER in kinds and styles == "qml"):
            styled = styles
    package = _package_stem(str(arg("package_name") or "export"))
    return {"folder": folder, "subfolder": subfolder, "zipped": zipped, "existing": existing, "predicted": predicted,
            "vector": vector_format if LayerKind.VECTOR in kinds else None,
            "raster": raster_format if LayerKind.RASTER in kinds else None,
            "cloud": cloud_format if LayerKind.POINT_CLOUD in kinds else None,
            "package": package if zipped else "", "single": package if single and not zipped else "",
            "styles": styled}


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
