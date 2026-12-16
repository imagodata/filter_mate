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
