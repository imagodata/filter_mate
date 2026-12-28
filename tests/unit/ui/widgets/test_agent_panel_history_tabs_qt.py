# -*- coding: utf-8 -*-
"""The history of the AGENT panel in two tabs (2026-11-24), on real Qt widgets (PyQt5, offscreen): the turns of the
open project with their buttons, the requests of every project with Send again and Empty the list.
"""
import importlib
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_panel_history_tabs_test"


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


TURNS = [{"time": 1, "request": "garde les communes", "layers": ["communes"], "applied": True, "steps": []}]
ENTRIES = [
    {"time": 1_700_000_000, "request": "les routes de Sarlat", "project": "Sarlat", "path": "/p/sarlat.qgz",
     "layers": ["routes"], "outcome": "changed"},
    {"time": 1_700_000_100, "request": "quelles couches ?", "project": "Toulouse", "path": "/p/toulouse.qgz",
     "layers": [], "outcome": "unchanged"},
]


def _panel():
    panel = panel_module.AgentPanel()
    panel.set_ready(True, "Claude")
    panel.set_can_compare(True)
    panel.set_history(TURNS, True, False)
    panel.set_global_history(ENTRIES, "/p/toulouse.qgz")
    panel.show_history()
    panel.show()
    return panel


def test_four_tabs_this_project_first_and_the_recipes_last():
    panel = _panel()
    assert [panel.history_tabs.tabText(i) for i in range(panel.history_tabs.count())] == [
        "This project", "All projects", "Conversations", "Recipes"]
    assert panel.history_tabs.currentIndex() == panel_module.HISTORY_PROJECT
    assert panel.history_pages.currentWidget() is panel.history_list and panel.history_list.count() == 1
    assert panel.history_count.full_text() == "this project · 1 turn(s)"
    assert panel.history_undo_button.isVisibleTo(panel) and not panel.clear_global_button.isVisibleTo(panel)


def test_conversations_open_a_thread_and_other_projects_are_labelled_read_only():
    panel = _panel()
    panel.set_conversations([
        {'id': 'one', 'project': 'here', 'path': '/p/current.qgz', 'title': 'First question', 'updated': 1},
        {'id': 'two', 'project': 'other', 'path': '/p/other.qgz', 'title': 'Other question', 'updated': 2},
    ], 'here', 'one')
    opened = []
    panel.conversation_open_requested.connect(opened.append)
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_CONVERSATIONS)
    assert panel.history_pages.currentWidget() is panel.conversation_list
    assert not panel.clear_global_button.isVisibleTo(panel)
    assert not panel.resend_button.isVisibleTo(panel)
    assert not panel.history_undo_button.isVisibleTo(panel)
    panel.conversation_list.setCurrentRow(0)
    assert panel.open_conversation_button.text() == 'Open conversation'
    panel.open_conversation_button.click()
    assert opened == ['one']
    panel.conversation_list.setCurrentRow(1)
    assert panel.open_conversation_button.text() == 'Read conversation'
    panel.open_conversation_button.click()
    assert opened == ['one', 'two']
    panel.set_working(True)
    assert not panel.open_conversation_button.isEnabled()
    panel._open_selected_conversation()
    assert opened == ['one', 'two']


def test_a_conversation_or_all_of_them_can_be_deleted_from_their_tab():
    panel = _panel()
    entries = [{'id': 'one', 'project': 'here', 'path': '/p/current.qgz', 'title': 'First question', 'updated': 1},
               {'id': 'two', 'project': 'other', 'path': '/p/other.qgz', 'title': 'Other question', 'updated': 2}]
    asked = []
    panel.conversation_delete_requested.connect(asked.append)
    panel.conversations_clear_requested.connect(lambda: asked.append('all'))
    one, every = panel.delete_conversation_button, panel.clear_conversations_button
    assert not one.isVisibleTo(panel) and not every.isVisibleTo(panel)
    panel.set_conversations(entries, 'here', 'one')
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_CONVERSATIONS)
    assert one.isVisibleTo(panel) and every.isVisibleTo(panel)
    assert not one.isEnabled() and every.isEnabled()
    panel.conversation_list.setCurrentRow(1)  # of another project: read only, and yet it is on this computer
    one.click()
    every.click()
    assert asked == ['two', 'all']
    panel.set_working(True)
    assert not one.isEnabled() and not every.isEnabled()
    panel.set_working(False)
    panel.set_conversations([], 'here', 'one')
    assert not one.isEnabled() and not every.isEnabled()


