"""The session of the layout editor: entering it, leaving it, discarding it (audit of 2026-12-06)."""
import importlib
import types
from unittest.mock import Mock, call

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtCore, QtGui, QtWidgets, exploring_editor, host, kinds, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
QTest = importlib.import_module(BINDING + ".QtTest").QTest


def said_warnings(monkeypatch):
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    return said


def shown_retries(monkeypatch):
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    shown = []
    monkeypatch.setattr(feedback, "show_warning_with_action",
                        lambda words, action, callback, *_rest, **_kw: shown.append((words, action, callback))
                        or QtWidgets.QWidget())
    return shown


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


def test_one_discard_ends_a_session_whose_layout_cannot_be_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    editor._write()  # a project with a layout of its own: without one, Discard has nothing to write
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.abandon() is True and not editor.editing
    assert editor.positions()["filtering"] == names  # the start of the session is back on screen
    assert len(shown) == 1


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


def test_closing_the_creation_dialog_leaves_a_session_opened_since(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create_button.click()  # « + »: its menu; « Empty panel… », the dialog
    next(action for action in ctrl.create_menu._menu.actions() if action.objectName() == "action_create_empty").trigger()
    dialog = ctrl._editors[-1]
    assert not editor.editing  # the dialog opens no session
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    dialog.close()
    assert editor.is_editing("filtering") and editor.positions()["filtering"][1] == names[0]


def test_the_creation_dialog_holds_nothing_back_and_closing_it_changes_nothing(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    before = dict(entries)
    ctrl.create_button.click()  # « + »: its menu; « Empty panel… », the dialog
    next(action for action in ctrl.create_menu._menu.actions() if action.objectName() == "action_create_empty").trigger()
    assert not editor.editing and not editor._frozen
    ctrl._editors[-1].close()
    assert not editor.editing and entries == before and len(ctrl.modules()) == 1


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
    # The menu of the rail gives the whole list: what it leaves out of More tools would be pinned to the rail.
    in_more = set(editor.exploring_layout_hidden("vector"))
    assert editor.change_exploring_tools("vector", in_more | {"zoom"})
    assert not editor.editing and editor.exploring_hidden("vector") - {"reset"} == frozenset({"zoom"})
    assert not editor.exploring_shortcuts("vector")
    # During a session of another panel it stays out of its history, and Discard keeps it.
    assert editor.begin_panel("filtering")
    assert not editor.set_exploring_tools("vector", [])  # the list of the session of EXPLORING only
    assert editor.change_exploring_tools("vector", in_more | {"zoom", "link"})
    assert not editor.history.undo_stack and not editor.changed()
    assert editor.abandon()
    assert editor.exploring_hidden("vector") - {"reset"} == frozenset({"zoom", "link"})
    assert not editor.exploring_shortcuts("vector")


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
    assert editor.abandon(confirm=True) and not editor.editing and not asked
    assert ctrl.modules()[0]["title"] == "Renamed meanwhile" and not entries  # no layout of its own, as before


def test_one_discard_ends_the_session_even_when_nothing_could_be_put_back(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.changed()
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    monkeypatch.setattr(ctrl, "save", Mock(side_effect=RuntimeError("the tabs cannot be written")))
    said = said_warnings(monkeypatch)
    assert editor.abandon() is True and not editor.editing
    # The tabs were not put back: said apart, without a Retry that would only write the layout (final review).
    assert said == ["The custom panels could not be put back as they were."] and shown == []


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
    assert editor.begin_panel("exporting")  # neither m1 nor FILTERING, which shows the widget: not of the session
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.abandon() and not editor.editing  # the baseline named m1.w2 in FILTERING; its tab is not put back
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


def test_discard_after_an_undo_puts_the_start_of_the_session_back(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1) and editor.move_row(names[0], "filtering", 2)
    editor.undo()
    assert editor.positions()["filtering"] != names
    assert editor.abandon() is True and not editor.editing
    assert editor.positions()["filtering"] == names


def _exploring_groups(dock):
    """The three groups of a vector layer, the first one ticked, each with one field."""
    page = dock.frame_exploring
    root = QtWidgets.QVBoxLayout(page)
    dock.verticalLayout_exploring_tabs_content = root
    groups = {}
    for name in ("single", "multiple", "custom"):
        group = QtWidgets.QGroupBox(name, page)
        group.setObjectName("mGroupBox_exploring_%s_selection" % name)
        group.setCheckable(True)
        field = QtWidgets.QLineEdit(name, group)
        QtWidgets.QVBoxLayout(group).addWidget(field)
        group.setChecked(name == "single")
        root.addWidget(group)
        groups[name] = group, field
    root.activate()  # the groups settled, as in a dock once shown: Qt disables what an unticked one holds
    QtWidgets.QApplication.processEvents()
    return groups


def test_what_an_unticked_group_holds_stays_disabled_after_a_session(layout_editor):
    """Qt disables the children of an unticked group and clears the attribute the freeze reads."""
    editor, ctrl, state, project, dock, entries = layout_editor
    group, field = _exploring_groups(dock)["multiple"]
    assert not group.isChecked() and not field.isEnabled()
    assert editor.begin_panel("exploring") and not field.isEnabled()
    editor.finish()
    assert not editor.editing and not field.isEnabled()
    group.setChecked(True)
    assert field.isEnabled()  # ticking the group still gives it back


def test_what_a_group_unticked_during_the_session_holds_stays_disabled(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    groups = _exploring_groups(dock)
    group, field = groups["single"]
    assert editor.begin_panel("exploring")
    group.setChecked(False)  # as a change of layer does
    groups["custom"][0].setChecked(True)
    editor.finish()
    assert not field.isEnabled() and groups["custom"][1].isEnabled()


def test_what_was_enabled_in_an_unticked_group_comes_back_enabled(layout_editor):
    """The fold button of the group, a field the plugin enabled itself: enabled before, enabled after."""
    editor, ctrl, state, project, dock, entries = layout_editor
    group, field = _exploring_groups(dock)["multiple"]
    field.setEnabled(True)  # as set_widgets_enabled_state(True) does, whatever the group
    assert not group.isChecked() and field.isEnabled()
    assert editor.begin_panel("exploring") and not field.isEnabled()
    editor.finish()
    assert field.isEnabled()
    group.setChecked(True)
    group.setChecked(False)
    assert not field.isEnabled()  # and the group still rules it afterwards
    group.setChecked(True)
    assert field.isEnabled()


def test_a_field_enabled_during_the_session_comes_back_enabled_in_an_unticked_group(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    group, field = _exploring_groups(dock)["multiple"]
    assert editor.begin_panel("exploring")
    field.setEnabled(True)  # the plugin asks for it during the session: held, and kept for the end
    assert not field.isEnabled()
    editor.finish()
    assert field.isEnabled()


def test_a_group_ticked_during_the_session_gives_back_what_it_holds(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    group, field = _exploring_groups(dock)["multiple"]
    assert editor.begin_panel("exploring")
    group.setChecked(True)
    editor.finish()
    assert field.isEnabled()


def test_a_field_disabled_on_purpose_stays_so_whatever_its_group(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    groups = _exploring_groups(dock)
    for name in ("single", "multiple"):
        groups[name][1].setEnabled(False)
    assert editor.begin_panel("exploring")
    groups["multiple"][0].setChecked(True)
    editor.finish()
    assert not groups["single"][1].isEnabled() and not groups["multiple"][1].isEnabled()
    force = QtCore.Qt.WidgetAttribute.WA_ForceDisabled
    assert groups["single"][1].testAttribute(force) and groups["multiple"][1].testAttribute(force)


def test_a_field_enabled_then_its_group_unticked_comes_back_disabled(layout_editor):
    """A change of layer during the session: the dock enables every widget, then unticks the group."""
    editor, ctrl, state, project, dock, entries = layout_editor
    group, field = _exploring_groups(dock)["single"]
    assert editor.begin_panel("exploring")
    field.setEnabled(True)
    group.setChecked(False)
    editor.finish()
    assert not field.isEnabled() and not field.testAttribute(QtCore.Qt.WidgetAttribute.WA_ForceDisabled)
    group.setChecked(True)
    assert field.isEnabled()


def _quietly(group, checked):
    group.blockSignals(True)  # as the raster and point cloud panels tick their groups
    group.setChecked(checked)
    group.blockSignals(False)


_GROUP_STEPS = {
    "tick": lambda group, field: group.setChecked(True),
    "untick": lambda group, field: group.setChecked(False),
    "tick quietly": lambda group, field: _quietly(group, True),
    "untick quietly": lambda group, field: _quietly(group, False),
    "enable the field": lambda group, field: field.setEnabled(True),
    "group off": lambda group, field: group.setEnabled(False),
    "group on": lambda group, field: group.setEnabled(True),
    "panel off": lambda group, field: group.parentWidget().setEnabled(False),
    "panel on": lambda group, field: group.parentWidget().setEnabled(True),
}


def _group_with_a_fold(parent, name):
    """A group, a field, and a button the group enables again at each tick or untick, as QGIS does its fold."""
    group = QtWidgets.QGroupBox(name, parent)
    group.setObjectName("mGroupBox_exploring_%s_selection" % name)
    group.setCheckable(True)
    field, fold = QtWidgets.QLineEdit(name, group), QtWidgets.QToolButton(group)
    column = QtWidgets.QVBoxLayout(group)
    column.addWidget(fold)
    column.addWidget(field)
    group.toggled.connect(lambda _checked: fold.setEnabled(True))
    return group, field, fold


def test_a_held_field_ends_as_qt_would_have_left_it(layout_editor):
    """The same steps on a group of the session and on one Qt rules alone give the same widgets.

    Every step is one the plugin takes during a session, but a disable of the field: a held field already is,
    Qt says nothing of it (the limit the guard states).
    """
    import random
    editor, ctrl, state, project, dock, entries = layout_editor
    panel = QtWidgets.QWidget(dock.frame_exploring)
    root = QtWidgets.QVBoxLayout(dock.frame_exploring)
    root.addWidget(panel)
    dock.verticalLayout_exploring_tabs_content = QtWidgets.QVBoxLayout(panel)
    held_group, held, held_fold = _group_with_a_fold(panel, "multiple")
    dock.verticalLayout_exploring_tabs_content.addWidget(held_group)
    aside = QtWidgets.QWidget()
    aside_panel = QtWidgets.QWidget(aside)
    QtWidgets.QVBoxLayout(aside).addWidget(aside_panel)
    free_group, free, free_fold = _group_with_a_fold(aside_panel, "free")
    QtWidgets.QVBoxLayout(aside_panel).addWidget(free_group)
    for layout in (root, aside.layout()):
        layout.activate()
    QtWidgets.QApplication.processEvents()
    force = QtCore.Qt.WidgetAttribute.WA_ForceDisabled
    pairs = ((held_group, held, held_fold), (free_group, free, free_fold))

    def both(names):
        for name in names:
            for group, field, _fold in pairs:
                _GROUP_STEPS[name](group, field)

    def facts(group, field, fold):
        return (field.isEnabled(), field.testAttribute(force), fold.isEnabled(), fold.testAttribute(force),
                group.isChecked(), group.isEnabled())

    names = sorted(_GROUP_STEPS)
    for seed in range(600):
        chance = random.Random(seed)
        for group, field, fold in pairs:  # from the same place: all enabled, the group ticked
            group.parentWidget().setEnabled(True)
            group.setEnabled(True)
            group.setChecked(True)
            field.setEnabled(True)
            fold.setEnabled(True)
        before = [chance.choice(names) for _ in range(chance.randint(0, 3))]
        both(before)
        if chance.random() < 0.25:
            before.append("disable the field")
            for _group, field, _fold in pairs:
                field.setEnabled(False)
        assert facts(*pairs[0]) == facts(*pairs[1]), (seed, before)
        assert editor.begin_panel("exploring"), seed
        assert held in editor._frozen and held_fold in editor._frozen
        during = [chance.choice(names) for _ in range(chance.randint(0, 7))]
        for name in during:
            both([name])
            if chance.random() < 0.15:
                editor._freeze()  # a change of the tabs or of layer freezes again
        editor.finish()
        assert facts(*pairs[0]) == facts(*pairs[1]), (seed, before, during)
        after = [chance.choice(names) for _ in range(2)]
        both(after)
        assert facts(*pairs[0]) == facts(*pairs[1]), (seed, before, during, after)
        assert [child.objectName() for child in held_group.findChildren(QtWidgets.QWidget)
                if child not in (held, held_fold)] == [], seed
    assert not editor._freeze_guard._groups and not editor._freeze_guard._ticked and not editor._frozen


def test_a_widget_deleted_during_the_session_is_forgotten(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    group, field = _exploring_groups(dock)["multiple"]
    assert editor.begin_panel("exploring") and field in editor._frozen
    group.setParent(None)
    group.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    QtWidgets.QApplication.processEvents()
    editor.finish()
    assert not editor._frozen and not editor._freeze_guard._ticked and not editor._freeze_guard._groups


def test_a_drop_under_more_moves_the_local_copy_there(exploring_editor):
    """The usual order of the rail, not the one of the table: the local copy stands above More."""
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    table = choices.LAYOUT_BUTTONS["vector"]
    usual = choices.usual_order("vector")
    assert usual.index("stream_copy") < usual.index("more") < usual.index("reset")
    assert editor.exploring_order("vector") == usual
    assert editor.begin_panel("exploring")
    copy, more, zoom = table["stream_copy"], table["more"], table["zoom"]
    assert editor.move_exploring_item("buttons", "vector", copy, None, [zoom, copy, more])
    order = editor.exploring_order("vector")
    assert order.index("stream_copy") > order.index("more") and editor.changed()
    assert editor.move_exploring_item("buttons", "vector", copy, more, [zoom, more, copy])
    assert editor.exploring_order("vector") == usual and not editor.changed()


def test_hiding_a_tool_keeps_the_usual_order_of_the_rail(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    usual = choices.usual_order("vector")
    hidden = set(editor.exploring_layout_hidden("vector")) | {"follow"}
    assert editor.change_exploring_tools("vector", hidden)
    assert editor.exploring_order("vector") == usual


def test_escape_on_a_handle_of_exploring_ends_a_session_of_the_whole_dock(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    dock.show()
    assert editor.begin()
    assert editor.editing and editor.editing_host is None
    zoom = dock.pushButton_exploring_zoom
    assert zoom in editor._exploring_drag._handles
    zoom.setFocus()
    QTest.keyClick(zoom, QtCore.Qt.Key.Key_Escape)
    assert not editor.editing


def shown_rail(dock, choices):
    names = choices.LAYOUT_BUTTONS["vector"].values()
    column = dock.verticalLayout_exploring_content
    widgets = [column.itemAt(index).widget() for index in range(column.count())]
    return [widget for widget in widgets if widget is not None and widget.objectName() in names
            and widget.isVisibleTo(dock.frame_exploring)]


def test_alt_arrows_move_a_handle_of_exploring_by_one_place(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    dock.show()
    assert editor.begin_panel("exploring")
    before = shown_rail(dock, choices)
    assert len(before) >= 3
    first, second = before[0], before[1]
    alt = QtCore.Qt.KeyboardModifier.AltModifier
    first.setFocus()
    QTest.keyClick(first, QtCore.Qt.Key.Key_Down, alt)
    assert shown_rail(dock, choices)[:2] == [second, first] and editor.changed()
    assert len(editor.history.undo_stack) == 1
    QTest.keyClick(first, QtCore.Qt.Key.Key_Up, alt)
    assert shown_rail(dock, choices) == before and not editor.changed()
    QTest.keyClick(first, QtCore.Qt.Key.Key_Up, alt)  # already first: nothing moves, nothing is recorded
    assert shown_rail(dock, choices) == before and len(editor.history.undo_stack) == 2
    last = before[-1]
    QTest.keyClick(last, QtCore.Qt.Key.Key_Down, alt)  # already last
    assert shown_rail(dock, choices) == before
    QTest.keyClick(last, QtCore.Qt.Key.Key_Up, alt)
    assert shown_rail(dock, choices)[-2:] == [last, before[-2]]


def test_the_arrows_alone_or_with_another_modifier_move_nothing(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    dock.show()
    assert editor.begin_panel("exploring")
    before = shown_rail(dock, choices)
    held = QtCore.Qt.KeyboardModifier
    for modifiers in (held.NoModifier, held.AltModifier | held.ShiftModifier, held.ControlModifier):
        QTest.keyClick(before[0], QtCore.Qt.Key.Key_Down, modifiers)
    assert shown_rail(dock, choices) == before and not editor.changed()


def test_alt_arrows_do_nothing_on_the_rail_outside_a_session_of_exploring(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    dock.show()
    before = shown_rail(dock, choices)
    assert not editor._exploring_drag.step(before[0], 1)  # no handle without a session
    assert editor.begin_panel("filtering")
    QTest.keyClick(before[0], QtCore.Qt.Key.Key_Down, QtCore.Qt.KeyboardModifier.AltModifier)
    assert shown_rail(dock, choices) == before
    assert not editor._exploring_drag.step(before[0], 1)


def test_the_handle_moved_by_the_keyboard_keeps_it(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    dock.show()
    QtWidgets.QApplication.setActiveWindow(dock)
    assert editor.begin_panel("exploring")
    first = shown_rail(dock, choices)[0]
    first.setFocus()
    assert editor._exploring_drag.step(first, 1)
    QtWidgets.QApplication.processEvents()
    assert first in editor._exploring_drag._handles
    if QtWidgets.QApplication.focusWidget() is not None:  # offscreen platforms may give no focus at all
        assert QtWidgets.QApplication.focusWidget() is first


def test_a_button_moved_and_moved_back_is_no_change(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    assert editor.begin_panel("exploring")
    table = choices.LAYOUT_BUTTONS["vector"]
    zoom, sync = table["zoom"], table["sync"]
    assert editor.move_exploring_item("buttons", "vector", sync, zoom, [zoom, sync]) and editor.changed()
    assert editor.move_exploring_item("buttons", "vector", zoom, sync, [sync, zoom])
    assert not editor.changed()


def test_a_widget_of_the_session_deleted_does_not_keep_the_dock_frozen(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    assert editor._frozen  # the actions of the dock are held during the session
    monkeypatch.setattr(editor.exploring_button, "setVisible", Mock(side_effect=RuntimeError("deleted")))
    editor._end_session("done")
    assert not editor.editing and editor.editing_host is None
    assert not editor._frozen  # _thaw ran


def test_end_session_never_raises(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(editor, "_park_edit_ui", Mock(side_effect=[RuntimeError("deleted"), None, None, None]))
    editor._end_session("dock")
    assert not editor.editing and not editor.toolbar.isVisible()
    assert not editor._frozen


def test_done_ends_the_session_when_the_layout_cannot_be_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    assert editor.begin_panel("filtering")
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    names = move_first_row_down(editor)
    assert editor.finish() is True and not editor.editing
    assert editor.positions()["filtering"][1] == names[0]  # what was done stays on screen
    assert len(shown) == 1 and shown[0][1] == "Retry"
    assert shown[0][0] == "The panel layout could not be saved in this project."


def test_retry_writes_the_layout_and_clears_the_error(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    assert editor.begin_panel("filtering")
    write = project.writeEntry
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    move_first_row_down(editor)
    editor.finish()
    monkeypatch.setattr(project, "writeEntry", write)
    shown[0][2]()
    assert not editor._save_error and editor._save_message is None


def test_the_layout_is_written_again_before_the_project_is_saved(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown_retries(monkeypatch)
    assert editor.begin_panel("filtering")
    write = project.writeEntry
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    move_first_row_down(editor)
    editor.finish()
    assert editor._save_error
    monkeypatch.setattr(project, "writeEntry", write)
    editor._before_project_write()
    assert not editor._save_error


def test_a_second_way_out_does_not_show_the_retry_twice(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    editor.finish()
    assert editor.begin_panel("filtering")
    editor.finish()
    assert len(shown) == 1


def test_discard_is_greyed_while_an_operation_runs_and_done_is_not(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        editor._busy_timer.timeout.emit()
        assert not editor.abandon_button.isEnabled() and editor.finish_button.isEnabled()
        assert editor.abandon_button.toolTip() == (
            "Wait for the current operation to finish, or open a supported project.")
        assert not editor.can_discard()
    finally:
        ctrl._feedback = None
    editor._busy_timer.timeout.emit()
    assert editor.abandon_button.isEnabled() and editor.can_discard()


def test_a_discard_asked_while_busy_says_why_and_keeps_the_session(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        assert editor.abandon() is False and editor.editing and len(said) == 1
    finally:
        ctrl._feedback = None


def test_the_busy_check_runs_only_during_a_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    assert editor._busy_timer.isActive()
    editor.finish()
    assert not editor._busy_timer.isActive()


def test_escape_on_a_chip_of_a_rail_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    chip = dock._fm_sections.top_rail.findChildren(QtWidgets.QAbstractButton)[0]
    QTest.keyClick(chip, QtCore.Qt.Key.Key_Escape)
    assert not editor.editing


def test_escape_on_the_pencil_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    QTest.keyClick(editor.toggle, QtCore.Qt.Key.Key_Escape)
    assert not editor.editing


def test_escape_in_an_open_combo_box_closes_it_and_keeps_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    combo = QtWidgets.QComboBox(dock.EXPORTING)
    combo.addItems(["a", "b"])
    assert editor.begin_panel("exporting")
    dock.show()
    combo.setEnabled(True)
    combo.showPopup()
    QTest.keyClick(combo.view(), QtCore.Qt.Key.Key_Escape)
    assert editor.is_editing("exporting")
    dock.hide()


def test_hiding_the_dock_ends_the_session_as_done(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = move_first_row_down(editor)
    QtWidgets.QApplication.sendEvent(dock, QtGui.QHideEvent())
    QtWidgets.QApplication.processEvents()
    assert not editor.editing and editor.positions()["filtering"][1] == names[0]


def test_a_dock_hidden_then_shown_at_once_keeps_its_session(layout_editor):
    """Floating or docking the dock hides and shows it in one go: the session goes on."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    assert editor.begin_panel("filtering")
    QtWidgets.QApplication.sendEvent(dock, QtGui.QHideEvent())
    QtWidgets.QApplication.processEvents()
    assert editor.is_editing("filtering")
    dock.hide()


def test_the_pencil_in_a_session_shows_the_way_out_and_does_not_leave(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    editor.toggle.click()
    assert editor.editing and editor.toggle.isChecked()
    assert editor.toolbar.property("fm_flash") is True


def test_the_shortcut_still_ends_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    editor.toggle_editing()
    assert not editor.editing


def test_a_refused_entry_leaves_the_tooltip_of_the_pencil_alone(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said_warnings(monkeypatch)
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        editor.toggle.click()
    finally:
        ctrl._feedback = None
    assert not editor.editing and editor.toggle.toolTip() == "Edit panel layout (Ctrl+Shift+E)"
    assert editor.toggle.accessibleName() == "Edit panel layout"  # the keys are read, not spoken as its name
    assert editor.undo_button.toolTip() == "Undo layout change (Ctrl+Z)"
    assert editor.redo_button.toolTip() == "Redo layout change (Ctrl+Y)"
    assert editor.finish_button.toolTip() == "Finish editing layout"


def test_the_bar_follows_exploring_into_a_panel_that_scrolls(exploring_editor):
    editor, ctrl, state, project, dock, entries = exploring_editor[:6]
    assert editor.begin_panel("exploring")
    page = dock._fm_sections._pages["exploring"]
    assert editor.toolbar.parentWidget() is page  # in the dock, EXPLORING does not scroll: the bar is in it
    area = QtWidgets.QScrollArea()
    area.setWidget(page)  # as a QGIS panel of its own holds it
    QtWidgets.QApplication.processEvents()
    assert editor.toolbar.parentWidget() is area.viewport()  # pinned at the top of what scrolls
    assert editor.finish() and not editor.editing
    area.takeWidget()


def test_a_custom_panel_has_no_edit_button_of_its_own(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    tab = ctrl.tab("m1")
    assert tab.findChild(QtWidgets.QPushButton, "pushButton_module_configure") is None


def test_filter_asked_on_a_panel_being_edited_says_why(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    assert ctrl.run("m1", "filter") is None and len(said) == 1
    assert said[0] == "This panel is being edited: click Done first."


def test_removing_the_edited_panel_ends_the_session_and_says_so(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    ctrl.save([module for module in ctrl.modules() if module["id"] != "m1"])
    assert not editor.editing
    assert said == ["The panel being edited was removed: its editing has ended."]


# --- Final review of the branch (2026-12-07)

def test_escape_in_a_text_field_of_another_panel_keeps_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    field = QtWidgets.QLineEdit(dock.EXPORTING)
    assert editor.begin_panel("filtering")
    dock.show()
    field.setEnabled(True)
    field.show()
    field.setFocus()
    QtWidgets.QApplication.processEvents()
    try:
        QTest.keyClick(field, QtCore.Qt.Key.Key_Escape)
        assert editor.is_editing("filtering")
    finally:
        dock.hide()


@pytest.mark.parametrize("kind", ["QComboBox", "QCheckBox", "QPushButton"])
def test_escape_in_the_form_of_a_widget_keeps_the_session_whatever_the_control(layout_editor, kind):
    """Review of 21/12/2026: the form of a new widget is mostly lists (its kind, its layer, its field). Escape from
    one of them still ended the session and added the widget, a range on the first field."""
    editor, ctrl, state, project, dock, entries = layout_editor
    form = QtWidgets.QWidget(editor.hosts["filtering"].page)
    form._embedded = True  # as the form of a widget open in its panel (ui/dialogs/module_editor.py)
    control = getattr(QtWidgets, kind)(form)
    assert editor.begin_panel("filtering")
    dock.show()
    form.setEnabled(True)
    form.show()
    control.setFocus()
    QtWidgets.QApplication.processEvents()
    try:
        QTest.keyClick(control, QtCore.Qt.Key.Key_Escape)
        assert editor.is_editing("filtering")
    finally:
        dock.hide()


@pytest.mark.parametrize("kind", ["QLineEdit", "QSpinBox", "QPlainTextEdit"])
def test_escape_in_a_text_field_of_the_panel_edited_keeps_the_session(layout_editor, kind):
    """The form of a new widget is in the page of its panel: Escape typed in its title ended the session, and the
    widget it described was added (audit of 21/12/2026). A field lets the key through without using it."""
    editor, ctrl, state, project, dock, entries = layout_editor
    field = getattr(QtWidgets, kind)(editor.hosts["filtering"].page)
    assert editor.begin_panel("filtering")
    dock.show()
    field.setEnabled(True)
    field.show()
    field.setFocus()
    QtWidgets.QApplication.processEvents()
    try:
        QTest.keyClick(field, QtCore.Qt.Key.Key_Escape)
        assert editor.is_editing("filtering")
        editor.finish_button.setFocus()
        QTest.keyClick(editor.finish_button, QtCore.Qt.Key.Key_Escape)  # from a button it is still the way out
        assert not editor.editing
    finally:
        dock.hide()


def test_a_retry_closed_by_the_user_is_shown_again_on_the_next_failure(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    editor.finish()
    editor._save_message.deleteLater()  # the cross of the message bar
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    editor.finish()
    assert len(shown) == 2


def test_a_project_change_drops_the_retry_of_the_project_that_left(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    write = project.writeEntry
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    editor.finish()
    assert editor._save_message is not None
    editor.before_project_change()
    editor.project_reloaded()
    assert editor._save_message is None and not editor._save_error
    monkeypatch.setattr(project, "writeEntry", write)


def test_unloading_stops_the_busy_check_and_drops_the_retry(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown_retries(monkeypatch)
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    editor.finish()
    assert editor.begin_panel("filtering")
    editor.teardown()
    assert not editor._busy_timer.isActive() and editor._save_message is None


def test_the_busy_check_does_nothing_once_the_session_is_over(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    editor.finish()
    asked = Mock(return_value=True)
    monkeypatch.setattr(editor, "can_discard", asked)
    editor._refresh_discard()
    assert not asked.called


def test_the_pencil_brings_the_edited_panel_into_view(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    opened = Mock(return_value=True)
    monkeypatch.setattr(dock._fm_sections, "open_section", opened)
    editor.pencil_clicked()
    assert editor.editing and opened.call_args == call("filtering")


def test_a_discard_that_could_not_put_the_tabs_back_says_so_without_retry(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    monkeypatch.setattr(ctrl, "save", Mock(side_effect=RuntimeError("the tabs cannot be written")))
    assert editor.abandon() is True and not editor.editing
    assert shown == [] and said == ["The custom panels could not be put back as they were."]


def test_done_ends_the_session_even_when_writing_raises(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = shown_retries(monkeypatch)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    editor._save_error = "not saved"
    store = importlib.import_module(PKG + ".ui.controllers.layout_editor").layout_store
    monkeypatch.setattr(store, "write", Mock(side_effect=RuntimeError("broken")))
    assert editor.finish() is True and not editor.editing and len(shown) == 1


def test_discard_ends_the_session_even_when_restoring_raises(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said_warnings(monkeypatch)
    shown_retries(monkeypatch)
    assert editor.begin_panel("filtering")
    move_first_row_down(editor)
    monkeypatch.setattr(editor, "_apply", Mock(side_effect=RuntimeError("broken")))
    assert editor.abandon() is True and not editor.editing


def test_deleting_the_edited_panel_from_its_menu_ends_the_session_without_a_warning(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    said = said_warnings(monkeypatch)
    assert editor.begin_panel("module_m1")
    ctrl.delete("m1")
    assert not editor.editing and said == []
