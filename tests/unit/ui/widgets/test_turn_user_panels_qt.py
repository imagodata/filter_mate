# -*- coding: utf-8 -*-
"""The custom panels the user makes, changes or removes while a turn of the agent runs, once this turn is undone.

They were compared from its first call to its end: the Undo of a turn deleted a panel the user had made meanwhile, with
its widgets, without a word. The real controller, layout editor, tools and undo; the project is a stand-in.
"""
import copy
import importlib
import json
import random
import types
from unittest.mock import MagicMock

import pytest

from .test_turn_tabs_qt import (  # noqa: F401 - dock, host, layout_editor and real_qt are fixtures
    PKG, REMOVE, RENAME, _back, _label, _listed, controller_module, dock, host, layout_editor, model, real_qt,
    turn_effects)

pytestmark = pytest.mark.unit

RENAME_C = ("set_module", {"module_id": "m3", "title": "C2"})
MAKE = ("create_module", {"title": "N", "place": "bottom"})
SPLIT = ("split_module", {"module_id": "m1", "parts": [{"title": "N", "widgets": ["m1.w2"]}]})


def _ranged(dock):
    """A range in B."""
    dock.ctrl.save(model.with_row(dock.ctrl.modules(), "m2", {
        "id": "m2.w1", "kind": "range", "title": "n", "layer_id": "L", "layer_name": "Layer", "field": "n", "low": 0,
        "high": 10, "minimum": 0, "maximum": 10, "integer": True}))


def _chooses(dock, low=4):
    """The user moves the range of B."""
    row = next(tab for tab in dock.ctrl.modules() if tab["id"] == "m2")["rows"][0]
    dock.ctrl.save(model.replaced_row(dock.ctrl.modules(), dict(row, low=low)))
    assert next(tab for tab in dock.ctrl.modules() if tab["id"] == "m2")["rows"][0]["low"] == low


def _titles(dock, name):
    return [row["title"] for row in next(tab for tab in dock.ctrl.modules() if tab["title"] == name)["rows"]]


def _made(dock, title="U"):
    return dock.ctrl.create(title, allow_empty=True)


def _widgets(dock):
    return sum(len(tab["rows"]) for tab in dock.ctrl.modules())


def _renames(dock, module_id, title):
    return lambda: dock.ctrl.rename(module_id, title)


def _merges(dock, row_id, into):
    """The user merges the panel of ``row_id``, its only widget, into the panel ``into``."""
    return lambda: dock.ctrl.save(model.without_module(
        model.moved_row(dock.ctrl.modules(), row_id, into, 0), row_id.split(".")[0]))


def test_a_panel_the_user_makes_stays(dock):
    effects = dock.step(RENAME, lambda: _made(dock), RENAME_C)
    assert dock.shown() == "f e A B2 C2 U"
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C U" and _listed(dock) == "A B C U"
    assert _back(effects, undo=False) == (_label(), []) and dock.shown() == "f e A B2 C2 U"
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C U"


def test_a_panel_the_user_makes_after_the_last_call_is_no_part_of_the_turn(dock):
    """The agent writes its answer, and the passes of its panels run."""
    assert dock.step(("set_module", {"module_id": "m2", "title": "B"}), lambda: _made(dock)) == []
    effects = dock.step(RENAME, lambda: _made(dock, "V"))
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C U V"


def test_a_panel_the_user_makes_while_another_tool_waits_stays(dock):
    """A download, a long search: the dock is alive, and the call is not on the panels."""
    dock.tools.run = lambda name, arguments, run=dock.tools.run: (
        _made(dock) if name == "zoom_to" else run(name, arguments))
    effects = dock.step(RENAME, ("zoom_to", {}), RENAME_C)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C U"


def test_a_widget_the_user_adds_to_a_panel_the_turn_leaves_alone_stays(dock):
    row = dict(copy.deepcopy(dock.ctrl.modules()[0]["rows"][0]), id="m2.w1", title="Mine")
    effects = dock.step(RENAME_C, lambda: dock.ctrl.save(model.with_row(dock.ctrl.modules(), "m2", row)), MAKE)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C" and _titles(dock, "B") == ["Mine"]


def test_a_panel_the_turn_and_the_user_changed_is_left_as_they_have_it(dock):
    """As one they change after the turn: the undo names it."""
    effects = dock.step(RENAME, _renames(dock, "m2", "Mine"), RENAME_C)
    assert _back(effects) == (_label(), ["Mine"]) and _listed(dock) == "A Mine C"
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "A Mine C2", "as the turn left it"


def test_a_panel_the_turn_changed_again_goes_back_to_what_the_user_made_of_it(dock):
    effects = dock.step(RENAME, _renames(dock, "m2", "Mine"), RENAME)
    assert _back(effects) == (_label(), ["Mine"]) and _listed(dock) == "A Mine C"
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "A B2 C", "done again whole"
    assert _back(effects) == (_label(), ["Mine"]) and _listed(dock) == "A Mine C"


def test_a_panel_left_to_the_user_is_theirs_before_every_call(dock):
    """They gave it, after the turn, the title one of its first calls had given: it is named once, and stays."""
    effects = dock.step(RENAME, _renames(dock, "m2", "Mine"), ("set_module", {"module_id": "m2", "title": "B3"}))
    dock.ctrl.rename("m2", "B2")
    assert _back(effects) == ([], ["B2"]) and _listed(dock) == "A B2 C"


