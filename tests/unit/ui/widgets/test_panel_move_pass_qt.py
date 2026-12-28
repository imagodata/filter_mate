"""A widget given to another panel asks the passes of the panels that apply by themselves (follow-up of lot 6,
23/12/2026): the panel it left takes back its condition, the one it went to writes it, as after a split. Out of a
layout session at once, the one it left first; in one, at its end. Before, the condition of the widget stayed on the
layers of the panel it left, which no choice took back."""
import importlib
import types

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, free_ids, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
apply_plan = importlib.import_module(PKG + ".core.modules.apply_plan")  # no Qt in it


def _apply_all(ctrl, state, low=3):
    """Every panel applies by itself and holds what it applied; the range of n of m1 (m1.w2) chosen from ``low``."""
    for module in state.data:
        if module["id"] == "m1":
            module["rows"][1]["low"] = low
        module["auto"] = True
        module["applied_settings"] = apply_plan.settings(module)
    ctrl._sync(ctrl.modules())


@pytest.fixture
def applied(layout_editor):  # noqa: F811
    """m1 (a count m1.w1, a range of n m1.w2 chosen from 3) and Other, empty, both below and applying by themselves,
    each holding what it applied; the passes they start are noted, none run."""
    editor, ctrl, state, _project, _dock, _entries = layout_editor
    state.direct = True  # « Filter directly »: every panel applies by itself
    other = ctrl.create("Other", allow_empty=True)
    _apply_all(ctrl, state)
    ran = []
    ctrl.run = lambda module_id, command, auto=False, lot=None: ran.append((module_id, command, auto))
    return types.SimpleNamespace(editor=editor, ctrl=ctrl, state=state, other=other, ran=ran)


def _rows_of(state, module_id):
    return [row["kind"] for row in next(module for module in state.data if module["id"] == module_id)["rows"]]


def test_a_widget_moved_out_of_a_session_asks_the_pass_of_the_panel_it_left_then_of_the_one_it_went_to(applied):
    ctrl, other = applied.ctrl, applied.other
    assert not ctrl._auto
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert _rows_of(applied.state, "m1") == ["stat"] and _rows_of(applied.state, other) == ["range"]
    assert list(ctrl._auto) == ["m1", other] and ctrl._auto_timer.isActive()
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True), (other, "filter", True)]


def test_a_widget_that_chooses_nothing_moved_asks_no_pass(applied):
    ctrl = applied.ctrl
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(applied.other), "m1.w1", 0)  # the count: no condition
    assert _rows_of(applied.state, applied.other) == ["stat"]
    assert not ctrl._auto and not ctrl._deferred


def test_panels_that_wait_for_filter_ask_no_pass_when_a_widget_moves(applied):
    ctrl, state = applied.ctrl, applied.state
    ctrl.set_direct(False)
    assert not any(module.get("auto") for module in state.data)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(applied.other), "m1.w2", 0)
    assert _rows_of(state, applied.other) == ["range"] and not ctrl._auto and not ctrl._deferred


def test_a_move_refused_asks_no_pass(applied):
    ctrl, state = applied.ctrl, applied.state
    state.writable = False  # a project of a newer format: nothing moves
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(applied.other), "m1.w2", 0)
    assert _rows_of(state, "m1") == ["stat", "range"] and not ctrl._auto


def test_a_widget_that_chooses_removed_asks_the_pass_of_its_panel(applied):
    """Its condition went with it: the panel takes it back from its layers (asked nothing, it stayed there)."""
    ctrl = applied.ctrl
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert _rows_of(applied.state, "m1") == ["stat"] and list(ctrl._auto) == ["m1"] and ctrl._auto_timer.isActive()
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)]


def test_a_widget_that_chooses_nothing_removed_asks_no_pass(applied):
    ctrl = applied.ctrl
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w1")  # the count
    assert _rows_of(applied.state, "m1") == ["range"] and not ctrl._auto and not ctrl._deferred


def test_a_widget_removed_in_a_session_asks_the_pass_at_its_end_and_nothing_once_discarded(applied):
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    for ended in (editor.abandon, editor.finish):
        assert editor.begin_panel("module_m1")
        ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
        assert _rows_of(state, "m1") == ["stat"] and not ctrl._auto and list(ctrl._deferred) == ["m1"]
        ended()
    assert not ctrl._deferred and list(ctrl._auto) == ["m1"]  # Discard asked nothing, Done asks it
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)]


def _two_ranges(applied):
    """m1 with a second range of n (m1.w3, chosen from 4): a widget that chooses stays in it after m1.w2 goes."""
    ctrl, state = applied.ctrl, applied.state
    for module in state.data:
        if module["id"] == "m1":
            module["rows"].append(dict(module["rows"][1], id="m1.w3", title="n again", low=4))
    _apply_all(ctrl, state)


@pytest.mark.parametrize("session", [True, False])
def test_the_panel_a_widget_left_and_then_lost_another_one_still_passes_first(applied, session):
    """Put at the end each time it was asked, the panel left then losing another widget passed after the one the
    first went to, which then lost it (third review of the follow-ups of #162). In a session of every panel, and out
    of any before the pause of the pass ends (an agent that removes after a split)."""
    editor, ctrl, other = applied.editor, applied.ctrl, applied.other
    _two_ranges(applied)
    if session:
        assert editor.begin()
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w3")
    assert list(ctrl._deferred if session else ctrl._auto) == ["m1", other]
    if session:
        editor.finish()
    assert list(ctrl._auto) == ["m1", other]
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def test_a_split_then_a_widget_removed_from_the_panel_split_keeps_it_first(applied):
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    _two_ranges(applied)
    created = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w3")
    assert list(ctrl._deferred) == ["m1", created[0]]
    editor.finish()
    assert list(ctrl._auto) == ["m1", created[0]]


def _duo(applied):
    """« Above », empty, in a duo with m1 below it; both apply by themselves and hold what they applied."""
    ctrl, state = applied.ctrl, applied.state
    upper = ctrl.create("Above", place="top", allow_empty=True)
    ctrl.set_mate(upper, "m1")
    _apply_all(ctrl, state)
    return upper


def test_a_widget_given_to_the_other_half_of_a_duo_asks_the_passes_at_the_end_of_the_session(applied):
    """In a layout session no pass starts (``_auto_apply``): those of the move wait for its end, as a split's, and
    make one step of Undo."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    upper = _duo(applied)
    lots = []
    ctrl.run = lambda module_id, command, auto=False, lot=None: lots.append((module_id, lot))
    assert editor.begin_panel("module_" + upper)
    assert editor.move_row("m1.w2", "module_" + upper, 0)
    assert _rows_of(state, "m1") == ["stat"] and _rows_of(state, upper) == ["range"]
    assert not ctrl._auto and list(ctrl._deferred) == ["m1", upper]
    ctrl._auto_apply()  # the pause of a pass ends while the session lasts
    assert not lots
    editor.finish()
    assert not ctrl._deferred and list(ctrl._auto) == ["m1", upper]
    ctrl._auto_apply()
    assert [name for name, _lot in lots] == ["m1", upper]
    assert lots[0][1] is not None and lots[0][1] is lots[1][1]  # one gesture: one step for Undo


def test_a_move_of_a_session_taken_back_writes_nothing_at_its_end(applied, monkeypatch):
    """Discarded, the panels hold what they applied again: no pass, not even for a panel that holds nothing on its
    layers (review of lot 6: its pass ran all the same, as ``state_of`` says « none » for it)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied" if module.get("applied") else "none")
    upper = _duo(applied)
    assert editor.begin_panel("module_" + upper)
    assert editor.move_row("m1.w2", "module_" + upper, 0)
    assert set(ctrl._deferred) == {"m1", upper}
    editor.abandon()
    assert _rows_of(state, "m1") == ["stat", "range"] and not ctrl._deferred and not ctrl._auto
    ctrl._auto_apply()
    assert not applied.ran


