# -*- coding: utf-8 -*-
"""A skill of the user changed, turned off or removed no longer guides the conversation that had loaded it (review of
27/12/2026): the conversation taken up again sends its text no more (core/agent/compaction.withdraw_skills)."""
import json
from dataclasses import replace
from pathlib import Path

import pytest

from core.agent import skills
from core.agent.compaction import trim_results, withdraw_skills
from core.agent.messages import ROLE_ASSISTANT, ROLE_USER, Message, TextPart, ToolCallPart, ToolResultPart

pytestmark = pytest.mark.unit

MINE = skills.Skill("naming", "Naming", "how we name", "Theme first.\n" * 40, trust="user", folder=Path("/p/naming"))
THEIRS = replace(MINE, name="survey", trust="project", body="Read the sheet.\n" * 40)


def talk(*loaded):
    """A conversation that loaded each skill, two of them in one turn under the same call id."""
    out = [Message(ROLE_USER, (TextPart("name my layers"),))]
    for skill in loaded:
        out += [Message(ROLE_ASSISTANT, (ToolCallPart("c1", "load_skill", {"name": skill.name}),
                                         ToolCallPart("c1", "list_layers", {}))),
                Message(ROLE_USER, (ToolResultPart("c1", json.dumps(skills.answer(skill))),
                                    ToolResultPart("c1", '{"layers": []}')))]
    return out + [Message(ROLE_ASSISTANT, (TextPart("done"),))]


def texts(messages):
    return [part.content for message in messages for part in message.parts if isinstance(part, ToolResultPart)]


def test_a_skill_that_stands_as_it_was_loaded_stays():
    messages = talk(MINE, THEIRS, skills.SKILLS["cartography"])
    assert withdraw_skills(messages, {"naming": MINE, "survey": THEIRS}) == messages
    assert withdraw_skills([], {}) == []


@pytest.mark.parametrize("held", [
    {},  # turned off, or in the trash
    {"naming": replace(MINE, body="Year first.\n")},  # changed
    {"naming": replace(MINE, trust="project")},  # another one of this name, of the project
])
def test_a_skill_gone_or_changed_is_said_no_more(held):
    messages = talk(MINE, skills.SKILLS["cartography"])
    said = texts(withdraw_skills(messages, held))
    assert "Theme first" not in said[0] and "'naming'" in said[0] and "no longer hold" in said[0]
    assert said[1:] == texts(messages)[1:]  # the other answer of the turn, and the skill of FilterMate
    assert "Theme first" in texts(messages)[0]  # the conversation kept is not written over
    assert not [name for name in skills.loaded_skills(withdraw_skills(messages, held)) if name == "naming"]
    assert "Theme first" not in " ".join(texts(trim_results(withdraw_skills(messages, held), keep=0)[0]))


def test_each_time_it_was_loaded_is_looked_at():
    now = replace(MINE, body="Year first.\n" * 40)
    said = texts(withdraw_skills(talk(MINE, now), {"naming": now}))
    assert "no longer hold" in said[0] and "Year first" in said[2]
