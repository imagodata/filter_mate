"""Browse local collections and bind a portable recipe to the current project."""
from __future__ import annotations

import json
from pathlib import Path

from qgis.PyQt.QtCore import QCoreApplication, QIODevice, QSaveFile, QUrl, Qt
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                                 QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                                 QPlainTextEdit, QPushButton, QVBoxLayout)
from qgis.core import QgsProject, QgsSettings

from ...adapters.agent import reference_store, skill_sources, source_metadata
from ...adapters.agent.account_gate import processing_refusal
from ...adapters.agent.recipes_store import SCOPE, read_recipes
from ...adapters.public_api.processing_catalogue import catalogue
from ...adapters.public_api.processing_models import open_model
from ...adapters.public_api.processing_proposals import available_layout_name, layer_geometry, missing_role_fields, prepare
from ...core.agent import library, library_products, skills
from ...core.agent.open_data import KIND_STAC, extent_note
from ...core.agent.sources import BUILT_IN as SOURCES
from . import agent_skill_names
from .agent_your_skills import YourSkills, state as skill_state
from .agent_processing import (_grid_details, _show_proposal, _vector_details, open_catalogue, plugin_state_label,
                               processing_closed, reference_status, skill_resource_states)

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


def _detail(row, origin, project, processing=None):
    source_titles = {source.id: source.title for source in SOURCES}
    lines = [_tr(row["title"]), origin, _tr("Collection revision · {}").format(library.revision(row)[:12]),
             "", _tr(row["description"]), "", _tr(row["prompt"])]
    if row["skills"]:
        lines += ["", _tr("Skills"), *[f"/{name} \u2014 {agent_skill_names.title(name)}".rstrip(" \u2014")
                                       for name in row["skills"]]]
    if row["sources"]:
        lines += ["", _tr("Sources"), *[source_titles.get(key, key) for key in row["sources"]]]
    for product in row["products"]:
        lines += ["", f"{_tr(product['title'])} · {product['id']}", _tr(product["use"])]
    if recipe := row.get("recipe"):
        found = processing if processing is not None else catalogue().detail(recipe["algorithm"])
        lines += ["", _tr("Processing"), f"{recipe['algorithm']} · {_processing_status(found['status'])}"]
        if found.get("reason"):
            lines.append(found["reason"])
        layers = tuple(project.mapLayers().values())
        for role in recipe["roles"]:
            lines.append(_role_label(role))
            if not any(not missing for _, missing in _role_layers(layers, role)):
                lines.append(_tr("Input unavailable in this project: {}").format(_tr(role["label"])))
        if recipe.get("layout"):
            lines.append(_tr("Then create a print layout of the output: {}").format(_tr(recipe["layout"])))
    if row["references"]:
        lines += ["", _tr("References"), *[f"{item['title']}\n{item['url']}" for item in row["references"]]]
    return "\n".join(lines)


def _role_label(role):
    geometry = {"point": _tr("Points"), "line": _tr("Lines"), "polygon": _tr("Polygons"), "raster": _tr("Raster")}
    parts = [_tr(role["label"]), geometry[role["geometry"]]]
    if fields := role.get("fields"):
        parts.append(_tr("Required fields · {}").format(", ".join(fields)))
    return "\n".join(parts)


def _role_layers(layers, role):
    for layer in layers:
        if layer.isValid() and layer_geometry(layer) == role["geometry"]:
            yield layer, missing_role_fields(layer, role)


def _processing_status(value):
    status = {"eligible": _tr("Available to the Agent"), "unavailable": _tr("Unavailable to the Agent"),
              "obsolete": _tr("Obsolete"), "not_registered": _tr("Not registered")}
    return status.get(value, value)


def _model_detail(model, origin):
    found = catalogue().detail(model)
    lines = [found.get("name", model), origin, model, "", _processing_status(found["status"])]
    if found.get("reason"):
        lines.append(found["reason"])
    if found.get("steps"):
        lines += ["", _tr("Processing steps"), *[item["algorithm_id"] for item in found["steps"]]]
    return "\n".join(lines)