def test_a_widget_that_chooses_nothing_given_in_a_session_applies_no_value_changed_there(applied):
    """A value changed in a session is never applied by itself, at its end either: moving a count, which changes
    nothing the panels write, does not apply it (review of lot 6)."""
    editor, ctrl = applied.editor, applied.ctrl
    upper = _duo(applied)
    assert editor.begin_panel("module_" + upper)
    row = dict(next(module for module in ctrl.modules() if module["id"] == "m1")["rows"][1], low=6)
    ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), row)
    ctrl._auto_apply()  # its pass, asked at once, does not start in the session
    assert not applied.ran and not ctrl._auto
    assert editor.move_row("m1.w1", "module_" + upper, 0)  # the count
    assert not ctrl._deferred
    editor.finish()
    ctrl._auto_apply()
    assert not applied.ran


def test_a_pass_already_waiting_in_the_panel_it_went_to_goes_after_that_of_the_panel_it_left(applied):
    """The one it left first, or the other panel keeps, as the base of its filter, the condition it writes itself:
    its « Unfilter » would leave it on the layer (review of lot 6)."""
    ctrl, other = applied.ctrl, applied.other
    waiting = {}
    ctrl._auto[other] = waiting  # its pass waits (FILTERING busy, a pass retried...), with the steps of its gesture
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._auto) == ["m1", other] and ctrl._auto["m1"] is waiting and ctrl._auto[other] is waiting
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def test_the_panel_it_left_passes_first_even_when_the_other_one_takes_its_targets_over(applied, monkeypatch):
    """Not the order of Filter of the bar (``apply_plan.pass_order``, a spatial filter that takes its targets over
    first): the panel it went to would start from the condition the one it left still held there, the same text,
    which the pass of that one then took off (two reviews of #162, by real passes, ``test_panel_pass``)."""
    from .test_module_tab_qt import controller_module
    ctrl, other = applied.ctrl, applied.other
    for module in (apply_plan, controller_module):  # the order of Filter, and the order of « Filter directly »
        monkeypatch.setattr(module, "takes_over", lambda rows: any(row["kind"] == "range" for row in rows))
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._auto) == ["m1", other]
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def test_the_panel_it_went_to_waits_behind_the_one_it_left_when_another_session_shows_a_widget_of_it(applied):
    """A widget of m1 shown in Third, whose session is open: m1 waits for its end, and the panel it went to waits
    behind it rather than pass first (review of lot 6)."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    third = ctrl.create("Third", allow_empty=True)
    _apply_all(ctrl, state)
    assert editor.begin() and editor.move_row("m1.w1", "module_" + third, 0) and editor.finish()  # the count lent
    assert ctrl._widget_host("m1", "m1.w1") == "module_" + third
    assert editor.begin_panel("module_" + third)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert not ctrl._auto and list(ctrl._deferred) == ["m1", other]
    ctrl._resume_auto()  # a choice saved meanwhile: the panel it went to is not edited, it waits all the same
    assert not ctrl._auto
    editor.finish()
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def test_a_session_opened_before_the_passes_of_a_move_makes_them_wait_for_its_end(applied):
    """Dropped, the panel it left kept the condition of the widget gone; the panel it went to waits behind it rather
    than pass first (two reviews of lot 6)."""
    editor, ctrl, other = applied.editor, applied.ctrl, applied.other
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._auto) == ["m1", other]
    assert editor.begin_panel("module_m1")  # within the pause of the pass, or while FILTERING holds it back
    ctrl._auto_apply()
    assert not applied.ran and list(ctrl._deferred) == ["m1", other]
    editor.finish()
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


@pytest.mark.parametrize("ended", ["finish", "abandon"])
def test_a_session_that_goes_on_in_another_panel_keeps_the_pass_of_the_one_it_left(applied, ended):
    """Left by #184: the session follows a row to another panel, and the pass of the one it left started at once;
    Discard then put its widget back, and the layers kept the condition of the change taken back."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    assert editor.begin() and editor.move_row("filtering.buffer", "module_m1", 0) and editor.finish()
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    assert editor.move_row("filtering.buffer", "module_" + other, 0)
    assert editor.is_editing("module_" + other) and not editor.is_editing("module_m1")
    assert list(ctrl._deferred) == ["m1"] and not ctrl._auto
    ctrl._auto_apply()
    assert not applied.ran
    getattr(editor, ended)()
    assert not ctrl._deferred and list(ctrl._auto) == (["m1"] if ended == "finish" else [])
    assert _rows_of(state, "m1") == (["stat"] if ended == "finish" else ["stat", "range"])


@pytest.mark.parametrize("ended", ["finish", "abandon"])
@pytest.mark.parametrize("session", ["its panel showing it", "its own, which followed it", "then followed to another"])
def test_a_widget_removed_where_another_panel_shows_it_asks_the_pass_at_the_end_of_the_session(applied, session, ended):
    """The range of m1 shown in FILTERING, removed there: Discard gives it back. The pass of m1 started at once, as no
    row left of m1 was edited, and Discard gave back a range whose condition was gone (review of the follow-ups of #184)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    assert editor.begin_panel("module_m1") and editor.move_row("m1.w2", "filtering", 0)  # the session follows it
    if session != "its own, which followed it":
        assert editor.finish() and editor.begin_panel("filtering")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    if session == "then followed to another":
        assert editor.move_row("filtering.buffer", "module_" + applied.other, 0)
    assert _rows_of(state, "m1") == ["stat"] and list(ctrl._deferred) == ["m1"] and not ctrl._auto
    getattr(editor, ended)()
    assert _rows_of(state, "m1") == (["stat"] if ended == "finish" else ["stat", "range"])
    assert not ctrl._deferred and list(ctrl._auto) == (["m1"] if ended == "finish" else [])


def test_a_widget_moved_out_of_a_panel_the_session_left_waits_with_it(applied):
    """m1 owes a pass and the session went on in Other: a widget moved from m1 to Third asks both, m1 first. Third passed
    at once, before m1, and lost the condition of the widget (review of the follow-ups of #184)."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    _two_ranges(applied)
    third = ctrl.create("Third", allow_empty=True)
    _apply_all(ctrl, state)
    assert editor.begin() and editor.move_row("filtering.buffer", "module_m1", 0) and editor.finish()
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w3")
    assert editor.move_row("filtering.buffer", "module_" + other, 0)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(third), "m1.w2", 0)
    ctrl._auto_apply()
    assert not applied.ran and list(ctrl._deferred) == ["m1", third]
    editor.finish()
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", third]


def test_the_panel_a_widget_went_to_waits_behind_the_one_it_left_when_a_session_asked_that_one_again(applied):
    """A widget moved from m1 to Other, then a session of m1 opened within the pause of the pass removes another one: m1
    waits for its end already, and Other behind it."""
    editor, ctrl, other = applied.editor, applied.ctrl, applied.other
    _two_ranges(applied)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._auto) == ["m1", other] and editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w3")
    ctrl._auto_apply()
    assert not applied.ran and list(ctrl._deferred) == ["m1", other]
    editor.finish()
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def _value(ctrl, module_id, index, **changes):
    return dict(next(module for module in ctrl.modules() if module["id"] == module_id)["rows"][index], **changes)


def test_a_choice_in_the_panel_it_went_to_waits_behind_the_panel_it_left(applied):
    """The passes of the move wait for the session of Third, which shows a widget of m1: a choice in the panel it
    went to, which is not edited, does not make it pass first (second review of lot 6)."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    third = ctrl.create("Third", allow_empty=True)
    _apply_all(ctrl, state)
    assert editor.begin() and editor.move_row("m1.w1", "module_" + third, 0) and editor.finish()  # the count lent
    assert editor.begin_panel("module_" + third)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._deferred) == ["m1", other]
    ctrl._row_changed(ctrl._generation, ctrl.tab(other), _value(ctrl, other, 0, low=5))
    ctrl._auto_apply()
    assert not applied.ran and list(ctrl._deferred) == ["m1", other]
    editor.finish()
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def test_a_pass_of_a_choice_is_still_dropped_by_a_session_opened_before_it(applied):
    """Only what a move or a split asked waits: a value changed then edited stays as the session leaves it."""
    editor, ctrl = applied.editor, applied.ctrl
    row = dict(next(module for module in ctrl.modules() if module["id"] == "m1")["rows"][1], low=6)
    ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), row)
    assert "m1" in ctrl._auto
    assert editor.begin_panel("module_m1")
    ctrl._auto_apply()
    editor.finish()
    ctrl._auto_apply()
    assert not applied.ran and not ctrl._deferred


def test_a_split_after_a_move_in_the_session_keeps_the_pass_the_move_asked(applied):
    """The split asked for m1 too: its entry no longer takes the place of that of the move, which stands when the
    split is undone (review of lot 6)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    for module in state.data:
        if module["id"] == "m1":
            module["rows"].append(dict(module["rows"][0], id="m1.w3", title="stat 2"))
    upper = _duo(applied)
    assert editor.begin_panel("module_" + upper)
    assert editor.move_row("m1.w2", "module_" + upper, 0)
    created = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w3"]}])
    editor.undo()  # the split taken back, the move kept
    assert _rows_of(state, "m1") == ["stat", "stat"] and _rows_of(state, upper) == ["range"]
    assert not any(module["id"] in created for module in ctrl.modules())
    editor.finish()
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", upper]


