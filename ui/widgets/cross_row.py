"""A compact, expandable source-entity picker, without changing QGIS selection."""
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ...adapters.modules.store import layer_of
from ...core.modules.cross import MAX_CHOSEN
from .custom_widgets import QgsCheckableComboBoxFeaturesListPickerWidget


class CrossRow(QWidget):
    changed = pyqtSignal(dict)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.widget, self.applied, self._loading = dict(row), dict(row), False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = QPushButton(self)
        self.summary.setCheckable(True)
        self.summary.setStyleSheet("text-align: left;")
        layout.addWidget(self.summary)
        self.picker = QgsCheckableComboBoxFeaturesListPickerWidget({}, self)
        self.picker.setMinimumHeight(0)
        self.picker.setMaximumHeight(260)
        self.picker.items_le.hide()
        layout.addWidget(self.picker)
        self.picker.hide()
        self.summary.toggled.connect(self.picker.setVisible)
        self.picker.updatingCheckedItemList.connect(self._changed)
        self.picker.populationFinished.connect(self._restore)
        self.refill()

    def set_widget(self, row):
        self.widget = dict(row)
        self.applied = dict(row)
        self.refill()

    def _caption(self):
        labels = [str(item[0]) for item in self.picker.checkedItems()]
        self.summary.setText(", ".join(labels[:4]) or str(len(self.widget.get("chosen", []))) + " ▾")

    def _restore(self):
        self._loading = True
        try:
            self.picker.setCheckedFeatureIds(self.widget.get("chosen", []), emit_signal=False)
            self._caption()
        finally:
            self._loading = False

    def refill(self):
        layer = layer_of(self.widget)
        if layer is None:
            return
        self._loading = True
        try:
            props = dict(infos=dict(primary_key_name=self.widget["key"],
                                    primary_key_is_numeric=layer.fields().field(self.widget["key"]).isNumeric()),
                         exploring=dict(multiple_selection_expression=self.widget["display"]))
            self.picker.setLayer(layer, props, preserve_checked=True)
            self.picker.setDisplayExpression(self.widget["display"], preserve_checked=True)
        finally:
            self._loading = False
        self._restore()

    def _changed(self, *_args):
        if self._loading:
            return
        self.widget["chosen"] = self.picker.getCheckedFeatureIds()[:MAX_CHOSEN]
        self.applied = dict(self.widget)
        self._restore()
        self.changed.emit(dict(self.widget))