def _skill_title(skill):
    return agent_skill_names.title(skill.name) or skill.title if skill.trust == "builtin" else skill.title


def _skill_detail(skill, origin):
    lines = [_skill_title(skill), origin, "", f"/{skill.name}", skill.summary]
    if skill.trust != "builtin":  # all the agent would receive of it, to read before
        lines = [_skill_title(skill), origin, skill_state(skill), "", skills.shown(skill).strip()]
    resources = skill_resource_states(skill)
    if resources:
        lines += ["", _tr("Processing requirements")]
    for row in resources:
        lines += ["", _tr(row["capability"])]
        if row["qgis_min"] or row["qgis_max"]:
            lines.append(_tr("Declared QGIS compatibility · {} to {}").format(row["qgis_min"] or "?", row["qgis_max"] or "?"))
        if not row["compatible_qgis"]:
            lines.append(_tr("Outside the declared QGIS range"))
        for item in row["algorithm_states"]:
            lines.append(f"{item['id']} · {_processing_status(item['status'])}")
        for item in row["provider_states"]:
            status = _tr("Provider active") if item["active"] else _tr("Provider inactive or missing")
            lines.append(f"{item['id']} · {status}")
        for item in row["plugin_states"]:
            lines.append(f"{item['id']} · {plugin_state_label(item)}")
        if row["documentation"]:
            lines.append(row["documentation"])
    return "\n".join(lines)


def _product_key(product):
    return product["source"], product["id"]


def _product_detail(product, project):
    key = _product_key(product)
    collections = library_products.DECLARATIONS.get(key, ())
    values = {name: (_tr(value), ordinal) for ordinal, (_url, facts) in enumerate(collections, 1)
              for name, value in facts.items()}
    lines = [_tr(product["title"]), " / ".join(key), "", _tr(product["use"]), ""]
    fields = (("publisher", _tr("Publisher")), ("kind", _tr("Resource type")), ("coverage", _tr("Declared coverage")),
              ("date", _tr("Edition or acquisition date")), ("resolution", _tr("Resolution or scale")),
              ("licence", _tr("Declared licence")), ("format", _tr("Format")), ("access", _tr("Access method")))
    if "vertical" in values:
        fields += (("vertical", _tr("Declared vertical reference")),)
    for field, label in fields:
        value, ordinal = values.get(field, (_tr("Unknown"), None))
        lines.append(f"{label} · {value}" + (f" [{ordinal}]" if ordinal is not None else ""))
    if collections:
        lines += ["", _tr("Metadata references"), *[f"[{ordinal}] {url}"
                  for ordinal, (url, _facts) in enumerate(collections, 1)]]
    observation = library_products.QGIS_CHECKS.get(key)
    lines += ["", _tr("Last reference check in QGIS")]
    if observation:
        date, result, bbox = observation
        lines += [f"{date} · {_tr(result)}", _tr("Checked bounds (EPSG:4326) · {}").format(", ".join(map(str, bbox)))]
    else:
        lines.append(_tr("Unknown"))
    observed = _project_product_details(project, key)
    if observed:
        lines += ["", _tr("Source records in this project"), *observed]
    return "\n".join(lines)


def _project_product_details(project, key):
    observed = []
    seen = set()
    for layer in project.mapLayers().values():
        for source in source_metadata.sources_of(layer):
            collection = source.get("collection_id")
            if not collection and source.get("service") == KIND_STAC:
                collection = source.get("publisher")  # The scene collection was previously stored here.
            identifier = source.get("grid_product") or collection or source["id"]
            if (source.get("platform"), identifier) != key:
                continue
            signature = (source["id"], source.get("format"), source.get("accessed"))
            if signature in seen:
                continue
            seen.add(signature)
            observed.append(" · ".join(value for value in signature if value))
            metadata = source.get("metadata", {})
            if bbox := metadata.get("requested_bbox"):
                observed.append(_tr("Requested bounds (EPSG:4326) · {}").format(", ".join(map(str, bbox))))
            if coverage := extent_note(metadata):
                observed.append(_tr(coverage))
            observed.extend(_grid_details(source))
            observed.extend(_vector_details(source))
            if len(seen) == 5:
                return observed
    return observed


