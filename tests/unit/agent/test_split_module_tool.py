# -*- coding: utf-8 -*-
"""split_module in the catalog of the chat (2026-12-14): a panel of many widgets made several panels by the agent.

It changes the custom panels as the other tools of the panels do (chat only, never in a recipe, undone with the turn),
it is offered by the requests that ask to split a panel, with the skill that says how to lay panels out, and the
titles it gives are translated where Qt is, with the words of the dock. What it does to the panels is tested on the
real tool in tests/unit/adapters/test_split_module_tool.py.
"""
import ast
import json
from pathlib import Path

import pytest

from core.agent.families import CORE, bringing
from core.agent.json_schema import validate
from core.agent.preoffer import Facts, decide
from core.agent.recipes import NOT_KEPT
from core.agent.session import tool_weight
from core.agent.skills import SKILLS
from core.agent.tool_catalog import CREATE_MODULE, SPLIT_MODULE, chat_tools, family_of
from core.agent.tool_schema import for_model
from core.modules import split

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TOOLS = {tool.name: tool for tool in chat_tools()}
VECTOR = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE}
SKILL_SIZES = {name: len(skill.body) for name, skill in SKILLS.items() if skill.trust == "builtin" and "chat" in skill.audience}


def offer(text):
    return decide(text, VECTOR, HELD, skills=SKILL_SIZES, weigh=tool_weight)


def test_it_changes_the_panels_of_the_chat_and_weighs_little():
    tool = TOOLS[SPLIT_MODULE]
    assert tool.chat_only and not tool.read_only and not tool.requires_confirmation
    assert tool.summary and family_of(SPLIT_MODULE) == family_of(CREATE_MODULE)
    weight = len(json.dumps({"name": tool.name, "description": tool.description,
                             "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))
    assert weight < 800, weight
    assert SPLIT_MODULE not in CORE and SPLIT_MODULE in NOT_KEPT


@pytest.mark.parametrize("arguments, valid", [
    ({"module_id": "m1"}, True),
    ({"module_id": "m1", "parts": [{"title": "Charts", "widgets": ["m1.w5", "m1.w8"]}]}, True),
    ({"parts": [{"title": "Charts", "widgets": ["m1.w5"]}]}, False),
    ({"module_id": "m1", "parts": []}, False),
    ({"module_id": "m1", "parts": [{"title": "Charts"}]}, False),
    ({"module_id": "m1", "parts": [{"title": "Charts", "widgets": []}]}, False),
    ({"module_id": "m1", "parts": [{"title": "Charts", "widgets": ["m1.w5"], "place": "top"}]}, False),
    ({"module_id": "m1", "parts": [{"title": "x" * 25, "widgets": ["m1.w5"]}]}, False),
    ({"module_id": "m1", "how": "halves"}, False),
])
def test_its_arguments(arguments, valid):
    assert (validate(arguments, TOOLS[SPLIT_MODULE].input_schema) == []) is valid


def test_it_comes_with_the_skills_of_the_panels():
    assert set(bringing(list(TOOLS.values()), SKILLS.values())[SPLIT_MODULE]) == {
        "modules", "panel-design", "panel-studio"}
    assert "split_module" in SKILLS["modules"].body and "split_module" in SKILLS["panel-design"].body


@pytest.mark.parametrize("text", [
    "Découpe le panneau Explore, il a trop de widgets.",
    "Scinde mon panneau Zones en deux.",
    "Mon panneau Explore a trop de widgets",
    "Sépare les filtres et les graphiques dans deux panneaux.",
    "Fais plusieurs panneaux qui fonctionnent ensemble à partir de mon panneau Explore.",
    "Fais plusieurs panneaux de celui-ci, il est trop long.",
    "Split the panel Explore, it has too many widgets.",
    "Break up the Explore panel into several panels.",
    "My panel is too long, make several panels that work together.",
])
def test_a_request_to_split_a_panel_offers_it_with_the_skill_of_the_design(text):
    found = offer(text)
    assert SPLIT_MODULE in found.tools and found.skills == ("panel-design",), found


@pytest.mark.parametrize("text", [
    "Crée un panneau Zones avec une liste des MRO qui filtre le réseau.",
    "Propose-moi des panneaux pour mon projet",
    "Ouvre le panneau des couches de QGIS",
    "Le panneau de droite est trop étroit, agrandis-le",
    "Ajoute un widget plage dans le panneau Zones",
    "Découpe la couche des routes par les communes.",
])
def test_other_requests_on_panels_do_not_offer_it(text):
    assert SPLIT_MODULE not in offer(text).tools


def test_the_titles_of_a_split_are_translated_in_the_context_of_the_dock():
    """The chat gives ModuleTools the words of the titles (core/modules/split.py) as the dock translates them
    (ModulesController: QCoreApplication.translate("Modules", ...)): one translation for both, and literal calls the
    translation tools can read."""
    tree = ast.parse((ROOT / "ui" / "controllers" / "agent_chat_controller.py").read_text(encoding="utf-8"))
    words = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_split_words")
    calls = [node for node in ast.walk(words) if isinstance(node, ast.Call) and getattr(node.func, "attr", "") ==
             "translate"]
    translated = {call.args[1].value for call in calls if call.args[0].value == "Modules"}
    assert len(translated) == len(calls)
    worded = {value for name, value in vars(split).items() if name.endswith("_TITLE") and any(
        char.isalpha() for char in value)}
    assert translated == worded == {"{} · figures", "{} · numbers", "{} · charts", "{} · values"}


def test_the_skill_of_the_design_says_what_only_the_user_does():
    body = SKILLS["panel-design"].body
    assert "in its own panel" in body and "pencil" in body and "never claim" in body
    assert not any("detach" in name or "float" in name for name in TOOLS)  # no tool opens a panel of its own
    assert "Split only when the user asks" in body and "ask_user" in body
