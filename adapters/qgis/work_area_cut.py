# -*- coding: utf-8 -*-
"""The work area a layer of a web service is cut to, kept with the layer apart from the text of its filter (2026-12-25).

The agent adds a WFS layer cut to its work area (``intersects_bbox``, a filter its server applies). The text of the filter
is no memory of that cut: a cross filter in « Replace » writes a list of keys or its own extent over it, the filter of a
local copy cannot hold it. Kept as a custom property of the layer, for the service it was made on, it gives the
``clear_filters`` of the agent something to go back to, and a layer that leaves its copy an area, never the whole service.

The user decides all the same: a layer whose filter was taken off whole (the Unfilter of the dock, the filter window of
QGIS) shows its service, and nothing cuts it again. The property follows the filter for that (:func:`follow`): off when it
is emptied, on again when it holds the cut or is the one that was emptied (an Undo).
"""
from __future__ import annotations

import logging
from functools import partial
from typing import Any, Dict, Iterable, List

from ...core.agent import work_area as rules
try:
    from ...filtermate_core.domain.source_capability import split_extent_subset
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.source_capability import split_extent_subset

logger = logging.getLogger(__name__)

_FOLLOWED: Dict[str, List[Any]] = {}  # layer id -> [layer, the slot connected to its filter, that filter when last read]


def _service_key(layer) -> str:
    """The print of the service ``layer`` reads, or read before its local copy; '' when its filter is not one the server
    applies (a file, a database, a web map)."""
    from qgis.core import QgsDataSourceUri
    from . import stream_copy
    record = stream_copy.record_of(layer)
    source, provider = ((record.stream_source, record.stream_provider) if record is not None
                        else (layer.source(), layer.providerType()))
    if not stream_copy.filter_in_source(provider):
        return ""
    uri = QgsDataSourceUri(source or "")
    return rules.service_key(provider.lower(), uri.param("url"), uri.param("typename"), uri.param("srsname"))


def remember_cut(layer, cut: str) -> None:
    """``layer`` was cut to its work area by ``cut`` (``extent_expression``): kept with the layer, for that service."""
    key = _service_key(layer)
    if cut and key:
        layer.setCustomProperty(rules.CUT_PROPERTY, rules.cut_text(cut, key))
        follow(layer)


def cut_of_service(layer) -> str:
    """The cut of the work area of ``layer`` on its service, also while it reads its local copy; '' when it has none, when
    the user took it off, or when the layer reads another service since (the user changed its source)."""
    try:
        cut, key, off = rules.read_cut(layer.customProperty(rules.CUT_PROPERTY))
        return cut if cut and not off and key == _service_key(layer) else ""
    except (AttributeError, RuntimeError):  # no such property here, or a layer QGIS deleted
        return ""


def kept_cut(layer) -> str:
    """:func:`cut_of_service` of a layer that reads its service now; '' for a local copy, which holds that area and
    nothing else."""
    from . import stream_copy
    try:
        return cut_of_service(layer) if stream_copy.filter_in_source(layer.providerType()) else ""
    except (AttributeError, RuntimeError):
        return ""


def cut_alone(layer) -> str:
    """The filter ``layer`` goes back to when the filters of the user go: the cut of its work area.

    '' when it has no work area, and when it has no filter at all: the user sees the whole service.
    """
    current = (layer.subsetString() or "").strip() if hasattr(layer, "subsetString") else ""
    cut = kept_cut(layer) if current else ""
    if not cut:
        return ""
    rest, bounds, clean = split_extent_subset(current)
    if clean and not rest and bounds == split_extent_subset(cut)[1]:
        return current  # that cut alone, written another way: nothing to take off
    return cut


# --- the property follows the filter ------------------------------------------------------------------------------------

def _filter_changed(layer_id: str) -> None:
    followed = _FOLLOWED.get(layer_id)
    if followed is None:
        return
    layer = followed[0]
    from . import stream_copy
    try:
        cut, key, off = rules.read_cut(layer.customProperty(rules.CUT_PROPERTY))
        if not cut or not stream_copy.filter_in_source(layer.providerType()) or not layer.isValid():
            return  # the filter of a local copy says nothing of the area its service is cut to, nor a service not reached
        text = (layer.subsetString() or "").strip()
        before, followed[2] = followed[2], text
        if not text:
            now = off or rules.service_key(before)
        elif off and (off == rules.service_key(text) or cut in text
                      or split_extent_subset(text)[1] == split_extent_subset(cut)[1]):
            now = ""
        else:
            now = off
        if now != off:
            layer.setCustomProperty(rules.CUT_PROPERTY, rules.cut_text(cut, key, now))
    except RuntimeError:  # deleted by QGIS
        _FOLLOWED.pop(layer_id, None)


def follow(layer) -> None:
    """Hear the filter of ``layer``, once (a layer that has a work area)."""
    _unfollow(layer.id())
    changed = getattr(layer, "subsetStringChanged", None)
    if changed is None:
        return
    for layer_id, followed in list(_FOLLOWED.items()):
        try:
            followed[0].id()
        except RuntimeError:  # deleted by QGIS since
            _FOLLOWED.pop(layer_id, None)
    slot = partial(_filter_changed, layer.id())
    changed.connect(slot)
    _FOLLOWED[layer.id()] = [layer, slot, (layer.subsetString() or "").strip()]
    _filter_changed(layer.id())  # emptied while nothing heard it: FilterMate off, or a QGIS without it


def follow_layers(layers: Iterable[Any]) -> None:
    """Hear the layers that have a work area: those of a project just read, a duplicate, one an Undo brings back."""
    for layer in layers:
        try:
            if rules.read_cut(layer.customProperty(rules.CUT_PROPERTY))[0]:
                follow(layer)
        except (AttributeError, RuntimeError):
            continue


def _unfollow(layer_id: str) -> None:
    layer, slot, _filter = _FOLLOWED.pop(layer_id, (None, None, ""))
    try:
        if layer is not None:
            layer.subsetStringChanged.disconnect(slot)
    except (TypeError, RuntimeError):  # deleted by QGIS, or not connected any more
        pass


def unfollow_all() -> None:
    for layer_id in list(_FOLLOWED):
        _unfollow(layer_id)


__all__ = ["cut_alone", "cut_of_service", "follow", "follow_layers", "kept_cut", "remember_cut", "unfollow_all"]
