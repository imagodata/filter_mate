# -*- coding: utf-8 -*-
"""The tooltips of Undo and Redo of the action bar (ui/controllers/history_tips.py): one composition for the three
histories they walk."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

from core.domain.history_timeline import KIND_AGENT, KIND_COVERAGE, KIND_VECTOR  # same strings in both packages

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_PKG = "fm_history_tips"


@pytest.fixture
def tips(monkeypatch):
    """The module alone, in a package of its own (the package ui.controllers imports Qt classes)."""
    for name, path in ((_PKG, None), (f"{_PKG}.ui", None), (f"{_PKG}.ui.controllers", None),
                       (f"{_PKG}.core", _ROOT / "core")):
        package = types.ModuleType(name)
        package.__path__ = [str(path)] if path else []
        monkeypatch.setitem(sys.modules, name, package)
    spec = importlib.util.spec_from_file_location(f"{_PKG}.ui.controllers.history_tips",
                                                  _ROOT / "ui" / "controllers" / "history_tips.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_tr", lambda text: text)
    return module


def test_undo_says_what_it_undoes_from_which_history_and_how_far(tips):
    assert tips.button_tip(True, 'Filter: "type" = 1', KIND_VECTOR, 3).split("\n") == [
        'Undo: Filter: "type" = 1', "History: vector filters of the dock", "Steps to undo: 3",
        "Right-click: the history of the project"]
    assert tips.button_tip(False, "Clip", KIND_COVERAGE, 1, "DEM").split("\n")[:3] == [
        "Redo: Clip", "History: raster / point cloud filters of DEM", "Steps to redo: 1"]


def test_nothing_to_do_still_names_the_history_and_the_right_click(tips):
    assert tips.button_tip(True, "", KIND_AGENT, 4).split("\n") == [
        "Nothing to undo.", "History: turns of the agent", "Right-click: the history of the project"]
    # Another section open: no history walked.
    assert tips.button_tip(False).split("\n") == ["Nothing to redo.", "Right-click: the history of the project"]
    assert tips.history_name(KIND_COVERAGE) == "raster / point cloud filters" and tips.history_name("") == ""


def test_a_long_request_is_cut_on_one_line(tips):
    first = tips.button_tip(True, "keep\n  the " + "x" * 200, KIND_AGENT, 1).split("\n")[0]
    assert first.startswith("Undo: keep the x") and first.endswith("…") and len(first) == len("Undo: ") + 80


def test_a_step_without_words_is_still_said_to_be_undoable(tips):
    """A button that would do something never says there is nothing to do, even when its step has no label."""
    assert tips.button_tip(True, "", KIND_VECTOR, 2, available=True).split("\n") == [
        "Undo", "History: vector filters of the dock", "Steps to undo: 2", "Right-click: the history of the project"]
    assert tips.button_tip(False, "Clip", KIND_COVERAGE, 1, "DEM", available=False).split("\n")[0] == "Nothing to redo."


def test_no_right_click_line_without_the_history_panel(tips):
    assert tips.button_tip(True, "Turn", KIND_AGENT, 1, right_click=False).split("\n") == [
        "Undo: Turn", "History: turns of the agent", "Steps to undo: 1"]


def test_a_go_back_is_named_as_what_the_click_undoes_not_as_a_turn_of_the_agent(tips):
    """H7: Undo and Redo take a go-back of the history panel first, whatever section is open: the tooltip says so,
    and does not name it a turn of the agent, which it is not."""
    assert tips.button_tip(True, "Back to before: F1", KIND_AGENT, 1, available=True, went_back="F1",
                           first=True).split("\n") == [
        "Undo the go-back to before: F1", "A go-back comes first, whatever section is open.", "Steps to undo: 1",
        "Right-click: the history of the project"]
    assert tips.button_tip(False, "Back to before: F1", KIND_AGENT, 2, went_back="F1", first=True).split("\n")[:3] == [
        "Redo the go-back to before: F1", "A go-back comes first, whatever section is open.", "Steps to redo: 2"]
    # Nothing to take (the agent at work): said as for any history.
    assert tips.button_tip(True, "", KIND_AGENT, 0, available=False, went_back="F1", first=True).split("\n")[0] == \
        "Nothing to undo."


def test_a_go_back_that_is_not_first_is_a_step_of_the_agent_like_the_others(tips):
    """AGENT open, the go-back no longer first (a change on one of its layers since): the turns of the agent take it
    as one of their steps, and the tooltip does not say it comes first whatever section is open."""
    assert tips.button_tip(True, "Back to before: F1", KIND_AGENT, 1, available=True, went_back="F1").split("\n") == [
        "Undo the go-back to before: F1", "History: turns of the agent", "Steps to undo: 1",
        "Right-click: the history of the project"]


def test_a_refused_step_says_why_instead_of_what_it_is(tips):
    why = "Undo refused: F3 changed Roads, set back since by the go-back to before: F1. Undo the go-back first."
    assert tips.button_tip(True, "", KIND_VECTOR, 0, available=False, refused=why).split("\n") == [
        why, "History: vector filters of the dock", "Right-click: the history of the project"]


def test_the_keys_are_said_with_what_the_click_does_and_only_then(tips):
    """« Undo: Clip (Ctrl+Z) »: the keys after the first line (A12); none where the click would do nothing."""
    assert tips.button_tip(True, "Clip", KIND_VECTOR, 1, keys="Ctrl+Z").split("\n")[:2] == [
        "Undo: Clip (Ctrl+Z)", "History: vector filters of the dock"]
    assert tips.button_tip(False, "", KIND_VECTOR, 1, available=True, keys="Ctrl+Y").split("\n")[0] == "Redo (Ctrl+Y)"
    assert tips.button_tip(True, keys="Ctrl+Z").split("\n")[0] == "Nothing to undo."
    refused = tips.button_tip(True, "Clip", KIND_VECTOR, 1, available=True, refused="Set back since.", keys="Ctrl+Z")
    assert refused.split("\n")[0] == "Set back since."
