"""Nonmodal editors for the same project descriptions used by the agent."""
from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QScrollArea, QFrame,
)

from ...core.domain.api_requests import PREDICATES
from ...core.modules import kinds, model
from ...adapters.modules import store
from ..widgets.checkable_menu import CheckableMenu


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def _select(combo, value):
    index = combo.findData(value)
    if index >= 0:
        combo.setCurrentIndex(index)


class _Editor(QDialog):
    submitted = pyqtSignal()

    def __init__(self, title, parent, embedded=False):
        super().__init__(parent)
        self._embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
        self.setWindowTitle(title)
        self.setProperty("fm_own_style", True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.column = QVBoxLayout(self)
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setHorizontalSpacing(12)
        self.form.setVerticalSpacing(8)
        self.column.addLayout(self.form)
        self.error = QLabel(self)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        self.column.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self)
        self.buttons.accepted.connect(self.submitted.emit)
        self.buttons.rejected.connect(self.close)
        self.column.addWidget(self.buttons)
        self.buttons.setVisible(not embedded)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setDefault(not embedded)
        self.resize(440, 220)

    def show_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def showEvent(self, event):  # noqa: N802
        from ..styles.editor_style import style_editor
        style_editor(self)
        super().showEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if self._embedded:
            QWidget.keyPressEvent(self, event)
        else:
            super().keyPressEvent(event)


class ModuleEditor(_Editor):
    def __init__(self, modules, icons=None, source_id="", parent=None, project=None, allow_empty=False):
        super().__init__(_tr("Create panel"), parent)
        self.setObjectName("dialog_module_editor")
        self.title = QLineEdit(self)
        self.title.setMaxLength(model.MAX_TITLE)
        self.title.setObjectName("lineEdit_module_title")
        self.source = QComboBox(self)
        self.source.addItem(_tr("Create panel"), "")
        if allow_empty:
            self.source.addItem(_tr("Empty panel"), "__empty__")
        for module in modules:
            self.source.addItem(module["title"], module["id"])
        self.icon = QComboBox(self)
        for name in model.ICONS:
            self.icon.addItem(name, name)
        _select(self.icon, model.DEFAULT_ICON)
        self.place = QComboBox(self)
        for text, value in (("Top", "top"), ("Bottom", "bottom")):
            self.place.addItem(_tr(text), value)
        _select(self.place, "bottom")
        self.presentation = QComboBox(self)
        self.presentation.setObjectName("comboBox_module_layout")
        for value, word, reference in (("rows", "Rows", "FILTERING"), ("groups", "Groups", "EXPLORING")):
            self.presentation.addItem(QCoreApplication.translate("SetupWizard", word) + " · " + reference, value)
        self.form.addRow(_tr("Title"), self.title)
        self.form.addRow(_tr("Start with"), self.source)
        self.form.addRow(_tr("Icon"), self.icon)
        self.form.addRow(_tr("Position"), self.place)
        self.form.addRow(QCoreApplication.translate("SetupWizard", "Layout"), self.presentation)
        self.widget_editor = WidgetEditor(parent=self, embedded=True, project=project)
        self.fields_area = QScrollArea(self)
        self.fields_area.setFrameShape(QFrame.Shape.NoFrame)
        self.fields_area.setWidgetResizable(True)
        self.fields_area.setMinimumHeight(180)
        self.fields_area.setMaximumHeight(400)
        self.fields_area.setWidget(self.widget_editor)
        self.column.insertWidget(1, self.fields_area, 1)
        self.widget_editor.validity_changed.connect(self._validate)
        self._modules = {module["id"]: module for module in modules}
        self.source.currentIndexChanged.connect(self._source_changed)
        _select(self.source, source_id or ("__empty__" if allow_empty else ""))
        self.title.textChanged.connect(self._validate)
        self._validate()
        self.resize(500, 500)
        # Use the same icon files as the row buttons, including their theme variants.
        if icons is not None:
            from qgis.PyQt.QtWidgets import QPushButton
            sample = QPushButton(self)
            sample.hide()
            for index, name in enumerate(model.ICONS):
                icons.set_button_icon(sample, name)
                self.icon.setItemIcon(index, sample.icon())
            sample.deleteLater()

    def _source_changed(self):
        module = self._modules.get(self.source.currentData())
        if module is not None:
            self.title.setText(module["title"])
            _select(self.icon, module["icon"])
            _select(self.place, module["place"])
            _select(self.presentation, module.get("layout", "rows"))
        show_fields = self.source.currentData() != "__empty__" and (module is None or not module["rows"])
        self.widget_editor.setVisible(show_fields)
        self.fields_area.setVisible(show_fields)
        self._validate()

    def _validate(self):
        source = self._modules.get(self.source.currentData())
        ready = self.source.currentData() == "__empty__" or bool(source and source["rows"]) or self.widget_editor.is_valid()
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(bool(self.title.text().strip()) and ready)

    def description(self):
        source = self._modules.get(self.source.currentData())
        empty = self.source.currentData() == "__empty__"
        return dict(title=self.title.text().strip(), source_id="" if empty else self.source.currentData(),
                    icon=self.icon.currentData(), place=self.place.currentData(), layout=self.presentation.currentData(),
                    widget=None if empty or source and source["rows"] else self.widget_editor.description())


