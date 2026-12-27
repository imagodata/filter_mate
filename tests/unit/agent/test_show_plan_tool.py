# -*- coding: utf-8 -*-
"""show_plan in the catalog of the chat (26/12/2026): the plan of the panels to build, on a card with Build.

Validated by Simon (« la carte de plan avec Construire »). The tool only shows: it runs in the four modes, comes with
the skill of the conversation (panel-studio), and no recipe keeps it. Build on the card makes nothing: it sends the
order of the user (ui/controllers/agent_panels.py, played in tests/unit/ui/controllers/test_agent_plan_card.py).
"""
import json

import pytest

from core.agent import plan_card
from core.agent.families import CORE, bringing
from core.agent.permissions import RUN, PermissionPolicy
from core.agent.postures import POSTURES, posture_level
from core.agent.preoffer import Facts, decide
from core.agent.recipes import NOT_KEPT
from core.agent.request_kind import PANEL, tool_kind
from core.agent.session import tool_weight
from core.agent.skills import SKILLS
from core.agent.tool_catalog import CREATE_MODULE, PROPOSE_PANELS, SHOW_PLAN, chat_tools, family_of
from core.agent.tool_executor import ToolExecutor
from core.agent.messages import ToolCallPart
from core.agent.tool_schema import for_model
from core.modules import model

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
VECTOR = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE}
PLAN = {"panels": [
    {"title": "Communes", "where": "above FILTERING", "widgets": ["a list of the communes to choose from (nom)"]},
    {"title": "Bâti", "where": "a duo, below", "widgets": ["how many buildings are left", "bars of the use (usage)",
                                                            "a range of the height (hauteur)"]}]}


def test_it_only_shows_belongs_to_the_chat_and_weighs_little():
    tool = TOOLS[SHOW_PLAN]
    assert tool.read_only and tool.chat_only and not tool.requires_confirmation
    assert tool.summary and family_of(SHOW_PLAN) == family_of(CREATE_MODULE) == family_of(PROPOSE_PANELS)
    weight = len(json.dumps({"name": tool.name, "description": tool.description,
                             "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))
    assert weight < 900, weight
    panels = tool.input_schema["properties"]["panels"]
    assert (panels["maxItems"], panels["items"]["properties"]["widgets"]["maxItems"]) == (
        plan_card.MOST_PANELS, plan_card.MOST_WIDGETS)
    assert panels["items"]["properties"]["title"]["maxLength"] == model.MAX_TITLE
    assert tool_kind(SHOW_PLAN) == PANEL


@pytest.mark.parametrize("posture", POSTURES)
def test_it_runs_in_every_mode(posture):
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    assert policy.verdict(TOOLS[SHOW_PLAN], PLAN) == RUN


def test_it_comes_with_the_skill_of_the_conversation_and_no_recipe_keeps_it():
    assert SHOW_PLAN not in CORE and SHOW_PLAN in NOT_KEPT
    assert bringing(list(TOOLS.values()), SKILLS.values())[SHOW_PLAN] == ["panel-studio"]
    body = " ".join(SKILLS["panel-studio"].body.split())
    assert "show the plan with show_plan" in body and "Build nothing in the turn that showed the plan" in body


@pytest.mark.parametrize("text", [
    "Aide-moi à concevoir un tableau de bord pour suivre les travaux",
    "Accompagne-moi pour créer un tableau de bord",
    "Analyse le projet et propose-moi un tableau de bord",
])
def test_it_is_offered_with_the_conversation(text):
    found = decide(text, VECTOR, HELD, skills=set(SKILLS), weigh=tool_weight)
    assert found.skills == ("panel-studio",) and SHOW_PLAN in found.tools, found


def test_a_dashboard_asked_with_no_more_words_is_not_offered_the_plan():
    found = decide("Fais-moi un tableau de bord", VECTOR, HELD, skills=set(SKILLS), weigh=tool_weight)
    assert SHOW_PLAN not in found.tools and PROPOSE_PANELS in found.tools, found


def test_the_card_shows_each_panel_where_it_opens_and_its_widgets_one_by_one():
    assert plan_card.shown(PLAN) == [
        ("Communes", "above FILTERING", ("a list of the communes to choose from (nom)",)),
        ("Bâti", "a duo, below", ("how many buildings are left", "bars of the use (usage)", "a range of the height (hauteur)"))]
    assert plan_card.answer(plan_card.shown(PLAN)) == {"shown": ["Communes", "Bâti"], "note": plan_card.SHOWN}
    assert "Nothing is built until then" in plan_card.SHOWN


def test_blanks_are_cleaned_and_a_panel_without_a_title_is_left_out():
    plan = {"panels": [{"title": "  Sites \n", "widgets": ["  bars of\tthe type ", ""]},
                       {"title": " ", "widgets": ["a count"]}]}
    assert plan_card.shown(plan) == [("Sites", "", ("bars of the type",))]
    assert plan_card.shown({}) == [] and plan_card.shown({"panels": None}) == []


def test_the_order_names_the_panels_ticked_in_quotation_marks():
    assert plan_card.quoted([("Sites", "", ()), ("Bâti (2024)", "", ())], [0, 1]) == "“Sites”, “Bâti (2024)”"


def test_what_goes_with_the_order_says_the_widgets_ticked_and_those_left_out():
    shown = plan_card.shown(PLAN)
    whole = ("the user accepted these panels of the plan shown on the card: “Bâti” (a duo, below): how many buildings are "
             "left · bars of the use (usage) · a range of the height (hauteur)")
    assert plan_card.accepted(shown, [1]) == plan_card.accepted(shown, [1], {1: [0, 1, 2]}) == whole
    assert plan_card.accepted(shown, [0, 1], {1: [0, 2]}) == (
        "the user accepted these panels of the plan shown on the card: “Communes” (above FILTERING): a list of the "
        "communes to choose from (nom) | “Bâti” (a duo, below): how many buildings are left · a range of the height "
        "(hauteur) [unticked by the user, do not build: bars of the use (usage)]")


@pytest.mark.parametrize("arguments, problem", [
    ({}, "panels"), ({"panels": []}, "panels"),
    ({"panels": [{"title": "Sites"}]}, "widgets"),
    ({"panels": [{"title": "x" * (model.MAX_TITLE + 1), "widgets": ["a count"]}]}, "title"),
    ({"panels": [{"title": "Sites", "widgets": ["a count"]}] * (plan_card.MOST_PANELS + 1)}, "panels"),
    ({"panels": [{"title": "Sites", "widgets": ["a count"] * (plan_card.MOST_WIDGETS + 1)}]}, "widgets"),
    ({"panels": [{"title": "Sites", "widgets": ["a count"], "kind": "chart"}]}, "kind"),
])
def test_a_plan_out_of_its_bounds_is_refused_before_any_card(arguments, problem):
    shown = []
    executor = ToolExecutor([TOOLS[SHOW_PLAN]], {SHOW_PLAN: lambda args: shown.append(args) or {}})
    result = executor.execute(ToolCallPart("c1", SHOW_PLAN, arguments))
    assert result.is_error and problem in str(result.content) and not shown, result
