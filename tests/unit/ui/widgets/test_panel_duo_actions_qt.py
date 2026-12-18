"""The action bar and the two panels of a duo (ui/controllers/panel_duos.py), with the real controller."""
import importlib
import types

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, model

real_qt, host, passes = support.real_qt, support.host, support.passes
pytestmark = pytest.mark.unit


class Histories:
    """The history of each panel, as the runner gives it: ``done`` and ``undone``, the operation to take last."""

    def __init__(self):
        self.done, self.undone, self.number = {}, {}, 0

    def add(self, name):
        self.number += 1
        self.done.setdefault(name, []).append(types.SimpleNamespace(op_id=self.number, description=f"step of {name}"))
        self.undone[name] = []

    def steps(self, name):
        return (self.done.get(name) or [None])[-1], (self.undone.get(name) or [None])[-1]

    def stacks(self, name):
        return self.done.get(name, []), self.undone.get(name, [])


@pytest.fixture
def duo(passes, monkeypatch):
    """m1 above, m2 below, each with a range; ``duo.ran``: what was asked of each panel."""
    ctrl = passes.ctrl
    modules = model.changed_module(ctrl.modules(), "m1", place="top")
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Second"))
    modules = model.changed_module(modules, "m2", place="bottom")
    ctrl.save(model.with_duo(modules, "m1", "m2"))
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    history, ran, states = Histories(), [], {"m1": "none", "m2": "none"}
    monkeypatch.setattr(runner, "steps", history.steps)
    monkeypatch.setattr(runner, "stacks", history.stacks)
    monkeypatch.setattr(runner, "state_of", lambda module, _project: states.get(module["id"], "none"))

    def run(module_id, command, confirmed=False, only=None, whole=()):
        ran.append((module_id, command) if only is None else (module_id, command, sorted(only), sorted(whole)))
        if command == "filter":
            history.add(module_id)
        elif command == "unfilter":
            history.add(module_id)
        else:
            source, other = ((history.done, history.undone) if command == "undo" else (history.undone, history.done))
            other.setdefault(module_id, []).append(source[module_id].pop())
        return types.SimpleNamespace(error="")
    monkeypatch.setattr(ctrl, "run", run)
    return types.SimpleNamespace(ctrl=ctrl, ran=ran, history=history, states=states, passes=passes)


def choose(duo, module_id, low):
    control = duo.ctrl.tab(module_id).control(module_id + ".w2")
    control.low.setValue(low)
    control.flush()
    _APP.processEvents()


def test_filter_applies_what_waits_in_both_panels_and_undo_takes_both_steps(duo):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    duo.ctrl.act("m2", "filter")
    assert sorted(duo.ran) == [("m1", "filter"), ("m2", "filter")]
    assert duo.ctrl._duos.clicks("m1") == (1, 0)
    duo.ran.clear()
    duo.ctrl.act("m1", "undo")
    assert duo.ran == [("m2", "undo"), ("m1", "undo")]  # the last one applied first
    duo.ran.clear()
    duo.ctrl.act("m1", "redo")
    assert duo.ran == [("m1", "redo"), ("m2", "redo")]


def test_undo_and_redo_walk_the_steps_of_every_panel_whichever_is_open(duo, monkeypatch):
    """2026-12-17: a filter made in a panel could not be taken back from the panel gone to."""
    modules = duo.ctrl.modules()
    duo.ctrl.save(model.changed_module(model.with_module(modules, model.copy_module(modules, "m1", "Third")), "m3",
                                       place="top"))
    duo.history.add("m1")
    assert duo.ctrl._duos.walked("m3") == ["m1", "m2", "m3"]
    assert duo.ctrl._duos.clicks("m3") == (1, 0) and duo.ctrl._duos.clicks(None) == (1, 0)
    duo.ctrl.act("m3", "undo")
    assert duo.ran == [("m1", "undo")]
    duo.ctrl.act(None, "redo")  # EXPLORING and FILTERING open
    assert duo.ran == [("m1", "undo"), ("m1", "redo")]
    monkeypatch.setattr(duo.ctrl, "_panel_editing", lambda key: key == "module_m1")
    assert duo.ctrl._duos.walked("m3") == ["m2", "m3"] and duo.ctrl._duos.walked("m1") == ["m1"]