def _moved_then_deleted(applied):
    """In a session of every panel, m1.w2 given to Other (« Move to ▸ »), then Other deleted (it filters nothing
    yet)."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    assert editor.begin()
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._deferred) == ["m1", other]
    ctrl.delete(other)
    assert other not in {module["id"] for module in state.data} and editor.editing
    ctrl._resume_auto()  # a widget moved meanwhile: the panel gone may come back, m1 waits all the same
    assert list(ctrl._deferred) == ["m1", other] and not ctrl._auto
    return editor, ctrl, state, other


def test_a_panel_deleted_in_a_session_and_given_back_by_undo_keeps_its_pass_in_its_place(applied):
    """Dropped with the panel, its Undo gave it back without its pass: the widget it got wrote nothing (follow-up of
    #162)."""
    editor, ctrl, state, other = _moved_then_deleted(applied)
    editor.undo()
    assert _rows_of(state, other) == ["range"]
    editor.finish()
    assert list(ctrl._auto) == ["m1", other] and not ctrl._gone
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", other]


def test_a_panel_deleted_in_a_session_and_still_gone_at_its_end_asks_nothing(applied):
    editor, ctrl, _state, _other = _moved_then_deleted(applied)
    editor.finish()
    assert list(ctrl._auto) == ["m1"] and not ctrl._deferred and not ctrl._gone


def test_another_panel_given_the_id_of_one_deleted_in_the_session_does_not_take_its_pass(applied):
    editor, ctrl, _state, other = _moved_then_deleted(applied)
    free_ids()
    assert ctrl.create("New", allow_empty=True) == other
    assert other not in ctrl._deferred and [made for _was, made in ctrl._gone[other]] == [(other,)]  # kept aside
    editor.finish()
    assert list(ctrl._auto) == ["m1"] and not ctrl._gone


def test_the_panel_deleted_given_back_after_another_one_took_its_id_keeps_its_pass(applied):
    """Deleted, a panel made with its id, both taken back by Undo: the one given back finds the pass of the widget it
    got (third review of #162: it was dropped when the other one took the id)."""
    editor, ctrl, state, other = _moved_then_deleted(applied)
    free_ids()
    assert ctrl.create("New", allow_empty=True) == other
    editor.undo()  # the panel made goes
    assert other not in {module["id"] for module in state.data} and other in ctrl._gone
    editor.undo()  # the panel deleted comes back, with the widget it got
    assert _rows_of(state, other) == ["range"] and not ctrl._gone
    editor.finish()
    assert list(ctrl._auto) == ["m1", other]


def test_a_panel_deleted_in_a_session_of_another_panel_holds_none_behind_it(applied):
    """The Undo of a session of some panels gives back none deleted (``LayoutEditor._restore_snapshot``): its pass
    goes with it, and the panel asked after it does not wait for the end of the session (third review of #162)."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    third = ctrl.create("Third", allow_empty=True)
    _apply_all(ctrl, state)
    assert editor.begin() and editor.move_row("m1.w1", "module_" + third, 0) and editor.finish()  # the count lent
    assert editor.begin_panel("module_" + third)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    assert list(ctrl._deferred) == ["m1", other]
    ctrl.delete("m1")
    assert editor.editing and "m1" not in ctrl._deferred and not ctrl._gone
    ctrl._resume_auto()  # a widget moved in the session, say
    assert list(ctrl._auto) == [other] and not ctrl._deferred


def test_a_panel_a_split_made_deleted_in_the_session_and_given_back_by_undo_keeps_its_pass(applied):
    """True of a split as of a move (follow-up of #162)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    for module in state.data:
        if module["id"] == "m1":
            module["rows"].append(dict(module["rows"][0], id="m1.w3", title="stat 2"))
    _apply_all(ctrl, state)
    assert editor.begin()
    created = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    assert list(ctrl._deferred) == ["m1", created[0]]
    ctrl.delete(created[0])
    editor.undo()
    editor.finish()
    assert list(ctrl._auto) == ["m1", created[0]]


def _split_then_deleted(applied):
    """In a session, the range of m1 split off, and the panel made deleted: its condition is of no panel."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    assert editor.editing and list(ctrl._deferred) == ["m1", created]
    ctrl.delete(created)
    assert created not in {module["id"] for module in state.data} and _rows_of(state, "m1") == ["stat"]
    return editor, ctrl, state, created


def test_a_panel_split_takes_back_the_condition_that_went_with_a_panel_made_then_deleted(applied):
    """The panel split asked its pass for the panels made alone: with none left at the end of the session, the
    condition of the widget stayed on its layers, which no panel held any more (follow-up of #176)."""
    editor, ctrl, _state, _created = _split_then_deleted(applied)
    editor.finish()
    assert list(ctrl._auto) == ["m1"] and not ctrl._deferred
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)]


@pytest.mark.parametrize("steps", [1, 2])
def test_a_panel_split_then_its_part_deleted_both_taken_back_asks_what_is_there(applied, steps):
    """The deletion undone, both panels ask; the split undone too, nothing: the panel holds what it applied."""
    editor, ctrl, state, created = _split_then_deleted(applied)
    for _step in range(steps):
        editor.undo()
    assert _rows_of(state, "m1") == (["stat"] if steps == 1 else ["stat", "range"])
    editor.finish()
    assert list(ctrl._auto) == (["m1", created] if steps == 1 else []) and not ctrl._deferred


def test_a_panel_split_then_its_part_deleted_both_redone_asks_its_pass(applied):
    editor, ctrl, state, _created = _split_then_deleted(applied)
    for step in (editor.undo, editor.undo, editor.redo, editor.redo):
        step()
    assert _rows_of(state, "m1") == ["stat"] and len(state.data) == 2
    editor.finish()
    assert list(ctrl._auto) == ["m1"]


def _unapplied_choice(ctrl):
    """A value of m1 changed in the session, its pause over: saved, applied by no pass."""
    ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), _value(ctrl, "m1", 1, low=5))
    ctrl._auto_apply()
    changed = next(module for module in ctrl.modules() if module["id"] == "m1")
    assert changed["rows"][1]["low"] == 5 and changed["applied_settings"] != apply_plan.settings(changed)
    assert not ctrl._auto


@pytest.mark.parametrize("deleted", [True, False])
@pytest.mark.parametrize("ended", ["discard", "undo", "undo then a value"])
def test_a_split_taken_back_applies_no_value_left_unapplied(applied, deleted, ended):
    """A split taken back asks nothing, its part deleted or not: a value a session left unapplied, before the split or
    after it was undone, waits for the next choice (review of 24/12/2026: Discard filtered the layers)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    if ended != "undo then a value":
        assert editor.begin()
        _unapplied_choice(ctrl)
        editor.finish()
        assert not ctrl._auto
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    if deleted:
        ctrl.delete(created)
    if ended == "discard":
        editor.abandon()
    else:
        for _step in range(2 if deleted else 1):
            editor.undo()
        if ended != "undo":
            _unapplied_choice(ctrl)
        editor.finish()
    assert _rows_of(state, "m1") == ["stat", "range"]
    assert not ctrl._auto and not ctrl._deferred


@pytest.mark.parametrize("deleted", [True, False])
def test_a_panel_made_with_the_id_of_the_part_of_a_split_taken_back_asks_nothing_for_it(applied, deleted):
    editor, ctrl = applied.editor, applied.ctrl
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    editor.undo()
    free_ids()
    assert ctrl.create("New", allow_empty=True) == created
    if deleted:
        ctrl.delete(created)
    _unapplied_choice(ctrl)
    editor.finish()
    assert not ctrl._auto and not ctrl._deferred


@pytest.mark.parametrize("deleted", [True, False])
@pytest.mark.parametrize("comes", ["made", "moved in"])
def test_another_widget_with_the_id_of_the_one_split_off_leaves_the_pass_asked(applied, deleted, comes):
    """A range of the same field, that chooses nothing, added where the one split off was: it takes its id, and is not
    the widget given back (review of 24/12/2026: the pass was lost, the condition stayed on the layers)."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    fresh = dict(_value(ctrl, "m1", 1, low=None), id=other + ".w1")
    if comes == "moved in":
        ctrl.save(model.with_row(ctrl.modules(), other, fresh))
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    if deleted:
        ctrl.delete(created)
    if comes == "moved in":
        ctrl.move_row(ctrl._generation, ctrl.tab(other), ctrl.tab("m1"), other + ".w1", 1)
    else:
        ctrl.save(model.with_row(ctrl.modules(), "m1", dict(fresh, id="m1.w2")))
    assert [row["id"] for row in ctrl.modules()[0]["rows"]] == ["m1.w1", "m1.w2"]
    editor.finish()
    assert list(ctrl._auto) == (["m1"] if deleted else ["m1", created])