def test_a_panel_left_to_the_user_is_theirs_before_the_steps_that_gave_the_same_title(dock):
    """« B2 » is what the first of three calls had given: taken for its work, the title of the user went."""
    calls = [("set_module", {"module_id": "m2", "title": title}) for title in ("B2", "B3", "B4")]
    effects = dock.step(calls[0], lambda: _made(dock), calls[1], lambda: _made(dock, "V"), calls[2])
    dock.ctrl.rename("m2", "B2")
    assert _back(effects)[1] == ["B2"] and _listed(dock) == "A B2 C U V"


def test_a_panel_the_user_removes_stays_removed(dock):
    effects = dock.step(RENAME, lambda: dock.remove("m3"), MAKE)
    assert dock.shown() == "f e A B2 N"
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B" and _listed(dock) == "A B"


def test_a_panel_of_the_turn_the_user_removes_is_no_part_of_it_any_more(dock):
    effects = dock.step(MAKE, lambda: dock.remove("m4"), RENAME)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "A B2 C"


def test_a_panel_the_turn_removed_comes_back_beside_the_one_the_user_made(dock):
    effects = dock.step(REMOVE, lambda: _made(dock), RENAME)
    assert dock.ctrl.modules()[-1]["id"] == "m4"
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C U"
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "B2 C U"


def test_a_panel_the_user_makes_after_an_undo_leaves_the_redo_its_own(dock):
    """N gone with the Undo, the next panel took its id: the Redo could not bring N back."""
    effects = dock.step(MAKE)
    assert _back(effects) == (_label(), []) and _made(dock) == "m5"
    assert _back(effects, undo=False) == (_label(), []) and sorted(_listed(dock).split()) == ["A", "B", "C", "N", "U"]


def test_a_panel_the_user_makes_after_removing_one_of_the_turn_is_not_named(dock):
    effects = dock.step(MAKE, RENAME_C)
    dock.remove("m4")
    assert _made(dock) == "m5" and _back(effects) == (_label(), []) and _listed(dock) == "A B C U"


def test_a_copy_takes_no_id_of_a_panel_gone(dock):
    dock.remove("m3")
    assert dock.ctrl.create("Copy", source_id="m1") == "m4"


def test_a_panel_the_user_makes_under_the_id_the_turn_freed_is_named(dock):
    """The one the turn removed cannot come back beside it."""
    effects = dock.step(REMOVE)
    dock.free()
    assert _made(dock) == "m1"
    assert _back(effects) == ([], ["U"]) and _listed(dock) == "B C U"


def test_a_panel_the_user_removes_then_another_one_under_its_id(dock):
    def both():
        dock.remove("m2")
        dock.free()
        assert _made(dock) == "m2"
    effects = dock.step(RENAME_C, both)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A C U"


def test_two_panels_the_user_merges_lose_no_widget(dock):
    def merge():
        panels = dock.ctrl.modules()
        for place, row in enumerate(["m1.w1", "m1.w2"]):
            panels = model.moved_row(panels, row, "m2", place)
        dock.ctrl.save(model.without_module(panels, "m1"))
    before = _widgets(dock)
    effects = dock.step(RENAME_C, merge, MAKE)
    assert _back(effects) == (_label(), []) and _listed(dock) == "B C" and _widgets(dock) == before == 2


def test_a_panel_the_user_splits_says_no_widget_twice(dock):
    def split():
        panels = dock.ctrl.modules()
        panels = model.with_module(panels, model.make_module(panels, "V", "bottom"))
        dock.ctrl.save(model.moved_row(panels, "m1.w2", "m4", 0))
    effects = dock.step(RENAME_C, split, RENAME)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C V" and _widgets(dock) == 2


def test_a_widget_the_agent_split_off_is_never_in_two_panels(dock):
    """The one split goes back whole only with the panel that took its widget; that one is the user's now."""
    effects = dock.step(SPLIT, _renames(dock, "m4", "Mine"), RENAME)
    assert _back(effects) == (_label(), ["Mine", "A"]) and _listed(dock) == "A Mine B C" and _widgets(dock) == 2
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "A Mine B2 C" and _widgets(dock) == 2


@pytest.mark.parametrize("during", [True, False])
def test_the_panel_split_off_that_the_user_merged_elsewhere_leaves_its_widget_there(dock, during):
    """The one split would go back whole, with the widget the user has in B now."""
    merge = _merges(dock, "m4.w1", "m2")
    effects = dock.step(SPLIT, *([merge] if during else []))
    if not during:
        merge()
    last = dock.ctrl.modules()
    assert _back(effects) == ([], ["A"]) and dock.ctrl.modules() == last


def test_the_panel_split_off_that_the_user_deleted_gives_its_widget_back(dock):
    before = dock.ctrl.modules()
    effects = dock.step(SPLIT, lambda: dock.remove("m4"))
    last = dock.ctrl.modules()
    assert _back(effects) == (_label(), []) and dock.ctrl.modules() == before
    assert _back(effects, undo=False) == (_label(), []) and dock.ctrl.modules() == last


def test_the_split_taken_back_by_hand_leaves_out_the_panel_split_off(dock):
    """The one split is whole again, the other one is still there: nothing ties them, that one goes."""
    before = dock.ctrl.modules()
    effects = dock.step(SPLIT)
    dock.ctrl.save([copy.deepcopy(before[0]), *dock.ctrl.modules()[1:]])
    assert _back(effects) == (_label(), []) and dock.ctrl.modules() == before


def test_a_panel_the_turn_made_goes_though_the_user_changed_another_one(dock):
    """Nothing went from one to the other."""
    effects = dock.step(MAKE, RENAME, _renames(dock, "m2", "Mine"))
    assert _back(effects) == (_label(), ["Mine"]) and _listed(dock) == "A Mine C"