def test_what_was_undone_before_another_filter_is_not_done_again_after_it(duo):
    """2026-12-18: filter in m1, undo, filter in m2, undo: Redo put back the filter of m1, not the last one undone."""
    steps = duo.ctrl._duos.steps
    duo.history.add("m1")
    assert steps(["m1", "m2"]) == (["m1"], [])
    duo.ctrl.act("m1", "undo")
    assert steps(["m1", "m2"]) == ([], ["m1"])
    duo.history.add("m2")
    assert steps(["m1", "m2"]) == (["m2"], []) and duo.ctrl._duos.clicks("m1") == (1, 0)
    duo.ctrl.act("m1", "undo")
    assert steps(["m1", "m2"]) == ([], ["m2"]) and duo.ctrl._duos.clicks("m1") == (0, 1)
    duo.ctrl.act("m1", "redo")
    assert steps(["m1", "m2"]) == (["m2"], [])


def test_steps_undone_one_after_the_other_are_done_again_in_their_order(duo):
    steps = duo.ctrl._duos.steps
    duo.history.add("m1")
    steps(["m1", "m2"])
    duo.history.add("m2")
    steps(["m1", "m2"])
    duo.ctrl.act("m1", "undo")
    duo.ctrl.act("m1", "undo")
    assert steps(["m1", "m2"]) == ([], ["m1"]) and duo.ctrl._duos.clicks("m1") == (0, 2)
    duo.ctrl.act("m1", "redo")
    assert steps(["m1", "m2"]) == (["m1"], ["m2"])


def test_filter_leaves_a_panel_whose_choices_did_not_change(duo):
    choose(duo, "m2", 5)
    duo.ctrl.act("m1", "filter")
    assert duo.ran == [("m2", "filter")]


def test_the_second_panel_waits_for_the_first_one_to_be_over(duo, monkeypatch):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain = duo.ctrl.run
    feedback = object()

    def slow(module_id, command, confirmed=False):
        result = plain(module_id, command)
        if len(duo.ran) == 1:
            duo.ctrl._feedback = feedback  # its operation goes on
        return result
    monkeypatch.setattr(duo.ctrl, "run", slow)
    duo.ctrl.act("m1", "filter")
    assert len(duo.ran) == 1 and duo.ctrl._duos.running
    duo.ctrl.act("m1", "filter")  # a second click meanwhile
    assert len(duo.ran) == 1
    duo.ctrl._feedback = None
    duo.ctrl._duos.over()
    _APP.processEvents()
    _APP.processEvents()
    assert len(duo.ran) == 2 and not duo.ctrl._duos.running
    assert duo.ctrl._duos.clicks("m1") == (1, 0)


def test_a_canceled_filter_leaves_the_other_panel_alone(duo, monkeypatch):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain = duo.ctrl.run

    def slow(module_id, command, confirmed=False):
        duo.ctrl._feedback = object()
        return plain(module_id, command)
    monkeypatch.setattr(duo.ctrl, "run", slow)
    duo.ctrl.act("m1", "filter")
    duo.ctrl._feedback = None
    duo.ctrl._duos.over(canceled=True)
    _APP.processEvents()
    assert len(duo.ran) == 1 and not duo.ctrl._duos.running


def test_unfilter_takes_back_both_the_newest_first(duo):
    for name in ("m1", "m2"):
        duo.history.add(name)
    modules = [dict(module, applied={"L": {"print": "p", "conditions": [], "base": ""}}) for module in duo.ctrl.modules()]
    duo.ctrl.save(modules)
    duo.ctrl.act("m1", "unfilter")
    assert duo.ran == [("m2", "unfilter"), ("m1", "unfilter")]
    duo.ran.clear()
    duo.ctrl.act("m1", "undo")  # one click gives both back
    assert [name for name, command in duo.ran if command == "undo"] == ["m1", "m2"]


def test_a_panel_of_no_duo_acts_alone(duo):
    duo.ctrl.save(model.with_duo(duo.ctrl.modules(), "m1", ""))
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    duo.ctrl.act("m1", "filter")
    assert duo.ran == [("m1", "filter")]