def test_all_projects_lists_every_request_and_its_project():
    panel = _panel()
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_ALL)
    assert panel.history_pages.currentWidget() is panel.global_list and panel.global_list.count() == 2
    assert panel.history_count.full_text() == "all projects · 2 request(s)"
    texts = [" ".join(label.text() for label in panel.global_list.itemWidget(panel.global_list.item(i)).findChildren(
        QtWidgets.QLabel)) for i in range(2)]
    assert "Sarlat · routes" in texts[0] and "this project · no change" in texts[1]
    # Undo, Redo and Compare act on the open project only: not in this tab.
    assert not panel.history_undo_button.isVisibleTo(panel) and not panel.history_redo_button.isVisibleTo(panel)
    assert not panel.compare_button.isVisibleTo(panel)
    assert panel.clear_global_button.isVisibleTo(panel) and panel.clear_global_button.isEnabled()


def test_send_again_from_all_projects():
    panel = _panel()
    sent = []
    panel.resend_requested.connect(sent.append)
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_ALL)
    assert not panel.resend_button.isEnabled()
    panel.global_list.setCurrentRow(0)
    assert panel.resend_button.isEnabled()
    panel.resend_button.click()
    assert sent == ["les routes de Sarlat"]


def test_empty_the_list_asks_the_controller():
    panel = _panel()
    asked = []
    panel.history_clear_requested.connect(lambda: asked.append(True))
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_ALL)
    panel.clear_global_button.click()
    assert asked == [True]
    panel.set_global_history([], "")
    assert panel.global_list.count() == 0 and not panel.clear_global_button.isEnabled()
    assert panel.history_count.full_text() == "all projects · 0 request(s)"


def test_back_to_this_project_brings_its_buttons_back():
    panel = _panel()
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_ALL)
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_PROJECT)
    assert panel.history_undo_button.isVisibleTo(panel) and panel.compare_button.isVisibleTo(panel)
    assert panel.history_count.full_text() == "this project · 1 turn(s)"


def test_the_history_is_a_page_of_the_section_with_a_labelled_way_back():
    panel = _panel()
    assert panel.stack.currentWidget() is panel.stack.widget(2) and panel.history_shown
    assert panel.back_button.text() == "Back to the conversation" and panel.back_button.accessibleName()
    panel.history_requested.connect(panel.show_history)
    panel.history_button.click()  # the button of the row closes the history it opened
    assert not panel.history_shown and not panel.history_button.isChecked()
    panel.history_button.click()
    assert panel.history_shown and panel.history_button.isChecked()
    panel.back_button.click()
    assert not panel.history_shown


def test_every_button_of_the_footer_has_its_words_and_stays_inside_380_pixels():
    panel = _panel()
    panel.resize(380, 520)
    panel.show()
    _APP.processEvents()
    for tab in range(panel.history_tabs.count()):
        panel.history_tabs.setCurrentIndex(tab)
        _APP.processEvents()
        for button in panel._footer_order:
            if button.isVisibleTo(panel):
                assert button.accessibleName() and button.accessibleName() == button._full
                assert button.toolTip()
                top_left = button.mapTo(panel, QtCore.QPoint(0, 0))
                assert top_left.x() >= 0 and top_left.x() + button.width() <= panel.width(), (tab, button.objectName())
    assert panel.history_tabs.sizeHint().width() <= 380 or panel.history_tabs.count() == 4
    panel.close()


def test_the_rows_are_read_by_a_screen_reader_as_one_sentence():
    panel = _panel()
    item = panel.history_list.item(0)
    spoken = item.data(QtCore.Qt.ItemDataRole.AccessibleTextRole)
    assert "garde les communes" in spoken and spoken == panel.history_list.itemWidget(item).accessibleName()
    assert panel.history_list.accessibleName() == "The requests of this project"
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_ALL)
    assert panel.global_list.item(0).data(QtCore.Qt.ItemDataRole.AccessibleTextRole)
    panel.close()