def choose_reference(parent, references, title):
    indexed = {" · ".join(str(value) for value in (item["title"], item.get("author"), item.get("year"),
                                                    item.get("version"), item["url"]) if value): item
               for item in references}
    if not indexed:
        return None
    label, accepted = QInputDialog.getItem(parent, title, _tr("Reference"), list(indexed), editable=False)
    return indexed.get(label) if accepted else None


def offer_search_references(chat, content, *, qgis_plugins=False):
    from ...core.agent.source_search import qgis_plugin_url

    try:
        value = json.loads(content)
    except ValueError:
        return
    if not isinstance(value, dict) or (qgis_plugins and value.get("source") != "qgis_plugins"):
        return
    rows = value.get("results")
    if not isinstance(rows, list):
        return
    references = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if qgis_plugins:
            plugin_id = row.get("plugin_id")
            if not (url := qgis_plugin_url(plugin_id)) or url != row.get("url"):
                continue
            row = dict(row, kind="software", title=row.get("title") or plugin_id, author=row.get("publisher"))
        try:
            references.append(library.reference({key: row[key] for key in ("title", "url", "kind", "author", "year", "version")
                                                 if key in row}))
        except ValueError:
            continue
    if not references:
        return
    generation = chat._memory_generation

    def pin_reference():
        if chat._memory_generation != generation:
            return
        item = choose_reference(chat.panel, references, _tr("Pin reference to project"))
        if item is None or chat._memory_generation != generation:
            return
        try:
            reference_store.pin(QgsProject.instance(), item)
        except ValueError as exc:
            QMessageBox.warning(chat.panel, _tr("Agent library"), str(exc))

    chat.panel.add_link(_tr("Pin reference to project"), pin_reference)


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
        for layer, missing in _role_layers(layers, role):
            text = f"{layer.name()} · {layer.crs().authid()} · {layer.id()[-8:]}"
            if missing:
                combo.addItem(text + " · " + _tr("Missing fields · {}").format(", ".join(missing)), "")
                combo.model().item(combo.count() - 1).setEnabled(False)
            else:
                combo.addItem(text, layer.id())
        combo.currentIndexChanged.connect(update)
        label = QLabel(_role_label(role), dialog)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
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


