"""A compact, expandable source-entity picker, without changing QGIS selection."""
from qgis.core import QgsExpression
from qgis.PyQt.QtCore import QCoreApplication, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ...adapters.modules.store import layer_of
from ...core.modules.cross import MAX_CHOSEN
from .row_controls import APPLY_DELAY_MS
from .custom_widgets import QgsCheckableComboBoxFeaturesListPickerWidget


class CrossRow(QWidget):
    changed = pyqtSignal(dict)
    validity_changed = pyqtSignal(bool)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.widget, self.applied, self._loading = dict(row), dict(row), False
        self._valid = True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(APPLY_DELAY_MS)
        self._timer.timeout.connect(self._apply_options)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = QPushButton(self)
        self.summary.setObjectName("pushButton_cross_selection")
        self.summary.setCheckable(True)
        self.summary.setStyleSheet("text-align: left;")
        layout.addWidget(self.summary)
        self.picker = QgsCheckableComboBoxFeaturesListPickerWidget({}, self)
        self.picker.setMinimumHeight(0)
        self.picker.setMaximumHeight(260)
        self.picker.items_le.hide()
        layout.addWidget(self.picker)
        self.picker.hide()
        self.options_toggle = QPushButton(QCoreApplication.translate("Modules", "Configure"), self)
        self.options_toggle.setObjectName("pushButton_cross_options")
        self.options_toggle.setCheckable(True)
        layout.addWidget(self.options_toggle)
        # Reuse the validated form and its bulk menus. These values belong to this source row in this panel,
        # independently of FILTERING's current layer and of the other panels.
        from ..dialogs.module_editor import WidgetEditor
        self.options = WidgetEditor(row, self, embedded=True)
        self.options.setObjectName("widget_cross_options")
        self.options.column.setContentsMargins(0, 0, 0, 0)
        for control in (self.options.kind, self.options.layer, self.options.title,
                        self.options.field, self.options.aggregate):
            self.options._visible(control, False)
        layout.addWidget(self.options)
        self.options.hide()
        self.options_toggle.toggled.connect(self.options.setVisible)
        self._valid = self.options.is_valid()
        self.options.validity_changed.connect(self._options_validated)
        self.options.buffer.valueChanged.connect(lambda *_args: self._options_validated(self.options.is_valid()))
        self.options.display.currentTextChanged.connect(lambda *_args: self._options_validated(self.options.is_valid()))
        self.options._project.layersAdded.connect(self._available_layers_changed)
        self.options._project.layersRemoved.connect(self._available_layers_changed)
        self.summary.toggled.connect(self.picker.setVisible)
        self.picker.updatingCheckedItemList.connect(self._changed)
        self.picker.populationFinished.connect(self._restore)
        self.refill()

    def set_widget(self, row):
        self.widget = dict(row)
        self.applied = dict(row)
        self.refill()

    def is_valid(self):
        return self._valid

    def _available_layers_changed(self, *_args):
        self._loading = True
        try:
            self.options.refresh_layers()
        finally:
            self._loading = False
        self._options_validated(self.options.is_valid())

    def _options_validated(self, valid):
        if self._loading:
            return
        expression = self.options.display.currentText().strip()
        display_valid = not expression or not QgsExpression(expression).hasParserError()
        self._valid = bool(valid and display_valid)
        self.validity_changed.emit(self._valid)
        if self._valid:
            self.options.show_error("")
            self._timer.start()
        else:
            self._timer.stop()
            labels = []
            if not self.options.description().get("targets"):
                labels.append(QCoreApplication.translate("Modules", "Target layers"))
            if not self.options.description().get("predicates"):
                labels.append(QCoreApplication.translate("Modules", "Spatial predicates"))
            if not display_valid:
                labels.append(QCoreApplication.translate("Modules", "Display field or expression"))
            self.options.show_error(" · ".join(labels))

    def _apply_options(self):
        if not self._valid:
            return False
        description = self.options.description()
        targets = [dict(layer_id=key, layer_name=self.options._layers[key].name(),
                        centroid=key in description["centroid_targets"]) for key in description["targets"]]
        updated = dict(self.widget, targets=targets, predicates=description["predicates"],
                       buffer=description["buffer"], display=description["display"] or self.widget["display"])
        if updated == self.widget:
            return False
        display_changed = updated["display"] != self.widget["display"]
        self.widget = updated
        self.applied = dict(updated)
        self.changed.emit(dict(updated))
        if display_changed:
            self.refill()
        return True

    def flush(self):
        self.options.buffer.interpretText()
        pending = self._timer.isActive()
        self._timer.stop()
        return self._apply_options() if pending else False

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
