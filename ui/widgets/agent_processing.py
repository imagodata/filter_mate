"""Dialogs for QGIS Processing in the Agent."""
from __future__ import annotations

import json

from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                                QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea,
                                QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ...core.agent.processing_catalogue import GEOMETRIES
from ...core.agent.processing_policy import LAYER_DESTINATIONS, LAYER_INPUTS, MULTI_LAYER_INPUTS


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


_STATUSES = {
    "unchecked": "To check", "eligible": "Eligible", "unavailable": "Unavailable", "obsolete": "Obsolete",
    "not_registered": "Not registered",
}
_GEOMETRIES = {
    "point": "Points", "line": "Lines", "polygon": "Polygons", "vector": "Vector", "raster": "Raster",
    "table": "Table", "mesh": "Mesh", "pointcloud": "Point cloud", "file": "File", "number": "Number",
}
_PAGE_SIZE = 25


class ProcessingCatalogueDialog(QDialog):
    def __init__(self, index, parent=None, chat_of=None):
        super().__init__(parent)
        self._index = index
        self._chat_of = chat_of
        self._page = {}
        self.chosen = ""
        self.setWindowTitle(_tr("Processing catalogue"))
        self.resize(800, 555)
        layout = QVBoxLayout(self)
        self.query = QLineEdit(self)
        self.query.setPlaceholderText(_tr("Search algorithms by name, purpose or ID"))
        self.query.setMaxLength(200)
        layout.addWidget(self.query)

        filters = QHBoxLayout()
        self.provider = QComboBox(self)
        self._fill_providers()
        self.geometry = QComboBox(self)
        self.geometry.setAccessibleName(_tr("Output geometry"))
        self.geometry.addItem(_tr("All outputs"), "")
        for geometry in GEOMETRIES:
            self.geometry.addItem(_tr(_GEOMETRIES[geometry]), geometry)
        self.status = QComboBox(self)
        self.status.setAccessibleName(_tr("Availability"))
        self.status.addItem(_tr("All availability states"), "")
        for status, label in _STATUSES.items():
            if status != "not_registered":
                self.status.addItem(_tr(label), status)
        self.all_entries = QCheckBox(_tr("Include hidden and obsolete algorithms"), self)
        self.all_entries.setChecked(True)
        for widget in (self.provider, self.geometry, self.status, self.all_entries):
            filters.addWidget(widget)
        layout.addLayout(filters)

        self.results = QTreeWidget(self)
        self.results.setHeaderLabels([_tr("Algorithm"), _tr("Provider"), _tr("Outputs"), _tr("Availability")])
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setColumnWidth(0, 330)
        self.results.setColumnWidth(1, 120)
        self.results.setColumnWidth(2, 145)
        layout.addWidget(self.results, 1)

        self.details = QPlainTextEdit(self)
        self.details.setAccessibleName(_tr("Algorithm details"))
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(145)
        layout.addWidget(self.details)

        nav = QHBoxLayout()
        self.count = QLabel(self)
        self.previous = QPushButton(_tr("Previous"), self)
        self.next = QPushButton(_tr("Next"), self)
        refresh = QPushButton(_tr("Refresh"), self)
        history = QPushButton(_tr("Processing history"), self)
        self.prepare = QPushButton(_tr("Prepare in Agent"), self)
        close = QPushButton(_tr("Close"), self)
        nav.addWidget(self.count, 1)
        for button in (self.previous, self.next, refresh, history, self.prepare, close):
            nav.addWidget(button)
        layout.addLayout(nav)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(125)
        self._debounce.timeout.connect(self._search)
        self.query.textChanged.connect(lambda: self._debounce.start())
        self.query.returnPressed.connect(self._search)
        for combo in (self.provider, self.geometry, self.status):
            combo.currentIndexChanged.connect(self._search)
        self.all_entries.toggled.connect(self._search)
        self.previous.clicked.connect(lambda: self._show_page(max(0, self._page["offset"] - _PAGE_SIZE)))
        self.next.clicked.connect(lambda: self._show_page(self._page["next_offset"]))
        refresh.clicked.connect(self._refresh)
        history.clicked.connect(self._history)
        close.clicked.connect(self.reject)
        self.prepare.clicked.connect(self._choose)
        self.results.currentItemChanged.connect(self._read_detail)
        self._search()

    def _history(self):
        from ..controllers.agent_processing import open_history
        open_history(self, self._chat_of)

    def _fill_providers(self):
        selected = self.provider.currentData()
        old_block = self.provider.blockSignals(True)
        try:
            providers, _count = self._index.overview()
            self.provider.clear()
            self.provider.setAccessibleName(_tr("Provider"))
            self.provider.addItem(_tr("All providers"), "")
            for provider in providers:
                self.provider.addItem(provider["name"], provider["id"])
            self.provider.setCurrentIndex(max(0, self.provider.findData(selected)))
        finally:
            self.provider.blockSignals(old_block)

    def _refresh(self):
        self._index.invalidate()
        self._fill_providers()
        self._search()

    def _search(self):
        self._debounce.stop()
        self._show_page()

    def _show_page(self, offset=0):
        if offset is None:
            return
        self._page = self._index.search(
            self.query.text(), self.provider.currentData(), self.geometry.currentData(), self.status.currentData(),
            self.all_entries.isChecked(), limit=_PAGE_SIZE, offset=offset, revision=self._page.get("revision", ""),
            check=bool(self.query.text().strip()))
        self.results.clear()
        self.details.clear()
        self.prepare.setEnabled(False)
        for row in self._page["algorithms"]:
            item = QTreeWidgetItem([row["name"], row["provider"],
                                    ", ".join(_tr(_GEOMETRIES[shape]) for shape in row["geometries"]),
                                    _tr(_STATUSES[row["status"]])])
            item.setData(0, Qt.ItemDataRole.UserRole, row["id"])
            item.setToolTip(0, row["id"])
            self.results.addTopLevelItem(item)
        self.count.setText(_tr("{} algorithms").format(self._page["total"]))
        self.previous.setEnabled(self._page["offset"] > 0)
        self.next.setEnabled(self._page["next_offset"] is not None)

    def _read_detail(self, item, _previous):
        if item is None:
            return
        row = self._index.detail(item.data(0, Qt.ItemDataRole.UserRole))
        item.setText(3, _tr(_STATUSES[row["status"]]))
        lines = [row["id"], _tr(_STATUSES[row["status"]])]
        if row.get("reason"):
            lines.append(row["reason"])
        if row.get("inputs"):
            lines.append(_tr("Inputs") + " · " + ", ".join(f"{p['name']} ({p['type']})" for p in row["inputs"]))
        if row.get("outputs"):
            lines.append(_tr("Outputs") + " · " + ", ".join(f"{p['name']} ({p['type']})" for p in row["outputs"]))
        self.details.setPlainText("\n".join(lines))
        self.prepare.setEnabled(row["status"] == "eligible")

    def _choose(self):
        if self.prepare.isEnabled() and self.results.currentItem() is not None:
            self.chosen = self.results.currentItem().data(0, Qt.ItemDataRole.UserRole)
            self.accept()


