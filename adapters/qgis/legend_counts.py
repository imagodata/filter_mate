# -*- coding: utf-8 -*-
"""The numbers of the Layers panel follow the filters set on the layers.

With « Show Feature Count », QGIS counts the features of each class of the legend once and keeps the counts until the
renderer of the layer changes or the layer is edited: a new filter is not one of these (``setSubsetString`` leaves the
counts as they are, and refreshing the legend reads them again as they were). Under « Tourisme et monuments [40] »,
« Monuments et mémoriaux [81] » still said the count before the filter (La Valette, 18/12/2026).

Here each layer whose node shows its counts is told its counts are no longer good (the slot
``invalidateSymbolCountedFlag`` of the layer, else a copy of its renderer set again), then its legend is refreshed,
which counts again. The filters of one Filter are gathered in one refresh. A count still running when a filter changes
again ends with the numbers of the filter before: the layer is counted once more.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional, Set

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QMetaObject, QObject, QTimer

logger = logging.getLogger("FilterMate")

WAIT = 300  # ms after the last filter set: Filter sets those of several layers one after the other
INVALIDATE = "invalidateSymbolCountedFlag"  # a slot of QgsVectorLayer (QGIS 3.28 to 4.4 at least)


def shows_counts(node: Any) -> bool:
    """Whether the node of a layer in the Layers panel shows the numbers of its features."""
    value = node.customProperty("showFeatureCount", 0)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true")
    try:
        return bool(int(value))
    except (TypeError, ValueError):
        return bool(value)


def forget_counts(layer: Any) -> None:
    """The counts of the classes of ``layer`` are no longer good: the next legend counts them again."""
    if layer.metaObject().indexOfMethod(INVALIDATE + "()") >= 0:
        QMetaObject.invokeMethod(layer, INVALIDATE)
        return
    renderer = layer.renderer()
    if renderer is not None:  # a renderer set again resets the counts too (and says the style changed)
        layer.setRenderer(renderer.clone())


class LegendCounts(QObject):
    """``view``: what gives the layer tree view of QGIS (``iface.layerTreeView``), None outside QGIS."""

    def __init__(self, view: Callable[[], Any], parent: Any = None) -> None:
        super().__init__(parent)
        self._view = view
        self._waiting: Set[str] = set()
        self._watched: Dict[str, Any] = {}
        self._asked: Dict[str, int] = {}  # {layer id: the counts asked since the last one ended}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(WAIT)
        self._timer.timeout.connect(self._refresh)
        project = QgsProject.instance()
        project.layersAdded.connect(self._watch)
        project.layersWillBeRemoved.connect(self._forget)
        self._watch(list(project.mapLayers().values()))

    def _watch(self, layers: Any) -> None:
        for layer in layers or ():
            if isinstance(layer, QgsVectorLayer) and layer.id() not in self._watched:
                layer.subsetStringChanged.connect(self._filtered)
                layer.symbolFeatureCountMapChanged.connect(self._counted)
                self._watched[layer.id()] = layer

    def _forget(self, layer_ids: Any) -> None:
        for layer_id in layer_ids or ():
            layer = self._watched.pop(layer_id, None)
            self._waiting.discard(layer_id)
            self._asked.pop(layer_id, None)
            if layer is not None:
                self._let_go(layer)

    def _let_go(self, layer: Any) -> None:
        for signal, slot in (("subsetStringChanged", self._filtered), ("symbolFeatureCountMapChanged", self._counted)):
            try:
                getattr(layer, signal).disconnect(slot)
            except (TypeError, RuntimeError, AttributeError):
                pass

    def _id_of_sender(self) -> Optional[str]:
        layer = self.sender()
        try:
            return layer.id() if layer is not None else None
        except RuntimeError:  # deleted meanwhile
            return None

    def _filtered(self) -> None:
        layer_id = self._id_of_sender()
        if layer_id:
            self._waiting.add(layer_id)
            self._timer.start()

    def _counted(self) -> None:
        """A count of the classes ended. Asked twice since the last one, it may have counted under the filter before
        (QGIS does not start a count while one runs): once more."""
        layer_id = self._id_of_sender()
        if layer_id and self._asked.pop(layer_id, 0) > 1:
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
            layer = self._watched.get(layer_id)
            try:
                node = root.findLayer(layer_id)
                if layer is None or node is None or not shows_counts(node):
                    continue
                forget_counts(layer)
                self._asked[layer_id] = self._asked.get(layer_id, 0) + 1
                view.refreshLayerSymbology(layer_id)
            except RuntimeError:  # the layer or the view went away
                continue
            except Exception:  # numbers of the legend are not worth a message
                logger.debug("The legend of %s was not counted again", layer_id, exc_info=True)

    def teardown(self) -> None:
        self._timer.stop()
        self._waiting.clear()
        self._asked.clear()
        project = QgsProject.instance()
        for signal, slot in ((project.layersAdded, self._watch), (project.layersWillBeRemoved, self._forget)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        for layer in self._watched.values():
            self._let_go(layer)
        self._watched.clear()
