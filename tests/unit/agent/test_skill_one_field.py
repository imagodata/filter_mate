# -*- coding: utf-8 -*-
"""One field, one widget that filters it (check of 28/12/2026): the skills of the panels say it in the same words, and
those of the code (tests/unit/adapters/modules/test_rows.py)."""
import pytest

from core.agent.skills import SKILLS

pytestmark = pytest.mark.unit

SAID = "one widget filters a field of a layer; a chart, a figure or the results may show it too."


def flat(name):
    return " ".join(SKILLS[name].body.split())


@pytest.mark.parametrize("name", ["modules", "panel-widgets", "panel-design", "panel-studio"])
def test_the_skills_say_what_the_panel_takes(name):
    assert "In a panel, " + SAID in flat(name) or "in a panel, " + SAID in flat(name)


def test_the_skill_of_the_layout_says_what_two_panels_do():
    assert "Two panels may each filter it: both conditions hold" in flat("panel-design")
    assert "across the panels" not in flat("panel-design")