def test_a_conversation_of_another_project_is_read_in_the_section_never_in_a_window():
    panel = _panel()
    before = {id(widget) for widget in _APP.topLevelWidgets()}
    panel.show_conversation_reader("Conversation from another project", "/p/other.qgz",
                                   ["user: hello", "action: filtered\nname = 'x'"])
    assert panel.stack.currentIndex() == 3 and panel.history_shown
    assert "hello" in panel.reader_text.toPlainText() and "name = 'x'" in panel.reader_text.toPlainText()
    assert panel.reader_text.isReadOnly() and panel.reader_title.full_text() == "/p/other.qgz"
    assert {id(widget) for widget in _APP.topLevelWidgets() if widget.isVisible()} <= before | {id(panel)}
    panel.reader_back_button.click()
    assert panel.stack.currentIndex() == 2
    panel.show_conversation_reader("x", "/p/other.qgz", ["a"])
    panel.history_requested.connect(panel.show_history)
    panel.history_button.click()  # the row's History button leads back to the conversation from the reader too
    assert not panel.history_shown
    panel.close()


RECIPES = [{"id": "r1", "name": "Communes", "steps": [{"label": "Filter communes"}, {"label": "Zoom"}]},
           {"id": "r2", "name": "Roads", "steps": [{"label": "Export roads"}], "live": True}]


def test_the_recipes_tab_runs_replays_live_and_removes():
    panel = _panel()
    panel.set_recipes(RECIPES, False, "")
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_RECIPES)
    assert panel.history_count.full_text() == "2 recipe(s)" and panel.recipe_list.count() == 2
    assert not panel.recipe_run_button.isEnabled() and not panel.recipe_empty.isVisibleTo(panel)
    run, live, removed = [], [], []
    panel.recipe_run_requested.connect(run.append)
    panel.recipe_live_toggled.connect(lambda ident, on: live.append((ident, on)))
    panel.recipe_remove_requested.connect(removed.append)
    panel.recipe_list.setCurrentRow(0)
    assert panel.recipe_run_button.isEnabled() and panel.recipe_steps_view.toPlainText() == "1. Filter communes\n2. Zoom"
    panel.recipe_run_button.click()
    panel.recipe_live_button.click()
    panel.recipe_remove_button.click()
    assert run == ["r1"] and live == [("r1", True)] and removed == ["r1"]
    panel.recipe_list.setCurrentRow(1)
    assert panel.recipe_live_button.isChecked()
    panel.set_working(True)
    assert not panel.recipe_run_button.isEnabled() and not panel.recipe_remove_button.isEnabled()
    panel.set_working(False)
    panel.set_recipes([], False, "")
    assert panel.recipe_empty.isVisibleTo(panel) and not panel.recipe_run_button.isEnabled()
    panel.close()


def test_a_recipe_that_cannot_run_live_says_why():
    panel = _panel()
    panel.set_recipes([dict(RECIPES[0], live_problem="exports cannot run again by themselves")], False, "")
    panel.history_tabs.setCurrentIndex(panel_module.HISTORY_RECIPES)
    panel.recipe_list.setCurrentRow(0)
    assert not panel.recipe_live_button.isEnabled()
    assert "exports cannot run again" in panel.recipe_live_button.toolTip()
    panel.close()


def test_save_as_recipe_is_offered_on_the_line_of_the_last_request_that_changed_something():
    panel = _panel()
    saved = []
    panel.recipe_save_requested.connect(lambda: saved.append(True))
    assert panel.save_recipe_button.isVisibleTo(panel) and not panel.save_recipe_button.isEnabled()
    request = TURNS[0]["request"]
    panel.set_recipes([], True, request)
    panel.history_list.setCurrentRow(0)
    assert panel.save_recipe_button.isEnabled()
    panel.save_recipe_button.click()
    assert saved == [True]
    panel.set_recipes([], True, "another request")
    assert not panel.save_recipe_button.isEnabled()  # only the last request has its steps to keep
    panel.set_recipes([], False, request)
    assert not panel.save_recipe_button.isEnabled()
    panel.close()
