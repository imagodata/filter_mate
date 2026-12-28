# -*- coding: utf-8 -*-
"""The menu "⋯" of the AGENT panel (5.1.4), on real Qt5/Qt6 widgets (offscreen): the work area among its entries,
the sources ticked, the models of FilterMate Cloud with the current one checked, the reasoning effort under Model, the
menu open during a turn.

Loaded under a private package with ``qgis.PyQt`` pointing at the installed binding for the import only (the root
conftest mocks Qt for the other tests), and ``qgis.core`` mocked. Skipped without Qt (run in a qgis/qgis image).
"""
import importlib
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

try:
    from PyQt6 import QtCore, QtGui, QtTest, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    from PyQt5 import QtCore, QtGui, QtTest

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_panel_quick_options_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock(), "qgis.PyQt.QtXml": MagicMock()}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return app, importlib.import_module(f"{_PKG}.ui.widgets.agent_panel")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, panel_module = _load()


@pytest.fixture(autouse=True)
def real_qt_icons(monkeypatch):
    qt_svg = importlib.import_module(QtWidgets.__package__ + ".QtSvg")
    for name, module in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets), ("QtSvg", qt_svg)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, module)
    yield
    for widget in _APP.topLevelWidgets():
        if isinstance(widget, QtWidgets.QMenu):
            widget.hide()


SOURCES = [("datagouv", "data.gouv.fr"), ("ign_wfs", "IGN (WFS)")]
MODELS = [("claude-haiku-5-5", True), ("claude-sonnet-5-5", False)]


def _filled():
    panel = panel_module.AgentPanel()
    panel.fill_options(SOURCES, MODELS)
    return panel


def _texts(menu):
    return [action.text() for action in menu.actions() if not action.isSeparator() and action.isVisible()]


def test_the_menu_has_the_work_area_after_the_model_and_two_levels():
    panel = _filled()
    root = panel.more_button.menu()
    texts = _texts(root)
    assert len(texts) == 7 and texts[2].startswith("Area: ")  # the work area chip of the row, a submenu since 5.1.5
    assert texts[:2] + texts[3:] == ["Sources", "Model", "Save project and layers…", "Settings…", "Cloud account…",
                                     "Help"]
    assert panel.area_menu.menuAction() is root.actions()[2] and not hasattr(panel, "area_chip")
    assert _texts(panel.help_menu) == ["How FilterMate works", "Set up FilterMate…", "Give feedback…"]
    # what went to the row, the History and the settings is not repeated in the menu
    everything = _texts(root) + _texts(panel.help_menu) + _texts(panel.sources_menu) + _texts(panel.models_menu)
    for gone in ("New conversation", "History…", "Recipes", "Default export folder…", "Advanced Designer workspace",
                 "Brainstorm a solution…", "MCP server of the plugin", "Microphone settings…", "Agent settings"):
        assert gone not in everything
    assert not hasattr(panel, "mcp_action") and not hasattr(panel, "designer_action")


def test_the_work_area_is_read_when_the_menu_opens_not_when_the_panel_is_built(monkeypatch):
    from importlib import import_module
    work_area = import_module(f"{_PKG}.adapters.public_api.work_area")
    calls = []

    def resolve(**_kwargs):
        calls.append(1)
        raise TypeError("a project that is not one")  # a mocked QgsProject: the menu must not crash on it

    monkeypatch.setattr(work_area, "resolve", resolve)
    panel = _filled()
    assert calls == []
    panel.more_button.menu().aboutToShow.emit()
    assert calls and panel.area_menu.title() == "Area: None (automatic)"


def test_the_network_mark_has_a_menu_of_its_own_that_is_not_the_menu_of_the_agent():
    panel = panel_module.AgentPanel()
    assert panel.activity_menu is not panel.more_button.menu()
    assert panel.activity_icon.menu() is None  # the mark opens it by hand (``open_activity_menu``): a click may look first


def test_the_menu_lists_the_sources_ticked():
    panel = _filled()
    ticks = {action.text(): action.isChecked() for action in panel.sources_menu.actions() if action.isCheckable()}
    assert ticks == {"data.gouv.fr": True, "IGN (WFS)": True}
    assert "Choose sources…" in _texts(panel.sources_menu)