def test_a_filter_that_fails_leaves_the_other_panel_alone(duo, monkeypatch):
    """The panel says why; its mate filtered alone would show a result nobody asked for."""
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain = duo.ctrl.run

    def slow(module_id, command, confirmed=False):
        duo.ctrl._feedback = object()
        return plain(module_id, command)
    monkeypatch.setattr(duo.ctrl, "run", slow)
    duo.ctrl.act("m1", "filter")
    first = duo.ran[0][0]
    duo.ctrl._release(failed=True)
    _APP.processEvents()
    assert duo.ran == [(first, "filter")] and not duo.ctrl._duos.running


def test_the_second_panel_waits_for_the_task_of_the_first_one_to_leave_the_list(duo, monkeypatch):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain, busy = duo.ctrl.run, {"now": False}

    def run(module_id, command, confirmed=False):
        busy["now"] = True
        return plain(module_id, command)
    monkeypatch.setattr(duo.ctrl, "run", run)
    monkeypatch.setattr(duo.ctrl, "_filtering_busy", lambda: busy["now"])
    duo.ctrl.act("m1", "filter")
    assert len(duo.ran) == 1 and duo.ctrl._duos.running, "refused while the task is listed, it would be lost"
    busy["now"] = False
    support.QtCore.QThread.msleep(importlib.import_module(PKG + ".ui.controllers.panel_duos").WAIT_MS + 20)
    _APP.processEvents()
    assert len(duo.ran) == 2


def test_reset_takes_both_panels_back_in_one_step(duo):
    for name in ("m1", "m2"):
        duo.history.add(name)
    plain = duo.ctrl.run

    def run(module_id, command, confirmed=False):
        result = plain(module_id, "unfilter" if command == "reset" else command)
        if command == "reset":
            duo.ran[-1] = (module_id, "reset")
        return result
    duo.ctrl.run = run
    try:
        duo.ctrl.act("m1", "reset")
        assert duo.ran == [("m2", "reset"), ("m1", "reset")]
        duo.ran.clear()
        duo.ctrl.act("m1", "undo")
        assert [name for name, command in duo.ran if command == "undo"] == ["m1", "m2"]
    finally:
        del duo.ctrl.run


def test_a_mate_being_edited_is_left_out_of_every_button(duo, monkeypatch):
    for name in ("m1", "m2"):
        duo.history.add(name)
    monkeypatch.setattr(duo.ctrl, "_panel_editing", lambda host: host == "module_m2")
    assert duo.ctrl._duos.acting("m1") == ["m1"]
    assert [op.op_id for op in duo.ctrl._duos.operations("m1")[0]] == [1]
    assert duo.ctrl._duos.clicks("m1") == (1, 0)


def test_what_still_waits_is_selected_again_after_an_undo(duo, monkeypatch):
    """Undo changes the filter of the layer, which empties its selection."""
    layer = types.SimpleNamespace(id=lambda: "L")
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", lambda key: layer if key else None, raising=False)
    for name in ("m1", "m2"):
        tab = duo.ctrl.tab(name)
        monkeypatch.setattr(tab, "waiting", lambda found, pointed=False, name=name: [] if pointed or name == "m1"
                            else ['"n" >= 5'])
    duo.ctrl._driver.select_waiting.reset_mock()
    duo.ctrl.show_waiting(["m1", "m2"])
    duo.ctrl._driver.select_waiting.assert_called_once_with("module_m2", layer, quiet=True)  # no map follows it
    duo.ctrl.save(model.changed_module(duo.ctrl.modules(), "m2", auto=True))
    duo.ctrl._driver.select_waiting.reset_mock()
    duo.ctrl.show_waiting(["m1", "m2"])
    duo.ctrl._driver.select_waiting.assert_not_called()


def test_a_panel_deleted_takes_its_selection_and_its_place_with_it(duo):
    room = duo.ctrl._dock._fm_sections.room = types.SimpleNamespace(forget=lambda keys: gone.extend(keys),
                                                                    project_changed=lambda: None)
    gone = []
    duo.ctrl._driver.drop_selection.reset_mock()
    duo.ctrl.save([module for module in duo.ctrl.modules() if module["id"] != "m2"])
    duo.ctrl._driver.drop_selection.assert_called_once_with("module_m2")
    assert gone == ["module_m2"] and room is duo.ctrl._dock._fm_sections.room


