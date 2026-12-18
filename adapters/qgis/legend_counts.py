# -*- coding: utf-8 -*-
"""The numbers of the Layers panel follow the filters set on the layers.

With « Show Feature Count », QGIS counts the features of each class of the legend once, and counts them again when its
own query builder sets a filter (``QgisApp::layerSubsetString`` refreshes the legend of the layer). A filter set by
FilterMate was not followed: under « Tourisme et monuments [40] », « Monuments et mémoriaux [81] » still said the count
before the filter (La Valette, 18/12/2026). Here each layer whose node shows its counts has its legend refreshed once
its filter changed, the changes of one Filter gathered in one refresh.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional, Set

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, QTimer

logger = logging.getLogger("FilterMate")

WAIT = 300  # ms after the last filter set: Filter sets those of several layers one after the other


def shows_counts(node: Any) -> bool:
    """Whether the node of a layer in the Layers panel shows the numbers of its features."""
    value = node.customProperty("showFeatureCount", 0)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true")
    try:
        return bool(int(value))
    except (TypeError, ValueError):
        return bool(value)


class LegendCounts(QObject):
    """``view``: what gives the layer tree view of QGIS (``iface.layerTreeView``), None outside QGIS."""

    def __init__(self, view: Callable[[], Any], parent: Any = None) -> None:
        super().__init__(parent)
        self._view = view
        self._waiting: Set[str] = set()
        self._watched: Dict[str, Any] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(WAIT)
        self._timer.timeout.connect(self._refresh)
        project = QgsProject.instance()
        project.layersAdded.connect(self._watch)
        project.layersRemoved.connect(self._forget)
        self._watch(list(project.mapLayers().values()))

    def _watch(self, layers: Any) -> None:
        for layer in layers or ():
            if isinstance(layer, QgsVectorLayer) and layer.id() not in self._watched:
                layer.subsetStringChanged.connect(self._filtered)
                self._watched[layer.id()] = layer

    def _forget(self, layer_ids: Any) -> None:
        for layer_id in layer_ids or ():
            self._watched.pop(layer_id, None)
            self._waiting.discard(layer_id)

    def _filtered(self) -> None:
        layer = self.sender()
        try:
            layer_id: Optional[str] = layer.id() if layer is not None else None
        except RuntimeError:  # deleted meanwhile
            return
        if layer_id:
            self._waiting.add(layer_id)
            self._timer.start()

    def _refresh(self) -> None:
        waiting, self._waiting = self._waiting, set()
        try:
            view = self._view()
        except Exception:  # nosec B110 - no interface (standalone, shutting down)
            view = None
        if view is None or not hasattr(view, "refreshLayerSymbology"):
            return
        root = QgsProject.instance().layerTreeRoot()
        for layer_id in waiting:
            try:
                node = root.findLayer(layer_id)
                if node is not None and shows_counts(node):
                    view.refreshLayerSymbology(layer_id)
            except RuntimeError:  # the layer or the view went away
                continue
            except Exception:  # numbers of the legend are not worth a message
                logger.debug("The legend of %s was not counted again", layer_id, exc_info=True)

    def teardown(self) -> None:
        self._timer.stop()
        self._waiting.clear()
        project = QgsProject.instance()
        for signal, slot in ((project.layersAdded, self._watch), (project.layersRemoved, self._forget)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        for layer in self._watched.values():
            try:
                layer.subsetStringChanged.disconnect(self._filtered)
            except (TypeError, RuntimeError):
                pass
        self._watched.clear()
