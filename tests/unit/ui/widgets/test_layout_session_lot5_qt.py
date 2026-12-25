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
    assert editor.selection.text().startswith("Select a row to move it.")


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


def _lent_to_filtering(editor, ctrl):
    """m1 with its second range (m1.w3), its first one (m1.w2) shown in FILTERING, whose session is open; m1 is live."""
    _with_a_second_range(ctrl)
    assert editor.begin_panel("module_m1") and editor.move_row("m1.w2", "filtering", 0) and editor.finish()
    assert editor.begin_panel("filtering")
    assert editor.host_of("m1.w2") == "filtering" and not editor.is_editing("module_m1")


def _ids(ctrl, module_id="m1"):
    return [row["id"] for module in ctrl.modules() if module["id"] == module_id for row in module["rows"]]


def test_a_lent_row_changed_in_the_session_of_the_panel_showing_it_is_put_back(layout_editor):
    """Left by #184: the session put back the panels it edited only, not the row m1 lends to FILTERING: Undo did
    nothing, Discard asked nothing and kept it."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _lent_to_filtering(editor, ctrl)
    low = _low(ctrl, "m1.w2")
    _set_low(ctrl, "m1.w2", 7)
    assert editor.changed() and len(editor.history.undo_stack) == 1
    editor.undo()
    assert _low(ctrl, "m1.w2") == low and not editor.changed()
    editor.redo()
    assert _low(ctrl, "m1.w2") == 7
    _set_low(ctrl, "m1.w3", 4)  # shown in m1, live: no change of the session
    assert editor.abandon() and not editor.editing
    assert _low(ctrl, "m1.w2") == low and _low(ctrl, "m1.w3") == 4


@pytest.mark.parametrize("widened", [False, True])
def test_a_lent_row_removed_in_the_session_of_the_panel_showing_it_comes_back_in_its_place(layout_editor, widened):
    editor, ctrl, state, project, dock, entries = layout_editor
    _lent_to_filtering(editor, ctrl)
    shown = editor.positions()["filtering"]
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert _ids(ctrl) == ["m1.w1", "m1.w3"] and editor.changed()
    assert not widened or editor.widen()  # the session opened to every panel: what it did before is still its own
    editor.undo()
    assert _ids(ctrl) == ["m1.w1", "m1.w2", "m1.w3"] and editor.positions()["filtering"] == shown
    editor.redo()
    assert _ids(ctrl) == ["m1.w1", "m1.w3"]
    assert editor.abandon()
    assert _ids(ctrl) == ["m1.w1", "m1.w2", "m1.w3"] and editor.positions()["filtering"] == shown


def test_a_lent_row_changed_then_the_session_opened_to_every_panel_is_put_back(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    _lent_to_filtering(editor, ctrl)
    low = _low(ctrl, "m1.w2")
    _set_low(ctrl, "m1.w2", 7)
    _set_low(ctrl, "m1.w3", 4)
    assert editor.widen() and editor.abandon()
    assert _low(ctrl, "m1.w2") == low and _low(ctrl, "m1.w3") == 4


def test_a_lent_row_changed_then_its_own_panel_joined_the_session_is_put_back(layout_editor):
    """The session follows a row to m1, which was live: what was set there meanwhile stays, not what the session did to
    the row m1 lends to the panel edited before."""
    editor, ctrl, state, project, dock, entries = layout_editor
    _lent_to_filtering(editor, ctrl)
    low = _low(ctrl, "m1.w2")
    _set_low(ctrl, "m1.w2", 7)
    _set_low(ctrl, "m1.w3", 4)
    assert editor.move_row("filtering.buffer", "module_m1", 0) and editor.is_editing("module_m1")
    assert editor.abandon()
    assert _low(ctrl, "m1.w2") == low and _low(ctrl, "m1.w3") == 4


@pytest.mark.parametrize("above", [False, True])
def test_the_zone_drawn_for_a_lent_row_comes_back_with_it(layout_editor, above):
    """The zone a panel keeps for a raster goes with the last widget of its duo that reads it: no widget shows this row,
    it went as a change of a live panel, and Discard gave the widget back without its zone (reviews of the follow-ups of
    #184). ``above``: the zone is kept by the upper half of the duo, as those drawn in one."""
    editor, ctrl, state, project, dock, entries = layout_editor
    raster = dict(layer_id="R", layer_name="Relief")
    holder = "m1"
    if above:
        holder = ctrl.create("Above", place="top", allow_empty=True)
        ctrl.set_mate(holder, "m1")
    modules = ctrl.modules()
    held = {module["id"]: module["rows"] for module in modules}
    held["m1"][1:] = [kinds.get("stat").make(dict(raster, id="m1.w2", kind="stat", title="relief", field=""))]
    held[holder].append(kinds.get("map_zone").make(
        dict(raster, id=holder + ".w3", kind="map_zone", title="", field=""),
        wkt="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))", area=1.0))
    ctrl.save(modules)
    start = ctrl.modules()
    assert holder + ".w3" in _ids(ctrl, holder)
    assert editor.begin() and editor.move_row("m1.w2", "filtering", 0) and editor.finish()
    assert editor.begin_panel("filtering")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert _ids(ctrl) == ["m1.w1"] and holder + ".w3" not in _ids(ctrl, holder)
    editor.undo()
    assert ctrl.modules() == start
    editor.redo()
    assert _ids(ctrl) == ["m1.w1"] and holder + ".w3" not in _ids(ctrl, holder)
    assert editor.abandon() and ctrl.modules() == start


def test_two_panels_that_lend_a_row_put_in_another_order_are_no_change_of_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.move_row("m2.w1", "filtering", 0)
    assert editor.finish() and editor.begin_panel("filtering")
    now = editor._snapshot()
    now["modules"].reverse()
    assert editor._session_lent(now) == editor._session_lent(editor._baseline) != {}


def test_the_choice_a_lent_chart_applied_during_the_session_stays_after_discard(layout_editor):
    """m1 is live and may filter while FILTERING, which shows its chart, is edited: what the pass wrote is on the layers,
    no session puts it back (the stamps of the panel already stayed)."""
    editor, _ctrl, *_rest = layout_editor
    chart = dict(id="m1.w2", kind="chart", layer_id="L", field="c", mode="categories")
    before = dict(id="m1", applied={}, applied_settings="0", rows=[chart])
    pick = dict(field="c", values=["A"])
    now = dict(before, applied={"L": "c"}, applied_settings="1", rows=[dict(chart, applied_pick=pick, title="A name")])
    kept = editor._carried(before, before, now, lambda _row: False, True)
    assert kept["rows"] == [dict(chart, applied_pick=pick)] and kept["applied_settings"] == "1"
    # The form of the chart gives it another condition, which takes its choice off: that is the session's
    form = dict(before, rows=[dict(chart, field="d")])
    held = dict(before, rows=[dict(chart, applied_pick=pick)])
    assert editor._carried(held, held, form, lambda _row: False, True) == held
    # Given its condition again by the form, without the choice: no pass ran, the layers hold it still
    assert editor._carried(held, before, dict(before, title="Named"), lambda _row: False, True) == dict(
        held, title="Named")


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
