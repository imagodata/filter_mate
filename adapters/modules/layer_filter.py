# -*- coding: utf-8 -*-
"""The filter of a layer as text, read and written the same way whatever the layer is.

A vector layer and a point cloud hold one (their subset string). A raster has none: FilterMate keeps a selection of its
pixels, and reads the others as NoData (``RasterSourceJob``: EXPLORING does the same). Here that selection is said and
written in the words of the widgets (``core/modules/raster_filter.py``), so that a pass of a panel, its Unfilter, its
Undo and what the project keeps of it are the same for the three.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from ...core.modules import raster_filter
from ..qgis.point_cloud_capability import is_point_cloud_layer, is_raster_layer

try:
    from ...filtermate_core.domain.layer_kind import LayerKind
    from ...filtermate_core.domain.raster_filter_criteria import RasterSelection
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
    from filtermate_core.domain.raster_filter_criteria import RasterSelection

logger = logging.getLogger("FilterMate.Modules")

ELSEWHERE = ("“{}” already holds a filter made in EXPLORING or in FILTERING (objects, a zone, an expression, another layer): "
             "remove it first.")


def kind_of(layer: Any) -> LayerKind:
    """What a snapshot of ``layer`` is taken as."""
    return (LayerKind.POINT_CLOUD if is_point_cloud_layer(layer) else LayerKind.RASTER if is_raster_layer(layer)
            else LayerKind.VECTOR)


def has_features(layer: Any) -> bool:
    """Whether something can be selected in ``layer``, counted and copied: neither points nor pixels can."""
    return kind_of(layer) is LayerKind.VECTOR


def read(layer: Any) -> str:
    """The filter ``layer`` holds now, "" for none."""
    if not is_raster_layer(layer):
        return layer.subsetString() or ""
    from ..qgis.coverage_layers.snapshots import take_snapshot
    held = take_snapshot(layer, LayerKind.RASTER)
    if not held.derived:
        return ""
    if held.geometry_wkt or not held.selection:
        return raster_filter.OTHER  # cut by the shape of another layer, or of a drawn zone
    try:
        return raster_filter.text(RasterSelection.from_dict(json.loads(held.selection)))
    except (TypeError, ValueError):
        return raster_filter.OTHER


def put(layer: Any, text: str) -> bool:
    """Write ``text`` as the filter of ``layer``; False when the layer keeps the one it had.

    A refusal is in the log, with what the provider said: a panel only says « The filter was refused by … », and on
    21/12/2026 nothing told why sixteen PostgreSQL layers had refused theirs."""
    if not is_raster_layer(layer):
        from ..qgis.subset_failure_reason import provider_error_count, provider_said
        before = provider_error_count(layer)
        done = bool(layer.setSubsetString(text))
        if not done:
            said = provider_said(layer, before)
            logger.warning("The filter of a panel was refused by %s%s", layer.name(),
                           f"; the provider said: {said}" if said else "")
        return done
    from ..qgis.coverage_layers.raster_adapter import clear_selection_preview
    from ..qgis.coverage_layers.snapshots import base_snapshot, registry, restore_snapshot, take_snapshot
    from ..qgis.coverage_layers.source_jobs import RasterSourceJob
    chosen = raster_filter.selection(text) if text else None
    if text and chosen is None:
        return False
    registry().install()  # a project saved now keeps the raster of the user, and this selection beside it
    clear_selection_preview(layer)  # the transparency EXPLORING shows a choice with, before it filters
    if chosen is None:
        restore_snapshot(layer, base_snapshot(take_snapshot(layer, LayerKind.RASTER)))
        return True
    job = RasterSourceJob(layer, chosen)
    if job.clips_source:  # a raster of several bands is masked by polygons, read whole: never on this thread
        job.release()
        return False
    if job.apply(layer) is None:
        logger.warning(f"Panel filter not written on the raster '{layer.name()}': {job.message}")
        return False
    return True


def why_refused(layer: Any, text: str) -> str:
    """The message (with the place of the name of the layer) for a filter ``put`` refused; "" when nothing more than
    the refusal is known."""
    return ELSEWHERE if is_raster_layer(layer) and raster_filter.OTHER in text else ""