def test_without_a_source_the_menu_says_so_and_still_offers_the_choice():
    panel = panel_module.AgentPanel()
    panel.fill_options([], MODELS)
    assert _texts(panel.sources_menu) == ["No source enabled", "Choose sources…"]
    assert not panel.sources_menu.actions()[0].isEnabled()


def test_choose_sources_opens_that_tab_of_the_settings():
    panel = _filled()
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    next(action for action in panel.sources_menu.actions() if action.text() == "Choose sources…").trigger()
    assert tabs == ["sources"]


def test_a_tick_emits_the_source_and_its_untick():
    panel = _filled()
    seen = []
    panel.source_toggled.connect(lambda source_id, on: seen.append((source_id, on)))
    next(action for action in panel.sources_menu.actions() if action.text() == "IGN (WFS)").trigger()
    assert seen == [("ign_wfs", False)]  # it was ticked: the click unticks it


def test_the_current_model_is_checked_and_another_is_chosen():
    panel = _filled()
    chosen = []
    panel.model_chosen.connect(chosen.append)
    entries = [action for action in panel.models_menu.actions() if action.isCheckable()]
    assert [(action.text(), action.isChecked()) for action in entries] == MODELS
    entries[0].trigger()
    assert chosen == [] and entries[0].isChecked()  # the one in use: nothing to change
    entries[1].trigger()
    assert chosen == ["claude-sonnet-5-5"]  # the model itself, not its rank in a list that may change


def test_the_model_menu_names_no_provider_and_has_nothing_to_forget():
    panel = _filled()
    assert _texts(panel.models_menu) == ["claude-haiku-5-5", "claude-sonnet-5-5", "Settings…"]
    assert all(action.menu() is None for action in panel.models_menu.actions())


def test_a_model_name_with_an_ampersand_is_no_mnemonic():
    panel = panel_module.AgentPanel()
    chosen = []
    panel.model_chosen.connect(chosen.append)
    panel.fill_options(SOURCES, [("a&b", False)])
    entry = panel.models_menu.actions()[0]
    assert entry.text() == "a&&b"
    entry.trigger()
    assert chosen == ["a&b"]


def test_a_model_only_another_plan_gives_is_greyed_with_the_name_of_that_plan():
    """Proposed as the others, it was refused by the service once a request was written for it (audit of 26/12/2026)."""
    panel = panel_module.AgentPanel()
    chosen = []
    panel.model_chosen.connect(chosen.append)
    panel.fill_options(SOURCES, [("claude-haiku-5-5", True)], elsewhere=[("claude-sonnet-5-6", "R&D")])
    entries = panel.models_menu.actions()[:2]
    assert [(entry.text(), entry.isEnabled(), entry.isChecked()) for entry in entries] == [
        ("claude-haiku-5-5", True, True), ("claude-sonnet-5-6 · R&&D plan", False, False)]
    entries[1].trigger()
    assert chosen == []


def test_the_model_menu_offers_the_reasoning_effort_only_when_the_model_has_it():
    panel = _filled()
    assert "Reasoning effort" not in _texts(panel.models_menu)
    panel.set_effort_options(("low", "high"), "high")
    panel.fill_options(SOURCES, MODELS)
    effort = next(action.menu() for action in panel.models_menu.actions() if action.text() == "Reasoning effort")
    assert [(action.text(), action.isChecked()) for action in effort.actions()] == [
        ("Automatic", False), ("Low", False), ("High", True)]
    picked = []
    panel.effort_changed.connect(picked.append)
    effort.actions()[1].trigger()
    assert picked == ["low"]
    assert _texts(panel.models_menu)[-1] == "Settings…"


def test_the_last_entry_of_the_model_menu_opens_the_model_tab():
    panel = _filled()
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    panel.models_menu.actions()[-1].trigger()
    assert tabs == ["provider"]  # the name the tab has always had for the links that open it


