# -*- coding: utf-8 -*-
"""Four modes under the line, one axis (core/agent/postures.py): the mode sets the legacy mode and the level, and the
settings keep it as the pair an older version reads."""
import pytest

from core.agent.modes import ACT, ASK, PLAN
from core.agent.permissions import ADVISOR, AUTONOMOUS, CAREFUL, STANDARD
from core.agent.postures import ACT as POSTURE_ACT
from core.agent.postures import (
    AUTO,
    DEFAULT_POSTURE,
    POSTURES,
    PROPOSE,
    RESPOND,
    as_posture,
    is_posture,
    posture_from_mode,
    posture_from_saved,
    posture_level,
    posture_or_default,
    posture_to_mode,
    saved_pair,
)

pytestmark = pytest.mark.unit


def test_four_postures_and_act_by_default():
    assert POSTURES == (RESPOND, PROPOSE, POSTURE_ACT, AUTO) and DEFAULT_POSTURE == POSTURE_ACT


@pytest.mark.parametrize("value, posture", [("respond", RESPOND), (" Propose ", PROPOSE), ("ACT", POSTURE_ACT),
                                            ("Auto", AUTO), ("", POSTURE_ACT), (None, POSTURE_ACT),
                                            ("ask", POSTURE_ACT), ("autonomous", POSTURE_ACT)])
def test_a_saved_value_is_read_as_a_posture(value, posture):
    assert posture_or_default(value) == posture


def test_legacy_modes_name_postures_and_never_auto():
    assert posture_from_mode(ASK) == RESPOND
    assert posture_from_mode(PLAN) == PROPOSE
    assert posture_from_mode(ACT) == POSTURE_ACT
    assert posture_from_mode("unknown") == POSTURE_ACT
    assert posture_from_mode("auto") == POSTURE_ACT  # a legacy mode is never Auto
    assert [as_posture(value) for value in ("ask", "plan", "act", "auto", "propose", "", "careful")] == [
        RESPOND, PROPOSE, POSTURE_ACT, AUTO, PROPOSE, POSTURE_ACT, POSTURE_ACT]


def test_each_posture_runs_the_mode_it_names():
    assert posture_to_mode(RESPOND) == ASK
    assert posture_to_mode(PROPOSE) == PLAN
    assert posture_to_mode(POSTURE_ACT) == ACT
    assert posture_to_mode(AUTO) == ACT  # an older version reads Act


def test_each_posture_runs_at_one_level():
    assert [posture_level(posture) for posture in POSTURES] == [ADVISOR, CAREFUL, STANDARD, AUTONOMOUS]
    assert posture_level("unknown") == STANDARD


@pytest.mark.parametrize("mode, level, posture", [
    # A profile of 5.1.3: Act followed the level of the Autonomy tab.
    ("act", "autonomous", AUTO), ("act", "standard", POSTURE_ACT), ("act", "careful", PROPOSE),
    ("act", "advisor", RESPOND),
    # Ask and Plan read only whatever the level.
    ("ask", "autonomous", RESPOND), ("ask", "standard", RESPOND), ("plan", "autonomous", PROPOSE),
    ("plan", "advisor", PROPOSE),
    # Nothing saved, or what cannot be read: Act.
    ("", "", POSTURE_ACT), (None, None, POSTURE_ACT), ("act", "", POSTURE_ACT), ("", "autonomous", AUTO),
    ("act", "unknown", POSTURE_ACT), ("damaged", "standard", POSTURE_ACT),
    # As 5.1.3 read the level: another spelling was the standard level there, never autonomous.
    ("act", " Autonomous ", POSTURE_ACT), ("act", "AUTONOMOUS", POSTURE_ACT),
])
def test_a_saved_profile_migrates_by_what_it_did(mode, level, posture):
    assert posture_from_saved(mode, level) == posture


@pytest.mark.parametrize("posture", POSTURES)
def test_what_is_saved_reads_back_and_reads_again_the_same(posture):
    pair = saved_pair(posture)
    assert posture_from_saved(*pair) == posture
    assert posture_from_saved(*saved_pair(posture_from_saved(*pair))) == posture  # read twice: never moves


def test_an_older_version_reads_the_nearest_behavior():
    assert saved_pair(AUTO) == (ACT, AUTONOMOUS)  # Act at the autonomous level in 5.1.3
    assert saved_pair(POSTURE_ACT) == (ACT, STANDARD)
    assert saved_pair(RESPOND) == (ASK, STANDARD) and saved_pair(PROPOSE) == (PLAN, STANDARD)
    assert saved_pair("unknown") == (ACT, STANDARD)


def test_only_auto_comes_from_the_autonomous_level():
    pairs = [(mode, level) for mode in ("", "ask", "plan", "act", "x") for level in ("", "advisor", "careful",
                                                                                   "standard", "autonomous", "x")]
    assert {pair for pair in pairs if posture_from_saved(*pair) == AUTO} == {("", "autonomous"), ("act", "autonomous"),
                                                                            ("x", "autonomous")}


def test_unambiguous_postures():
    assert is_posture(RESPOND) and is_posture(PROPOSE) and is_posture(AUTO)
    assert not is_posture(POSTURE_ACT) and not is_posture(ASK) and not is_posture("unknown")


@pytest.mark.parametrize("name", ["apply_filter", "zoom_to", "save_recipe", "undo_agent_step", "change_settings"])
def test_respond_refuses_changes_even_with_a_saved_allow_rule(name):
    from core.agent.permissions import REFUSE, PermissionPolicy
    from core.agent.tool_catalog import ToolSpec

    policy = PermissionPolicy(ADVISOR, rules={name: "allow"})
    policy.set_posture(RESPOND)
    assert policy.verdict(ToolSpec(name, "A change", {})) == REFUSE


@pytest.mark.parametrize("name", ["apply_filter", "zoom_to", "save_recipe", "undo_agent_step", "change_settings"])
def test_propose_asks_for_each_change_even_after_allowing_it(name):
    from core.agent.permissions import ASK as ASK_PERMISSION, PermissionPolicy
    from core.agent.tool_catalog import ToolSpec

    policy = PermissionPolicy(AUTONOMOUS, rules={name: "allow"})
    policy.set_posture(PROPOSE)
    policy.grant(name)
    tool = ToolSpec(name, "A change", {})
    assert policy.verdict(tool) == ASK_PERMISSION
    assert not policy.grantable(tool)


@pytest.mark.parametrize("posture", POSTURES)
def test_a_memory_proposal_only_shows_a_card_but_a_disabled_tool_stays_disabled(posture):
    from core.agent.permissions import RUN, TURNED_OFF, PermissionPolicy
    from core.agent.tool_catalog import ToolSpec

    tool = ToolSpec("add_project_note", "Keep a note", {})
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    assert policy.verdict(tool, {"scope": "user", "text": "RD means route départementale"}) == RUN
    policy.rules[tool.name] = "never"
    assert policy.verdict(tool, {"scope": "user"}) == TURNED_OFF