def test_a_panel_made_then_removed_by_the_turn_never_comes_back(dock):
    effects = dock.step(MAKE, _renames(dock, "m1", "Mine"), ("remove_module", {"module_id": "m4"}), RENAME,
                        _renames(dock, "m2", "Yours"))
    assert _back(effects) == ([], ["Yours"]) and _listed(dock) == "Mine Yours C"
    assert _back(effects, undo=False) == ([], []) and _listed(dock) == "Mine Yours C"


def test_a_panel_of_an_earlier_call_the_user_removes_at_the_end_is_not_done_again(dock):
    """The last calls changed nothing: what the user did goes with those before them."""
    effects = dock.step(MAKE, _renames(dock, "m1", "Mine"), ("set_module", {"module_id": "m3", "title": "C"}),
                        lambda: dock.remove("m4"))
    assert len([effect for effect in effects if effect[0] == "modules"]) == 1
    assert _back(effects) == ([], []) and _listed(dock) == "Mine B C", "nothing is left of the turn"
    assert _back(effects, undo=False) == ([], []) and _listed(dock) == "Mine B C"


def test_a_choice_the_user_makes_goes_back_with_the_filters_of_the_turn(dock):
    """The layers take back what they held before the turn: a panel that kept the choice would say another filter."""
    _ranged(dock)
    before = dock.ctrl.modules()
    effects = dock.step(RENAME, lambda: _chooses(dock), RENAME_C, lambda: _chooses(dock, 7))
    assert len([effect for effect in effects if effect[0] == "modules"]) == 1
    assert _back(effects) == (_label(), []) and dock.ctrl.modules() == before


def test_a_choice_made_after_the_turn_is_the_users(dock):
    _ranged(dock)
    effects = dock.step(RENAME)
    _chooses(dock)
    assert _back(effects) == ([], ["B2"]) and dock.ctrl.modules()[1]["rows"][0]["low"] == 4


def test_calls_whose_end_is_not_said_are_the_turns(dock):
    """Who runs the calls does not say when they end: until the next one, whatever it is, all is of the call."""
    recorder = turn_effects.EffectsRecorder()
    for name, arguments in (RENAME, ("zoom_to", {}), RENAME_C):
        recorder.before_call(types.SimpleNamespace(name=name, arguments=arguments))
        if name == "zoom_to":
            _made(dock)
        else:
            dock.tools.run(name, arguments)
    effects = [effect for effect in recorder.finish() if effect[0] in ("modules", "tabs")]
    assert _back(effects)[1] == [] and _listed(dock) == "A B C U"


def test_steps_taken_back_one_after_the_other_or_together(dock):
    """« Back to before this step »: each step holds its call and what follows until the next one."""
    def step(call, then=lambda: None):
        recorder = turn_effects.EffectsRecorder(settings=False)
        recorder.before_call(types.SimpleNamespace(name=call[0], arguments=call[1]))
        dock.tools.run(*call)
        recorder.after_call()
        then()
        return [effect for effect in recorder.finish() if effect[0] in ("modules", "tabs")]
    first, second = step(RENAME, lambda: _made(dock)), step(RENAME_C, _renames(dock, "m1", "Mine"))
    assert _back(second) == (_label(), []) and _listed(dock) == "Mine B2 C U"
    assert _back(second, undo=False) == (_label(), []) and _listed(dock) == "Mine B2 C2 U"
    assert _back(first + second) == (_label(), []) and _listed(dock) == "Mine B C U"


@pytest.mark.parametrize("call, back", [(RENAME, "A B C P W U"), (RENAME_C, "A B2 C P W U")])
def test_what_the_user_does_while_the_passes_run_is_of_no_step(dock, call, back):
    """The passes of a turn start at its end, and take a while: they are placed in its steps from the panels before
    and after them. ``call`` asked the one of A."""
    passes = importlib.import_module(PKG + ".adapters.agent.turn_passes")
    dock.ctrl.create("P", allow_empty=True)
    effects = []
    for one in (RENAME, RENAME_C):
        recorder = turn_effects.EffectsRecorder(settings=False)
        recorder.before_call(types.SimpleNamespace(name=one[0], arguments=one[1]))
        dock.tools.run(*one)
        recorder.after_call()
        if one is RENAME:
            effects.append(recorder.finish())
    _made(dock, "W")  # while the agent writes its answer
    noted = model.dumps(dock.ctrl.modules())
    panels = dock.ctrl.modules()
    panels[0]["applied"] = {"L": {"print": "p", "conditions": ["x"]}}
    dock.ctrl.save(panels, exact=True)
    _made(dock)
    effects.append(recorder.finish())
    _steps, placed = passes.in_their_steps(
        [("one", {}), ("two", {})], effects, noted, model.dumps(dock.ctrl.modules()), {}, {})
    used = [effect for step in placed[0 if call is RENAME else 1:] for effect in step if effect[0] == "modules"]
    assert _back(used) == (_label(), []) and _listed(dock) == back
    assert dock.ctrl.modules()[0]["applied"] == {}
    assert _back(used, undo=False) == (_label(), []) and _listed(dock) == "A B2 C2 P W U"