# --- what the band says -------------------------------------------------------------------------------------------

@pytest.fixture
def told(duo):
    return importlib.import_module(PKG + ".ui.controllers.panel_criteria").PanelCriteria(duo.ctrl)


def test_every_choice_of_a_panel_is_a_criterion_and_its_cross_takes_it_back(duo, told):
    assert told.every() == {"module_m1": [], "module_m2": []}
    choose(duo, "m1", 3)
    ((row_id, text),) = told.every()["module_m1"]
    assert row_id == "m1.w2" and "3" in text
    told.drop("module_m1", row_id)
    _APP.processEvents()
    assert told.every() == {"module_m1": [], "module_m2": []}
    assert duo.ran == [], "a panel that waits for Filter is not filtered by its cross"


def test_a_cross_does_nothing_while_the_panel_works_nor_for_a_row_gone(duo, told):
    choose(duo, "m1", 3)
    duo.ctrl._feedback = object()
    assert told.is_busy()
    told.drop("module_m1", "m1.w2")
    duo.ctrl._feedback = None
    told.drop("module_m1", "m1.w99")
    told.drop("module_m77", "m1.w2")
    assert len(told.every()["module_m1"]) == 1


def test_clear_resets_the_duo(duo, told, monkeypatch):
    asked = []
    monkeypatch.setattr(duo.ctrl, "act", lambda name, command: asked.append((name, command)))
    told.clear("module_m2")
    told.clear("module_m77")
    assert asked == [("m2", "reset")]


def test_the_figures_count_what_is_selected_then_what_is_shown(duo, told, monkeypatch):
    layer = types.SimpleNamespace(id=lambda: "L", name=lambda: "places", isValid=lambda: True,
                                  selectedFeatureCount=lambda: 36, featureCount=lambda: 1200)
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", lambda key: layer if key == "L" else None, raising=False)
    assert told.figures(["module_m1", "module_m2"]) == ""
    choose(duo, "m1", 3)
    assert told.figures(["module_m1", "module_m2"]) == "Selected: 36 places"
    modules = duo.ctrl.modules()
    from core.modules.apply_plan import settings
    applied = dict(modules[0], applied={"L": {"print": "p", "conditions": ["x"], "base": ""}})
    applied["applied_settings"] = settings(applied)
    duo.ctrl.save([applied] + modules[1:])
    said = told.figures(["module_m1", "module_m2"])
    assert said.startswith("Shown: 1") and said.endswith("200 places")
    layer.featureCount = lambda: -1  # a service that does not know
    assert told.figures(["module_m1"]) == ""


def test_the_figures_name_the_layer_the_duo_is_about_and_those_linked_under_it(duo, told, monkeypatch):
    def layer(name, chosen, shown):
        return types.SimpleNamespace(id=lambda: name[0].upper(), name=lambda: name, isValid=lambda: True,
                                     selectedFeatureCount=lambda: chosen, featureCount=lambda: shown)
    layers = {"L": layer("places", 12, 36), "V": layer("visits", 30, 90), "D": layer("districts", 1, 4)}
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", layers.get, raising=False)
    reading = types.SimpleNamespace(told=("L", "V"), layers=("D", "L", "V"))
    monkeypatch.setattr(duo.ctrl._facets, "known", lambda host_id: reading)
    choose(duo, "m1", 3)
    assert told.figures(["module_m1", "module_m2"]) == "Selected: 12 places · 30 visits"
    modules = duo.ctrl.modules()
    from core.modules.apply_plan import settings
    holds = {"print": "p", "conditions": ["x"], "base": ""}
    applied = dict(modules[0], applied={"D": holds, "V": holds, "L": holds})
    applied["applied_settings"] = settings(applied)
    duo.ctrl.save([applied] + modules[1:])
    # The districts only lead to the places: what is chosen there is said by the band already
    assert told.figures(["module_m1", "module_m2"]) == "Shown: 36 places · 90 visits"


def _filters(duo, **layers):
    modules = duo.ctrl.modules()
    for module in modules:
        module["applied"] = {layer: {"print": "p", "conditions": ["x"], "base": ""}
                             for layer in layers.get(module["id"], "")}
    duo.ctrl.save(modules)


