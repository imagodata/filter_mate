"""Browse local collections and bind a portable recipe to the current project."""
from __future__ import annotations

import json

from qgis.PyQt.QtCore import QCoreApplication, QIODevice, QSaveFile, QUrl, Qt
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                                 QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                                 QPlainTextEdit, QPushButton, QVBoxLayout)
from qgis.core import QgsProject, QgsSettings, QgsWkbTypes

from ...adapters.agent import reference_store
from ...adapters.agent.recipes_store import SCOPE, read_recipes
from ...adapters.public_api.processing_catalogue import catalogue
from ...adapters.public_api.processing_proposals import prepare
from ...core.agent import library, skills
from ...core.agent.sources import BUILT_IN as SOURCES
from .agent_processing import _show_proposal, reference_status

KEY = "agent_collections"
PROFILE_KEY = "FilterMate/agent/collections"


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


def _stored(project, profile):
    raw = QgsSettings().value(PROFILE_KEY, "", type=str) if profile else project.readEntry(SCOPE, KEY, "")[0]
    if not raw or len(raw) > library.MAX_BYTES * library.MAX_ENTRIES:
        return []
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    valid = []
    if isinstance(rows, list):
        for row in rows[:library.MAX_ENTRIES]:
            try:
                valid.append(library.collection(row))
            except ValueError:
                continue
    return valid


def _store(project, profile, row):
    current = [item for item in _stored(project, profile) if item["id"] != row["id"]]
    if len(current) == library.MAX_ENTRIES:
        raise ValueError(_tr("This library has reached its collection limit."))
    raw = json.dumps([*current, row], ensure_ascii=False)
    if profile:
        QgsSettings().setValue(PROFILE_KEY, raw)
    else:
        project.writeEntry(SCOPE, KEY, raw)


def _detail(row, origin):
    source_titles = {source.id: source.title for source in SOURCES}
    lines = [_tr(row["title"]), origin, "", _tr(row["description"]), "", _tr(row["prompt"])]
    if row["skills"]:
        lines += ["", _tr("Skills"), ", ".join(row["skills"])]
    if row["sources"]:
        lines += ["", _tr("Sources"), *[source_titles.get(key, key) for key in row["sources"]]]
    for product in row["products"]:
        lines += ["", f"{_tr(product['title'])} · {product['id']}", _tr(product["use"])]
    if recipe := row.get("recipe"):
        found = catalogue().detail(recipe["algorithm"])
        lines += ["", _tr("Processing"), f"{recipe['algorithm']} · {found['status']}"]
        if found.get("reason"):
            lines.append(found["reason"])
        lines.extend(f"{role['label']} · {role['geometry']}" for role in recipe["roles"])
        if recipe.get("layout"):
            lines.append(_tr("Then create a print layout of the output: {}").format(_tr(recipe["layout"])))
    if row["references"]:
        lines += ["", _tr("References"), *[f"{item['title']}\n{item['url']}" for item in row["references"]]]
    return "\n".join(lines)


def choose_reference(parent, references, title):
    indexed = {" · ".join(str(value) for value in (item["title"], item.get("author"), item.get("year"),
                                                    item.get("version"), item["url"]) if value): item
               for item in references}
    if not indexed:
        return None
    label, accepted = QInputDialog.getItem(parent, title, _tr("Reference"), list(indexed), editable=False)
    return indexed.get(label) if accepted else None


def pin_search_reference(chat, content, generation):
    try:
        value = json.loads(content)
    except ValueError:
        return
    references = []
    for row in value.get("results", ()) if isinstance(value, dict) else ():
        if not isinstance(row, dict):
            continue
        try:
            references.append(library.reference({key: row[key] for key in ("title", "url", "kind", "author", "year", "version")
                                                 if key in row}))
        except ValueError:
            continue
    item = choose_reference(chat.panel, references, _tr("Pin reference to project"))
    if item is not None and chat._memory_generation == generation:
        try:
            reference_store.pin(QgsProject.instance(), item)
        except ValueError as exc:
            QMessageBox.warning(chat.panel, _tr("Agent library"), str(exc))


