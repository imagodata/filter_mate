"""The session of the layout editor and the panels it left or never edited (audit of 2026-12-08, lot 5)."""
import importlib

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtWidgets, host, kinds, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit


def _with_a_second_range(ctrl):
    """m1 holds a stat (m1.w1), a range (m1.w2) and a second range (m1.w3)."""
    tab = next(module for module in ctrl.modules() if module["id"] == "m1")
    base = dict(id=model.new_row_id(tab), kind="range", layer_id="L", layer_name="Layer", title="other", field="n")
    row = kinds.get("range").make(base, minimum=0, maximum=10)
    ctrl.save(model.with_row(ctrl.modules(), "m1", row))
    assert row["id"] == "m1.w3"


def _set_low(ctrl, row_id, low):
    """What the live tab writes when its user moves the low end of a range."""
    modules = ctrl.modules()
    for module in modules:
        for row in module["rows"]:
            if row["id"] == row_id:
                row["low"] = low
    ctrl.save(modules)


def _low(ctrl, row_id):
    return next(row["low"] for module in ctrl.modules() for row in module["rows"] if row["id"] == row_id)


def test_discard_keeps_what_was_set_in_a_panel_the_session_left(layout_editor):
    """M1: a row moved out of m1, the session follows it; m1 is live again and a value set there stays."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_a_second_range(ctrl)
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w1", "filtering", 0)
    assert editor.is_editing("filtering") and not editor.is_editing("module_m1")
    _set_low(ctrl, "m1.w3", 4)
    assert editor.abandon() and not editor.editing
    assert _low(ctrl, "m1.w3") == 4
    assert editor.host_of("m1.w1") == "module_m1"  # the move itself is discarded


def test_discard_still_puts_back_what_the_session_did_to_the_panel_it_left(layout_editor):
    """M1: what the session removed from m1 before it left comes back with Discard, the live value kept."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_a_second_range(ctrl)
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.move_row("m1.w1", "filtering", 0)
    _set_low(ctrl, "m1.w3", 6)
    assert editor.abandon() and not editor.editing
    rows = [row["id"] for module in ctrl.modules() if module["id"] == "m1" for row in module["rows"]]
    assert rows == ["m1.w1", "m1.w2", "m1.w3"] and _low(ctrl, "m1.w3") == 6


def test_a_value_set_in_a_panel_not_edited_makes_no_step(layout_editor):
    """M4: each value set in a live panel during a session pushed an Undo step that put nothing back."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_a_second_range(ctrl)
    assert editor.begin_panel("filtering")
    for low in (1, 2, 3):
        _set_low(ctrl, "m1.w3", low)
    assert editor.history.undo_stack == [] and not editor.undo_button.isEnabled()


def test_undo_after_a_value_set_elsewhere_keeps_that_value(layout_editor):
    """M4: Undo of a move made in the session does not take back a value set meanwhile in a live panel."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_a_second_range(ctrl)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    _set_low(ctrl, "m1.w3", 5)
    assert len(editor.history.undo_stack) == 1
    editor.undo()
    assert editor.positions()["filtering"] == names and _low(ctrl, "m1.w3") == 5
    assert editor.abandon() and _low(ctrl, "m1.w3") == 5