@pytest.mark.parametrize("then", ["removed", "another field", "another layer"])
def test_a_widget_given_back_by_undo_then_changed_is_no_longer_of_the_split(applied, then):
    """The count split off, given back by Undo, then removed or changed: it chose nothing, and a value left unapplied
    before is not applied for it (review of 24/12/2026)."""
    editor, ctrl = applied.editor, applied.ctrl
    assert editor.begin()
    _unapplied_choice(ctrl)
    editor.finish()
    ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w1"]}])
    editor.undo()
    if then == "removed":
        ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w1")
    else:
        before = ctrl.modules()
        change = {"field": "z", "aggregate": "mean"} if then == "another field" else {"layer_id": "M", "layer_name": "M"}
        ctrl.save(model.with_row(before, "m1", _value(ctrl, "m1", 0, **change)))
        ctrl.ask_moved(before, "m1")
    editor.finish()
    assert not ctrl._auto and not ctrl._deferred


@pytest.mark.parametrize("deleted", [True, False])
@pytest.mark.parametrize("then", ["a value", "undone", "taken again"])
def test_a_widget_split_off_then_given_back_by_hand(applied, deleted, then):
    """The panel holds what it applied again: nothing to write, and a value changed after it stays unapplied. The move
    back undone, or made again the other way, the panel is without its widget: its pass is asked."""
    editor, ctrl, state, other = applied.editor, applied.ctrl, applied.state, applied.other
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    ctrl.move_row(ctrl._generation, ctrl.tab(created), ctrl.tab("m1"), created + ".w1", 1)
    assert _rows_of(state, "m1") == ["stat", "range"]
    if then == "undone":
        editor.undo()
    if deleted:
        ctrl.delete(created)
    if then == "a value":
        _unapplied_choice(ctrl)
    elif then == "taken again":
        ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    editor.finish()
    assert list(ctrl._auto) == {"a value": [], "undone": ["m1"] if deleted else ["m1", created],
                                "taken again": ["m1", other]}[then]


@pytest.mark.parametrize("ended", ["discard", "undo", "done"])
def test_a_widget_added_in_the_session_then_split_off_asks_nothing_for_the_panel_split(applied, ended):
    """The panel applied nothing for it, and neither Discard nor Undo gives it back there: a value left unapplied before
    is not applied for it (review of 24/12/2026: Discard filtered the layers)."""
    editor, ctrl = applied.editor, applied.ctrl
    assert editor.begin()
    _unapplied_choice(ctrl)
    editor.finish()
    assert editor.begin()
    ctrl.save(model.with_row(ctrl.modules(), "m1", dict(_value(ctrl, "m1", 1, low=None), id="m1.w3")))
    ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w3"]}])
    if ended == "discard":
        editor.abandon()
    else:
        while ended == "undo" and editor.history.undo_stack:
            editor.undo()
        editor.finish()
    assert not ctrl._auto and not ctrl._deferred


@pytest.mark.parametrize("ended", ["discard", "undo"])
def test_a_split_then_another_widget_with_its_id_all_taken_back_asks_nothing(applied, ended):
    """The panel ends the session as it began it: the value left unapplied before waits for the next choice."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    assert editor.begin()
    _unapplied_choice(ctrl)
    editor.finish()
    blank = dict(_value(ctrl, "m1", 1, low=None))
    ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    ctrl.save(model.with_row(ctrl.modules(), "m1", blank))
    if ended == "discard":
        editor.abandon()
    else:
        while editor.history.undo_stack:
            editor.undo()
        editor.finish()
    assert _rows_of(state, "m1") == ["stat", "range"] and not ctrl._auto and not ctrl._deferred


@pytest.mark.parametrize("then", ["done", "part deleted", "split undone"])
def test_a_pass_owed_before_the_session_of_a_split_is_not_lost_with_it(applied, then):
    """A widget that chooses removed, then the panel split before its pass starts: the split of a count, that waits in the
    session for nothing, took the pass with it (review of 24/12/2026)."""
    editor, ctrl = applied.editor, applied.ctrl
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    ctrl.save(model.with_row(ctrl.modules(), "m1", dict(_value(ctrl, "m1", 0), id="m1.w3")))
    assert list(ctrl._auto) == ["m1"]
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w1"]}])
    ctrl._auto_apply()
    assert not applied.ran
    if then == "part deleted":
        ctrl.delete(created)
    elif then == "split undone":
        editor.undo()
    editor.finish()
    assert "m1" in ctrl._auto and not ctrl._deferred


@pytest.mark.parametrize("deleted", [True, False])
def test_a_choice_cleared_in_a_session_before_leaves_the_layers_once_its_widget_is_split_off(applied, deleted):
    """Cleared in a session, it was applied by no pass: the layers still hold it, and the panel split, without that
    widget, has nothing left to take it back with (review of 24/12/2026)."""
    editor, ctrl = applied.editor, applied.ctrl
    assert editor.begin()
    ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), _value(ctrl, "m1", 1, low=0))
    ctrl._auto_apply()
    editor.finish()
    assert not ctrl._auto
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    if deleted:
        ctrl.delete(created)
    editor.finish()
    assert "m1" in ctrl._auto


def test_a_panel_with_a_widget_this_version_does_not_know_is_split(applied):
    """Kept as the project wrote it, whatever its field is (review of 24/12/2026: ``TypeError``)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    state.data[0]["rows"].append({"id": "m1.w3", "kind": "future", "layer_id": "L", "field": ["a", "b"], "title": "F"})
    ctrl._sync(ctrl.modules())
    created, = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    editor.finish()
    assert list(ctrl._auto) == ["m1", created]


def test_a_panel_split_then_its_part_deleted_discarded_asks_nothing(applied):
    editor, ctrl, state, _created = _split_then_deleted(applied)
    editor.abandon()
    assert _rows_of(state, "m1") == ["stat", "range"] and not ctrl._auto and not ctrl._deferred


def test_a_pass_of_the_panel_left_asked_again_stays_first_and_owed(applied):
    """Not ready (a layer FilterMate has not read yet): asked again, before the panel it went to, and still owed
    (second review of lot 6)."""
    editor, ctrl, other = applied.editor, applied.ctrl, applied.other
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    marker, started = object(), []

    def starting(module_id, command, auto=False, lot=None):
        started.append(module_id)
        ctrl._pass, ctrl._feedback = marker, types.SimpleNamespace(cancel=lambda: None)
    ctrl.run = starting
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(other), "m1.w2", 0)
    ctrl._auto_apply()
    assert started == ["m1"]
    report = types.SimpleNamespace(error="not read", reason=(panel_pass.NOT_READY, "L"), skipped={}, stages=None,
                                   replaced=None)
    ctrl._pass_done(marker, ctrl._generation, "m1", ctrl.tab("m1"), report, auto=True)
    assert list(ctrl._auto) == ["m1", other] and ctrl._owed == {"m1", other}
    assert editor.begin_panel("module_m1")  # a session opened before it is asked again: at its end
    ctrl._auto_apply()
    assert started == ["m1"] and list(ctrl._deferred) == ["m1", other]
    editor.finish()


