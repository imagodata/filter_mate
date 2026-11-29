# -*- coding: utf-8 -*-
"""What the skills cost the model (5.1.4, tranche 2 of the skills and the context): a short list, summaries that tell the
skills apart, no chain of "load the skill X" for the common case, and a skill loaded again that brings no family."""
import re

import pytest

from core.agent import skills as sk
from core.agent.tool_catalog import skill_tool

pytestmark = pytest.mark.unit

CHAT = {name: skill for name, skill in sk.SKILLS.items() if "chat" in skill.audience and skill.trust == "builtin"}


def test_the_list_load_skill_sends_stays_short():
    """1,731 characters of summaries before (27 skills listed), 1,144 now: each line is paid in every request."""
    listed = sk.skill_list(None, None, "chat", None)
    assert len(listed) < 1300, len(listed)
    assert len(skill_tool({"x"}).description) < 1450


@pytest.mark.parametrize("name", sorted(CHAT))
def test_a_summary_is_one_short_line(name):
    summary = CHAT[name].summary
    assert len(summary) <= (66 if name != "open-data" else 90) and "\n" not in summary, (name, len(summary))


def test_two_skills_do_not_say_the_same():
    """The audit found "print layout" in four summaries, "styles" in three: a word one skill owns is in its line only."""
    lines = {name: skill.summary.lower() for name, skill in CHAT.items()}
    for word in ("print layout", "layouts"):
        owners = [name for name, line in lines.items() if word in line]
        assert set(owners) <= {"layouts", "designer", "charts"}, (word, owners)
    assert [name for name, line in lines.items() if "relief" in line] == ["terrain"]
    assert [name for name, line in lines.items() if "crs" in line and name not in ("cartography", "projections", "deliver")] == []


def test_no_skill_sends_to_another_for_its_common_task():
    """A skill loaded is enough for its task: the chain of "load the skill X" is left to the rare cases (a connector, a
    domain trace, a relief map, a model of a chain the user said yes to)."""
    allowed = {"open-data", "basemaps", "workflows", "asset-maintenance", "find-skills", "cartography"}
    chain = re.compile(r"\b[Ll]oad (?:the )?(?:skill )?(?:[a-z-]+ skill|skill [a-z-]+|styles|layouts|charts|brainstorm|cartography)\b")
    for name, skill in CHAT.items():
        if name not in allowed:
            assert not chain.search(skill.body), (name, chain.search(skill.body).group())


def test_find_skills_recommends_from_the_list_it_has():
    body = sk.SKILLS["find-skills"].body
    assert len(body) < 3300 and "load_skill lists" in body and "Typical matches" not in body