@pytest.mark.parametrize("during", [True, False])
def test_done_again_a_widget_merged_elsewhere_is_not_told_twice(dock, during):
    """The undo left the panel split off out, that the user had merged into B: the redo made it again, and its widget
    was in both."""
    effects = dock.step(SPLIT, *([_renames(dock, "m1", "Mine")] if during else []))
    _merges(dock, "m4.w1", "m2")()
    last = dock.ctrl.modules()
    assert _back(effects) == ([], ["Mine" if during else "A"]) and dock.ctrl.modules() == last
    assert _back(effects, undo=False)[0] == [] and dock.ctrl.modules() == last


@pytest.mark.parametrize("during", [True, False])
def test_the_same_widget_given_to_two_panels_is_no_split(dock, during):
    """The count of one layer in two panels: none of them had it from the other, C is undone whoever has B."""
    row = copy.deepcopy(dock.ctrl.modules()[0]["rows"][0])
    run = dock.tools.run
    dock.tools.run = lambda name, arguments: run(name, arguments) if name != "create_widget" else dock.ctrl.save(
        model.with_row(dock.ctrl.modules(), arguments["to"], dict(row, id=f"{arguments['to']}.w5")))
    rename = _renames(dock, "m2", "Mine")
    effects = dock.step(("create_widget", {"to": "m2"}), ("create_widget", {"to": "m3"}), *([rename] if during else []))
    if not during:
        rename()
    assert _back(effects) == (_label(), ["Mine"]) and _titles(dock, "C") == [] and len(_titles(dock, "Mine")) == 1


def _steps(dock, *items):
    """The effects of each step, as ``TurnCheckpoint`` notes them: ``(call, what the user does during it)``."""
    told = []
    for call, gesture in items:
        recorder = turn_effects.EffectsRecorder(settings=False)
        recorder.before_call(types.SimpleNamespace(name=call[0], arguments=call[1]))
        if call[0] != "zoom_to":
            dock.tools.run(*call)
        recorder.after_call()
        if gesture is not None:
            gesture()
        told.append(tuple(effect for effect in recorder.finish() if effect[0] in ("modules", "tabs")))
    return told


ZOOM, SAME = ("zoom_to", {}), ("set_module", {"module_id": "m3", "title": "C"})


@pytest.mark.parametrize("first, between, gesture, back, last", [
    (RENAME, [], lambda dock: dock.ctrl.rename("m2", "B"), "A B C", "A B C2"),
    (RENAME, [], lambda dock: dock.ctrl.rename("m2", "Mine"), "A Mine C", "A Mine C2"),
    (MAKE, [], lambda dock: dock.remove("m4"), "A B C", "A B C2"),
    (MAKE, [(ZOOM, None), (SAME, None)], lambda dock: dock.remove("m4"), "A B C", "A B C2"),
    (RENAME, [], _made, "A B C U", "A B2 C2 U"),
])
def test_back_to_before_a_step_then_undone_gives_the_panels_as_they_were(dock, first, between, gesture, back, last):
    """What the user does while a call that writes no panel runs (a zoom, a download) was seen by no step: undoing
    « back to before this step » gave them the panel they had removed again."""
    steps = _steps(dock, (first, None), *between, (ZOOM, lambda: gesture(dock)), (RENAME_C, None))
    assert [len(step) > 0 for step in steps] == [True, *[False] * len(between), False, True], "a zoom is no step"
    effects = [effect for step in steps for effect in step]
    assert _listed(dock) == last
    _back(effects)
    assert _listed(dock) == back
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == last


def _duo(dock):
    """T, above, opens with B."""
    dock.ctrl.create("T", place="top", allow_empty=True)
    dock.ctrl.save(model.with_duo(dock.ctrl.modules(), "m2", "m4"))


def test_a_duo_the_user_makes_with_the_one_of_a_panel_removed_stays(dock):
    _duo(dock)
    effects = dock.step(("remove_module", {"module_id": "m2"}), lambda: dock.ctrl.save(
        model.with_duo(dock.ctrl.modules(), "m3", "m4")), ("set_module", {"module_id": "m1", "title": "A2"}))
    last = dock.ctrl.modules()
    assert _back(effects) == (_label(), []) and model.duos(dock.ctrl.modules()) == {"m4": "m3"}
    assert "duo" not in next(tab for tab in dock.ctrl.modules() if tab["id"] == "m2")
    assert _back(effects, undo=False) == (_label(), []) and dock.ctrl.modules() == last


def test_a_link_with_a_panel_the_user_removed_does_not_come_back(dock):
    """It would have held for the next panel made, under the id of the one gone."""
    _duo(dock)
    run = dock.tools.run
    dock.tools.run = lambda name, arguments: run(name, arguments) if arguments else dock.ctrl.save(
        model.with_duo(dock.ctrl.modules(), "m2"))
    effects = dock.step(("set_module", {}), lambda: dock.remove("m4"), RENAME_C)
    assert _back(effects) == (_label(), [])
    dock.free()
    dock.ctrl.create("V", place="top", allow_empty=True)
    assert dock.ctrl.modules()[-1]["id"] == "m4" and model.duos(dock.ctrl.modules()) == {}


def test_a_dashboard_made_a_panel_by_an_undo_stays_with_its_redo(dock, monkeypatch):
    """The panels are read again by an Undo: a dashboard of 5.1 whose layer was found since becomes a panel then. The
    Redo took it for one the turn had removed, and its old entry was gone."""
    first = dock.step(REMOVE)
    second = dock.step(RENAME)
    waiting = ["Dash"]

    def convert():
        if waiting:
            dock.state.data.append(model.make_module(dock.state.data, waiting.pop(), retired=controller_module.store.retired()))
    monkeypatch.setattr(dock.ctrl, "_convert_dashboard", convert)
    assert _back(second) == (_label(), []) and _listed(dock) == "B C Dash"
    assert _back(second, undo=False) == (_label(), []) and _listed(dock) == "B2 C Dash"
    assert _back(second) == (_label(), []) and _listed(dock) == "B C Dash"
    assert _back(first) == (_label(), []) and set(_listed(dock).split()) == {"A", "B", "C", "Dash"}