class WidgetEditor(_Editor):
    validity_changed = pyqtSignal(bool)

    def __init__(self, row=None, parent=None, project=None, embedded=False, kind=""):
        super().__init__(_tr("Edit widget") if row else _tr("Add widget"), parent, embedded)
        self.setObjectName("dialog_module_widget_editor")
        self._row = row or ({"kind": kind} if kind else {})  # ``kind``: the one a new widget starts with
        self._project = QgsProject.instance() if project is None else project
        self._layers = {layer.id(): layer for layer in self._project.mapLayers().values()
                        if isinstance(layer, QgsVectorLayer) and layer.isValid()}
        self.kind = QComboBox(self)
        for name, title in (("range", "Numeric range"), ("values", "Values"), ("cross", "Spatial list"),
                            ("stat", "Statistic"), ("chart", "Chart")):
            if kinds.get(name) is not None:
                self.kind.addItem(_tr(title), name)
        _select(self.kind, self._row.get("kind"))
        self.layer = QComboBox(self)
        self.layer.addItem(_tr("Select a layer"), "")
        for layer in sorted(self._layers.values(), key=lambda layer: layer.name().casefold()):
            self.layer.addItem(layer.name(), layer.id())
        self.title = QLineEdit(self._row.get("title", ""), self)
        self.title.setMaxLength(model.MAX_ROW_TITLE)
        self.field = QComboBox(self)
        self.aggregate = QComboBox(self)
        for value, text in (("count", "Count"), ("sum", "Sum"), ("mean", "Mean"), ("min", "Minimum"), ("max", "Maximum")):
            self.aggregate.addItem(_tr(text), value)
        _select(self.aggregate, self._row.get("aggregate", "count"))
        for label, control in (("Widget", self.kind), ("Layer", self.layer), ("Title", self.title),
                               ("Field", self.field), ("Aggregate", self.aggregate)):
            self.form.addRow(_tr(label), control)
        self.spatial = QWidget(self)
        spatial_form = QFormLayout(self.spatial)
        spatial_form.setContentsMargins(0, 0, 0, 0)
        self.display = QComboBox(self.spatial)
        self.display.setObjectName("comboBox_module_display_expression")
        self.display.setEditable(True)
        self.display.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.display.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.display.setMinimumContentsLength(12)
        self.display.lineEdit().setMaxLength(1000)
        self.display.lineEdit().setPlaceholderText(_tr("Display field or expression"))
        self.display.setEditText(self._row.get("display", ""))
        spatial_form.addRow(_tr("Display field or expression"), self.display)
        self.targets = QTreeWidget(self.spatial)
        self.targets.setHeaderLabels([_tr("Target layers"), _tr("Representative point")])
        self.targets.setRootIsDecorated(False)
        self.targets.setMaximumHeight(150)
        spatial_form.addRow(self.targets)
        self.predicates = QListWidget(self.spatial)
        self.predicates.setMaximumHeight(95)
        for name in PREDICATES:
            item = QListWidgetItem(QCoreApplication.translate("ComboboxPopulationManager", name), self.predicates)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in self._row.get("predicates", ["Intersect"])
                               else Qt.CheckState.Unchecked)
        spatial_form.addRow(_tr("Spatial predicates"), self.predicates)
        self.buffer = QDoubleSpinBox(self.spatial)
        self.buffer.setRange(0, 1000000)
        self.buffer.setDecimals(2)
        self.buffer.setValue(self._row.get("buffer", 0))
        spatial_form.addRow(_tr("Buffer (m)"), self.buffer)
        self.column.insertWidget(1, self.spatial)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.aggregate.currentIndexChanged.connect(self._kind_changed)
        self.layer.currentIndexChanged.connect(self._layer_changed)
        self.field.currentIndexChanged.connect(self._validate)
        self.targets.itemChanged.connect(self._validate)
        self.predicates.itemChanged.connect(self._validate)
        self._targets_menu = CheckableMenu(self.targets, self._validate, columns=(0, 1))
        self._predicates_menu = CheckableMenu(self.predicates, self._validate)
        for control in (self.kind, self.layer, self.field, self.aggregate, self.display):
            control.setMinimumWidth(0)
            control.setMinimumContentsLength(12)
            control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for label, control in (("Widget", self.kind), ("Layer", self.layer), ("Title", self.title),
                               ("Field", self.field), ("Aggregate", self.aggregate),
                               ("Display field or expression", self.display), ("Target layers", self.targets),
                               ("Spatial predicates", self.predicates)):
            control.setAccessibleName(_tr(label))
        found = store.layer_of(self._row, self._project) if row else None
        if found is not None:
            _select(self.layer, found.id())
        self._layer_changed()

    def _visible(self, widget, visible):
        widget.setVisible(visible)
        label = self.form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)

    def _kind_changed(self):
        kind = self.kind.currentData()
        self._visible(self.aggregate, kind == "stat")
        self._visible(self.field, kind not in ("cross",) and (kind != "stat" or self.aggregate.currentData() != "count"))
        self.spatial.setVisible(kind == "cross")
        layer = self._layers.get(self.layer.currentData())
        previous = self.field.currentData() or self._row.get("field")
        self.field.blockSignals(True)
        self.field.clear()
        if layer is not None:
            numeric = kind == "range" or (kind == "stat" and self.aggregate.currentData() != "count")
            for field in layer.fields():
                if not numeric or field.isNumeric():
                    self.field.addItem(field.name(), field.name())
        _select(self.field, previous)
        self.field.blockSignals(False)
        self._validate()

    def _layer_changed(self):
        expression = self.display.currentText()
        self.display.blockSignals(True)
        self.display.clear()
        layer = self._layers.get(self.layer.currentData())
        if layer is not None:
            for field in layer.fields():
                # The editable text is an expression, including for fields with spaces or quotes.
                self.display.addItem('"' + field.name().replace('"', '""') + '"')
        self.display.setCurrentIndex(-1)
        self.display.setEditText(expression)
        self.display.setEnabled(layer is not None)
        self.display.blockSignals(False)
        held = {self.targets.topLevelItem(n).data(0, Qt.ItemDataRole.UserRole):
                (self.targets.topLevelItem(n).checkState(0) == Qt.CheckState.Checked,
                 self.targets.topLevelItem(n).checkState(1) == Qt.CheckState.Checked)
                for n in range(self.targets.topLevelItemCount())}
        stored = {t["layer_id"]: t for t in self._row.get("targets", [])}
        self.targets.blockSignals(True)
        self.targets.clear()
        for layer in sorted(self._layers.values(), key=lambda layer: layer.name().casefold()):
            if layer.id() == self.layer.currentData():
                continue
            item = QTreeWidgetItem(self.targets, [layer.name(), ""])
            item.setData(0, Qt.ItemDataRole.UserRole, layer.id())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            target = stored.get(layer.id(), {})
            for column, checked in enumerate(held.get(layer.id(), (bool(target), target.get("centroid", False)))):
                item.setCheckState(column, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.targets.blockSignals(False)
        self._kind_changed()

    def refresh_layers(self):
        selected = self.layer.currentData()
        self._layers = {layer.id(): layer for layer in self._project.mapLayers().values()
                        if isinstance(layer, QgsVectorLayer) and layer.isValid()}
        self.layer.blockSignals(True)
        self.layer.clear()
        self.layer.addItem(_tr("Select a layer"), "")
        for layer in sorted(self._layers.values(), key=lambda layer: layer.name().casefold()):
            self.layer.addItem(layer.name(), layer.id())
        _select(self.layer, selected)
        self.layer.blockSignals(False)
        self._layer_changed()

    def _validate(self, *_args):
        kind = self.kind.currentData()
        valid = bool(self.layer.currentData())
        if kind == "cross":
            valid = valid and any(self.targets.topLevelItem(n).checkState(0) == Qt.CheckState.Checked
                                  for n in range(self.targets.topLevelItemCount()))
            valid = valid and any(self.predicates.item(n).checkState() == Qt.CheckState.Checked
                                  for n in range(self.predicates.count()))
        elif kind != "stat" or self.aggregate.currentData() != "count":
            valid = valid and bool(self.field.currentData())
        self._valid = bool(valid)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(self._valid)
        self.validity_changed.emit(self._valid)

    def is_valid(self):
        return self._valid

    def description(self):
        kind = self.kind.currentData()
        result = dict(kind=kind, layer=self.layer.currentData(), title=self.title.text().strip())
        if kind != "cross":
            result["field"] = "" if kind == "stat" and self.aggregate.currentData() == "count" else self.field.currentData()
        if kind == "stat":
            result["aggregate"] = self.aggregate.currentData()
        if kind == "cross":
            checked = [self.targets.topLevelItem(n) for n in range(self.targets.topLevelItemCount())
                       if self.targets.topLevelItem(n).checkState(0) == Qt.CheckState.Checked]
            result.update(display=self.display.currentText().strip(), targets=[t.data(0, Qt.ItemDataRole.UserRole) for t in checked],
                          centroid_targets=[t.data(0, Qt.ItemDataRole.UserRole) for t in checked
                                            if t.checkState(1) == Qt.CheckState.Checked],
                          predicates=[self.predicates.item(n).data(Qt.ItemDataRole.UserRole)
                                      for n in range(self.predicates.count())
                                      if self.predicates.item(n).checkState() == Qt.CheckState.Checked],
                          buffer=self.buffer.value())
        return result