def test_a_layer_is_released_by_the_panels_that_filter_it_and_no_other_layer_is(duo):
    _filters(duo, m1="LV", m2="L")
    duo.history.add("m1")
    duo.history.add("m2")
    assert duo.ctrl.release(["L", "elsewhere"], names=["m1", "m2"]) == {"L"}
    assert duo.ran == [("m2", "unfilter", ["L"], []), ("m1", "unfilter", ["L"], [])]  # the last one applied first
    assert duo.ctrl._duos._groups == [{"m2": 3, "m1": 4}], "one Undo takes both"
    duo.ran.clear()
    assert duo.ctrl.release(["V"], names=["m1", "m2"], whole=True) == {"V"}
    assert duo.ran == [("m1", "unfilter", ["V"], ["V"])]
    duo.ran.clear()
    assert duo.ctrl.release(["elsewhere"], names=["m1", "m2"]) == set() and duo.ran == []


def test_a_layer_left_without_any_filter_is_cleared_by_the_last_of_the_two(duo):
    _filters(duo, m1="L", m2="L")
    duo.history.add("m1")
    duo.history.add("m2")
    duo.ctrl.release(["L"], names=["m1", "m2"], whole=True)
    assert duo.ran == [("m2", "unfilter", ["L"], []), ("m1", "unfilter", ["L"], ["L"])]


def test_nothing_is_released_while_an_operation_is_under_way(duo):
    _filters(duo, m1="L")
    duo.ctrl._feedback = object()
    try:
        assert duo.ctrl.release(["L"], names=["m1"]) == {"L"} and duo.ran == []
    finally:
        duo.ctrl._feedback = None


def test_a_panel_being_edited_keeps_its_layers_and_one_that_fails_leaves_them_to_the_button(duo, monkeypatch):
    """2026-12-18 (review): a panel that could not take its conditions back counted its layers as given back all the
    same, and the click did nothing more. Being edited, it says so and they stay; without its page, they are the
    button's to clear; failed, they are too when nothing was to be left on them, and stay when its own conditions
    were asked for: the button would clear the filter that was there before them too."""
    _filters(duo, m1="L", m2="V")
    answers = {"m1": None, "m2": types.SimpleNamespace(error="refused")}
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command, **_more: answers[module_id])
    assert duo.ctrl.release(["L"], names=["m1"]) == {"L"} == duo.ctrl.release(["L"], names=["m1"], whole=True)
    assert duo.ctrl.release(["V"], names=["m2"], whole=True) == set()
    assert duo.ctrl.release(["V"], names=["m2"]) == {"V"}
    # The panels left are not asked: their layers stay with those of the one that failed, or go to the button with them
    duo.history.add("m1")
    duo.history.add("m2")  # the last one applied, asked first
    assert duo.ctrl.release(["L", "V"], names=["m1", "m2"]) == {"L", "V"}
    assert duo.ctrl.release(["L", "V"], names=["m1", "m2"], whole=True) == set()
    page, asked = duo.ctrl.tab, []
    monkeypatch.setattr(duo.ctrl, "tab", lambda name: None if name == "m1" else page(name))
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command, **_more: asked.append(module_id))
    assert duo.ctrl.release(["L"], names=["m1"]) == set() and asked == []


# --- the steps of one click: several duos, the Unfilter button, the passes a panel asks by itself -----------------

KEY = "filtermate_unfilter"


def test_a_larger_group_takes_in_the_groups_it_holds(duo):
    duos = duo.ctrl._duos
    duos._together({"m1": 1, "m2": 2})
    duos._together({"m1": 5, "m2": 6})
    duos._together({"m1": 1, "m2": 2, "m3": 3})
    assert duos._groups == [{"m1": 5, "m2": 6}, {"m1": 1, "m2": 2, "m3": 3}]
    duos._together({"m3": 9})  # one step alone is no group
    assert len(duos._groups) == 2


