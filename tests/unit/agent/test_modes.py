# -*- coding: utf-8 -*-
"""The legacy modes of the agent (2026-11-22): what the settings still hold beside the level, and the note of Ask."""
import pytest

from core.agent.modes import ACT, ASK, DEFAULT_MODE, MODES, PLAN, mode_note, mode_or_default

pytestmark = pytest.mark.unit


def test_three_modes_and_act_by_default():
    assert MODES == (ASK, PLAN, ACT) and DEFAULT_MODE == ACT


@pytest.mark.parametrize("value, mode", [("ask", ASK), (" Plan ", PLAN), ("ACT", ACT), ("", ACT), (None, ACT),
                                         ("auto", ACT), (3, ACT)])
def test_a_saved_value_is_read_as_a_mode(value, mode):
    assert mode_or_default(value) == mode


def test_the_notes_say_what_the_model_does_in_each_mode():
    assert "change nothing" in mode_note(ASK) and "Act mode" in mode_note(ASK)
    assert "Mode chosen by the user for this request: Answer." in mode_note(ASK)  # the name the user reads
    # Plan wrote steps and waited for a Go before the postures: Propose has a note of its own (core/agent/postures.py).
    assert mode_note(PLAN) == "" and mode_note(ACT) == "" and mode_note("unknown") == ""