def _import_scope(parent, row, filename):
    dialog = QDialog(parent)
    dialog.setWindowTitle(_tr("Import collection"))
    dialog.resize(580, 420)
    layout = QVBoxLayout(dialog)
    text = QPlainTextEdit(dialog)
    text.setReadOnly(True)
    text.setPlainText(_detail(row, f"{_tr('Imported file')} · {filename}", QgsProject.instance()))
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
        self.left_out = skill_sources.refresh()  # the skills of the user that do not follow the standard, and why
        self.generation = chat._memory_generation
        self.chosen = None
        self.setWindowTitle(_tr("Agent library"))
        self.resize(680, 520)
        layout = QVBoxLayout(self)
        search = QHBoxLayout()
        layout.addLayout(search)
        self.query = QLineEdit(self)
        self.query.setPlaceholderText(_tr("Search the library"))
        search.addWidget(self.query, 1)
        self.kind = QComboBox(self)
        for key, title in (("", _tr("All resources")), ("collection", _tr("Collections")), ("skill", _tr("Skills")),
                           ("recipe", _tr("Saved recipes")), ("model", _tr("Processing models")),
                           ("product", _tr("Data products")), ("reference", _tr("References"))):
            self.kind.addItem(title, key)
        search.addWidget(self.kind)
        self.rows = QListWidget(self)
        layout.addWidget(self.rows, 1)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        layout.addWidget(self.details, 2)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.draft = QPushButton(_tr("Use in chat"), self)
        self.recipe = QPushButton(_tr("Prepare treatment"), self)
        self.references = QPushButton(_tr("Review reference…"), self)
        self.export = QPushButton(_tr("Export…"), self)
        for button, callback in ((self.draft, self._choose_draft), (self.recipe, self._choose_recipe),
                                 (self.references, self._reference)):
            actions.addWidget(button)
            button.clicked.connect(callback)
        why = getattr(chat, "why_no_skill_from_chat", None)  # no entry without a chat that can send the request
        self.yours = YourSkills(self, self._current_skill, self._skills_changed,
                                *((self._choose_from_chat, why) if why is not None else ()))
        actions.addWidget(self.yours.button)
        files = QHBoxLayout()
        layout.addLayout(files)
        for button, callback in ((QPushButton(_tr("Project references…"), self), self._project_references),
                                 (self.export, self._export), (QPushButton(_tr("Import…"), self), self._import),
                                 (QPushButton(_tr("Close"), self), self.reject)):
            files.addWidget(button)
            button.clicked.connect(callback)
        self.query.textChanged.connect(self._refresh)
        self.kind.currentIndexChanged.connect(self._refresh)
        self.rows.currentItemChanged.connect(self._show)
        self._refresh()

    def _refresh(self):
        self.rows.clear()
        search = self.query.text().casefold().split()
        kind = self.kind.currentData()

        def append(entry_kind, title, origin, keywords, entry):
            if (not kind or entry_kind == kind) and all(word in f"{title} {origin} {keywords}".casefold() for word in search):
                item = QListWidgetItem(f"{title} · {origin}")
                item.setData(Qt.ItemDataRole.UserRole, entry)
                self.rows.addItem(item)

        products = {}
        for rows, origin in ((library.BUILT_IN, _tr("FilterMate")), (_stored(self.project, True), _tr("QGIS profile")),
                             (_stored(self.project, False), _tr("This project"))):
            for value in rows:
                row = library.collection(value)
                keywords = " ".join([_tr(row["description"]), *row["skills"], *row["sources"],
                                     *[_tr(item["title"]) for item in row["products"]]])
                append("collection", _tr(row["title"]), origin, keywords, (row, origin))
                for product in row["products"]:
                    products.setdefault(_product_key(product), product)
        for key, product in products.items():
            declarations = library_products.DECLARATIONS.get(key, ())
            keywords = " ".join([*key, _tr(product["use"]), *[_tr(value) for _url, facts in declarations
                                                              for value in facts.values()]])
            origin = _tr("Data product")
            links = [{"title": _tr(product["title"]), "url": url} for url, _facts in declarations]
            append("product", _tr(product["title"]), origin, keywords, ({"product": product, "references": links}, origin))
        for recipe in read_recipes(self.project):
            origin = _tr("Project recipe")
            description = _tr("{} steps").format(len(recipe["steps"]))
            if collection := recipe.get("collection"):
                description += "\n" + _tr("Source collection · {} · {}").format(collection["id"], collection["revision"])
            append("recipe", recipe["name"], origin, "", ({"saved_recipe": recipe["id"], "title": recipe["name"],
                   "description": description}, origin))
        origins = {"project": _tr("Project skill"), "user": _tr("Profile skill")}
        for line in self.left_out:  # first of the skills: a skill that does not come was only a line of the log
            append("skill", _tr("{} (left out)").format(line.name), origins.get(line.trust, ""), "",
                   ({"left_out": line}, origins.get(line.trust, "")))
        for skill in skill_sources.OFF.values():
            append("skill", _tr("{} (turned off)").format(skill.title), origins.get(skill.trust, ""), f"/{skill.name}",
                   ({"skill_off": skill}, origins.get(skill.trust, "")))
        self.skills = skills.all_skills()
        for skill in sorted(self.skills.values(), key=lambda skill: agent_skill_names.rank(skill.name)):
            origin = origins.get(skill.trust, _tr("FilterMate"))
            keywords = " ".join((f"/{skill.name}", skill.summary, *(_tr(item.capability) for item in skill.resources),
                                 *(algorithm for item in skill.resources for algorithm in item.algorithms)))
            append("skill", _skill_title(skill), origin, f"{keywords} {agent_skill_names.family(skill.name)}",
                   ({"skill": skill.name}, origin))
        if not kind or kind == "model":
            origins = {"project": _tr("Project model"), "model": _tr("Profile model"),
                       "filtermate_models": _tr("Session model")}
            for model in sorted(catalogue().models(), key=lambda row: (row["name"].casefold(), row["id"])):
                origin = origins.get(model["provider"], model["provider_name"])
                append("model", model["name"], origin, f"{model['id']} {model['group']}",
                       ({"model": model["id"]}, origin))
        for reference in reference_store.read(self.project):
            origin = _tr("Project reference")
            description = "\n".join([reference_status(reference), reference["url"], *[
                reference[key] for key in ("author", "year", "version") if key in reference]])
            append("reference", reference["title"], origin, description,
                   ({"project_reference": reference, "title": reference["title"], "description": description}, origin))
        self.rows.setCurrentRow(0)
        self._show()

    def _skill_of(self, row):
        return row.get("skill_off") or self.skills.get(row.get("skill")) if row else None

    def _current_skill(self):
        return self._skill_of(self._entry()[0])

    def _skills_changed(self, skill):
        """The skills of the user are read again, the list on ``skill``: this one, not another of its name elsewhere.
        The search and the kind picked stay when they show it (« Edit… » then Cancel cleared them)."""
        self.left_out = skill_sources.refresh()
        self._refresh()
        if skill is None or self._stand_on(skill):
            return
        self.kind.setCurrentIndex(self.kind.findData("skill"))
        self.query.clear()
        self._refresh()
        self._stand_on(skill)

    def _stand_on(self, skill) -> bool:
        for index in range(self.rows.count()):
            there = self._skill_of(self.rows.item(index).data(Qt.ItemDataRole.UserRole)[0])
            if there is not None and (there.name, there.trust) == (skill.name, skill.trust):
                self.rows.setCurrentRow(index)
                return True
        return False

    def _choose_from_chat(self):
        if self.generation == self.chat._memory_generation:
            self.chosen = ("skill_from_chat", None)
            self.accept()

    def _entry(self):
        item = self.rows.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else (None, "")

    def _show(self, *_):
        row, origin = self._entry()
        recipe = row.get("recipe") if row else None
        processing = catalogue().detail(recipe["algorithm"]) if recipe else None
        primary_label = {"saved_recipe": _tr("Open recipe"), "model": _tr("Open model draft"),
                         "product": _tr("Check this product in chat"), "project_reference": _tr("Review reference…")}
        self.draft.setText(next((label for key, label in primary_label.items() if row and key in row), _tr("Use in chat")))
        self.draft.setEnabled(row is not None and "left_out" not in row and "skill_off" not in row)
        self.recipe.setEnabled(bool(recipe))
        self.recipe.setText(_tr("Processing catalogue") if processing and processing["status"] != "eligible"
                            and not processing_refusal() else _tr("Prepare treatment"))
        self.references.setEnabled(bool(row and row.get("references")))
        self.export.setEnabled(bool(row and "version" in row))
        detail = ""
        if row:
            if "version" in row:
                detail = _detail(row, origin, self.project, processing)
            elif "model" in row:
                detail = _model_detail(row["model"], origin)
            elif "product" in row:
                detail = _product_detail(row["product"], self.project)
            elif "skill" in row:
                detail = _skill_detail(self.skills[row["skill"]], origin)
            elif "skill_off" in row:
                detail = _skill_detail(row["skill_off"], origin)
            elif "left_out" in row:
                line = row["left_out"]
                detail = "\n".join((_tr("{} (left out)").format(line.name), origin, "", agent_skill_names.left_out(line)))
            else:
                detail = "\n".join((row["title"], origin, "", row["description"]))
        self.details.setPlainText(detail)

    def _choose_draft(self):
        row, _origin = self._entry()
        if row is None or "left_out" in row or "skill_off" in row or self.generation != self.chat._memory_generation:
            return
        if "project_reference" in row:
            self._review_reference(row["project_reference"], pinned=True)
            return
        if "model" in row:
            self.chosen = ("model", row["model"])
            self.accept()
            return
        if "saved_recipe" in row:
            self.chosen = ("saved_recipe", row["saved_recipe"])
            self.accept()
            return
        if "skill" in row:
            self.chosen = ("draft", f"/{row['skill']} ")
            self.accept()
            return
        if "product" in row:
            product = row["product"]
            self.chosen = ("draft", _tr("Check whether {} / {} fits my area and intended use before adding it. {}").format(
                *_product_key(product), _tr(product["use"])))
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
        if not row or not row.get("recipe") or self.generation != self.chat._memory_generation:
            return
        if processing_refusal():  # said in the panel, with the way to the account, before any question here
            self.chosen = ("account", None)
            self.accept()
            return
        recipe = row["recipe"]
        try:
            if catalogue().detail(recipe["algorithm"])["status"] != "eligible":
                self.chosen = ("catalogue", recipe["algorithm"])
                self.accept()
                return
            arguments = _parameters(self, recipe)
            if arguments is not None and self.generation == self.chat._memory_generation:
                layout = available_layout_name(_tr(recipe.get("layout", "")), self.project)
                plan = prepare(recipe["algorithm"], arguments, objective=_tr(row["title"]),
                               layout_name=layout, roles=recipe["roles"])
                plan["collection"] = {"id": row["id"], "revision": library.revision(row), "roles": recipe["roles"]}
                self.chosen = ("recipe", plan)
                self.accept()
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))

    def _reference(self):
        row, _origin = self._entry()
        if not row or not row.get("references") or self.generation != self.chat._memory_generation:
            return
        item = choose_reference(self, row["references"], self.windowTitle())
        if item is not None and self.generation == self.chat._memory_generation:
            self._review_reference(item)

    def _project_references(self):
        references = reference_store.read(self.project)
        if not references:
            QMessageBox.information(self, self.windowTitle(), _tr("Pin a reference from an Agent search to see it here."))
            return
        item = choose_reference(self, references, _tr("Project references"))
        if item is None or self.generation != self.chat._memory_generation:
            return
        self._review_reference(item, pinned=True)

    def _review_reference(self, item, *, pinned=False):
        box = QMessageBox(self)
        box.setWindowTitle(_tr("Project references") if pinned else _tr("Reference"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        details = [item["title"], item["url"]]
        if pinned:
            details.append(reference_status(item))
        box.setText("\n".join(details))
        open_link = box.addButton(_tr("Open reference…"), QMessageBox.ButtonRole.ActionRole)
        search = box.addButton(_tr("Find reference in chat"), QMessageBox.ButtonRole.ActionRole)
        reviewed = box.addButton(_tr("Mark as reviewed"), QMessageBox.ButtonRole.ActionRole) if pinned else None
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
        elif chosen == search:
            metadata = " · ".join(item[key] for key in ("title", "author", "year", "version") if key in item)
            self.chosen = ("draft", _tr("Find a current public link for this reference and cite the candidates: {}").format(metadata))
            self.accept()
        elif reviewed is not None and chosen == reviewed:
            try:
                reference_store.mark_reviewed(self.project, item["url"])
                self._refresh()
            except ValueError as exc:
                QMessageBox.warning(self, self.windowTitle(), str(exc))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, _tr("Import collection"), "", _tr("JSON (*.json)"))
        if not path or self.generation != self.chat._memory_generation:
            return
        try:
            with open(path, "rb") as stream:
                row = library.read_collection(stream.read(library.MAX_BYTES + 1))
            profile = _import_scope(self, row, Path(path).name)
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
        try:
            data = library.write_collection(row)
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, _tr("Export collection"), row["id"] + ".json", _tr("JSON (*.json)"))
        if not path:
            return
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
            elif action == "model":
                try:
                    open_model(value)
                except ValueError as exc:
                    QMessageBox.warning(chat.panel, _tr("Agent library"), str(exc))
            elif action == "catalogue":
                open_catalogue(chat, query=value)
            elif action == "skill_from_chat":
                chat.save_chat_as_skill()
            elif action == "account":
                processing_closed(chat)
            else:
                _show_proposal(chat, value)
    finally:
        dialog.deleteLater()