def test_the_follower_of_a_failed_pass_owes_nothing_more(applied, monkeypatch):
    """Its pass dropped with the one it followed, it is no longer owed: a value changed later in its session stays
    unapplied at its end (second review of lot 6)."""
    editor, ctrl = applied.editor, applied.ctrl
    upper = _duo(applied)
    monkeypatch.setattr(ctrl, "_followers", lambda module_id: [upper] if module_id == "m1" else [])
    calls = []

    def failing(module_id, command, auto=False, lot=None):
        calls.append(module_id)
        ctrl._feedback = types.SimpleNamespace(cancel=lambda: None)  # under way
    ctrl.run = failing
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(upper), "m1.w2", 0)  # out of any session
    assert list(ctrl._auto) == ["m1", upper] and ctrl._owed == {"m1", upper}
    ctrl._auto_apply()
    assert calls == ["m1"] and ctrl._following == {upper}
    ctrl._release(failed=True)
    assert upper not in ctrl._auto and upper not in ctrl._owed
    ctrl.run = lambda module_id, command, auto=False, lot=None: applied.ran.append((module_id, command, auto))
    assert editor.begin_panel("module_" + upper)
    ctrl._row_changed(ctrl._generation, ctrl.tab(upper), _value(ctrl, upper, 0, low=7))
    ctrl._auto_apply()
    editor.finish()
    ctrl._auto_apply()
    assert not applied.ran


