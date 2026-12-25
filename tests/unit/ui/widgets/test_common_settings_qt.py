# -*- coding: utf-8 -*-
"""CONFIGURATION says its first settings in the words of the user (audit of 23/12/2026, A8): the group « Common
settings » over the tree (common_settings.py), and the names of the first levels of the tree (json_view/labels.py)."""
import importlib
import json
import os
import pathlib
import sys
import types

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui, QtTest = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui", "QtTest"))

pytestmark = pytest.mark.unit
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_common_settings_qt_test"
_QT = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
       "qgis.PyQt.QtWidgets": QtWidgets}


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    saved = {name: sys.modules.get(name) for name in _QT}
    sys.modules.update(_QT)
    try:
        for suffix in ("", ".core", ".core.agent", ".core.domain", ".infrastructure", ".ui", ".ui.widgets", ".ui.styles",
                       ".ui.layout", ".ui.controllers", ".adapters", ".adapters.agent"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        return (app,) + tuple(importlib.import_module(f"{_PKG}.{name}") for name in (
            "ui.widgets.common_settings", "ui.widgets.json_view.labels", "ui.widgets.json_view.model",
            "ui.widgets.json_view.searchable_view", "core.agent.setup_wizard", "core.domain.layout_presets"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, common, labels, model, searchable, wizard, presets = _load()
DEFAULT = json.loads((_ROOT / "config" / "config.default.json").read_text(encoding="utf-8"))


@pytest.fixture
def card(monkeypatch, tmp_path):
    for name, module in _QT.items():
        monkeypatch.setitem(sys.modules, name, module)
    kept = {}
    monkeypatch.setattr(common, "QSettings", lambda: types.SimpleNamespace(
        value=lambda key, default=None: kept.get(key, default), setValue=kept.__setitem__))
    values = {wizard.LANGUAGE: "auto", wizard.THEME: "auto", wizard.FILTERING_ON: True, wizard.EXPORTING_ON: True,
              wizard.AGENT_ON: False}
    applied, asked, state = [], [], {"layout": (presets.CLASSIC, True), "refuse": False}

    def apply_values(changes):
        if state["refuse"]:
            raise RuntimeError("no")
        applied.append(dict(changes))
        values.update(changes)

    settings = types.ModuleType(_PKG + ".adapters.agent.plugin_settings")
    settings.current_values = lambda paths: {path: values[path] for path in paths if path in values}
    monkeypatch.setitem(sys.modules, settings.__name__, settings)
    monkeypatch.setattr(sys.modules[_PKG + ".adapters.agent"], "plugin_settings", settings, raising=False)
    monkeypatch.setattr(common.CommonSettings, "_layout_now", lambda self: state["layout"])
    refused = []
    monkeypatch.setattr(common.CommonSettings, "_refused", lambda self, text: refused.append(text))
    dock = types.SimpleNamespace(_fm_sections=types.SimpleNamespace(view=types.SimpleNamespace(ask_layout=asked.append)),
                                 _config_model_manager=types.SimpleNamespace(apply_settings=apply_values))
    window = QtWidgets.QWidget()
    window.resize(327, 500)
    layout = QtWidgets.QVBoxLayout(window)
    layout.addWidget(QtWidgets.QTreeView(window))
    made = common.install(dock, layout)
    window.show()
    _APP.processEvents()
    assert layout.indexOf(made) == 0 and dock.config_common is made
    yield types.SimpleNamespace(card=made, values=values, applied=applied, asked=asked, state=state, refused=refused,
                                window=window)
    window.close()
    window.deleteLater()


def choose(field, value):
    field.setCurrentIndex(field.findData(value))
    field.activated.emit(field.currentIndex())
    _APP.processEvents()


def test_the_group_shows_what_the_configuration_holds(card):
    fields, boxes = card.card.fields, card.card.boxes
    assert card.card.title() == "Common settings" and [fields[key].currentText() for key in common.LINES] == [
        "As QGIS", "As QGIS", "Classic"]
    assert [boxes[key].isChecked() for key in ("filtering", "exporting", "agent")] == [True, True, False]
    card.values.update({wizard.LANGUAGE: "de", wizard.THEME: "dark", wizard.AGENT_ON: True})  # the tree, the agent
    card.state["layout"] = (presets.HYBRID, True)
    card.card.schedule()
    _APP.processEvents()
    assert [fields[key].currentData() for key in common.LINES] == ["de", "dark", presets.HYBRID]
    assert boxes["agent"].isChecked() and card.applied == [] and card.asked == []  # read, never applied


def test_the_languages_are_those_of_the_configuration():
    choices = DEFAULT["APP"]["DOCKWIDGET"]["LANGUAGE"]["choices"]
    assert sorted(entry[0] for entry in common.CommonSettings._languages()) == sorted(choices)
    themes = DEFAULT["APP"]["DOCKWIDGET"]["COLORS"]["ACTIVE_THEME"]["choices"]
    assert sorted(themes) == sorted(wizard.THEMES)


def test_a_choice_is_applied_as_an_edit_of_the_tree(card):
    choose(card.card.fields["language"], "it")
    choose(card.card.fields["theme"], "dark")
    choose(card.card.fields["theme"], "dark")  # the same again: nothing to do
    card.card.boxes["exporting"].click()
    _APP.processEvents()
    assert card.applied == [{wizard.LANGUAGE: "it"}, {wizard.THEME: "dark"}, {wizard.EXPORTING_ON: False}]
    choose(card.card.fields["layout"], presets.PANELS)
    assert card.asked == [presets.PANELS] and len(card.applied) == 3  # as « Layout ▸ », that moves the sections too
    assert card.card.fields["layout"].currentData() == presets.CLASSIC  # until it is in place


def test_a_change_refused_is_said_and_the_field_goes_back(card):
    card.state["refuse"] = True
    choose(card.card.fields["theme"], "light")
    assert card.refused and card.card.fields["theme"].currentData() == "auto"


def test_a_layout_of_their_own_is_said_and_separate_panels_only_where_sections_can_leave(card):
    field = card.card.fields["layout"]
    card.state["layout"] = (presets.CUSTOM, False)
    card.card.sync()
    assert field.currentText() == "Custom" and field.findData(presets.PANELS) < 0
    choose(field, presets.CUSTOM)
    assert card.asked == []  # nothing to put in place
    card.state["layout"] = (presets.CLASSIC, True)
    card.card.sync()
    assert field.findData(presets.CUSTOM) < 0 and field.findData(presets.PANELS) >= 0


def test_the_wheel_over_a_list_scrolls_the_page_and_changes_nothing(card):
    field = card.card.fields["theme"]
    wheel = QtGui.QWheelEvent(QtCore.QPointF(5, 5), QtCore.QPointF(5, 5), QtCore.QPoint(), QtCore.QPoint(0, -120),
                              Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,
                              False)
    _APP.sendEvent(field, wheel)
    assert field.currentData() == "auto" and card.applied == []


# --- the names of the tree -------------------------------------------------------------------------------------------

@pytest.fixture
def tree(monkeypatch):
    for name, module in {**_QT, "qgis.core": None}.items():  # outside QGIS: no icon in the field, no palette read
        monkeypatch.setitem(sys.modules, name, module)
    view = searchable.SearchableJsonView(model.JsonModel(data=json.loads(json.dumps(DEFAULT)), editable_values=True))
    yield view
    view.deleteLater()


def index_of(tree, *names):
    parent, found = QtCore.QModelIndex(), None
    for name in names:
        rows = [tree.model.index(row, 0, parent) for row in range(tree.model.rowCount(parent))]
        found = next(row for row in rows if row.data() == name)
        parent = found
    return found


def test_the_first_levels_have_words_and_the_keys_stay(tree, monkeypatch):
    monkeypatch.setattr(labels, "_tr", lambda text: "‹" + text + "›")
    said = [labels.shown(index_of(tree, *path)) for path in (
        ("Settings",), ("Settings", "Interface"), ("Settings", "Performance"),
        ("Settings", "Interface", "FEEDBACK_LEVEL"), ("Settings", "Interface", "EXPLORING tools"))]
    assert said == ["‹Settings›", "‹Interface›", "‹Features and performance›", "‹Messages shown›",
                    "‹Buttons of EXPLORING›"]
    assert index_of(tree, "Settings", "Interface", "FEEDBACK_LEVEL").data() == "FEEDBACK_LEVEL"  # what the handlers read
    assert labels.key_of(index_of(tree, "Settings")) == "APP"
    assert labels.where("Settings > Interface > LANGUAGE") == "‹Settings› > ‹Interface› > ‹Language›"


def test_every_name_is_the_one_of_a_row_there_is():
    names = set()

    def walk(node, depth):
        for key, child in node.items():
            if key.startswith("_") or not isinstance(child, dict) or child.get("_hidden"):
                continue
            names.add(child.get("_display_name") or key)
            if "value" not in child and depth < labels.LEVELS:
                walk(child, depth + 1)

    walk(DEFAULT, 1)
    assert not set(labels.words()) - names


def test_the_search_finds_the_word_and_the_key(tree, monkeypatch):
    monkeypatch.setattr(labels, "_tr", lambda text: {"Messages shown": "Messages affichés"}.get(text, text))
    row = index_of(tree, "Settings", "Interface", "FEEDBACK_LEVEL")
    assert row in tree._find_matches("affichés") and row in tree._find_matches("feedback_level")
    assert index_of(tree, "Settings", "Performance") in tree._find_matches("OPTIONS")
    assert tree._match_label.isHidden()
    tree.set_search_text("affichés")
    assert not tree._match_label.isHidden()
    tree.set_search_text("")
    assert tree._match_label.isHidden()


def test_a_screen_reader_says_what_the_tree_shows(tree, monkeypatch):
    """25/12/2026: the row drawn « Langue » was read « LANGUAGE »."""
    said = {"LANGUAGE": "Langue", "Settings": "Réglages"}
    monkeypatch.setattr(labels, "words", lambda: said)
    tree.model.init(json.loads(json.dumps(DEFAULT)), editable_values=True)
    role, found = Qt.ItemDataRole.AccessibleTextRole, []

    def read(parent, depth):
        for row in range(tree.model.rowCount(parent)):
            index = tree.model.index(row, 0, parent)
            key, spoken = index.data(), index.data(role)
            assert (spoken or key) == labels.shown(index)
            if spoken:
                found.append((key, spoken))
            read(index, depth + 1)

    read(QtCore.QModelIndex(), 1)
    assert set(found) == set(said.items())
    written = tree.model.serialize()  # the keys, as without another word
    # Another language: the words of the one before go, and nothing hears of a setting changed
    changed = []
    tree.model.itemChanged.connect(changed.append)
    monkeypatch.setattr(labels, "words", lambda: {"LANGUAGE": "Sprache"})
    QtCore.QCoreApplication.sendEvent(tree, QtCore.QEvent(QtCore.QEvent.Type.LanguageChange))
    found.clear()
    read(QtCore.QModelIndex(), 1)
    assert set(found) == {("LANGUAGE", "Sprache")} and changed == [] and not tree.model.signalsBlocked()
    monkeypatch.setattr(labels, "words", dict)
    tree.model.init(json.loads(json.dumps(DEFAULT)), editable_values=True)
    assert written == tree.model.serialize() and "DOCKWIDGET" in written["APP"]
