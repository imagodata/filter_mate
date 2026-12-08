"""A compact, expandable source-entity picker, without changing QGIS selection."""
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from ...adapters.modules.store import layer_of
from ...core.modules.cross import MAX_CHOSEN
from .custom_widgets import QgsCheckableComboBoxFeaturesListPickerWidget


class CrossRow(QWidget):
    """The source entities of a spatial list, chosen at use time.

    Its parameters (targets, predicates, buffer, display) are set in the editing session of the panel only, from
    the editor of the widget: at use time the panel filters with them and offers no way to change them.
    """

    changed = pyqtSignal(dict)
    validity_changed = pyqtSignal(bool)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.widget, self.applied, self._loading, self._valid = dict(row), dict(row), False, True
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
        # No target left in the project: the panel cannot filter with this list until it is edited again.
        self.missing = QLabel(QCoreApplication.translate("Modules", "Target layers"), self)
        self.missing.setObjectName("label_cross_missing_targets")
        self.missing.setTextFormat(Qt.TextFormat.PlainText)
        self.missing.hide()
        layout.addWidget(self.missing)
        self._project = QgsProject.instance()
        self._project.layersAdded.connect(self._check_targets)
        self._project.layersRemoved.connect(self._check_targets)
        self.summary.toggled.connect(self.picker.setVisible)
        self.picker.updatingCheckedItemList.connect(self._changed)
        self.picker.populationFinished.connect(self._restore)
        self.refill()
        self._check_targets()

    def set_widget(self, row):
        self.widget = dict(row)
        self.applied = dict(row)
        self.refill()
        self._check_targets()

    def is_valid(self):
        return self._valid

    def _check_targets(self, *_args):
        valid = any(layer_of(target, self._project) is not None for target in self.widget.get("targets", ()))
        self.missing.setVisible(not valid)
        if valid != self._valid:
            self._valid = valid
            self.validity_changed.emit(valid)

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