def test_the_passes_a_split_asks_in_a_session_are_one_step_of_undo(applied):
    """Released together at the end of the session, as those of a move (``_resume_auto``)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    for module in state.data:
        if module["id"] == "m1":
            module["rows"].append(dict(module["rows"][0], id="m1.w3", title="stat 2"))
    _apply_all(ctrl, state)
    lots = []
    ctrl.run = lambda module_id, command, auto=False, lot=None: lots.append((module_id, lot))
    created = ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])
    editor.finish()
    ctrl._auto_apply()
    assert [name for name, _lot in lots] == ["m1", created[0]]
    assert lots[0][1] is not None and lots[0][1] is lots[1][1]


@pytest.fixture
def real_passes(applied, monkeypatch):
    """``applied`` with the real ``run`` and the fake PanelPass of test_module_tab_qt."""
    from .test_module_tab_qt import _Feedback, _Pass, controller_module
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    monkeypatch.setattr(panel_pass, "PanelPass", _Pass)
    monkeypatch.setattr(controller_module, "QgsFeedback", _Feedback)
    _Pass.made.clear()
    del applied.ctrl.run
    dock = applied.ctrl._dock
    dock._filtering_in_progress = dock._plugin_busy = False
    return applied, _Pass


def test_a_pass_refused_at_once_drops_its_follower_without_an_error(real_passes, monkeypatch):
    """A layer in editing: PanelPass.start reports at once, the follower already asked is dropped while the passes
    are being started; it was read again from their list and raised a KeyError (second review of lot 6)."""
    applied, fake = real_passes
    ctrl = applied.ctrl
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    upper = _duo(applied)
    monkeypatch.setattr(ctrl, "_followers", lambda module_id: [upper] if module_id == "m1" else [])

    def refused(self):
        self.on_done(types.SimpleNamespace(error="editing", reason=(panel_pass.EDITING, "L"), skipped={},
                                           stages=None, replaced=None, applied={}, settings=None))
        return True
    monkeypatch.setattr(fake, "start", refused)
    ctrl.move_row(ctrl._generation, ctrl.tab("m1"), ctrl.tab(upper), "m1.w2", 0)  # out of any session
    assert list(ctrl._auto) == ["m1", upper]
    ctrl._auto_apply()
    assert not ctrl._auto and not ctrl._owed


# --- whose pass it is: a layer protected from the agent is not from its owner (27/12/2026) ---------------------------

@pytest.fixture
def protecting(real_passes, monkeypatch):
    """``real_passes``, a layer protected from the agent, m1 with two ranges: the ids given to each pass started."""
    applied, fake = real_passes
    _two_ranges(applied)
    protected_layers = importlib.import_module(PKG + ".adapters.agent.protected_layers")
    stored = {"ids": ["Numbers"]}

    def read_ids(project=None, strict=False):
        if stored["ids"] is None:
            raise ValueError("the layers protected from the agent cannot be read in this project")
        return stored["ids"]
    monkeypatch.setattr(protected_layers, "read_ids", read_ids)

    def ended(**report):
        """The pass under way reports; the ids it was given."""
        run = fake.made[-1]
        run.running = False
        run.on_done(types.SimpleNamespace(**{**dict(
            error="", reason=(), skipped={}, stages=None, replaced=None, applied={}, settings=None, charts=None, done=[]),
            **report}))
        return run.protected
    told = []  # what the agent reads with the next request
    monkeypatch.setattr(applied.ctrl._dock, "_agent_chat", types.SimpleNamespace(_settings_outcomes=told), raising=False)
    return types.SimpleNamespace(ctrl=applied.ctrl, state=applied.state, applied=applied, made=fake.made, stored=stored,
                                 ended=ended, told=told)


def _agent_removes_a_range(protecting):
    """The agent removes the second range of m1, as remove_widget does."""
    ctrl = protecting.ctrl
    before = ctrl.modules()
    ctrl.save(model.without_row(before, "m1.w3"))
    ctrl.ask_moved(before, "m1", hold=True)


def _chosen_by_the_user(protecting, low):
    ctrl = protecting.ctrl
    ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), _value(ctrl, "m1", 1, low=low))


def test_a_pass_the_agent_asked_is_told_the_protected_layers_and_one_of_the_user_is_not(protecting):
    ctrl = protecting.ctrl
    ctrl.begin_turn()
    _agent_removes_a_range(protecting)
    assert ctrl.release_turn()
    ctrl._auto_apply()
    assert len(protecting.made) == 1 and protecting.ended() == {"Numbers"}
    _chosen_by_the_user(protecting, 6)
    ctrl._auto_apply()
    assert len(protecting.made) == 2 and protecting.ended() == frozenset()
    ctrl.run("m1", "filter")
    assert len(protecting.made) == 3 and protecting.ended() == frozenset()


def test_a_pass_the_user_asks_after_the_agent_is_the_user_s(protecting):
    ctrl = protecting.ctrl
    ctrl.begin_turn()
    _agent_removes_a_range(protecting)
    _chosen_by_the_user(protecting, 6)
    ctrl._auto_apply()
    assert protecting.ended() == frozenset()


def test_a_pass_the_agent_asked_out_of_a_turn_is_told_the_protected_layers(protecting):
    _agent_removes_a_range(protecting)  # a recipe, a script: nothing is held
    protecting.ctrl._auto_apply()
    assert protecting.ended() == {"Numbers"}


def test_a_pass_refused_for_a_protected_layer_says_it_and_filter_of_the_user_applies_it(protecting):
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    ctrl = protecting.ctrl
    _agent_removes_a_range(protecting)
    ctrl._auto_apply()
    protecting.ended(error="x", reason=(panel_pass.PROTECTED, "Numbers"))
    assert ctrl.tab("m1")._status.text() == ("The agent cannot filter the layers you protected from it: Numbers. "
                                            "Click Filter to do it yourself.")
    assert not ctrl._auto and not ctrl._by_agent, "it does not come back by itself"
    assert len(protecting.told) == 1 and '["Numbers"], protected from you' in protecting.told[0]
    ctrl.run("m1", "filter")
    assert protecting.ended() == frozenset()
    assert len(protecting.told) == 1  # what the user does says nothing to the agent


def test_a_linked_layer_protected_from_the_agent_is_left_with_its_reason(protecting):
    """28/12/2026: « Left as they are: Roads » did not say why, and the agent was told nothing."""
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    ctrl = protecting.ctrl
    _agent_removes_a_range(protecting)
    ctrl._auto_apply()
    protecting.ended(skipped={"Roads": panel_pass.LINKED_PROTECTED})
    assert ctrl.tab("m1")._status.text() == "Not filtered with the others, protected from the agent: Roads"
    assert len(protecting.told) == 1 and "but not [\"Roads\"]" in protecting.told[0]


def test_a_pass_asked_again_while_a_layer_is_not_read_stays_the_agent_s(protecting):
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    ctrl = protecting.ctrl
    _agent_removes_a_range(protecting)
    ctrl._auto_apply()
    protecting.ended(error="x", reason=(panel_pass.NOT_READY, "Numbers"))
    assert list(ctrl._auto) == ["m1"]
    ctrl._auto_apply()
    assert len(protecting.made) == 2 and protecting.ended() == {"Numbers"}


def test_the_panel_that_follows_a_pass_of_the_agent_is_told_the_protected_layers_too(protecting, monkeypatch):
    ctrl = protecting.ctrl
    upper = _duo(protecting.applied)
    monkeypatch.setattr(ctrl, "_followers", lambda module_id: [upper] if module_id == "m1" else [])
    _agent_removes_a_range(protecting)
    ctrl._auto_apply()
    assert protecting.ended() == {"Numbers"} and list(ctrl._auto) == [upper]
    ctrl._auto_apply()
    assert protecting.made[-1].module["id"] == upper and protecting.ended() == {"Numbers"}
    _chosen_by_the_user(protecting, 6)  # in the first panel: both passes are the user's
    ctrl._auto_apply()
    assert protecting.ended() == frozenset()
    ctrl._auto_apply()
    assert protecting.made[-1].module["id"] == upper and protecting.ended() == frozenset()


def test_protected_layers_that_cannot_be_read_stop_the_pass_of_the_agent_alone(protecting):
    ctrl = protecting.ctrl
    protecting.stored["ids"] = None
    _agent_removes_a_range(protecting)
    ctrl._auto_apply()
    assert not protecting.made and ctrl._feedback is None
    assert ctrl.tab("m1")._status.text() == ("The layers protected from the agent could not be read. Click Filter to do "
                                            "it yourself.")
    assert ["could not be read" in said for said in protecting.told] == [True]
    ctrl.run("m1", "filter")
    assert len(protecting.made) == 1 and protecting.ended() == frozenset()


def test_filter_directly_ticked_by_the_agent_passes_as_the_agent(protecting):
    ctrl, state = protecting.ctrl, protecting.state
    ctrl.set_direct(False)
    next(module for module in state.data if module["id"] == "m1")["rows"][1]["low"] = 5  # a choice that waits
    ctrl._sync(ctrl.modules())
    ctrl.begin_turn()
    ctrl.set_direct(True, hold=True)
    assert ctrl.release_turn()
    ctrl._auto_apply()
    assert protecting.ended() == {"Numbers"}


def _filter_clicked(protecting, _monkeypatch):
    protecting.ctrl.run("m1", "filter")
    assert protecting.ended() == frozenset()


def _changed_back(protecting, monkeypatch):
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, _project: "applied")
    ctrl = protecting.ctrl
    held = next(module for module in ctrl.modules() if module["id"] == "m1")
    ctrl.save(model.with_module(ctrl.modules(), dict(held, applied_settings=apply_plan.settings(held))))
    ctrl._auto_apply()
    assert not protecting.made


def _canceled(protecting, _monkeypatch):
    protecting.ctrl._feedback = types.SimpleNamespace(cancel=lambda: None)
    protecting.ctrl._release(canceled=True)


def _failed_before_it(protecting, _monkeypatch):
    protecting.ctrl._following.add("m1")  # it follows the pass of another panel, which fails
    protecting.ctrl._feedback = types.SimpleNamespace(cancel=lambda: None)
    protecting.ctrl._release(failed=True)


def _directly_off(protecting, _monkeypatch):
    protecting.ctrl.set_direct(False)
    protecting.state.direct = True  # ticked again: a panel that waits asks its pass then, one that does not asks none


def _project_closing(protecting, _monkeypatch):
    protecting.ctrl._turn_held.add("m1")
    protecting.ctrl.release_turn(start=False)


@pytest.mark.parametrize("dropped", [
    _filter_clicked, _changed_back, _canceled, _failed_before_it, _directly_off, _project_closing])
def test_a_pass_of_the_agent_that_does_not_run_leaves_no_mark(protecting, monkeypatch, dropped):
    """28/12/2026: the mark stayed, and the next pass of the panel, asked by the user, was refused the layers protected
    from the agent (« The agent cannot filter the layers you protected from it », for a gesture of its owner)."""
    ctrl, editor = protecting.ctrl, protecting.applied.editor
    _agent_removes_a_range(protecting)
    assert ctrl._by_agent == {"m1"}
    dropped(protecting, monkeypatch)
    assert not ctrl._auto and not ctrl._by_agent
    passes = len(protecting.made)
    assert editor.begin_panel("module_m1")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")
    editor.finish()
    ctrl._auto_apply()
    assert len(protecting.made) == passes + 1 and protecting.ended() == frozenset()


def _widget_removed(ctrl):
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w2")


def _panel_split(ctrl):
    ctrl.split("m1", parts=[{"title": "Apart", "widgets": ["m1.w2"]}])


@pytest.mark.parametrize("gesture, protected", [(None, {"Numbers"}), (_widget_removed, frozenset()),
                                                (_panel_split, frozenset())])
def test_what_the_user_changes_in_a_session_is_theirs_though_a_pass_of_the_agent_waited_there(protecting, gesture,
                                                                                            protected):
    ctrl, editor = protecting.ctrl, protecting.applied.editor
    _agent_removes_a_range(protecting)
    assert editor.begin()  # a session opened before the pass starts: it waits for its end
    ctrl._auto_apply()
    assert not protecting.made and list(ctrl._deferred) == ["m1"]
    if gesture is not None:
        gesture(ctrl)
    editor.finish()
    ctrl._auto_apply()
    assert protecting.made[-1].module["id"] == "m1" and protecting.ended() == protected


def test_a_panel_given_back_by_undo_finds_the_pass_of_the_agent_that_waited_there(protecting):
    ctrl, editor = protecting.ctrl, protecting.applied.editor
    _agent_removes_a_range(protecting)
    assert editor.begin()
    ctrl._auto_apply()
    ctrl.delete("m1")
    editor.undo()
    editor.finish()
    ctrl._auto_apply()
    assert protecting.ended() == {"Numbers"}


# --- a widget changed in its place (review of #176) -------------------------------------------------------------------

from .test_panel_inline_edit_qt import inline_panel  # noqa: E402,F401 - fixture
from .test_widget_edit_lock_qt import widget_dialogs  # noqa: E402,F401 - fixture


@pytest.fixture
def formed(inline_panel):  # noqa: F811
    """The panel of the forms (m1: a count, a range of depth on Zones chosen from 3), applying by itself and holding
    what it applied; the passes it starts are noted, none run."""
    editor, ctrl, state, _project, _dock, _entries, _dialogs = inline_panel
    state.direct = True
    _apply_all(ctrl, state)
    ran = []
    ctrl.run = lambda module_id, command, auto=False, lot=None: ran.append((module_id, command, auto))
    return types.SimpleNamespace(editor=editor, ctrl=ctrl, state=state, ran=ran)


def _range_of(state):
    return next(module for module in state.data if module["id"] == "m1")["rows"][1]


@pytest.mark.parametrize("ended", ["finish", "abandon"])
def test_a_widget_whose_form_changes_its_condition_asks_the_pass_of_its_panel_at_the_end_of_the_session(formed, ended):
    """Its form reads another layer: the panel takes back the range of depth it wrote on Zones, at the end of the
    session of the form; Discard asks nothing. Asked nothing, the range stayed on Zones until the next choice."""
    editor, ctrl, state = formed.editor, formed.ctrl, formed.state
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w2")
    form.layer.setCurrentIndex(form.layer.findData("Numbers"))
    ctrl._inline.flush()
    assert _range_of(state)["layer_id"] == "Numbers" and not ctrl._auto and list(ctrl._deferred) == ["m1"]
    getattr(editor, ended)()
    assert not ctrl._deferred and list(ctrl._auto) == (["m1"] if ended == "finish" else [])
    ctrl._auto_apply()
    assert formed.ran == ([("m1", "filter", True)] if ended == "finish" else [])


@pytest.mark.parametrize("ended", ["finish", "abandon"])
def test_the_form_of_a_widget_shown_in_another_panel_is_taken_back_with_the_session_of_that_panel(formed, ended):
    """The range of m1 shown in FILTERING, whose session is open: Discard gives its settings back and asks nothing."""
    editor, ctrl, state = formed.editor, formed.ctrl, formed.state
    assert editor.begin() and editor.move_row("m1.w2", "filtering", 0) and editor.finish()
    assert editor.begin_panel("filtering")
    form = ctrl._inline.form("m1.w2")
    form.layer.setCurrentIndex(form.layer.findData("Numbers"))
    ctrl._inline.flush()
    assert _range_of(state)["layer_id"] == "Numbers" and list(ctrl._deferred) == ["m1"]
    getattr(editor, ended)()
    assert _range_of(state)["layer_id"] == ("Numbers" if ended == "finish" else "Zones")
    assert not ctrl._deferred and list(ctrl._auto) == (["m1"] if ended == "finish" else [])


def test_a_widget_renamed_by_its_form_asks_no_pass(formed):
    editor, ctrl = formed.editor, formed.ctrl
    assert editor.begin_panel("module_m1")
    ctrl._inline.form("m1.w2").title.setText("Depth")
    ctrl._inline.flush()
    assert _range_of(formed.state)["title"] == "Depth" and not ctrl._deferred
    editor.finish()
    assert not ctrl._auto and not formed.ran


@pytest.mark.parametrize("ask", [True, False])
def test_a_widget_changed_in_its_place_out_of_a_session_asks_the_pass_of_its_panel_at_once(formed, ask):
    """``save_widget`` out of any session (a form retried); ``ask`` False asks none (set_widget of the agent asks its
    pass now, held for the end of its turn: ``test_set_widget_of_the_agent_asks_its_pass_for_the_end_of_its_turn``)."""
    ctrl, state = formed.ctrl, formed.state
    row = ctrl.save_widget("m1", dict(kind="range", layer="Numbers", field="count"), "m1.w2", ask=ask)
    assert row["id"] == "m1.w2" and _range_of(state)["layer_id"] == "Numbers" and not ctrl._deferred
    assert list(ctrl._auto) == (["m1"] if ask else []) and ctrl._auto_timer.isActive() is ask
    ctrl._auto_apply()
    assert formed.ran == ([("m1", "filter", True)] if ask else [])


def _unapplied(formed, low=6):
    """m1 holds a value it did not apply (a choice made then a session opened before its pass): its range from 6, its
    layers from 3."""
    _range_of(formed.state)["low"] = low
    formed.ctrl._sync(formed.ctrl.modules())
    module = next(item for item in formed.state.data if item["id"] == "m1")
    assert module["applied_settings"] != apply_plan.settings(module)


def test_a_form_kept_asks_the_pass_though_its_panel_held_a_value_left_unapplied(formed):
    """The session changed the conditions of the panel: its pass applies it whole, the value left unapplied with it
    (as a move, #162)."""
    editor, ctrl = formed.editor, formed.ctrl
    _unapplied(formed)
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w2")
    form.layer.setCurrentIndex(form.layer.findData("Numbers"))
    ctrl._inline.flush()
    editor.finish()
    assert list(ctrl._auto) == ["m1"]


def test_a_pass_that_cannot_be_asked_leaves_the_form_saved(formed, monkeypatch):
    """The widget is written: a pass that cannot be asked is logged, never said as a save that failed (the form then
    kept the write as pending, and Retry refused it)."""
    editor, ctrl, state = formed.editor, formed.ctrl, formed.state
    assert editor.begin_panel("module_m1")

    def refused(*_args):
        raise RuntimeError("wrapped C/C++ object of type QWidget has been deleted")
    monkeypatch.setattr(ctrl, "ask_moved", refused)
    form = ctrl._inline.form("m1.w2")
    form.layer.setCurrentIndex(form.layer.findData("Numbers"))
    assert ctrl._inline.flush() is True
    assert _range_of(state)["layer_id"] == "Numbers" and not ctrl._inline._pending and not form._dirty


def test_a_widget_changed_twice_in_a_session_waits_once(formed):
    """Each save that changes its condition asks again (the form of a spatial filter at each pause in typing, the
    settings of a tile): the panel waits once for the end of the session, in the order asked."""
    editor, ctrl, state = formed.editor, formed.ctrl, formed.state
    assert editor.begin_panel("module_m1")
    for low in (5, 6):  # as two saves of a form or of the settings of a tile that each change its condition
        before = ctrl.modules()
        ctrl.save(model.with_row(before, "m1", dict(_range_of(state), low=low)))
        ctrl.ask_moved(before, "m1")
        assert _range_of(state)["low"] == low
    assert ctrl._deferred == {"m1": ("m1",)} and not ctrl._auto
    editor.finish()
    assert list(ctrl._auto) == ["m1"]


def test_a_pass_owed_before_the_session_stays_due_though_its_form_is_undone(formed):
    """A widget removed out of any session owes the pass of its panel; a session opened before it starts makes it wait
    (``_auto_apply``). A form changed then undone there takes back only the form: the pass of the removal stays due."""
    editor, ctrl, state = formed.editor, formed.ctrl, formed.state
    module = next(item for item in state.data if item["id"] == "m1")
    module["rows"].append(dict(module["rows"][1], id="m1.w3", title="depth again", low=4))
    _apply_all(ctrl, state)
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w3")
    assert list(ctrl._auto) == ["m1"] and "m1" in ctrl._owed
    assert editor.begin_panel("module_m1")
    ctrl._auto_apply()
    assert list(ctrl._deferred) == ["m1"] and not ctrl._auto
    form = ctrl._inline.form("m1.w2")
    form.layer.setCurrentIndex(form.layer.findData("Numbers"))
    ctrl._inline.flush()
    assert ctrl._deferred == {"m1": ("m1",)}
    editor.undo()
    assert _range_of(state)["layer_id"] == "Zones"
    editor.finish()
    assert list(ctrl._auto) == ["m1"]


# --- the passes a call of the agent asks, at the end of its turn (decision of Simon of 24/12/2026) -------------------

def _removed_by_the_agent(applied, hold=True):
    """The agent removes the range of m1 (``ModuleTools._ask_passes``): its panel takes back its condition."""
    ctrl = applied.ctrl
    before = ctrl.modules()
    ctrl.save(model.without_row(ctrl.modules(), "m1.w2"))
    assert _rows_of(applied.state, "m1") == ["stat"]
    ctrl.ask_moved(before, "m1", hold=hold)


def test_a_pass_a_call_of_the_agent_asks_waits_for_the_end_of_its_turn(applied):
    """Started between two calls, it refused the next one (« Wait for the filtering operation… ») and ended after the
    record of the turn, whose Undo left the panel as the pass wrote it."""
    ctrl = applied.ctrl
    ctrl.begin_turn()
    _removed_by_the_agent(applied)
    assert list(ctrl._auto) == ["m1"] and ctrl._turn_held == {"m1"}
    ctrl._auto_apply()
    assert not applied.ran and list(ctrl._auto) == ["m1"]
    assert ctrl.passes_pending() is False  # none runs nor waits for its turn: the end of the turn lets them go
    ctrl._auto_timer.stop()  # it timed out during the turn, for nothing
    assert ctrl.release_turn() is True and ctrl._auto_timer.isActive() and not ctrl._turn_held
    assert ctrl.passes_pending() is True
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)] and not ctrl._auto
    assert ctrl.release_turn() is False  # nothing more waits