def test_clear_of_the_band_is_one_step_of_undo_however_many_panels_it_resets(duo, told, monkeypatch):
    """2026-12-18 (review): « Clear » reset each duo in its turn, one step of Undo for each."""
    modules = duo.ctrl.modules()
    duo.ctrl.save(model.changed_module(model.with_module(modules, model.copy_module(modules, "m1", "Third")), "m3",
                                       place="top"))
    choose(duo, "m2", 5)
    choose(duo, "m3", 4)
    plain = duo.ctrl.run
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command, confirmed=False: plain(
        module_id, "unfilter" if command == "reset" else command))
    told.clear("module_m2")
    assert sorted(name for name, _command in duo.ran) == ["m1", "m2", "m3"]
    assert [sorted(group) for group in duo.ctrl._duos._groups] == [["m1", "m2", "m3"]]
    assert duo.ctrl._duos.clicks("m1") == (1, 0)
    duo.ran.clear()
    duo.ctrl.act("m1", "undo")
    assert sorted(duo.ran) == [("m1", "undo"), ("m2", "undo"), ("m3", "undo")]
    assert duo.ctrl._duos.clicks("m1") == (0, 1)


def test_the_band_is_busy_while_a_panel_asks_about_its_large_targets(duo, told):
    duo.ctrl._confirming = object()
    try:
        assert told.is_busy()
    finally:
        duo.ctrl._confirming = None


def _click_of_the_menu(duo):
    """The panel m1 gave back its layer (its step 1), the button cleared another one (its operation 7)."""
    duos = duo.ctrl._duos
    _filters(duo, m1="L")
    marks = duos.marks()
    duo.ctrl.release(["L"], names=["m1"])
    duos.together_since(marks, {KEY: 7})
    duo.ran.clear()
    return duos


def test_the_click_on_unfilter_and_the_step_of_the_panel_it_was_made_with_are_taken_together(duo):
    """2026-12-18 (review): one click in the menu of Unfilter, two steps of Undo. Undo enters by the click, the
    newest (``HistoryController._take_unfilter``): the step of the panel follows."""
    duos = _click_of_the_menu(duo)
    assert duos._groups == [{"m1": 1, KEY: 7}]
    assert duos.made_with(KEY, 7) == {"m1": 1} and duos.made_with(KEY, 8) == {} and duos.made_with(KEY, None) == {}
    assert duos.joined(KEY) == ({7}, set()) and duos.clicks("m1") == (1, 0)
    assert duos.joined("another history") == (set(), set())
    assert duos.ready_with(KEY, 7) is True
    duos.take_with(KEY, 7, True)
    assert duo.ran == [("m1", "undo")] and duos.joined(KEY) == (set(), {7})
    assert duos.take_with(KEY, 7, True) == [] and len(duo.ran) == 1  # no longer the next step of the panel
    duos.take_with(KEY, 7, False)
    assert duo.ran[-1] == ("m1", "redo")


def test_the_tooltip_reads_the_words_of_the_whole_click(duo):
    """``HistoryController._click_words``: from the click of the button, the words of the steps of the panels it
    takes with it; from the steps of the panels, the click they were made with."""
    duos = _click_of_the_menu(duo)
    assert duos.click_of(KEY, [1]) == 7 and duos.click_of(KEY, [2, 9]) is None and duos.click_of(KEY, []) is None
    said = duos.said_with(KEY, 7, True)
    assert said == ["step of m1"] == duo.ctrl.said_with(KEY, 7, True)
    assert duos.said_with(KEY, 7, False) == [] and duos.said_with(KEY, 8, True) == []  # nothing undone; another click
    duos.take_with(KEY, 7, True)
    assert duos.said_with(KEY, 7, True) == [] and duos.said_with(KEY, 7, False) == said
    assert duo.ctrl.click_of(KEY, [1]) == 7


def test_the_click_is_counted_as_the_bar_counts_the_steps_of_the_panels(duo, monkeypatch):
    """While the panel the bar serves is edited, Undo walks its steps alone (``walked``): the click of the button
    made with a step of another panel is no longer counted with it, and counts for itself."""
    duos = _click_of_the_menu(duo)
    assert duos.joined(KEY, "m2") == ({7}, set())
    monkeypatch.setattr(duo.ctrl, "_panel_editing", lambda key: key == "module_m2")
    assert duos.walked("m2") == ["m2"] and duos.joined(KEY, "m2") == (set(), set())
    assert duos.joined(KEY, "m1") == ({7}, set())  # from the other panel, the one edited is left out, not m1


