# -*- coding: utf-8 -*-
"""« Ask the agent about … » (26/12/2026): in the menu of a custom panel, on a right click on one of its widgets and
in the menu of its tile, AGENT opens with what was clicked named in the request, which is written and not sent."""
import importlib
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtCore, QtGui, QtWidgets, host, layout_editor, real_qt,
)
from .test_panels_board_qt import boarded, registered  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit


def _menu_of_panel(dock, key="module_m1"):
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    holder = types.SimpleNamespace(_dock=dock, groups=lambda: [], _present=lambda: (), _home={},
                                   can_detach=lambda _key: False, detach=None, detach_all=None, group=None,
                                   attach=None, attach_all=None,
                                   _panel_command_possible=section_panels.SectionPanels._panel_command_possible,
                                   _add_direct=lambda *_args: None)
    return section_panels.SectionPanels.build_menu(holder, key, dock)


def _names(menu):
    return [action.objectName() for action in menu.actions()]


def _with_agent(dock):
    dock._agent_chat = types.SimpleNamespace(ask_about=Mock())
    return dock._agent_chat.ask_about


def _right_click(editor, widget, by_key=False):
    reason = QtGui.QContextMenuEvent.Reason.Keyboard if by_key else QtGui.QContextMenuEvent.Reason.Mouse
    point = QtCore.QPoint(2, 2)
    return editor.eventFilter(widget, QtGui.QContextMenuEvent(reason, point, widget.mapToGlobal(point)))


@pytest.fixture
def popped(monkeypatch):
    """The menus Qt was asked to show, never shown."""
    menus = []
    monkeypatch.setattr(QtWidgets.QMenu, "popup", lambda self, *_args: menus.append(self))
    return menus