def test_options_are_asked_when_the_menu_opens():
    panel = panel_module.AgentPanel()
    asked = []
    panel.options_requested.connect(lambda: asked.append(True))
    panel.more_button.menu().aboutToShow.emit()
    assert asked == [True]


def test_the_menu_button_is_a_real_button_that_stays_usable_during_a_turn():
    panel = _filled()
    assert panel.more_button.text() == "⋯" and panel.more_button.accessibleName() == "More actions"
    panel.set_working(True)
    assert panel.more_button.isEnabled() and panel.settings_action.isEnabled()
    panel.set_working(False)


def test_the_unstable_processing_model_designer_is_not_offered_in_the_menu():
    panel = _filled()
    assert "Processing model designer…" not in _texts(panel.more_button.menu())


def _open_sources(panel):
    root = panel.more_button.menu()
    root.popup(QtCore.QPoint(20, 20))
    root.setActiveAction(panel.sources_menu.menuAction())
    panel.sources_menu.popup(root.mapToGlobal(root.actionGeometry(panel.sources_menu.menuAction()).topRight()))
    _APP.processEvents()
    return root, panel.sources_menu


def _click(menu, action):
    QtTest.QTest.mouseClick(menu, QtCore.Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    _APP.processEvents()


def test_several_sources_can_be_unchecked_and_checked_without_closing_the_menu_chain():
    panel = _filled()
    seen = []
    panel.source_toggled.connect(lambda source_id, on: seen.append((source_id, on)))
    root, group = _open_sources(panel)
    first, second = [action for action in group.actions() if action.isCheckable()]
    _click(group, second)
    _click(group, first)
    _click(group, second)
    assert seen == [("ign_wfs", False), ("datagouv", False), ("ign_wfs", True)]
    assert not first.isChecked() and second.isChecked()
    assert all(menu.isVisible() for menu in (root, group))


@pytest.mark.parametrize("key", [QtCore.Qt.Key.Key_Space, QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter])
def test_source_toggles_stay_open_with_the_keyboard(key):
    panel = _filled()
    seen = []
    panel.source_toggled.connect(lambda source_id, on: seen.append((source_id, on)))
    root, group = _open_sources(panel)
    group.setActiveAction(group.actions()[1])
    QtTest.QTest.keyClick(group, key)
    group.setActiveAction(group.actions()[0])
    QtTest.QTest.keyClick(group, key)
    assert seen == [("ign_wfs", False), ("datagouv", False)]
    assert root.isVisible() and group.isVisible()


def test_escape_closes_the_source_submenu():
    panel = _filled()
    _root, group = _open_sources(panel)
    QtTest.QTest.keyClick(group, QtCore.Qt.Key.Key_Escape)
    assert not group.isVisible()


def test_clicking_outside_closes_the_menu_chain():
    panel = _filled()
    root, group = _open_sources(panel)
    outside = group.mapFromGlobal(QtCore.QPoint(-100, -100))
    QtTest.QTest.mouseClick(group, QtCore.Qt.MouseButton.LeftButton, pos=outside)
    assert not group.isVisible() and not root.isVisible()


def test_opening_settings_closes_the_menu():
    panel = _filled()
    settings = []
    panel.settings_requested.connect(lambda: settings.append(True))
    root = panel.more_button.menu()
    root.popup(QtCore.QPoint(20, 20))
    _click(root, panel.settings_action)
    assert not root.isVisible() and settings == [True]


def test_the_recipes_refresh_keeps_the_selection_and_does_not_emit_another_toggle():
    panel = _filled()
    recipe = {"id": "r1", "name": "Roads & buildings", "steps": [{"label": "Filter"}], "live": False}
    panel.set_recipes([recipe], True, "")
    panel.select_recipe("r1")
    seen = []

    def refresh(ident, on):
        seen.append((ident, on))
        panel.set_recipes([dict(recipe, live=on)], True, "")

    panel.recipe_live_toggled.connect(refresh)
    panel.recipe_live_button.click()
    assert panel.selected_recipe_id() == "r1" and panel.recipe_live_button.isChecked()
    panel.recipe_live_button.click()
    assert not panel.recipe_live_button.isChecked()
    assert seen == [("r1", True), ("r1", False)]


def test_automatic_heads_the_models_only_when_it_can_be_chosen():
    panel = _filled()
    panel.fill_options(SOURCES, MODELS)
    assert "Automatic" not in [action.text() for action in panel.models_menu.actions()]
    chosen = []
    panel.model_chosen.connect(chosen.append)
    panel.fill_options(SOURCES, MODELS, automatic=False)
    first = panel.models_menu.actions()[0]
    assert (first.text(), first.isChecked()) == ("Automatic", False)
    first.trigger()
    assert chosen == ["auto"]
    panel.fill_options(SOURCES, [(name, False) for name, _current in MODELS], automatic=True)
    first = panel.models_menu.actions()[0]
    assert first.isChecked()  # as the menu opens
    first.trigger()  # chosen again: it stays the one in use
    assert first.isChecked() and chosen == ["auto"]


POWER = "More power for the next request"


def _entry(menu, text):
    return next(action for action in menu.actions() if action.text() == text)


def test_more_power_is_under_automatic_only_when_it_is_offered():
    panel = panel_module.AgentPanel()
    panel.set_effort_options(("low", "medium", "high"), "")
    panel.fill_options(SOURCES, MODELS, automatic=True)
    before = _texts(panel.models_menu)
    assert POWER not in before and not panel.models_menu.toolTipsVisible()
    panel.fill_options(SOURCES, MODELS, automatic=True, more_power=False)
    assert _texts(panel.models_menu) == ["Automatic", POWER] + before[1:]
    action = _entry(panel.models_menu, POWER)
    assert action.isCheckable() and not action.isChecked()
    assert panel.models_menu.toolTipsVisible() and "next request only" in action.toolTip()
    picked = []
    panel.more_power_picked.connect(picked.append)
    action.trigger()
    assert picked == [True]
    panel.fill_options(SOURCES, MODELS, automatic=True, more_power=True)  # the menu opened again
    assert picked == [True]  # filling the menu picks nothing
    action = _entry(panel.models_menu, POWER)
    assert action.isChecked()
    action.trigger()
    assert picked == [True, False]


@pytest.mark.parametrize("picks_model", [False, True])
def test_each_level_says_which_model_answers_where_it_is_offered(picks_model):
    panel = panel_module.AgentPanel()
    panel.set_effort_options(("low", "medium", "high", "xhigh"), "", **({"picks_model": True} if picks_model else {}))
    panel.fill_options(SOURCES, MODELS, automatic=True, **({"more_power": False} if picks_model else {}))
    submenu = _entry(panel.models_menu, "Reasoning effort").menu()
    for menu in (submenu, panel.effort_button.menu()):
        assert menu.toolTipsVisible() is picks_model
        said = [action.toolTip() for action in menu.actions()]
        if not picks_model:  # the text of the action, which Qt gives and no menu shows
            assert said == [action.text() for action in menu.actions()]
            continue
        chosen, smaller, larger = said[0], said[1], said[3]
        assert said == [chosen, smaller, chosen, larger, larger] and len({chosen, smaller, larger}) == 3
        assert "each request" in chosen and "smaller" in smaller and "larger" in larger
        assert not any("claude" in words or "haiku" in words or "sonnet" in words for words in said)


def test_the_name_of_the_model_says_why_it_answered_in_its_tooltip():
    panel = panel_module.AgentPanel()
    panel.set_destination("FilterMate Cloud · Automatic · sonnet-5-6")
    plain = panel.destination.toolTip()
    panel.set_destination("FilterMate Cloud · Automatic · sonnet-5-6", "You asked for more power for this request.")
    assert panel.destination.full_text() == "Sent to: FilterMate Cloud · Automatic · sonnet-5-6"
    assert "You asked for more power" in panel.destination.toolTip() and "sonnet-5-6" in panel.destination.toolTip()
    panel.set_destination("FilterMate Cloud · Automatic · sonnet-5-6")
    assert panel.destination.toolTip() == plain
    panel.set_destination("", "a reason without a model")
    assert panel.destination.toolTip() == ""
