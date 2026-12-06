"""The session of the layout editor: entering it, leaving it, discarding it (audit of 2026-12-06)."""
import importlib
import types
from unittest.mock import Mock, call

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtCore, QtGui, QtWidgets, host, kinds, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
QTest = importlib.import_module(BINDING + ".QtTest").QTest


def said_warnings(monkeypatch):
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    return said


def move_first_row_down(editor, host="filtering"):
    names = list(editor.positions()[host])
    assert editor.move_row(names[0], host, 1)
    return names


def test_discard_without_a_change_neither_asks_nor_writes(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = []
    editor._confirm_discard = lambda: asked.append(1) or True
    assert editor.begin_panel("filtering")
    before = dict(entries)
    editor.abandon_button.click()
    assert not editor.editing and not asked
    assert entries == before  # the project is not written, hence not marked as modified


def test_discard_asks_before_losing_changes_and_keeps_them_when_refused(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    answers = [False, True]
    editor._confirm_discard = lambda: answers.pop(0)
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    editor.abandon_button.click()
    assert editor.is_editing("filtering") and editor.positions()["filtering"][1] == names[0]
    editor.abandon_button.click()
    assert not editor.editing and editor.positions()["filtering"] == names and not answers


def test_the_question_of_discard_defaults_to_cancel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    seen = {}

    def answer():
        box = QtWidgets.QApplication.activeModalWidget()
        seen["text"], seen["buttons"] = box.text(), len(box.buttons())
        box.defaultButton().click()

    QtCore.QTimer.singleShot(0, answer)
    editor.abandon_button.click()
    assert seen["text"] and seen["buttons"] == 2
    assert editor.is_editing("filtering") and editor.positions()["filtering"][1] == names[0]
    editor.abandon()  # what a program asks is not questioned
    assert not editor.editing and editor.positions()["filtering"] == names


def test_a_second_discard_leaves_a_session_whose_layout_cannot_be_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.abandon() is False and editor.editing and editor._save_error
    assert editor.positions()["filtering"] == names
    assert editor.abandon() is True and not editor.editing
    assert len(said) == 1 and not editor._save_error


def test_a_refused_entry_is_said_and_keeps_the_session_that_is_open(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("filtering")
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())  # an operation of a tab is running
    try:
        assert not editor.begin_panel("exporting")
        assert editor.is_editing("filtering") and len(said) == 1
        assert call("exporting") not in dock._fm_sections.open_section.call_args_list
        names = list(editor.positions()["filtering"])
        editor.undo()
        assert editor.positions()["filtering"] == names
    finally:
        ctrl._feedback = None
    assert editor.finish()
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        assert not editor.begin_panel("filtering") and not editor.editing and len(said) == 2
    finally:
        ctrl._feedback = None


def test_the_shortcut_edits_an_editable_panel_when_the_keyboard_is_elsewhere(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    page = QtWidgets.QWidget(dock.dockWidgetContents)
    line = QtWidgets.QLineEdit(page)
    dock._fm_sections._pages["agent"] = page
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: line))
    assert editor.active_panel() == "agent"  # Ctrl+Z there stays with the agent
    wanted = editor.panel_to_edit()
    assert wanted in editor.hosts or wanted == "exploring"
    line.setParent(dock.FILTERING)
    assert editor.panel_to_edit() == "filtering"


def test_closing_the_tab_dialog_leaves_a_session_opened_since(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create_button.click()
    dialog = ctrl._editors[-1]
    assert editor.editing and editor.editing_host is None
    assert editor.finish()
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    dialog.close()
    assert editor.is_editing("filtering") and editor.positions()["filtering"][1] == names[0]


def test_closing_the_tab_dialog_still_discards_the_session_it_opened(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create_button.click()
    assert editor.editing
    ctrl._editors[-1].close()
    assert not editor.editing


def test_a_new_widget_does_not_inherit_the_place_of_one_that_was_removed(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "filtering", 0)
    assert editor.finish() and editor.host_of("m1.w2") == "filtering"
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert all("m1.w2" not in names for names in editor._state["rows"].values())
    tab = next(module for module in ctrl.modules() if module["id"] == "m1")
    row = kinds.get("stat").make(dict(id=model.new_row_id(tab), kind="stat", layer_id="L", layer_name="Layer",
                                      title="stat", field=""))
    assert row["id"] == "m1.w2"  # the identifier is used again
    ctrl.save(model.with_row(ctrl.modules(), "m1", row))
    assert editor.host_of("m1.w2") == "module_m1"


def test_a_tool_shown_or_hidden_from_the_rail_opens_no_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.change_exploring_tools("vector", ["zoom"])
    assert not editor.editing and editor.exploring_hidden("vector") == frozenset({"zoom"})
    # During a session of another panel it stays out of its history, and Discard keeps it.
    assert editor.begin_panel("filtering")
    assert not editor.set_exploring_tools("vector", [])  # the list of the session of EXPLORING only
    assert editor.change_exploring_tools("vector", ["zoom", "link"])
    assert not editor.history.undo_stack and not editor.changed()
    assert editor.abandon()
    assert editor.exploring_hidden("vector") == frozenset({"zoom", "link"})


def test_escape_on_the_bar_of_the_session_ends_it(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    QTest.keyClick(editor.finish_button, QtCore.Qt.Key.Key_Escape)
    assert not editor.editing and editor.positions()["filtering"][1] == names[0]  # as Done: the move is kept


def test_closing_the_dock_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    QtWidgets.QApplication.sendEvent(dock, QtGui.QCloseEvent())
    assert not editor.editing


def test_the_list_of_tools_says_what_it_is_and_closes_with_close(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dialog = editor.show_exploring_tools()
    assert dialog is not None and editor.is_editing("exploring")
    tools = dialog.findChild(QtWidgets.QListWidget, "listWidget_layout_exploring_tools")
    assert tools.accessibleName() == dialog.windowTitle() and tools.toolTip()
    box = dialog.findChild(QtWidgets.QDialogButtonBox, "buttonBox_layout_tools")
    close = box.button(QtWidgets.QDialogButtonBox.StandardButton.Close)
    assert close.isDefault()
    assert not [button for button in dialog.findChildren(QtWidgets.QPushButton)
                if button.text() == editor.finish_button.text()]  # one Done: the one of the session
    close.click()
    assert dialog.isHidden() and editor.is_editing("exploring")
    editor.finish()


# --- after the review of the change above ---------------------------------------------------------------------


def test_the_keyboard_on_the_bar_is_in_the_panel_of_the_session(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    editor.toolbar.setParent(dock.dockWidgetContents)  # as when pinned over the page: no longer inside it
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: editor.undo_button))
    assert editor.active_panel() == "filtering"  # Ctrl+Z from Undo of the bar undid a filter otherwise
    assert editor.finish()
    assert editor.active_panel() != "filtering" or dock._fm_sections.bottom_key() == "filtering"


def test_what_another_tab_changes_is_no_change_of_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    asked = []
    editor._confirm_discard = lambda: asked.append(1) or True
    assert editor.begin_panel("filtering")
    renamed = [dict(module, title="Renamed meanwhile") for module in ctrl.modules()]
    ctrl.save(renamed)
    assert not editor.changed()
    before = dict(entries)
    assert editor.abandon(confirm=True) and not editor.editing and not asked
    assert ctrl.modules()[0]["title"] == "Renamed meanwhile" and entries == before


def test_a_second_discard_leaves_even_when_nothing_could_be_put_back(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.changed()
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    monkeypatch.setattr(ctrl, "save", Mock(side_effect=RuntimeError("the tabs cannot be written")))
    assert editor.abandon() is False and editor.editing and editor.changed()
    assert editor.abandon() is True and not editor.editing and len(said) == 1


def test_a_session_ended_while_discard_was_asked_keeps_what_done_kept(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    editor._confirm_discard = lambda: editor.finish() and True  # Done, by a program, while the question is open
    assert editor.abandon(confirm=True) is True and not editor.editing
    assert editor.positions()["filtering"][1] == names[0]


def test_a_project_that_left_while_discard_was_asked_is_not_restored(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)

    def leave():
        editor.before_project_change()
        editor.project_reloaded()
        return True

    editor._confirm_discard = leave
    writes = state.writes
    assert editor.abandon(confirm=True) is True and not editor.editing
    assert state.writes == writes  # the tabs of the project that left are not written into the one that came


def test_discard_does_not_bring_back_the_place_of_a_widget_removed_meanwhile(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "filtering", 0)
    assert editor.finish() and editor.host_of("m1.w2") == "filtering"
    assert editor.begin_panel("filtering")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.abandon() and not editor.editing  # the baseline names m1.w2 in FILTERING; its tab is not put back
    assert all("m1.w2" not in names for names in editor._state["rows"].values())
    tab = next(module for module in ctrl.modules() if module["id"] == "m1")
    row = kinds.get("stat").make(dict(id=model.new_row_id(tab), kind="stat", layer_id="L", layer_name="Layer",
                                      title="stat", field=""))
    assert row["id"] == "m1.w2"
    ctrl.save(model.with_row(ctrl.modules(), "m1", row))
    assert editor.host_of("m1.w2") == "module_m1"


def test_a_section_the_saved_order_does_not_name_keeps_its_usual_place(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    order = type(editor)._rail_order
    # AGENT joins the top rail after the order was read: it stays first, as the plugin registers it.
    assert order(["exploring"], ["agent", "exploring"]) == ["agent", "exploring"]
    assert order(["exploring", "agent"], ["agent", "exploring"]) == ["exploring", "agent"]  # what the user set
    assert order(["exporting", "filtering"], ["filtering", "exporting", "configuration"]) == [
        "exporting", "filtering", "configuration"]
    assert order(["filtering"], ["filtering", "module_m1"]) == ["filtering", "module_m1"]  # a tab goes last
    assert order(["gone", "filtering"], ["filtering"]) == ["filtering"]


def test_undo_and_discard_keep_the_placements_this_version_does_not_know(layout_editor):
    """Second review: the purge of rows that are gone erased what a newer version of the plugin had placed."""
    editor, ctrl, state, project, dock, entries = layout_editor
    editor._state["rows"]["filtering"] = list(editor.positions()["filtering"]) + ["filtering.future_row"]
    editor._state["rows"]["future_host"] = ["future_host.a"]

    def kept():
        rows = editor._state["rows"]
        return "filtering.future_row" in rows["filtering"] and rows.get("future_host") == ["future_host.a"]

    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    assert kept()
    editor.undo()
    assert kept()
    move_first_row_down(editor)
    assert editor.abandon() and kept()


def test_discard_after_an_undo_still_puts_the_session_back(layout_editor, monkeypatch):
    """Second review: an Undo between two Discards made the second one leave with the changes kept."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1) and editor.move_row(names[0], "filtering", 2)
    with monkeypatch.context() as patch:
        patch.setattr(project, "writeEntry", lambda *_: False)
        assert editor.abandon() is False and editor.editing
    editor.undo()  # back to the first move: a change again, and the project can be written now
    assert editor.positions()["filtering"] != names
    assert editor.abandon() is True and not editor.editing
    assert editor.positions()["filtering"] == names