def _parameters(parent, recipe):
    dialog = QDialog(parent)
    dialog.setWindowTitle(_tr("Choose input layers"))
    form = QFormLayout(dialog)
    selectors = {}
    layers = sorted(QgsProject.instance().mapLayers().values(), key=lambda layer: (layer.name().casefold(), layer.id()))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dialog)

    def update():
        buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(all(widget.currentData() for widget in selectors.values()))

    for role in recipe["roles"]:
        combo = QComboBox(dialog)
        combo.addItem(_tr("Choose a layer"), "")
        for layer in layers:
            if not layer.isValid():
                continue
            geometry = (QgsWkbTypes.geometryDisplayString(layer.geometryType()).lower() if hasattr(layer, "geometryType")
                        else "raster" if hasattr(layer, "bandCount") else "")
            if geometry == role["geometry"]:
                combo.addItem(f"{layer.name()} · {layer.crs().authid()} · {layer.id()[-8:]}", layer.id())
        combo.currentIndexChanged.connect(update)
        label = QLabel(_tr(role["label"]), dialog)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setBuddy(combo)
        form.addRow(label, combo)
        selectors[role["parameter"]] = combo
    form.addRow(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    update()
    try:
        if dialog.exec():
            return {key: combo.currentData() for key, combo in selectors.items()}
    finally:
        dialog.deleteLater()
    return None


def _import_scope(parent, row):
    dialog = QDialog(parent)
    dialog.setWindowTitle(_tr("Import collection"))
    dialog.resize(580, 420)
    layout = QVBoxLayout(dialog)
    text = QPlainTextEdit(dialog)
    text.setReadOnly(True)
    text.setPlainText(_detail(row, _tr("Imported file")))
    layout.addWidget(text)
    choices = QComboBox(dialog)
    choices.addItem(_tr("This project"), False)
    choices.addItem(_tr("QGIS profile"), True)
    layout.addWidget(choices)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dialog)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    try:
        return choices.currentData() if dialog.exec() else None
    finally:
        dialog.deleteLater()