def test_a_panel_the_agent_splits_off_then_deletes_leaves_the_pass_of_the_panel_split(applied):
    """The panel made has no pass any more, and needs none: the condition of its widget is still the one that the panel
    split applied, whose own pass takes it off the layers (follow-ups of #227)."""
    ctrl, other = applied.ctrl, applied.other
    holds = {"Zones": {"print": "p", "conditions": ['"depth" >= 3']}}
    next(module for module in applied.state.data if module["id"] == "m1")["applied"] = holds
    ctrl.begin_turn()
    before = ctrl.modules()
    ctrl.save(model.moved_row(before, "m1.w2", other, 0))
    ctrl.ask_moved(before, "m1", other, hold=True)
    ctrl.save(model.without_module(ctrl.modules(), other))
    assert ctrl.release_turn() is True
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)] and not ctrl._auto and not ctrl._turn_held
    assert ctrl.modules()[0]["applied"]["Zones"]["conditions"] == ['"depth" >= 3'], "what its pass takes back"


def test_out_of_a_turn_a_pass_the_tools_ask_starts_at_once(applied):
    """A script or a bench that runs the tools alone: nothing would let a pass held go."""
    ctrl = applied.ctrl
    _removed_by_the_agent(applied)
    assert not ctrl._turn_held
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)]