def test_the_menu_of_a_panel_asks_the_agent_about_it_under_its_layout(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    menu = _menu_of_panel(dock)
    names = _names(menu)
    assert names.index("action_section_ask_agent") == names.index("action_section_edit_layout") + 1
    entry = menu.actions()[names.index("action_section_ask_agent")]
    assert entry.text() == "Ask the agent about “Zones”…" and entry.isEnabled()
    entry.trigger()
    asked.assert_called_once_with("Panel “Zones” (m1): ")  # its title for the user, its id for the agent
    assert not editor.editing and state.writes == 0  # nothing changed: a request written, not sent


def test_a_dock_without_agent_offers_nobody_to_ask(layout_editor, popped):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert not ctrl.asks_agent() and ctrl.ask_label("m1") == "" and not ctrl.ask_agent("m1")
    assert "action_section_ask_agent" not in _names(_menu_of_panel(dock))
    assert _right_click(editor, editor.rows["m1.w1"].holder) is False and not popped  # the click stays Qt's


def test_a_panel_of_filtermate_has_no_such_entry(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_agent(dock)
    assert "action_section_ask_agent" not in _names(_menu_of_panel(dock, "filtering"))


def test_nobody_is_asked_while_a_layout_is_edited(layout_editor, popped):
    """The agent changes no panel during a session (adapters/agent/modules_tools.py): the entry would lead to a
    refusal."""
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    assert ctrl.asks_agent()
    assert editor.begin_panel("filtering")
    assert not ctrl.asks_agent() and ctrl.ask_label("m1") == "" and not ctrl.ask_agent("m1.w1")
    assert "action_section_ask_agent" not in _names(_menu_of_panel(dock))
    asked.assert_not_called()
    editor.finish()
    assert ctrl.asks_agent() and "action_section_ask_agent" in _names(_menu_of_panel(dock))


@pytest.mark.parametrize("by_key", [False, True])
def test_a_right_click_on_a_widget_out_of_a_session_asks_the_agent_about_it(layout_editor, popped, by_key):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    row = editor.rows["m1.w2"]
    assert _right_click(editor, row.holder, by_key) is True
    menu, = popped
    entry, = menu.actions()
    assert entry.objectName() == "action_module_widget_ask_agent" and entry.text() == "Ask the agent about “range”…"
    entry.trigger()
    asked.assert_called_once_with("Widget “range” (m1.w2): ")
    assert not editor.editing and state.writes == 0


def test_a_right_click_on_a_row_of_filtermate_stays_as_it_was(layout_editor, popped):
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_agent(dock)
    row = next(row for row in editor.rows.values() if not row.owner.startswith("module_"))
    assert _right_click(editor, row.handles[0]) is False and not popped


def test_a_widget_gone_since_its_menu_opened_asks_nothing(layout_editor, popped):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    assert _right_click(editor, editor.rows["m1.w2"].holder) is True
    entry, = popped[0].actions()
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    entry.trigger()
    asked.assert_not_called()


def test_a_request_that_cannot_be_written_never_raises_into_the_menu(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_agent(dock).side_effect = RuntimeError("the panel of the agent is gone")
    assert ctrl.ask_agent("m1") is False


def test_a_translation_that_lost_the_id_still_names_it(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    controller_module = importlib.import_module(PKG + ".ui.controllers.modules_controller")
    monkeypatch.setattr(controller_module, "_tr", lambda text: "Panneau {title} : " if text.startswith("Panel") else text)
    assert ctrl.ask_agent("m1")
    asked.assert_called_once_with("“Zones” (m1): ")


def test_the_menu_of_a_tile_asks_the_agent_about_its_widget(boarded):
    board, modules = boarded.board, boarded.modules
    assert "action_panels_window_ask_agent" not in _names(board.menu("module_m3", board._lent["m3.w1"]))
    modules.ask_label = lambda row_id: f"Ask the agent about “{row_id}”…"
    modules.ask_agent = Mock()
    menu = board.menu("module_m3", board._lent["m3.w1"])
    entry = next(action for action in menu.actions() if action.objectName() == "action_panels_window_ask_agent")
    assert entry.text() == "Ask the agent about “m3.w1”…"
    entry.trigger()
    modules.ask_agent.assert_called_once_with("m3.w1")
    # A tile a layout session moved to another panel: named by its own id, not by the panel that shows it
    lent = board._lent["m3.w1"]
    lent.member = "module_m1"
    entry = next(action for action in board._row_actions(QtWidgets.QMenu(board), lent)
                 if action is not None and action.objectName() == "action_panels_window_ask_agent")
    entry.trigger()
    assert modules.ask_agent.call_args.args == ("m3.w1",)
    head = board.menu("module_m3")  # the "⋯" of the head of the panel: no widget to name
    assert "action_panels_window_ask_agent" not in _names(head)


def test_a_title_with_an_ampersand_is_not_read_as_a_shortcut(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    ctrl.rename("m1", "Bois & forêts")
    assert ctrl.ask_label("m1") == "Ask the agent about “Bois && forêts”…"  # what a menu shows as one « & »
    assert ctrl.ask_agent("m1")
    asked.assert_called_once_with("Panel “Bois & forêts” (m1): ")


def test_a_request_that_could_not_be_written_says_so(layout_editor):
    """No account yet: AGENT is shown and its field cannot be typed in (AgentChatController.ask_about)."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_agent(dock).return_value = False
    assert ctrl.ask_agent("m1") is False


def test_a_translation_whose_marks_are_broken_still_names_it(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    controller_module = importlib.import_module(PKG + ".ui.controllers.modules_controller")
    monkeypatch.setattr(controller_module, "_tr", lambda text: text.replace("{title}", "{titre}").replace("{}", "{0} {1}"))
    assert ctrl.ask_label("m1") == "Ask the agent about “Zones”…"
    assert ctrl.ask_agent("m1.w2")
    asked.assert_called_once_with("“range” (m1.w2): ")


def test_a_right_click_on_a_widget_of_a_shared_card_asks_about_that_widget(layout_editor, popped):
    """Widgets that share a card (« In figures », « Choose » of the ready duos) lend it their controls, and the card of
    each is hidden: the shared card asks for the menu of the widget under the pointer (first review)."""
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = _with_agent(dock)
    shared = importlib.import_module(PKG + ".ui.widgets.shared_card")
    tab = ctrl.tab("m1")
    members = [shared.Member(row_id, row_id, QtWidgets.QLabel(row_id), QtWidgets.QLabel(""), False)
               for row_id in ("m1.w1", "m1.w2")]
    card = shared.SharedCard("Choose", members, tab)
    card.menu_asked = tab.cards._ask_menu
    card.resize(240, 160)
    card.show()
    QtWidgets.QApplication.processEvents()
    control = members[1].control
    point = control.mapTo(card, QtCore.QPoint(3, 3))
    assert card.row_at(point) == "m1.w2" and card.row_at(QtCore.QPoint(-5, -5)) == ""
    event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, point, card.mapToGlobal(point))
    card.contextMenuEvent(event)
    assert event.isAccepted() and len(popped) == 1
    entry, = popped[0].actions()
    assert entry.text() == "Ask the agent about “range”…"
    entry.trigger()
    asked.assert_called_once_with("Widget “range” (m1.w2): ")
    # During a session the widgets are edited, not asked about: no menu from the card
    assert editor.begin_panel("module_m1")
    card.contextMenuEvent(QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, point, card.mapToGlobal(point)))
    assert len(popped) == 1
    editor.finish()
    card.hide()
    card.deleteLater()
