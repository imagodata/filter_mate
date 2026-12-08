"""A compact, expandable source-entity picker, without changing QGIS selection."""
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from ...adapters.modules.store import layer_of
from ...core.modules.cross import MAX_CHOSEN
from .custom_widgets import QgsCheckableComboBoxFeaturesListPickerWidget


LIST_ROWS = (3, 8)  # the fewest and the most features the list of a spatial widget shows without scrolling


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
        self.picker.setMaximumHeight(260)  # until its list is filled: then ``_fit`` sizes it to its rows
        self.picker.items_le.hide()
        layout.addWidget(self.picker)
        self.picker.hide()
        # Its source or every target gone from the project: the panel cannot filter with this list until it is edited again.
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
        self.picker.populationFinished.connect(self._fit)
        self.picker.filter_le.textChanged.connect(lambda *_args: QTimer.singleShot(0, self._fit))
        self.refill()
        self._check_targets()

    def set_widget(self, row):
        self.widget = dict(row)
        self.applied = dict(row)
        self.refill()
        self._check_targets()

    def _fit(self):
        """The height of the list from its rows: three to eight in view, no blank under a short list."""
        layer = layer_of(self.widget)
        listing = self.picker.list_widgets.get(layer.id()) if layer is not None else None
        if listing is None:
            return
        shown = sum(1 for n in range(listing.count()) if not listing.item(n).isHidden())
        row = listing.sizeHintForRow(0) if listing.count() else listing.fontMetrics().height() + 4
        height = min(max(shown, LIST_ROWS[0]), LIST_ROWS[1]) * row + 2 * listing.frameWidth() + 2
        listing.setMinimumHeight(0)
        listing.setMaximumHeight(height)
        self.picker.setMaximumHeight(self.picker.filter_le.sizeHint().height() + self.picker.layout.spacing() + height)

    def is_valid(self):
        return self._valid

    def _key_index(self, layer):
        """Where the key field of the list is in ``layer``; -1 when it is gone (renamed, removed)."""
        return layer.fields().lookupField(self.widget.get("key", "")) if layer is not None else -1

    def _check_targets(self, *_args):
        valid = self._key_index(layer_of(self.widget, self._project)) >= 0 and any(
            layer_of(target, self._project) is not None for target in self.widget.get("targets", ()))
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
        index = self._key_index(layer)
        self._check_targets()
        if index < 0:
            # Its layer, or its key field, is gone: the list cannot be read, and the panel says it cannot filter
            # with it. QgsFields.field(name) raised KeyError here, and the panels of the project did not open.
            return
        self._loading = True
        try:
            props = dict(infos=dict(primary_key_name=self.widget["key"],
                                    primary_key_is_numeric=layer.fields().at(index).isNumeric()),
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