class ProcessingProposalDialog(QDialog):
    def __init__(self, plan, layers, revise, parent=None, *, read_only=False):
        super().__init__(parent)
        self.plan = plan
        self._revise = revise
        self.revised = None
        self.save_copy = False
        steps = plan.get("steps")
        self.setWindowTitle(_tr("Processing chain") if steps else _tr("Processing proposal"))
        self.resize(550, 525)
        layout = QVBoxLayout(self)
        scope = QLabel(_tr("QGIS validates the run and its temporary inputs before calculation."), self)
        scope.setWordWrap(True)
        layout.addWidget(scope)
        if read_only:
            mode = QLabel(_tr("Choose Propose, Act or Auto to run this Processing proposal."), self)
            mode.setWordWrap(True)
            layout.addWidget(mode)
        self.error = QLabel(self)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        if plan.get("review_note"):
            self.error.setText(plan["review_note"])
            self.error.show()
        self.forms = []
        if steps:
            tabs = QTabWidget(self)
            earlier = []
            for step in steps:
                form = _ProcessingStepForm(step, layers, earlier, tabs)
                self.forms.append(form)
                tabs.addTab(form, step["id"])
                destinations = {field["name"] for field in step["fields"] if field["type"] in LAYER_DESTINATIONS}
                earlier.extend((f"{step['id']} · {row['name']}", {"step": step["id"], "output": row["name"]})
                               for row in step["outputs"] if row["name"] in destinations)
            layout.addWidget(tabs, 1)
        else:
            self.forms.append(_ProcessingStepForm(plan, layers, [], self))
            layout.addWidget(self.forms[0], 1)
        standard = QDialogButtonBox.StandardButton.Close if read_only else QDialogButtonBox.StandardButton.Cancel
        actions = QDialogButtonBox(standard, parent=self)
        if read_only:
            for form in self.forms:
                form.set_read_only()
        else:
            if plan.get("collection"):
                save = actions.addButton(_tr("Save a recipe copy"), QDialogButtonBox.ButtonRole.ActionRole)
                save.clicked.connect(lambda: self._validate(save_copy=True))
            run = actions.addButton(_tr("Continue to run"), QDialogButtonBox.ButtonRole.AcceptRole)
            run.setDefault(False)
            actions.accepted.connect(self._validate)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)

    def _validate(self, *, save_copy=False):
        try:
            if self.plan.get("steps"):
                steps = []
                for step, form in zip(self.plan["steps"], self.forms):
                    parameters, names = form.arguments()
                    steps.append({"id": step["id"], "algorithm_id": step["algorithm_id"],
                                  "parameters": parameters, "names": names})
                self.revised = self._revise(self.plan, steps, layout_name=self.forms[-1].layout_name())
            else:
                form = self.forms[0]
                self.revised = self._revise(self.plan, *form.arguments(), layout_name=form.layout_name())
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.save_copy = save_copy
        self.accept()


