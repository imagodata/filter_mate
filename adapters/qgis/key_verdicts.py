# -*- coding: utf-8 -*-
"""
The verdicts on the keys of the layers (source_capability_probe.key_field_is_unique), forgotten when their data change.

2026-12-28: they were kept for the whole session. An ``id`` proven unique, then repeated by a feature copied and saved,
went on being the key of its layer (``"id" IN (...)`` kept both features); a repeated field put right stayed refused until
QGIS was started again. A layer is forgotten when its edits are saved and when its data change, every one of them when
the project does. A filter is no change of the data: the providers say ``dataChanged`` for it too, before the layer says
``subsetStringChanged``.
"""
import logging
from typing import Any, Dict, Tuple

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject

from .source_capability_probe import clear_capability_cache, forget_keys

logger = logging.getLogger(__name__)


class KeyVerdicts(QObject):
    """Follows the vector layers of the project until ``teardown``."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._watched: Dict[str, Tuple[Any, tuple]] = {}  # layer id -> the layer, its signals and their slots
        self._subsets: Dict[str, str] = {}
        self._project = QgsProject.instance()
        self._signals = ((self._project.layersAdded, self._watch), (self._project.layersWillBeRemoved, self._unwatch),
                         (self._project.cleared, clear_capability_cache))
        for signal, slot in self._signals:
            signal.connect(slot)
        self._watch(self._project.mapLayers().values())

    def _watch(self, layers: Any) -> None:
        for layer in layers or ():
            if not isinstance(layer, QgsVectorLayer) or layer.id() in self._watched:
                continue
            layer_id = layer.id()
            signals = ((layer.afterCommitChanges, lambda layer_id=layer_id: forget_keys(layer_id, saved=True)),
                       (layer.dataChanged, lambda layer_id=layer_id: self._changed(layer_id)),
                       (layer.subsetStringChanged, lambda layer_id=layer_id: self._filtered(layer_id)))
            for signal, slot in signals:
                signal.connect(slot)
            self._watched[layer_id] = (layer, signals)
            self._filtered(layer_id)

    def _unwatch(self, layer_ids: Any) -> None:
        for layer_id in layer_ids or ():
            _layer, signals = self._watched.pop(layer_id, (None, ()))
            self._subsets.pop(layer_id, None)
            forget_keys(layer_id)
            for signal, slot in signals:
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass

    def _filtered(self, layer_id: str) -> None:
        self._subsets[layer_id] = self._subset(layer_id)

    def _changed(self, layer_id: str) -> None:
        """dataChanged: a filter being set, or the data."""
        if self._subset(layer_id) == self._subsets.get(layer_id):
            forget_keys(layer_id)
        else:
            self._filtered(layer_id)

    def _subset(self, layer_id: str) -> str:
        try:
            return self._watched[layer_id][0].subsetString() or ''
        except (KeyError, RuntimeError):  # deleted meanwhile
            return ''

    def teardown(self) -> None:
        self._unwatch(list(self._watched))
        for signal, slot in self._signals:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
