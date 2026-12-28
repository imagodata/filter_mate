# -*- coding: utf-8 -*-
"""The band over EXPORTING: the layers Export would write, and how many features of each (mockup of 16/12/2026).

The numbers are those the layers show now, filtered or not: what EXPORTING writes.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QSizePolicy

from .selection_strip import _ElidedLabel

LAYERS = "checkableComboBoxLayer_exporting_layers"
LAYERS_KEY = "pushButton_checkable_exporting_layers"
HEIGHT = 40  # px, as the mockup


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def words(layers: List[Tuple[str, Any]]) -> str:
    """``[(name, features shown, or None when it has none or they are not known)]``."""
    if not layers:
        return _tr("No layer to export")
    named = [name if count is None else ("≈\u00a0" if getattr(count, "estimated", False) else "")  # an estimate
             + f"{count:,} ".replace(",", " ") + name for name, count in layers]
    return _tr("To export: {layers}").format(layers=", ".join(named))


class ExportBand(QFrame):
    emptied = pyqtSignal(bool)  # it says that there is nothing to export, or no longer

    def __init__(self, dock: Any, parent: Any) -> None:
        super().__init__(parent)
        self._dock = dock
        self._watched: Dict[str, Any] = {}
        self._followed = False
        self._why: List[str] = []  # the numbers said « ≈ » are not exact: under the mouse
        self.empty = False  # « No layer to export »: Export does not call for a click (ui/layout/main_action.py)
        self.setObjectName("frame_export_band")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(max(HEIGHT, self.fontMetrics().height() + 18))
        row = QHBoxLayout(self)
        row.setContentsMargins(11, 0, 11, 0)
        self.label = _ElidedLabel(self)
        self.label.setObjectName("label_export_band")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._read)
        self.hide()

    def read(self, *_args: Any) -> None:
        """Once the list, its key or a filter has settled."""
        if not self.isHidden():
            self._timer.start()

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self._follow()
        self._read()

    def _follow(self) -> None:
        combo, key = getattr(self._dock, LAYERS, None), getattr(self._dock, LAYERS_KEY, None)
        if self._followed or combo is None or key is None:
            return
        self._followed = True
        model = combo.model()
        for signal in (model.dataChanged, model.rowsInserted, model.rowsRemoved, model.modelReset, key.toggled):
            signal.connect(self.read)

    def _read(self) -> None:
        try:
            layers = self._layers()
            said = words(layers)
        except RuntimeError:  # the dock or a layer went away
            return
        if said != self.label.full_text():
            self.label.set_full_text(said)
        self.label.setToolTip("\n".join([said, *self._why]))
        if self.empty != (not layers):
            self.empty = not layers
            self.emptied.emit(self.empty)

    def _layers(self) -> List[Tuple[str, Any]]:
        from qgis.core import QgsProject, QgsVectorLayer
        from ...adapters.qgis.result_notes import result_note

        combo = getattr(self._dock, LAYERS, None)
        if combo is None:
            return []  # the key of the list is not asked: Export writes the layers ticked, and turns it on again
        layers = [QgsProject.instance().mapLayer(combo._item_layer_id(item) or "") for item in combo._items()
                  if item.checkState() == Qt.CheckState.Checked]
        layers = [layer for layer in layers if layer is not None]
        for layer in layers:
            self._watch(layer)
        native = getattr(self._dock, "_fm_native", None)
        vectors = [layer for layer in layers if isinstance(layer, QgsVectorLayer)] if native else []
        shown = native.shown.of(vectors) if native else {}
        self._why = [why for why in dict.fromkeys(map(result_note, vectors)) if why]
        return [(layer.name(), shown.get(layer.id())) for layer in layers]

    def _watch(self, layer: Any) -> None:
        """A filter set or taken off a layer changes what is written."""
        signal = getattr(layer, "subsetStringChanged", None)
        if signal is not None and layer.id() not in self._watched:
            self._watched[layer.id()] = True
            signal.connect(self.read)

    def forget_layers(self, layer_ids: Any = None) -> None:
        """A layer opened again with the same id is another object. ``layer_ids``: those that leave the project,
        still in it when QGIS says so."""
        from qgis.core import QgsProject
        self._watched = {layer_id: True for layer_id in self._watched
                         if layer_id not in (layer_ids or ()) and QgsProject.instance().mapLayer(layer_id) is not None}
        self.read()