@pytest.mark.parametrize("since, named", [("f e B A C U", True), ("f e A B C U", False)])
def test_a_dashboard_made_a_panel_by_an_undo_is_not_said_as_tabs_put_back(dock, monkeypatch, since, named):
    """Its tab alone made the order of the tabs another one: the Undo said it had put them back, and it had not."""
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    assert dock.shown() == "f e C A B"
    _made(dock)
    dock.drag(*since.split())
    waiting = ["Dash"]

    def convert():
        if waiting:
            dock.state.data.append(model.make_module(dock.state.data, waiting.pop(), retired=controller_module.store.retired()))
    monkeypatch.setattr(dock.ctrl, "_convert_dashboard", convert)
    assert _back(effects) == ([], _label() if named else [])
    assert "Dash" in dock.shown() and dock.shown().replace("Dash ", "") == since


def test_an_undo_the_project_did_not_take_can_be_asked_again(dock, monkeypatch):
    effects = dock.step(MAKE)
    with monkeypatch.context() as refused:
        refused.setattr(controller_module.store, "write_modules", lambda *_args: False)
        assert _back(effects)[0] == [] and _listed(dock) == "A B C N"
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"


def test_a_panel_made_takes_no_place_of_one_that_an_undo_removed(dock):
    """An Undo leaves in the project where the widgets of the panels it removes were, for its Redo: the next panel made
    under that id, once QGIS was started again, had its first widget in FILTERING."""
    effects = dock.step(SPLIT)
    assert dock.editor.begin() and dock.editor.move_row("m4.w1", "filtering", 0) and dock.editor.finish()
    _back(effects)
    assert dock.editor.host_of("m4.w1") is None
    _back(effects, undo=False)
    assert dock.editor.host_of("m4.w1") == "filtering"  # where the user had it
    _back(effects)
    dock.free()
    assert dock.ctrl.create("Again", source_id="m1", allow_empty=True) == "m4"
    assert dock.editor.host_of("m4.w1") == "module_m4"


@pytest.mark.parametrize("into", ["filtering", "module_m3"])
def test_a_widget_made_takes_no_place_of_one_that_an_undo_removed(dock, into):
    """The next widget of a panel takes the first number free: the one the user added there, once the turn that had
    added another was undone, was shown where they had put that other one."""
    _ranged(dock)
    row = dict(dock.ctrl.modules()[1]["rows"][0], id="m2.w2", field="other")
    run = dock.tools.run
    dock.tools.run = lambda name, arguments: run(name, arguments) if arguments else dock.ctrl.save(
        model.with_row(dock.ctrl.modules(), "m2", row))
    effects = dock.step(("set_module", {}))
    assert dock.editor.begin() and dock.editor.move_row("m2.w2", into, 0) and dock.editor.finish()
    assert _back(effects) == (_label(), []) and dock.editor.host_of("m2.w2") is None
    assert _back(effects, undo=False) == (_label(), []) and dock.editor.host_of("m2.w2") == into
    _back(effects)
    dock.ctrl.save(model.with_row(dock.ctrl.modules(), "m2", dict(row, field="mine")))
    assert dock.editor.host_of("m2.w2") == "module_m2"


def test_a_panel_made_takes_no_widget_lent_to_one_that_an_undo_removed(dock):
    effects = dock.step(SPLIT)
    assert dock.editor.begin() and dock.editor.move_row("m1.w1", "module_m4", 0) and dock.editor.finish()
    _back(effects)
    assert dock.editor.host_of("m1.w1") == "module_m1"
    dock.free()
    assert dock.ctrl.create("Again", source_id="m1", allow_empty=True) == "m4"
    assert dock.editor.host_of("m1.w1") == "module_m1"


@pytest.mark.parametrize("during", [True, False])
def test_the_panel_whose_duo_the_user_removed_is_not_theirs_for_that(dock, during):
    _duo(dock)
    effects = dock.step(RENAME, *([lambda: dock.remove("m4"), RENAME_C] if during else []))
    if not during:
        dock.remove("m4")
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == ("A B2 C2" if during else "A B2 C")


@pytest.mark.parametrize("during", [True, False])
def test_a_panel_the_user_removed_is_named(dock, during):
    """What the turn did to it is not undone."""
    effects = dock.step(RENAME, RENAME_C, *([lambda: dock.remove("m2")] if during else []))
    if not during:
        dock.remove("m2")
    assert _back(effects) == (_label(), ["B2"]) and _listed(dock) == "A C"


@pytest.mark.parametrize("name", ["m1", "m4"])
def test_a_panel_removed_leaves_its_id_to_the_one_the_turn_had_removed(dock, name):
    """N took the id of A, and is renamed by a later call: A comes back all the same once N is gone."""
    effects = dock.step(REMOVE, _renames(dock, "m3", "C3"), *([dock.free] if name == "m1" else []), MAKE,
                        _renames(dock, "m2", "B3"), ("set_module", {"module_id": name, "title": "N2"}))
    dock.remove(name)
    assert _back(effects) == (_label(), ["N2"]) and _listed(dock) == "A B3 C3"


