# -*- coding: utf-8 -*-
"""« Filter directly » set by a turn of the agent is undone with the turn (report of 20/12/2026: undoing a turn left
it ticked). The option is an entry of the project beside the panels (``store.direct``); the effect of the turn puts it
back after the panels, either way, through the dock as its entry in a menu does, and only while it is as the turn left
it. The real undo of a turn, loaded as in test_layout_edit_guards.py."""
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import dock, model, store, turn_effects  # noqa: F401 - dock is a fixture

pytestmark = pytest.mark.unit


@pytest.fixture
def option(dock, monkeypatch):  # noqa: F811
    """The option of the project, set through the dock (``ModulesController.set_direct``)."""
    state = {"on": True, "order": []}
    monkeypatch.setattr(store, "direct", lambda project=None: state["on"])
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())

    def set_direct(on, quiet=False):
        assert quiet is True  # no pass in the middle of an undo
        state["order"].append("direct")
        state["on"] = on
    dock._fm_modules.set_direct.side_effect = set_direct
    dock._fm_modules.reload.side_effect = lambda: state["order"].append("panels")
    return state


DIRECT = ("direct", "", False, True)


def test_undone_the_option_is_put_back_and_applied_again(dock, option):  # noqa: F811
    done, left = turn_effects.apply_effects([DIRECT], undo=True)
    assert option["on"] is False and left == [] and len(done) == 1
    done, left = turn_effects.apply_effects([DIRECT], undo=False)
    assert option["on"] is True and left == [] and len(done) == 1


def test_set_by_the_user_since_it_is_theirs(dock, option):  # noqa: F811
    option["on"] = False  # unticked by the user after the turn
    done, left = turn_effects.apply_effects([DIRECT], undo=True)
    assert done == [] and len(left) == 1
    dock._fm_modules.set_direct.assert_not_called()


def test_a_dock_that_refuses_says_it_left(dock, option):  # noqa: F811
    dock._fm_modules.set_direct.side_effect = model.ModuleError("Wait for filtering to finish.")
    done, left = turn_effects.apply_effects([DIRECT], undo=True)
    assert option["on"] is True and done == [] and len(left) == 1


@pytest.mark.parametrize("undo", [True, False])
def test_after_the_panels_whichever_way(dock, option, undo):  # noqa: F811
    """The option writes the panels too (each one's ``auto``): the effect of the panels compares them first."""
    before = model.parse(model.dumps(dock.saved["modules"]))[0]
    after = model.parse(model.dumps([dict(before[0], auto=True, title="New")]))[0]
    assert before != after
    dock.saved["modules"] = [dict(tab) for tab in after]
    effects = [("modules", "", model.dumps(before), model.dumps(after)), DIRECT]
    for way in (True, False)[:1 if undo else 2]:
        option["order"].clear()
        done, left = turn_effects.apply_effects(effects, undo=way)
    assert left == [] and option["order"] == ["panels", "direct"] and option["on"] is not undo


def test_several_steps_put_it_back_once(dock, option):  # noqa: F811
    """Ticked by a step, unticked by the next: one change from what the first found to what the last left, or none."""
    option["on"] = False
    done, left = turn_effects.apply_effects([("direct", "", False, True), ("direct", "", True, False)], undo=True)
    assert done == [] and left == [] and option["order"] == []
    option["on"] = True
    steps = [("direct", "", False, True), ("direct", "", True, False), ("direct", "", False, True)]
    done, left = turn_effects.apply_effects(steps, undo=True)
    assert len(done) == 1 and left == [] and option["order"] == ["direct"] and option["on"] is False


def test_the_option_set_since_leaves_the_panels_of_the_turn_undone(dock, option):  # noqa: F811
    """« Filter directly » set by the user after the turn writes ``auto`` on every panel: the panels the turn made or
    changed are still its own, and go back."""
    before = model.parse(model.dumps(dock.saved["modules"]))[0]
    after = model.parse(model.dumps(before + [dict(before[0], id="m2", title="Made")]))[0]
    dock.saved["modules"] = [dict(tab, auto=True) for tab in after]  # ticked by the user since
    done, left = turn_effects.apply_effects([("modules", "", model.dumps(before), model.dumps(after))], undo=True)
    assert left == [] and [tab["id"] for tab in dock.saved["modules"]] == ["m1"]