def test_a_pass_held_lets_the_others_start(applied):
    ctrl, other = applied.ctrl, applied.other
    ctrl.begin_turn()
    _removed_by_the_agent(applied)
    ctrl._auto[other] = None  # a pass the user asked meanwhile, after it
    assert ctrl.passes_pending() is True
    ctrl._auto_apply()
    assert applied.ran == [(other, "filter", True)] and list(ctrl._auto) == ["m1"]


def test_a_pass_the_user_asks_starts_at_once_though_the_agent_held_it(applied):
    ctrl = applied.ctrl
    ctrl.begin_turn()
    before = ctrl.modules()
    ctrl.save(model.with_row(ctrl.modules(), "m1", _value(ctrl, "m1", 1, low=5)))  # the agent changes the range
    ctrl.ask_moved(before, "m1", hold=True)
    assert ctrl._turn_held == {"m1"}
    ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), _value(ctrl, "m1", 1, low=7))  # then the user chooses
    assert "m1" not in ctrl._turn_held
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)]


def test_a_pass_a_gesture_of_the_user_asks_is_no_longer_held(applied):
    ctrl = applied.ctrl
    ctrl.begin_turn()
    before = ctrl.modules()
    _removed_by_the_agent(applied)
    ctrl.ask_moved(before, "m1")  # the same pass, asked by a gesture of the user (a move, a removal in the dock)
    assert "m1" not in ctrl._turn_held
    ctrl._auto_apply()
    assert applied.ran == [("m1", "filter", True)]


def test_filter_directly_turned_on_by_the_agent_starts_what_waits_at_the_end_of_its_turn(applied):
    ctrl, state = applied.ctrl, applied.state
    ctrl.set_direct(False)
    for module in state.data:
        if module["id"] == "m1":
            module["rows"][1]["low"] = 6  # a choice that waits for Filter
    ctrl.begin_turn()
    ctrl.set_direct(True, hold=True)
    assert "m1" in ctrl._auto and "m1" in ctrl._turn_held
    ctrl._auto_apply()
    assert not applied.ran
    ctrl.release_turn()
    ctrl._auto_apply()
    assert ("m1", "filter", True) in applied.ran


def test_filter_directly_turned_on_by_the_user_starts_what_waits_at_once(applied):
    ctrl, state = applied.ctrl, applied.state
    ctrl.set_direct(False)
    for module in state.data:
        if module["id"] == "m1":
            module["rows"][1]["low"] = 6
    ctrl.begin_turn()
    ctrl._turn_held.add("m1")  # asked by a call of the agent before
    ctrl.set_direct(True)
    assert "m1" in ctrl._auto and "m1" not in ctrl._turn_held


def test_the_follower_of_a_pass_the_user_asks_is_not_held(applied, monkeypatch):
    ctrl, other = applied.ctrl, applied.other
    monkeypatch.setattr(ctrl, "_followers", lambda module_id: [other] if module_id == "m1" else [])
    monkeypatch.setattr(ctrl, "run", lambda module_id, command, auto=False, lot=None: applied.ran.append(module_id))
    ctrl.begin_turn()
    ctrl._turn_held.add(other)
    ctrl._auto["m1"] = None
    ctrl._auto_apply()
    assert applied.ran == ["m1"] and other in ctrl._auto and other not in ctrl._turn_held


def test_a_turn_writes_the_choice_that_waits_and_leaves_the_value_being_typed(applied):
    """``TurnCheckpoint.begin`` asks it before the photo of the panels (review of #171)."""
    ctrl = applied.ctrl
    ctrl.set_direct(False)
    box = ctrl.tab("m1").control("m1.w2").low
    box.setValue(6)
    assert _value(ctrl, "m1", 1)["low"] == 3  # in its pause
    ctrl.settle_choices()
    assert _value(ctrl, "m1", 1)["low"] == 6
    box.lineEdit().setText("8")  # typed, Enter not pressed
    ctrl.settle_choices()
    assert _value(ctrl, "m1", 1)["low"] == 6 and box.lineEdit().text() == "8"


def test_a_turn_writes_the_distance_just_set_in_the_band(applied, monkeypatch):
    """It waits for its own pause (``CriteriaBand``), in the dock and in a block of the panels window: set_widget lost it
    at once, and the Undo of a turn took it back (second review of the rests of #171)."""
    ctrl, written = applied.ctrl, []
    with monkeypatch.context() as patched:  # the view back before the fixture takes the controller down
        patched.setattr(ctrl, "_view", types.SimpleNamespace(
            band=types.SimpleNamespace(flush=lambda: written.append("band"))))
        patched.setattr(ctrl, "_tell_window", written.append)
        ctrl.settle_choices()
    assert written == ["band", "flush_bands"]


@pytest.mark.parametrize("hold", [True, False])
def test_filter_directly_set_by_the_agent_leaves_the_value_being_typed(applied, hold):
    """Written then, the panels the tool read before and saves after took it back at once, without any Undo (second
    review of the rests of #171). The user who ticks it is done typing."""
    ctrl = applied.ctrl
    ctrl.set_direct(False)
    ctrl.tab("m1").control("m1.w2").low.lineEdit().setText("8")
    ctrl.set_direct(True, hold=hold)
    assert _value(ctrl, "m1", 1)["low"] == (3 if hold else 8)


def test_a_choice_in_the_panel_a_widget_went_to_frees_the_one_it_left_too(applied):
    """The agent moves a widget, the user chooses in the panel it went to: that one alone would pass first, and the
    panel left would then take the condition off the layers (review of 24/12/2026)."""
    ctrl, other = applied.ctrl, applied.other
    ctrl.begin_turn()
    before = ctrl.modules()
    ctrl.save(model.moved_row(ctrl.modules(), "m1.w2", other, 0))
    ctrl.ask_moved(before, "m1", other, hold=True)
    assert ctrl._turn_held == {"m1", other}
    ctrl._row_changed(ctrl._generation, ctrl.tab(other), _value(ctrl, other, 0, low=7))
    ctrl._auto_apply()
    assert [name for name, *_rest in applied.ran] == ["m1", other]


def test_a_pass_the_user_cancels_leaves_those_the_agent_asked(applied):
    ctrl, other = applied.ctrl, applied.other
    ctrl.begin_turn()
    _removed_by_the_agent(applied)
    ctrl._auto[other] = None
    ctrl._owed.add(other)
    ctrl._feedback = types.SimpleNamespace(cancel=lambda: None)
    ctrl._release(canceled=True)
    assert list(ctrl._auto) == ["m1"] and ctrl._owed == {"m1"} and ctrl._turn_held == {"m1"}


def test_the_passes_of_a_project_that_closes_go_with_it(applied):
    ctrl, other = applied.ctrl, applied.other
    ctrl.begin_turn()
    _removed_by_the_agent(applied)
    ctrl._auto[other] = None  # of the user
    assert ctrl.release_turn(start=False) is False
    assert list(ctrl._auto) == [other] and not ctrl._turn_held and "m1" not in ctrl._owed


def test_a_project_changed_lets_nothing_wait(applied):
    ctrl = applied.ctrl
    ctrl.begin_turn()
    _removed_by_the_agent(applied)
    ctrl.reload()  # another project
    assert not ctrl._turn_held and not ctrl._turn_open


def test_set_widget_of_the_agent_asks_its_pass_for_the_end_of_its_turn(formed):
    """set_widget asked none before (``ask=False``): the condition of the widget as it was stayed on the layers."""
    ctrl, state = formed.ctrl, formed.state
    ctrl.begin_turn()
    ctrl.save_widget("m1", dict(kind="range", layer="Numbers", field="count"), "m1.w2", hold=True)
    assert _range_of(state)["layer_id"] == "Numbers" and list(ctrl._auto) == ["m1"] and ctrl._turn_held == {"m1"}
    ctrl._auto_apply()
    assert not formed.ran
    ctrl.release_turn()
    ctrl._auto_apply()
    assert formed.ran == [("m1", "filter", True)]
