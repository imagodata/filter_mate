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
        self.done.setdefault(name, []).append(types.SimpleNamespace(op_id=self.number))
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
    monkeypatch.setattr(runner, "state_of", lambda module, _project: states[module["id"]])

    def run(module_id, command, confirmed=False):
        ran.append((module_id, command))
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
    duo.ctrl._driver.select_waiting.assert_called_once_with("module_m2", layer)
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


def test_the_project_is_read_once_to_say_every_panel_and_again_after(duo, monkeypatch):
    store = support.controller_module.store
    reads, plain = [], store.read_modules
    monkeypatch.setattr(store, "read_modules", lambda: reads.append(True) or plain())
    duo.ctrl.refresh_status()
    assert len(reads) == 1 and duo.ctrl._read_once is None
    duo.ctrl.modules()
    assert len(reads) == 2