@pytest.mark.parametrize("whole", [True, False])
def test_a_widget_the_agent_made_then_split_off_is_done_again_once(dock, whole):
    """Two effects, and the panel split off is the user's: the first one done again gave the widget to the panel it had
    left, the second one could not take it from it any more."""
    run, row = dock.tools.run, dict(copy.deepcopy(dock.ctrl.modules()[0]["rows"][0]), id="m1.w9", field="f9")
    dock.tools.run = lambda name, arguments: run(name, arguments) if name != "create_widget" else dock.ctrl.save(
        model.with_row(dock.ctrl.modules(), "m1", row))
    make, split = ("create_widget", {}), ("split_module", {"module_id": "m1", "parts": [
        {"title": "N", "widgets": ["m1.w9"]}]})
    effects = dock.step(make, lambda: _made(dock), split) if whole else dock.step(make) + dock.step(split)
    assert len([effect for effect in effects if effect[0] == "modules"]) == 2
    dock.ctrl.rename(next(tab["id"] for tab in dock.ctrl.modules() if tab["title"] == "N"), "Mine")
    last = dock.ctrl.modules()
    _back(effects)
    assert _back(effects, undo=False)[1] == [] and dock.ctrl.modules() == last


def test_done_again_after_the_user_changed_another_panel(dock):
    """Redo gives back what the Undo found, but for what changed since."""
    effects = dock.step(RENAME, lambda: _made(dock), RENAME_C, MAKE)
    assert _listed(dock) == "A B2 C2 U N" and _back(effects) == (_label(), []) and _listed(dock) == "A B C U"
    dock.ctrl.rename("m2", "Mine")
    dock.ctrl.rename("m1", "Yours")
    assert _back(effects, undo=False) == (_label(), ["Mine"]) and _listed(dock) == "Yours Mine C2 U N"
    assert _back(effects)[1] == [] and _listed(dock) == "Yours Mine C U"


@pytest.mark.parametrize("gesture", ["to B", "back to A"])
def test_what_the_user_did_of_the_widget_of_the_turn_is_done_again_as_it_was(dock, gesture):
    """Moved to another panel after the turn, or put back where it was by hand: nothing to undo, nor to do again."""
    effects = dock.step(SPLIT)
    before = _widgets(dock)
    _merges(dock, "m4.w1", "m2" if gesture == "to B" else "m1")()
    last = dock.ctrl.modules()
    _back(effects)
    assert _back(effects, undo=False)[1] == [] and dock.ctrl.modules() == last and _widgets(dock) == before


def _refused(dock, monkeypatch, why):
    """What keeps the panels from being written, and how it ends."""
    if why == "layout":
        assert dock.editor.begin_panel("module_m3")
        return dock.editor.finish
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.store"), "write_modules", MagicMock(
        side_effect=RuntimeError("the project is locked")))
    return monkeypatch.undo


@pytest.mark.parametrize("why", ["layout", "raises"])
def test_an_undo_refused_can_be_asked_again(dock, monkeypatch, why):
    """The history goes on all the same: what is asked next takes back nothing, and the Undo after it does its work."""
    before, effects = dock.ctrl.modules(), dock.step(RENAME, REMOVE)
    last = dock.ctrl.modules()
    with monkeypatch.context() as patch:
        ends = _refused(dock, patch, why)
        assert _back(effects) == ([], _label()) and dock.ctrl.modules() == last
        ends()
    assert _back(effects, undo=False) == ([], []) and dock.ctrl.modules() == last
    for _turn in range(2):
        assert _back(effects) == (_label(), []) and dock.ctrl.modules() == before
        assert _back(effects, undo=False) == (_label(), []) and dock.ctrl.modules() == last


def test_a_project_full_since_keeps_the_panels_of_the_user(dock, monkeypatch):
    """The panels past the last one a project can hold were cut when it was read again."""
    before, effects = dock.ctrl.modules(), dock.step(REMOVE)
    dock.ctrl.save([*dock.ctrl.modules(), dict(dock.ctrl.modules()[0], id="m9", title="U")])
    monkeypatch.setattr(model, "MAX_MODULES", 3)
    assert _back(effects) == ([], _label()) and _listed(dock) == "B C U"
    assert _back(effects, undo=False) == ([], [])
    dock.remove("m9")
    assert _back(effects) == (_label(), []) and dock.ctrl.modules() == before


def test_an_undo_that_left_all_to_the_user_can_be_asked_again(dock):
    """« Back to before this step » is not kept in the history then: nothing says these panels undone."""
    effects = dock.step(RENAME)
    dock.ctrl.rename("m2", "Mine")
    for _turn in range(2):
        assert _back(effects) == ([], ["Mine"]) and _listed(dock) == "A Mine C"
    dock.ctrl.rename("m2", "B2")
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"


def test_a_panel_the_user_removed_does_not_come_back_with_a_redo_of_nothing(dock):
    effects = dock.step(MAKE)
    dock.remove("m4")
    assert dock.editor.begin_panel("module_m2")
    assert _back(effects) == ([], _label())
    dock.editor.finish()
    assert _back(effects, undo=False) == ([], []) and _listed(dock) == "A B C"


@pytest.mark.parametrize("again", [0, 1, 2])
def test_a_redo_refused_loses_no_panel(dock, again):
    """The history says it done: it is undone again, or « back to before this step » asked again, once or twice."""
    effects = dock.step(MAKE, lambda: dock.ctrl.rename("m3", "Mine"))
    last = dock.ctrl.modules()
    assert _back(effects) == (_label(), [])
    assert dock.editor.begin_panel("module_m2")
    assert _back(effects, undo=False) == ([], _label())
    dock.editor.finish()
    for _turn in range(again):
        assert _back(effects) == ([], []) and _listed(dock) == "A B Mine"
    assert _back(effects, undo=False) == (_label(), []) and dock.ctrl.modules() == last


