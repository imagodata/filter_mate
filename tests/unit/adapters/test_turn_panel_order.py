# -*- coding: utf-8 -*-
"""The order of the custom panels, once a turn of the agent is undone or done again (``turn_effects.apply_effects``)."""
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import TAB, dock, model, turn_effects  # noqa: F401 - dock is a fixture

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def project(monkeypatch):
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())


def _panels(names):
    """Panels in that order; « B* » is the panel B changed."""
    modules = [dict(TAB, id=f"m{ord(name[0]) - 64}", title=name) for name in names.split()]
    assert _said(model.parse(model.dumps(modules))[0]) == names
    return model.parse(model.dumps(modules))[0]


def _said(modules):
    return " ".join(tab["title"] for tab in modules)


def _go(dock, there, now, wanted):  # noqa: F811
    """The panels ``now``, those a turn left being ``there`` and those to go to ``wanted``."""
    dock.saved["modules"] = _panels(now)
    done, left = turn_effects.apply_effects(
        [("modules", "", model.dumps(_panels(wanted)), model.dumps(_panels(there)))], undo=True)
    found = _said(dock.saved["modules"])
    assert len(done) == (found != now), "said undone when something was"
    return found, left


@pytest.mark.parametrize("before, after", [
    ("A B X", "A* N B* M X"),  # two splits
    ("A B X", "B* X"),  # one removed, the one after it changed
    ("A B X", "X A B"),  # one moved, nothing else
    ("A B X", "X* N B"),  # removed, made, changed and moved
    ("A", "A N"),
])
def test_the_panels_come_back_in_their_order_then_go_again(dock, before, after):  # noqa: F811
    """Each put at its place in turn, two of them changed places (follow-ups of #227)."""
    undone, again = _go(dock, after, after, before), _go(dock, before, before, after)
    assert (undone, again) == ((before, []), (after, []))


@pytest.mark.parametrize("before, after, now, found", [
    ("A B X", "B* X", "X B*", "A X B"),  # the user put X first: A comes back before the panels it stood before
    ("A B X", "B* X", "B* X U", "A B X U"),  # a panel of theirs, made since
    ("A B X", "B* X", "B* U X", "A B U X"),
    ("A B X", "A* N B X", "A* N U B X", "A U B X"),  # after one that goes: after the one before it
    ("A B X", "X A B", "X A", "A X"),  # one of them deleted since
])
def test_the_panels_the_user_moved_or_made_since_keep_their_place(dock, before, after, now, found):  # noqa: F811
    assert _go(dock, after, now, before) == (found, [])


def test_a_panel_only_moved_then_moved_again_by_the_user_stays(dock):  # noqa: F811
    assert _go(dock, "X A B", "A X B", "A B X") == ("A X B", [])


def test_a_panel_of_the_user_under_the_freed_id_keeps_its_place(dock):  # noqa: F811
    """A panel made takes the smallest id that is free: the one the turn removed may be of theirs since."""
    dock.saved["modules"] = _panels("B X A!")
    texts = [model.dumps(_panels(names)) for names in ("A B X", "B X")]
    effects = [("modules", "", *texts)]
    for undo, named in ((True, ["A!"]), (False, []), (True, ["A!"])):  # nothing undone: nothing to do again
        _done, left = turn_effects.apply_effects(effects, undo=undo)
        assert (left, _said(dock.saved["modules"])) == (named, "B X A!")


def test_a_turn_that_only_filters_directly_leaves_the_panels_the_user_moved_unsaid(dock):  # noqa: F811
    """« Filter directly » writes the panels, the turn moved none: nothing of it is left."""
    dock.saved["modules"] = [dict(tab, auto=True) for tab in _panels("B A")]
    texts = [model.dumps(_panels("A B")), model.dumps([dict(tab, auto=True) for tab in _panels("A B")])]
    _done, left = turn_effects.apply_effects([("modules", "", *texts)], undo=True)
    assert (left, _said(dock.saved["modules"])) == ([], "B A")


def test_a_panel_of_the_turn_that_the_user_changed_stays_in_its_place(dock):  # noqa: F811
    dock.saved["modules"] = _panels("A* N! B X")  # N, made by the turn, changed by the user since
    texts = [model.dumps(_panels(names)) for names in ("A B X", "A* N B X")]
    done, left = turn_effects.apply_effects([("modules", "", *texts)], undo=True)
    assert (left, _said(dock.saved["modules"])) == (["N!"], "A N! B X")