def test_the_step_of_the_panel_undone_alone_leaves_the_click_alone(duo):
    """The banner of the panels window took the step of the panel back: the click of the button, undone after it,
    finds nothing to take with it."""
    duos = _click_of_the_menu(duo)
    duo.ctrl.run("m1", "undo")
    duo.ran.clear()
    assert duos.take_with(KEY, 7, True) == [] and duo.ran == []


def test_a_panel_at_work_keeps_the_click_from_being_half_undone(duo):
    duos = _click_of_the_menu(duo)
    duo.ctrl._feedback = object()
    try:
        assert duos.ready_with(KEY, 7) is False and duos.ready_with(KEY, 8) is True
        assert duos.take_with(KEY, 7, True) == [] and duo.ran == []
    finally:
        duo.ctrl._feedback = None


def test_redo_of_the_step_of_the_panel_asks_for_the_click_made_with_it(duo, monkeypatch):
    """Redo enters by the step of the panel, the oldest one undone (``act``): the click of the button follows, and
    says them both (``HistoryController.take_unfilter_of``)."""
    duos, asked = _click_of_the_menu(duo), []
    history = types.SimpleNamespace(redo_lost=lambda: frozenset(), take_unfilter_of=lambda op_id, undo, said: (
        asked.append((op_id, undo, said)) or True))
    monkeypatch.setattr(duo.ctrl._dock, "_history_controller", lambda: history, raising=False)
    duos.take_with(KEY, 7, True)
    run = duo.ctrl.run
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command: types.SimpleNamespace(
        error=run(module_id, command).error, done={"L": "Layer"}))  # it changed a layer: its words are said
    duo.ctrl.act("m1", "redo")
    assert duo.ran[-1] == ("m1", "redo") and asked == [(7, False, ("step of m1",))]
    duo.history.add("m2")  # a step of no click of the button
    duo.ctrl.act("m1", "undo")
    assert len(asked) == 1


def test_the_passes_one_gesture_asks_of_two_panels_are_one_step_of_undo(duo):
    """2026-12-18 (review): a choice the card of the other panel follows asked for the pass of both, and Undo took
    them one by one."""
    duos, lot = duo.ctrl._duos, {}
    duos.asked("m1", lot)
    assert duos.lot("m1") is lot and duos.lot("m2") is None
    duo.history.add("m1")
    duos.over()
    assert lot == {"m1": 1} and duos._groups == [] and duos.lot("m1") is None
    duos.asked("m2", lot)
    duos.over(canceled=True)  # refused: no step, nothing put with the first
    assert lot == {"m1": 1} and duos._groups == []
    duos.asked("m2", lot)
    duo.history.add("m2")
    duos.over()
    assert duos._groups == [{"m1": 1, "m2": 2}] and duos.clicks("m1") == (1, 0)
    duos.asked("m1", None)  # a pass alone
    duo.history.add("m1")
    duos.over()
    assert duos._groups == [{"m1": 1, "m2": 2}] and duos.clicks("m1") == (2, 0)


def test_the_project_is_read_once_to_say_every_panel_and_again_after(duo, monkeypatch):
    store = support.controller_module.store
    reads, plain = [], store.read_modules
    monkeypatch.setattr(store, "read_modules", lambda: reads.append(True) or plain())
    duo.ctrl.refresh_status()
    assert len(reads) == 1 and duo.ctrl._read_once is None
    duo.ctrl.modules()
    assert len(reads) == 2


# --- each half of the dock chosen separately ------------------------------------------------------------------------

