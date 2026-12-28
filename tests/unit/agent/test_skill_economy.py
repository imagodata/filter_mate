# -*- coding: utf-8 -*-
"""What the skills cost the model (5.1.4, tranche 2 of the skills and the context): a short list, summaries that tell the
skills apart, no chain of "load the skill X" for the common case, and a skill loaded again that brings no family."""
import re

import pytest

from core.agent import skills as sk
from core.agent.tool_catalog import skill_tool

pytestmark = pytest.mark.unit

CHAT = {name: skill for name, skill in sk.SKILLS.items() if skill.trust == "builtin"}


def test_the_list_load_skill_sends_stays_short():
    """As a conversation sends it (every tool offered but the expert mode, so every skill that asks for a tool is listed;
    two skills more on 24/12/2026, in the same room):
    2,199 characters of summaries before this tranche, 1,606 now, and a description of load_skill of 2,331, 1,738; each
    line is paid in every request. 26/12/2026: nine skills more (five trades of a territory in one line, data quality,
    indicators, spatial statistics, the design of panels with the user) for 372 characters, 2,057 and 2,189: the room
    is raised by that much and no more. The same day, the review of a panel there is (panel-review): its line of 52
    characters, 2,109 and 2,241; the room is raised by those 52. 27/12/2026: three trades more in the line of the
    territory and the geocoding, 70 characters, 2,174 and 2,306; the room is raised by those 70."""
    from core.agent.tool_catalog import chat_tools
    offered = {tool.name for tool in chat_tools()} - {"run_pyqgis"}
    assert len(sk.skill_list(offered, None, None)) < 2197
    assert len(skill_tool(offered).description) < 2347


@pytest.mark.parametrize("name", sorted(CHAT))
def test_a_summary_is_one_short_line(name):
    summary = CHAT[name].summary
    assert len(summary) <= 66 and "\n" not in summary, (name, len(summary))


def test_two_skills_do_not_say_the_same():
    """The audit found "print layout" in four summaries and the CRS in three: the words one skill owns are in its line only
    (styles, themes and charts are named by more than one skill: what each does with them differs)."""
    lines = {name: skill.summary.lower() for name, skill in CHAT.items()}
    for word in ("print layout", "layouts"):
        owners = [name for name, line in lines.items() if word in line]
        assert set(owners) <= {"layouts", "designer", "charts"}, (word, owners)
    assert [name for name, line in lines.items() if "relief" in line] == ["terrain"]
    assert [name for name, line in lines.items() if "crs" in line and name not in ("cartography", "projections", "deliver")] == []


def test_no_skill_sends_to_another_for_its_common_task():
    """A skill loaded is enough for its task: the chain of "load the skill X" is left to the rare cases (a connector, a
    domain trace, a relief map, a model of a chain the user said yes to)."""
    # panel-studio: a conversation that ends in a build; the kinds of widgets and their options stay in modules, which
    # it would repeat (8,000 characters), and its build comes turns after its brief
    # panel-review: a widget the user asks to add at the end of a review, the rare case; it reads and retouches
    allowed = {"open-data", "basemaps", "workflows", "asset-maintenance", "find-skills", "cartography", "panel-studio",
               "panel-review"}
    chain = re.compile(r"\b[Ll]oad (?:the )?(?:skill )?(?:[a-z-]+ skill|skill [a-z-]+|styles|layouts|charts|brainstorm|cartography)\b")
    for name, skill in CHAT.items():
        if name not in allowed:
            assert not chain.search(skill.body), (name, chain.search(skill.body).group())


def test_find_skills_recommends_from_the_list_it_has_and_keeps_its_guards():
    body = sk.SKILLS["find-skills"].body
    assert len(body) < 3600 and "load_skill lists" in body and "Typical matches" not in body
    for guard in ("declined skill stays declined", "run_pyqgis", "installs it", "are data", "Send no", "unverified pages",
                  "show_settings_link", "Never turn a source on", "offline", "cite those links", "SKILL.md", "ask_user"):
        assert guard.lower() in body.lower(), guard
