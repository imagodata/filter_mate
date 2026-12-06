"""Creating and editing a panel: the pencil, the menu of the bar of the session, an empty panel."""
import importlib
import types

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtCore, QtWidgets, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
QTest = importlib.import_module(BINDING + ".QtTest").QTest


def actions(menu):
    return {action.objectName(): action for action in menu.findChildren(type(menu.menuAction()))
            if action.objectName()}


def test_the_pencil_edits_the_panel_the_keyboard_is_in(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    line = QtWidgets.QLineEdit(dock.EXPORTING)
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: line))
    editor.toggle.click()
    assert editor.editing_host == "exporting" and editor.is_editing("exporting")
    assert not editor.is_editing("filtering") and not editor.is_editing("module_m1")
    editor.toggle.click()
    assert not editor.editing


def test_a_click_on_the_pencil_leaves_the_keyboard_where_it_is(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    policy = editor.toggle.focusPolicy()
    assert policy == QtCore.Qt.FocusPolicy.TabFocus  # reached by Tab, not taken by a click


def test_the_bar_of_a_panel_leads_to_every_panel_and_the_bar_of_the_dock_does_not(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    assert not editor.panel_button.isHidden()
    menu = editor.panel_menu()
    assert list(actions(menu)) == ["action_layout_every_panel"]  # a panel of the plugin has no property to change
    actions(menu)["action_layout_every_panel"].trigger()
    assert editor.editing and editor.editing_host is None
    assert all(editor.is_editing(key) for key in ("exploring", "filtering", "exporting", "module_m1"))
    assert editor.panel_button.isHidden() and editor.panel_menu() is None
    assert not editor.widen()  # nothing wider than every panel


def test_widening_keeps_the_history_and_what_discard_puts_back(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    session = editor.session
    assert editor.widen()
    assert editor.session == session and editor.changed() and editor.undo_button.isEnabled()
    assert editor.move_row("exporting." + next(iter(editor.positions()["exporting"])).split(".", 1)[1], "exporting", 1)
    editor.undo()
    editor.undo()
    assert editor.positions()["filtering"] == names and not editor.changed()
    editor.redo()
    assert editor.positions()["filtering"][1] == names[0]
    editor._confirm_discard = lambda: True
    editor.abandon_button.click()
    assert not editor.editing and editor.positions()["filtering"] == names


def test_widening_leaves_what_the_other_panels_did_meanwhile(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    before = list(editor.positions()["module_m1"])
    assert editor.move_row(before[0], "module_m1", 1)
    live = ctrl.tab("m2").control("m2.w2")
    live.low.setValue(7)  # another panel, live during the session of this one
    ctrl.tab("m2").flush()
    assert editor.widen()
    assert not live.isEnabled()  # every panel is held now
    assert len(editor.history.undo_stack) == 1  # the step that only held the value of the other panel is gone
    editor.undo()
    assert editor.positions()["module_m1"] == before
    assert ctrl.tab("m2").widgets()[1]["low"] == 7  # Undo put back the move, not the value of the other panel
    editor.redo()
    editor._confirm_discard = lambda: True
    editor.abandon_button.click()
    assert not editor.editing and editor.positions()["module_m1"] == before
    assert ctrl.tab("m2").widgets()[1]["low"] == 7


def test_widening_does_not_bring_back_a_panel_deleted_during_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    ctrl.delete("m2")
    assert editor.is_editing("module_m1") and ctrl.tab("m2") is None
    assert editor.widen()
    while editor.history.undo_stack:
        editor.undo()
    assert ctrl.tab("m2") is None and [module["id"] for module in ctrl.modules()] == ["m1"]
    editor.abandon()
    assert ctrl.tab("m2") is None


def test_the_bar_of_a_custom_panel_holds_its_commands(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    found = actions(menu)
    assert set(found) == {
        "action_layout_panel_add_widget", "action_layout_panel_rename", "action_layout_panel_duplicate",
        "action_layout_panel_move", "action_layout_panel_layout_rows", "action_layout_panel_layout_groups",
        "action_layout_panel_delete", "action_layout_every_panel"}
    assert found["action_layout_panel_layout_rows"].isChecked()
    found["action_layout_panel_layout_groups"].trigger()
    assert ctrl.modules()[0].get("layout") == "groups" and editor.is_editing("module_m1")
    opened = []
    ctrl.edit_widget = lambda module_id, row_id="", kind="": opened.append((module_id, row_id, kind))
    found["action_layout_panel_add_widget"].trigger()
    assert opened == [("m1", "", "")]
    found["action_layout_panel_delete"].trigger()
    confirm = ctrl._menus[-1].findChild(QtWidgets.QPushButton, "pushButton_module_confirm")
    confirm.click()
    assert not ctrl.modules() and not editor.editing  # the panel of the session went: so did the session


def test_the_menu_of_the_bar_opens_under_its_button_and_never_blocks(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    assert editor.show_panel_menu() is None  # no session: no menu
    assert editor.begin_panel("filtering")
    menu = editor.show_panel_menu()
    assert menu is not None and menu.isVisible()
    menu.close()


def test_the_creation_button_is_there_without_a_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create_button.setParent(dock.dockWidgetContents)  # the rail of the fixture gives it no parent
    ctrl.create_button.show()
    dock.show()
    assert not editor.editing and not ctrl.create_button.isHidden()
    assert editor.begin_panel("filtering") and not ctrl.create_button.isHidden()
    assert editor.finish() and not ctrl.create_button.isHidden()


def test_creation_is_refused_and_said_while_the_layout_cannot_change(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    ctrl._feedback = object()
    try:
        assert ctrl.edit_module() is None and len(said) == 1 and not ctrl._editors
    finally:
        ctrl._feedback = None


def test_creation_during_a_session_ends_it_and_edits_the_new_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin()
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    dialog = ctrl.edit_module()
    dialog.title.setText("New panel")
    dialog.submitted.emit()
    assert editor.editing_host == "module_m2"
    assert editor.positions()["filtering"][1] == names[0]  # what the first session did is kept, as by Done


def test_an_empty_panel_says_what_to_do_and_offers_the_widgets_that_filter(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    dialog = ctrl.edit_module()
    dialog.title.setText("New panel")
    dialog.submitted.emit()
    tab = ctrl.tab("m2")
    assert editor.is_editing("module_m2")
    assert not tab.empty.isHidden() and not tab.add_widget.isHidden() and not tab.starters.isHidden()
    assert editor.inspector.isHidden()  # nothing to say about rows where there is none
    kinds_offered = [button.objectName() for button in tab.starters.findChildren(QtWidgets.QPushButton)]
    assert kinds_offered == ["pushButton_module_start_values", "pushButton_module_start_range",
                             "pushButton_module_start_cross"]
    opened = []
    ctrl.edit_widget = lambda module_id, row_id="", kind="": opened.append((module_id, row_id, kind))
    tab.findChild(QtWidgets.QPushButton, "pushButton_module_start_range").click()
    tab.add_widget.click()  # the plain button offers no kind
    assert opened == [("m2", "", "range"), ("m2", "", "")]


def test_the_editor_of_a_new_widget_starts_with_the_kind_it_was_asked(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = types.SimpleNamespace(mapLayers=lambda: {})
    for kind in ("values", "cross"):
        editor = editor_module.WidgetEditor(project=project, kind=kind)
        assert editor.kind.currentData() == kind and editor.windowTitle() == "Add widget"
        editor.deleteLater()
    plain = editor_module.WidgetEditor(project=project)
    assert plain.kind.currentIndex() == 0
    plain.deleteLater()


def test_a_panel_with_rows_shows_neither_the_empty_words_nor_the_starters(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    tab = ctrl.tab("m1")
    assert tab.empty.isHidden() and tab.starters.isHidden() and tab.add_widget.isHidden()
    assert editor.begin_panel("module_m1")
    assert tab.empty.isHidden() and tab.starters.isHidden() and not tab.add_widget.isHidden()
    assert not editor.inspector.isHidden()
    assert tab._body_layout.contentsMargins().top() == 0


def test_the_words_about_rows_come_with_the_first_row_of_an_empty_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    state.data.append(model.make_module(state.data, "Empty"))
    ctrl.reload()
    editor = dock._fm_layout_editor
    assert editor.begin_panel("module_m2") and editor.inspector.isHidden()
    row = dict(state.data[0]["rows"][0], id="m2.w1")
    ctrl.save(model.with_row(ctrl.modules(), "m2", row))
    assert editor.is_editing("module_m2") and not editor.inspector.isHidden()
    assert ctrl.tab("m2").starters.isHidden()