class _ProcessingStepForm(QScrollArea):
    def __init__(self, plan, layers, earlier, parent):
        super().__init__(parent)
        self.setWidgetResizable(True)
        fields = QWidget(self)
        self.setWidget(fields)
        layout = QVBoxLayout(fields)
        title = QLabel(f"{plan['name']} · {plan['algorithm_id']}", fields)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        if plan.get("assumptions"):
            assumptions = QLabel("\n".join(_tr(line) for line in plan["assumptions"]), fields)
            assumptions.setTextFormat(Qt.TextFormat.PlainText)
            assumptions.setWordWrap(True)
            layout.addWidget(assumptions)
        self._source_coverage = QLabel(fields)
        self._source_coverage.setTextFormat(Qt.TextFormat.PlainText)
        self._source_coverage.setWordWrap(True)
        layout.addWidget(self._source_coverage)
        self._coverage_readers = []
        self._layer_coverage = {}
        self._layer_names = {}
        for layer in layers:
            notes = layer.get("source_notes", plan.get("source_notes", {}).get(layer["id"], ()))
            self._layer_coverage[layer["id"]] = (layer["name"], notes)
            self._layer_names.setdefault(layer["name"], []).append(layer["id"])
        form = QFormLayout()
        layout.addLayout(form)
        layout.addStretch()
        self._editors = {}
        self._names = {}
        self._layout_name = None
        for field in plan["fields"]:
            name, kind = field["name"], field["type"]
            value = plan["parameters"].get(name)
            label = field["description"] or name
            if name in plan["units"]:
                label += f" ({plan['units'][name]})"
            widget, read = self._editor(fields, field, value, layers, earlier)
            if kind in LAYER_INPUTS:
                self._coverage_readers.append(read)
                combo = widget if isinstance(widget, QComboBox) else widget.findChild(QComboBox)
                combo.currentIndexChanged.connect(self._show_source_coverage)
            elif kind in MULTI_LAYER_INPUTS:
                self._coverage_readers.append(read)
                widget.textChanged.connect(self._show_source_coverage)
            if kind in LAYER_DESTINATIONS:
                box = QWidget(fields)
                row = QHBoxLayout(box)
                row.setContentsMargins(0, 0, 0, 0)
                row.addWidget(widget)
                output_name = QLineEdit(plan["names"].get(name, ""), box)
                output_name.setPlaceholderText(_tr("Output layer name"))
                output_name.setMaxLength(200)
                row.addWidget(output_name)
                widget = box
                self._names[name] = output_name
            form.addRow(label, widget)
            self._editors[name] = read
        if plan.get("layout_name"):
            self._layout_name = QLineEdit(plan["layout_name"], fields)
            self._layout_name.setMaxLength(100)
            self._layout_name.setPlaceholderText(_tr("Name for the map of the Processing output"))
            form.addRow(_tr("Then create a print layout"), self._layout_name)
        self._show_source_coverage()

    def _show_source_coverage(self, *_):
        lines = []
        for read in self._coverage_readers:
            try:
                value = read()
            except ValueError:
                continue  # An incomplete value is checked when the form is submitted.
            for reference in value if isinstance(value, list) else (value,):
                if isinstance(reference, dict):
                    reference = reference.get("layer")
                if not isinstance(reference, str):
                    continue
                layer = self._layer_coverage.get(reference)
                if layer is None and len(ids := self._layer_names.get(reference, ())) == 1:
                    layer = self._layer_coverage[ids[0]]
                if layer is not None:
                    name, notes = layer
                    lines.extend(f"{name} · {_tr(note)}" for note in notes)
        self._source_coverage.setText("\n".join(dict.fromkeys(lines)))
        self._source_coverage.setVisible(bool(lines))

    def _editor(self, parent, field, value, layers, earlier):
        kind = field["type"]
        if kind in LAYER_INPUTS:
            combo = QComboBox(parent)
            combo.addItem(_tr("Choose a project layer"), "")
            for layer in layers:
                combo.addItem(layer["name"], layer["id"])
            for label, reference in earlier:
                combo.addItem(label, reference)
            reference = value.get("layer", value) if isinstance(value, dict) else value
            combo.setCurrentIndex(next((i for i in range(combo.count()) if combo.itemData(i) == reference), 0))
            if kind != "source":
                return combo, combo.currentData
            box = QWidget(parent)
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(combo, 1)
            selected = QCheckBox(_tr("Selected features only"), box)
            selected.setChecked(isinstance(value, dict) and value.get("selected_only", False))
            row.addWidget(selected)

            def update_selection():
                if isinstance(combo.currentData(), dict):
                    selected.setChecked(False)
                    selected.setEnabled(False)
                else:
                    selected.setEnabled(bool(combo.currentData()))

            combo.currentIndexChanged.connect(update_selection)
            update_selection()
            return box, lambda: {"layer": combo.currentData(), "selected_only": True} \
                if selected.isEnabled() and selected.isChecked() else combo.currentData()
        if kind in LAYER_DESTINATIONS or kind == "boolean":
            combo = QComboBox(parent)
            combo.addItem(_tr("Algorithm default"), None)
            combo.addItem(_tr("Yes"), True)
            if kind == "boolean" or field["optional"]:
                combo.addItem(_tr("No"), False)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            return combo, combo.currentData
        if kind == "enum" and not field.get("multiple") and not field.get("options_truncated"):
            combo = QComboBox(parent)
            combo.addItem(_tr("Algorithm default"), None)
            for number, label in enumerate(field.get("options", ())):
                combo.addItem(str(label), number)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            return combo, combo.currentData
        if kind == "enum" and field.get("multiple") and field.get("options") and not field.get("options_truncated"):
            editor = self._enum_editor(parent, field, value)
            if editor is not None:
                return editor
        entry = QLineEdit(parent)
        as_json = kind in {"number", "distance", "area", "volume", "band", "scale", "duration", "matrix", "multilayer",
                           "enum", "range", "heatmappixelsize", "interpolationpixelsize"} or isinstance(value, (list, dict))
        if value is not None:
            entry.setText(json.dumps(value, ensure_ascii=False) if as_json else str(value))
        if field.get("default") is not None:
            entry.setPlaceholderText(str(field["default"]))
        return entry, lambda: (json.loads(entry.text()) if as_json else entry.text()) if entry.text() else None

    @staticmethod
    def _enum_editor(parent, field, value):
        labels = field["options"]
        initial = field.get("default") if value is None else value
        selected = initial if isinstance(initial, list) else [] if initial is None else [initial]
        indices = {str(index): index for index in range(len(labels))}
        if any(str(item) not in indices for item in selected):
            return None  # The JSON editor preserves values outside the displayed choices.
        selected = [indices[str(item)] for item in selected]
        box = QWidget(parent)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        default = field.get("default")
        defaults = default if isinstance(default, list) else [default]
        default_labels = [labels[indices[str(item)]] for item in defaults if str(item) in indices]
        caption = _tr("Algorithm default")
        if default_labels:
            caption += " · " + ", ".join(default_labels)
        use_default = QCheckBox(caption, box)
        layout.addWidget(use_default)
        choices = QListWidget(box)
        choices.setObjectName(field["name"])
        choices.setAccessibleName(field["description"] or field["name"])
        layout.addWidget(choices)
        for index, label in enumerate(labels):
            item = QListWidgetItem(str(label), choices)
            item.setCheckState(Qt.CheckState.Checked if index in selected else Qt.CheckState.Unchecked)
        choices.setFixedHeight(min(6, len(labels)) * (choices.sizeHintForRow(0) + 2) + 4)

        def remember(item):
            index = choices.row(item)
            if item.checkState() == Qt.CheckState.Checked:
                if index not in selected:
                    selected.append(index)
            else:
                selected[:] = [entry for entry in selected if entry != index]

        choices.itemChanged.connect(remember)
        use_default.toggled.connect(lambda checked: choices.setVisible(not checked))
        use_default.setChecked(value is None)
        return box, lambda: None if use_default.isChecked() else list(selected)

    def arguments(self):
        parameters = {}
        for name, read in self._editors.items():
            value = read()
            if value is not None and value != "":
                parameters[name] = value
        return parameters, {name: edit.text() for name, edit in self._names.items()}

    def layout_name(self):
        return self._layout_name.text() if self._layout_name is not None else None

    def set_read_only(self):
        for field in self.findChildren(QLineEdit):
            field.setReadOnly(True)
        for kind in (QComboBox, QCheckBox, QListWidget):
            for field in self.findChildren(kind):
                field.setEnabled(False)