def test_the_panels_written_are_undone_though_the_dock_failed_to_show_them(dock, monkeypatch):
    before, effects = dock.ctrl.modules(), dock.step(MAKE, RENAME)
    last = dock.ctrl.modules()
    for undo, there in ((True, before), (False, last), (True, before)):
        with monkeypatch.context() as patch:
            patch.setattr(dock.ctrl, "reload", MagicMock(side_effect=RuntimeError("a widget is gone")))
            assert _back(effects, undo=undo) == ([], _label()) and dock.ctrl.modules() == there
    assert _back(effects, undo=False) == (_label(), []) and dock.ctrl.modules() == last


def test_the_undo_names_a_panel_by_the_title_it_has_now(dock):
    effects = dock.step(RENAME, _renames(dock, "m2", "Mine"), RENAME_C)
    for title in ("Yours", "B2"):
        assert _back(effects)[1] == [dock.ctrl.modules()[1]["title"]]
        _back(effects, undo=False)
        dock.ctrl.rename("m2", title)
    assert _back(effects) == (_label(), ["B2"]) and _listed(dock) == "A B2 C"


def test_the_undo_names_again_what_it_left_to_the_user(dock):
    effects = dock.step(RENAME, _renames(dock, "m2", "Mine"), RENAME_C)
    for _turn in range(2):
        assert _back(effects) == (_label(), ["Mine"]) and _listed(dock) == "A Mine C"
        assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "A Mine C2"


def test_steps_taken_back_by_the_user_themself_are_undone_whole(dock):
    """« Mine », then again the title the call had given, while a zoom runs: theirs no more (as the turn says it)."""
    steps = _steps(dock, (RENAME, None), (ZOOM, _renames(dock, "m2", "Mine")), (ZOOM, _renames(dock, "m2", "B2")))
    whole = dock.step(RENAME_C, _renames(dock, "m3", "Mine"), ("set_module", {"module_id": "m1", "title": "A"}),
                      _renames(dock, "m3", "C2"))
    assert _back(steps[0]) == (_label(), []) and _back(whole) == (_label(), []) and _listed(dock) == "A B C"


def test_a_link_of_the_user_with_a_panel_of_the_turn_goes_with_it(dock):
    effects = dock.step(("create_module", {"title": "T", "place": "top"}), lambda: dock.ctrl.save(
        model.with_duo(dock.ctrl.modules(), "m2", "m4")), RENAME_C)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"
    dock.free()
    dock.ctrl.create("V", place="top", allow_empty=True)
    assert dock.ctrl.modules()[-1]["id"] == "m4" and model.duos(dock.ctrl.modules()) == {}


def test_a_panel_the_user_put_above_filtering_keeps_no_other_duo(dock):
    _duo(dock)
    effects = dock.step(("remove_module", {"module_id": "m2"}), lambda: dock.ctrl.save(
        model.with_duo(dock.ctrl.modules(), "m4", model.FILTERING)), RENAME_C)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C T"
    assert model.explorers(dock.ctrl.modules()) == ["m4"] and model.duos(dock.ctrl.modules()) == {}


def test_the_duo_of_a_panel_the_turn_removed_comes_back_with_it(dock):
    _duo(dock)
    before = dock.ctrl.modules()
    effects = dock.step(("remove_module", {"module_id": "m4"}), RENAME_C)
    assert model.duos(dock.ctrl.modules()) == {}
    assert _back(effects) == (_label(), []) and dock.ctrl.modules() == before


def test_the_title_given_back_by_the_user_is_as_wanted_though_its_duo_is_gone(dock):
    _duo(dock)
    effects = dock.step(RENAME, RENAME_C)
    dock.remove("m4")
    dock.ctrl.rename("m2", "B")
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"


def test_a_panel_only_moved_is_said_with_the_panels_when_the_dock_says_no_order(dock, monkeypatch):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    monkeypatch.setattr(turn_effects, "_tab_order", lambda: None)
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"
    assert _back(effects) == ([], []), "nothing more to undo"


def test_the_panels_found_are_kept_once_for_an_operation(dock, monkeypatch):
    """Undone or done again: what the next one has to give back, the panels of a big project being long."""
    monkeypatch.setattr(turn_effects, "_PANELS_FOUND", {})
    effects = dock.step(RENAME)
    for undo in (True, False, True):
        assert _back(effects, undo=undo) == (_label(), [])
        assert [undone for _effects, undone, *_panels in turn_effects._PANELS_FOUND.values()] == [undo]


def test_the_panels_found_last_are_those_kept(dock, monkeypatch):
    monkeypatch.setattr(turn_effects, "_PANELS_FOUND", {})
    monkeypatch.setattr(turn_effects, "TABS_FOUND", 2)
    first, second, third = (dock.step(call) for call in (RENAME, RENAME_C, MAKE))
    for effects, undo in ((third, True), (second, True), (third, False), (first, True)):
        assert _back(effects, undo=undo) == (_label(), [])
    assert [held[0] for held in turn_effects._PANELS_FOUND.values()] == [
        [effect for effect in effects if effect[0] == "modules"] for effects in (third, first)]