@pytest.fixture
def apart(duo, monkeypatch):
    """m1 and m3 above, m2 below, a duo with m1; ``apart.show(above, below)``: the panels that show."""
    ctrl, duo.states["m3"] = duo.ctrl, "none"
    modules = model.with_module(ctrl.modules(), model.copy_module(ctrl.modules(), "m1", "Third"))
    ctrl.save(model.changed_module(modules, "m3", place="top"))
    view_module = importlib.import_module(PKG + ".ui.layout.duo_view")

    class View:
        apart, shown = True, ("", "")
        _sections = types.SimpleNamespace(detached=set(), _is_custom=lambda key: str(key).startswith("module_"))
        working, on = view_module.DuoView.working, True
        explorer = view_module.DuoView.explorer

        def _open_keys(self):
            return tuple(key or None for key in self.shown)

        def showing(self):
            return self.shown

        def served(self):
            return [key for key in self.shown if key.startswith("module_")]

        def said(self):
            return []

        def under_agent(self):
            return False

        def update_criteria(self):
            pass
    ctrl._view = duo.view = View()
    ctrl._dock._fm_sections.is_open = lambda key: key in duo.view.shown
    told = []
    monkeypatch.setattr(ctrl._driver, "set_mates", told.append, raising=False)
    duo.told = told

    def show(above, below):
        duo.view.shown = (above, below)
        ctrl.halves_changed()
    duo.show = show
    show("module_m1", "module_m2")
    yield duo
    ctrl._view = None


def test_the_two_panels_that_show_work_together_whatever_the_project_says(apart):
    duos = apart.ctrl._duos
    assert duos.of("m2") == ["m1", "m2"] and duos.duo("m2") == ["m1", "m2"]
    apart.show("module_m3", "module_m2")
    assert duos.of("m2") == duos.of("m3") == duos.acting("m3") == ["m3", "m2"]
    assert duos.of("m1") == ["m1"]  # its mate shows with another one
    assert duos.duo("m3") == ["m3"] and duos.duo("m2") == ["m2"], "each margin keeps to the layers of its panel"
    assert apart.told[-1] == {"module_m3": "module_m2", "module_m2": "module_m3"}, "their choices are crossed"


def test_a_panel_beside_a_section_of_filtermate_works_alone(apart):
    for pair in (("exploring", "module_m2"), ("", "module_m2")):
        apart.show(*pair)
        assert apart.ctrl._duos.of("m2") == ["m2"]
    apart.show("module_m1", "filtering")
    assert apart.ctrl._duos.of("m1") == ["m1"]


def test_one_filter_and_one_undo_for_the_two_panels_that_show(apart):
    apart.show("module_m3", "module_m2")
    choose(apart, "m3", 3)
    choose(apart, "m2", 5)
    apart.ran.clear()
    apart.ctrl.act("m2", "filter")
    assert sorted(apart.ran) == [("m2", "filter"), ("m3", "filter")]
    apart.ran.clear()
    apart.ctrl.act("m3", "undo")
    assert sorted(apart.ran) == [("m2", "undo"), ("m3", "undo")]


def test_above_filtering_a_choice_selects_and_the_bar_stays_with_filtering(apart):
    """Asked on 17/12/2026: a custom panel in the place of EXPLORING; the filter comes after, with a predicate and a
    buffer. With FILTERING folded, or elsewhere, the panel filters by itself."""
    apart.show("module_m1", "filtering")
    apart.ctrl.section_opened("filtering")
    choose(apart, "m1", 4)
    assert apart.ctrl.active_id() is None
    for below in ("", "exporting"):
        apart.show("module_m1", below)
        apart.ctrl.section_opened(below or None)
        choose(apart, "m1", 5 if below else 6)
        assert apart.ctrl.active_id() == "m1"


def test_the_bar_names_the_panels_it_acts_on(apart):
    apart.show("module_m3", "module_m2")
    apart.ctrl.section_opened("module_m2")
    titles = {module["id"]: module["title"] for module in apart.ctrl.modules()}
    assert apart.ctrl.served_titles() == [titles["m3"], titles["m2"]]
    assert apart.ctrl.filtering() == []  # Unfilter takes back what those that filter wrote
    modules = apart.ctrl.modules()
    modules[0]["applied"] = modules[1]["applied"] = {"L": {"print": "p", "conditions": ["x"], "base": ""}}
    apart.ctrl.save(modules)
    assert apart.ctrl.filtering() == ["m2"] and apart.ctrl.filtering(["m1", "m3"]) == ["m1"]
    apart.ctrl.section_opened("filtering")
    assert apart.ctrl.served_titles() == []


def test_a_mate_in_its_own_panel_stays_one(apart):
    apart.view._sections.detached.add("module_m1")
    apart.show("module_m3", "module_m2")
    assert apart.ctrl._duos.of("m1") == ["m1", "m2"] and apart.ctrl._duos.of("m3") == ["m3"]