def test_a_change_in_the_edited_panel_still_makes_a_step(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert len(editor.history.undo_stack) == 1
    editor.undo()
    assert [row["id"] for row in ctrl.modules()[0]["rows"]] == ["m1.w1", "m1.w2"]


def test_opening_a_live_panel_during_a_session_gives_its_actions_back(layout_editor):
    """M5: in the session of m1, FILTERING opened kept its Filter greyed: the freeze followed the panel of the
    last freeze, not the one open."""
    editor, ctrl, state, project, dock, entries = layout_editor
    filter_button = dock.pushButton_action_filter
    assert editor.begin_panel("module_m1")
    assert filter_button in editor._frozen
    ctrl.section_opened("filtering")
    assert filter_button not in editor._frozen
    ctrl.section_opened("module_m1")
    assert filter_button in editor._frozen and not filter_button.isEnabled()


def test_opening_the_edited_panel_holds_its_actions_back(layout_editor):
    """M5: in the session of FILTERING, the open m1 is live; FILTERING opened again holds its Filter back."""
    editor, ctrl, state, project, dock, entries = layout_editor
    filter_button = dock.pushButton_action_filter
    assert editor.begin_panel("filtering")
    assert filter_button in editor._frozen
    ctrl.section_opened("module_m1")
    assert filter_button not in editor._frozen
    ctrl.section_opened("filtering")
    assert filter_button in editor._frozen and not filter_button.isEnabled()


def test_a_new_session_selects_no_row_of_the_last_one(layout_editor):
    """M9: the row selected in one session showed in the inspector of the next, in another panel."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    editor.row_menu = lambda *_args: None
    assert editor.move_row("m1.w2", "module_m1", 0)
    assert editor._selected == "m1.w2"
    assert editor.finish()
    assert editor.begin_panel("filtering")
    assert editor._selected is None
    assert editor.selection.text() == "Move the complete row, including its button"


def test_a_row_lent_to_a_section_turned_off_goes_home_until_it_comes_back(layout_editor):
    """M2: a row of m1 placed in FILTERING was hidden with FILTERING turned off, and still filtered with m1."""
    editor, ctrl, state, project, dock, entries = layout_editor
    chrome = importlib.import_module(PKG + ".ui.layout.dock_chrome")
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "filtering", 0)
    assert editor.finish() and editor.host_of("m1.w2") == "filtering"
    shown = {"filtering": False}
    dock._fm_sections.section_shown = lambda key: shown.get(key, True)
    chrome._follow_sections(dock)
    assert editor.host_of("m1.w2") == "module_m1"
    holder = editor.rows["m1.w2"].holder
    assert ctrl.tab("m1").isAncestorOf(holder)
    assert "m1.w2" in editor._state["rows"]["filtering"]  # its place is kept for the day FILTERING comes back
    shown["filtering"] = True
    chrome._follow_sections(dock)
    assert editor.host_of("m1.w2") == "filtering" and dock.FILTERING.isAncestorOf(holder)


def test_a_lent_row_removed_in_the_session_comes_back_with_undo_and_discard(layout_editor):
    """Review: a row of m1 shown in the edited FILTERING is the session's, though m1 is not edited."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "filtering", 0)
    steps = len(editor.history.undo_stack)
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert len(editor.history.undo_stack) == steps + 1
    editor.undo()
    assert [row["id"] for row in ctrl.modules()[0]["rows"]] == ["m1.w1", "m1.w2"]
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.abandon() and [row["id"] for row in ctrl.modules()[0]["rows"]] == ["m1.w1", "m1.w2"]


def test_a_value_set_in_a_lent_row_shown_in_a_live_panel_is_no_step_of_the_session(layout_editor):
    """Review: m1 is edited, its row lent to FILTERING is live there: a value set in it is not the session's."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "filtering", 0)
    assert editor.finish()
    assert editor.begin_panel("module_m1")
    _set_low(ctrl, "m1.w2", 7)
    assert editor.history.undo_stack == []
    assert editor.abandon() and _low(ctrl, "m1.w2") == 7


def test_a_value_set_elsewhere_and_a_row_removed_in_the_session_part_ways(layout_editor):
    """One save may hold both: the live value is kept by Undo, the removal is undone."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_a_second_range(ctrl)
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w3", "filtering", 0)
    assert editor.finish()
    assert editor.begin_panel("module_m1")
    modules = ctrl.modules()
    modules[0]["rows"] = [row for row in modules[0]["rows"] if row["id"] != "m1.w2"]
    next(row for row in modules[0]["rows"] if row["id"] == "m1.w3")["low"] = 3
    ctrl.save(modules)
    assert len(editor.history.undo_stack) == 1
    editor.undo()
    assert [row["id"] for row in ctrl.modules()[0]["rows"]] == ["m1.w1", "m1.w2", "m1.w3"]
    assert _low(ctrl, "m1.w3") == 3


def test_rows_reordered_in_a_panel_the_session_left_keep_their_order_on_discard(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    _with_a_second_range(ctrl)
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w1", "filtering", 0)
    ctrl.save(model.moved_row(ctrl.modules(), "m1.w3", "m1", 1))
    order = [row["id"] for row in ctrl.modules()[0]["rows"]]
    assert editor.abandon()
    assert [row["id"] for row in ctrl.modules()[0]["rows"]] == order


def _hide_filtering(editor, dock):
    chrome = importlib.import_module(PKG + ".ui.layout.dock_chrome")
    dock._fm_sections.section_shown = lambda key: key != "filtering"
    chrome._follow_sections(dock)


def test_moving_a_row_beside_one_sent_home_moves_it(layout_editor):
    """Review: the index shown was applied to the layout, where the row sent home is still in FILTERING."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "filtering", 0)
    assert editor.finish()
    _hide_filtering(editor, dock)
    assert editor.positions()["module_m1"] == ["m1.w1", "m1.w2"]
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w1", "module_m1", 1)
    assert editor.positions()["module_m1"] == ["m1.w2", "m1.w1"]


def test_a_section_turned_off_is_no_destination(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    _hide_filtering(editor, dock)
    assert editor.begin_panel("module_m1")
    assert not editor.move_row("m1.w1", "filtering", 0)
    assert editor.is_editing("module_m1") and editor.host_of("m1.w1") == "module_m1"
    assert "filtering" not in editor.destinations("m1.w1")


def test_the_session_of_a_section_turned_off_ends_as_done(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    _hide_filtering(editor, dock)
    assert not editor.editing
    assert editor._state["rows"]["filtering"][1] == names[0]  # what it did is kept