def test_what_the_user_did_again_then_took_back_by_hand_is_done_again(dock):
    """The Redo in between had nothing to do: the turn is still to be done again."""
    effects = dock.step(RENAME)
    assert _back(effects) == (_label(), [])
    dock.ctrl.rename("m2", "B2")
    assert _back(effects, undo=False) == _back(effects) == ([], []) and _listed(dock) == "A B2 C"
    dock.ctrl.rename("m2", "B")
    assert _back(effects, undo=False) == (_label(), []) and _listed(dock) == "A B2 C"


def test_nothing_undone_is_not_said_undone(dock):
    effects = dock.step(RENAME, _renames(dock, "m2", "Mine"))
    assert _back(effects) == ([], ["Mine"]) and _listed(dock) == "A Mine C"


@pytest.mark.parametrize("seed", range(8))
def test_whatever_each_does_the_user_keeps_what_is_theirs(dock, seed):
    """Any calls and gestures on five panels, compared with what each panel went through: undone, it is as the user
    last made it, else as before the turn; done again, all is as the turn left it."""
    draw, serial = random.Random(seed), iter(range(10 ** 6))
    row = copy.deepcopy(dock.ctrl.modules()[0]["rows"][0])
    for title in "DE":
        _made(dock, title)

    def now():
        return {tab["id"]: json.dumps(tab, sort_keys=True) for tab in dock.ctrl.modules()}

    def wanted(name):
        panel = next(tab for tab in dock.ctrl.modules() if tab["id"] == name)
        if draw.random() < 0.5:
            return dict(panel, title=f"t{next(serial)}")
        number = next(serial) + 100
        return dict(panel, rows=[*panel["rows"], dict(row, id=f"{name}.w{number}", title=str(number))][-3:])

    for _turn in range(6):
        first, theirs, asked, both, calls = now(), {}, set(), set(), []
        for _ in range(draw.randint(2, 6)):
            name = draw.choice(sorted(first))
            if draw.random() < 0.5:
                asked.add(name)
                calls.append(("set_module", {"module_id": name, "title": f"a{next(serial)}"}))
                continue

            def gesture(name=name):
                dock.ctrl.save(model.with_module(dock.ctrl.modules(), wanted(name)))
                theirs[name] = now()[name]
            calls.append(gesture)
            both |= {name} & asked  # the agent changed it before them
        effects, last = dock.step(*calls), now()
        left, undone = _back(effects)[1], now()
        assert undone == {**first, **theirs}
        assert sorted(left) == sorted(json.loads(undone[name])["title"] for name in both)
        _back(effects, undo=False)
        assert now() == last
        assert _back(effects)[1] == left and now() == undone


@pytest.mark.parametrize("seed", range(6))
def test_whatever_goes_from_a_panel_to_another_no_widget_is_lost_nor_told_twice(dock, seed):
    """Panels split, made and removed by the agent; merged, removed, filled and emptied by the user in between."""
    draw, serial = random.Random(seed), iter(range(100, 10 ** 6))
    base = copy.deepcopy(dock.ctrl.modules()[0]["rows"][0])

    def widget(name):
        number = next(serial)
        return dict(base, id=f"{name}.w{number}", title=str(number), field=f"f{number}")

    def fill():
        panels = [dict(tab, rows=[widget(tab["id"]) for _ in range(3)]) for tab in dock.ctrl.modules()[:4]]
        dock.ctrl.save(panels)

    def now():
        return {tab["id"]: json.dumps(tab, sort_keys=True) for tab in dock.ctrl.modules()}

    def held():
        return sorted(row["title"] for tab in dock.ctrl.modules() for row in tab["rows"])

    def gesture():
        panels = dock.ctrl.modules()
        one, other = draw.sample(panels, 2)
        kind = draw.choice(["merge", "merge", "move", "remove", "add", "make"])
        if kind == "remove":
            dock.remove(one["id"])
        elif kind == "add":
            dock.ctrl.save(model.with_row(panels, one["id"], widget(one["id"])))
        elif kind == "make":
            _made(dock, f"U{next(serial)}")
        else:
            for row in one["rows"] if kind == "merge" else one["rows"][:1]:
                panels = model.moved_row(panels, row["id"], other["id"], 0)
            dock.ctrl.save(model.without_module(panels, one["id"]) if kind == "merge" else panels)

    def call():
        one = draw.choice([tab for tab in dock.ctrl.modules()])
        if len(one["rows"]) > 1 and draw.random() < 0.6:
            return "split_module", {"module_id": one["id"], "parts": [
                {"title": f"S{next(serial)}", "widgets": [one["rows"][-1]["id"]]}]}
        return draw.choice([MAKE, ("remove_module", {"module_id": one["id"]}),
                            ("set_module", {"module_id": one["id"], "title": f"a{next(serial)}"})])
    for _turn in range(4):
        while len(dock.ctrl.modules()) < 4:
            _made(dock, f"F{next(serial)}")
        fill()
        recorder = turn_effects.EffectsRecorder()
        for _ in range(draw.randint(2, 4)):
            name, arguments = call()
            recorder.before_call(types.SimpleNamespace(name=name, arguments=arguments))
            dock.tools.run(name, arguments)
            recorder.after_call()
            while len(dock.ctrl.modules()) < 2:
                _made(dock, f"F{next(serial)}")
            gesture()
        effects = [effect for effect in recorder.finish() if effect[0] in ("modules", "tabs")]
        there, last = held(), now()
        _back(effects)
        after = held()
        assert set(there) <= set(after) and len(set(after)) == len(after)
        _back(effects, undo=False)
        assert now() == last
