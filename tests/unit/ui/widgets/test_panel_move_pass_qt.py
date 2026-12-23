"""A widget given to another panel asks the passes of the panels that apply by themselves (follow-up of lot 6,
23/12/2026): the panel it left takes back its condition, the one it went to writes it, as after a split. Out of a
layout session at once, the one it left first; in one, at its end. Before, the condition of the widget stayed on the
layers of the panel it left, which no choice took back."""
import importlib
import types

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, host, layout_editor, model, real_qt,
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


def test_a_widget_given_to_the_other_half_of_a_duo_asks_the_passes_at_the_end_of_the_session(applied):
    """In a layout session no pass starts (``_auto_apply``): those of the move wait for its end, as a split's."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    upper = ctrl.create("Above", place="top", allow_empty=True)
    ctrl.set_mate(upper, "m1")
    _apply_all(ctrl, state)
    assert editor.begin_panel("module_" + upper)
    assert editor.move_row("m1.w2", "module_" + upper, 0)
    assert _rows_of(state, "m1") == ["stat"] and _rows_of(state, upper) == ["range"]
    assert not ctrl._auto and set(ctrl._deferred) == {"m1", upper}
    ctrl._auto_apply()  # the pause of a pass ends while the session lasts
    assert not applied.ran
    editor.finish()
    assert not ctrl._deferred and list(ctrl._auto) == ["m1", upper]
    ctrl._auto_apply()
    assert [call[0] for call in applied.ran] == ["m1", upper]


def test_a_move_of_a_session_taken_back_writes_nothing_at_its_end(applied, monkeypatch):
    """Discarded, the panels hold what they applied again, and their layers too: no pass writes it again
    (``_auto_apply`` passes over a panel changed and changed back)."""
    editor, ctrl, state = applied.editor, applied.ctrl, applied.state
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied")  # the layers hold it still
    upper = ctrl.create("Above", place="top", allow_empty=True)
    ctrl.set_mate(upper, "m1")
    _apply_all(ctrl, state)
    assert editor.begin_panel("module_" + upper)
    assert editor.move_row("m1.w2", "module_" + upper, 0)
    assert set(ctrl._deferred) == {"m1", upper}
    editor.abandon()
    assert _rows_of(state, "m1") == ["stat", "range"] and not ctrl._deferred
    ctrl._auto_apply()
    assert not applied.ran