class LibraryDialog(QDialog):
    def __init__(self, chat):
        super().__init__(chat.panel)
        self.chat = chat
        self.project = QgsProject.instance()
        self.generation = chat._memory_generation
        self.chosen = None
        self.setWindowTitle(_tr("Agent library"))
        self.resize(680, 520)
        layout = QVBoxLayout(self)
        self.query = QLineEdit(self)
        self.query.setPlaceholderText(_tr("Find a collection, skill or source"))
        layout.addWidget(self.query)
        self.rows = QListWidget(self)
        layout.addWidget(self.rows, 1)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        layout.addWidget(self.details, 2)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.draft = QPushButton(_tr("Use in chat"), self)
        self.recipe = QPushButton(_tr("Prepare treatment"), self)
        self.references = QPushButton(_tr("Open reference…"), self)
        self.export = QPushButton(_tr("Export…"), self)
        for button, callback in ((self.draft, self._choose_draft), (self.recipe, self._choose_recipe),
                                 (self.references, self._reference)):
            actions.addWidget(button)
            button.clicked.connect(callback)
        files = QHBoxLayout()
        layout.addLayout(files)
        for button, callback in ((QPushButton(_tr("Project references…"), self), self._project_references),
                                 (self.export, self._export), (QPushButton(_tr("Import…"), self), self._import),
                                 (QPushButton(_tr("Close"), self), self.reject)):
            files.addWidget(button)
            button.clicked.connect(callback)
        self.query.textChanged.connect(self._refresh)
        self.rows.currentItemChanged.connect(self._show)
        self._refresh()

    def _refresh(self):
        self.rows.clear()
        search = self.query.text().casefold().split()

        def append(title, origin, tooltip, entry):
            if all(word in f"{title} {tooltip}".casefold() for word in search):
                item = QListWidgetItem(f"{title} · {origin}")
                item.setData(Qt.ItemDataRole.UserRole, entry)
                self.rows.addItem(item)

        for rows, origin in ((library.BUILT_IN, _tr("FilterMate")), (_stored(self.project, True), _tr("QGIS profile")),
                             (_stored(self.project, False), _tr("This project"))):
            for value in rows:
                row = library.collection(value)
                keywords = " ".join([_tr(row["description"]), *row["skills"], *row["sources"],
                                     *[_tr(item["title"]) for item in row["products"]]])
                append(_tr(row["title"]), origin, keywords, (row, origin))
        for recipe in read_recipes(self.project):
            origin = _tr("Project recipe")
            append(recipe["name"], origin, origin, ({"saved_recipe": recipe["id"], "title": recipe["name"],
                   "description": _tr("{} steps").format(len(recipe["steps"]))}, origin))
        for skill in skills.all_skills().values():
            if skill.trust in ("user", "project"):
                origin = _tr("Project skill") if skill.trust == "project" else _tr("Profile skill")
                append(skill.title, origin, f"/{skill.name} {skill.summary}", ({"skill": skill.name, "title": skill.title,
                       "description": skill.summary}, origin))
        self.rows.setCurrentRow(0)
        self._show()

    def _entry(self):
        item = self.rows.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else (None, "")

    def _show(self, *_):
        row, origin = self._entry()
        self.draft.setText(_tr("Open recipe") if row and "saved_recipe" in row else _tr("Use in chat"))
        self.draft.setEnabled(row is not None)
        self.recipe.setEnabled(bool(row and row.get("recipe")))
        self.references.setEnabled(bool(row and row.get("references")))
        self.export.setEnabled(bool(row and "version" in row))
        detail = ""
        if row:
            detail = (_detail(row, origin) if "version" in row
                      else "\n".join((row["title"], origin, "", row["description"])))
        self.details.setPlainText(detail)

    def _choose_draft(self):
        row, _origin = self._entry()
        if "saved_recipe" in row:
            self.chosen = ("saved_recipe", row["saved_recipe"])
            self.accept()
            return
        if "skill" in row:
            self.chosen = ("draft", f"/{row['skill']} ")
            self.accept()
            return
        draft = _tr(row["prompt"])
        if row["products"]:
            candidates = "; ".join(f"{item['source']} / {item['id']}" for item in row["products"])
            draft += "\n" + _tr("Check these candidate products against my area and purpose: {}").format(candidates)
        self.chosen = ("draft", draft)
        self.accept()

    def _choose_recipe(self):
        row, _origin = self._entry()
        recipe = row["recipe"]
        try:
            if catalogue().detail(recipe["algorithm"])["status"] != "eligible":
                raise ValueError(_tr("Review the Processing availability shown in this collection."))
            arguments = _parameters(self, recipe)
            if arguments is not None and self.generation == self.chat._memory_generation:
                layout = _tr(recipe.get("layout", ""))
                base, index = layout, 2
                while layout and self.project.layoutManager().layoutByName(layout) is not None:
                    ending = f" ({index})"
                    layout = base[:100 - len(ending)] + ending
                    index += 1
                self.chosen = ("recipe", prepare(recipe["algorithm"], arguments, objective=_tr(row["title"]),
                                                layout_name=layout))
                self.accept()
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))

    def _reference(self):
        row, _origin = self._entry()
        item = choose_reference(self, row["references"], self.windowTitle())
        if item is not None:
            QDesktopServices.openUrl(QUrl(item["url"]))

    def _project_references(self):
        references = reference_store.read(self.project)
        if not references:
            QMessageBox.information(self, self.windowTitle(), _tr("Pin a reference from an Agent search to see it here."))
            return
        item = choose_reference(self, references, _tr("Project references"))
        if item is None or self.generation != self.chat._memory_generation:
            return
        box = QMessageBox(self)
        box.setWindowTitle(_tr("Project references"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("\n".join((item["title"], item["url"], reference_status(item))))
        open_link = box.addButton(_tr("Open reference…"), QMessageBox.ButtonRole.ActionRole)
        reviewed = box.addButton(_tr("Mark as reviewed"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        try:
            box.exec()
            chosen = box.clickedButton()
        finally:
            box.deleteLater()
        if self.generation != self.chat._memory_generation:
            return
        if chosen == open_link:
            QDesktopServices.openUrl(QUrl(item["url"]))
        if chosen == reviewed:
            try:
                reference_store.mark_reviewed(self.project, item["url"])
            except ValueError as exc:
                QMessageBox.warning(self, self.windowTitle(), str(exc))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, _tr("Import collection"), "", _tr("JSON (*.json)"))
        if not path or self.generation != self.chat._memory_generation:
            return
        try:
            with open(path, "rb") as stream:
                row = library.read_collection(stream.read(library.MAX_BYTES + 1))
            profile = _import_scope(self, row)
            if profile is None or self.generation != self.chat._memory_generation:
                return
            if any(item["id"] == row["id"] for item in _stored(self.project, profile)) and QMessageBox.question(
                    self, self.windowTitle(), _tr("Replace this collection?"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            if self.generation == self.chat._memory_generation:
                _store(self.project, profile, row)
                self._refresh()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))

    def _export(self):
        row, _origin = self._entry()
        path, _ = QFileDialog.getSaveFileName(self, _tr("Export collection"), row["id"] + ".json", _tr("JSON (*.json)"))
        if not path:
            return
        data = (json.dumps(row, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        output = QSaveFile(path)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
            QMessageBox.warning(self, self.windowTitle(), output.errorString())


def open_library(chat):
    dialog = LibraryDialog(chat)
    try:
        if dialog.exec() and dialog.chosen and chat._memory_generation == dialog.generation:
            action, value = dialog.chosen
            if action == "draft":
                chat.panel.insert_draft_text(value)
            elif action == "saved_recipe":
                chat._show_history()
                chat.panel.select_recipe(value)
            else:
                _show_proposal(chat, value)
    finally:
        dialog.deleteLater()
