# -*- coding: utf-8 -*-
"""propose_panels in the catalog of the chat (2026-12-13): a light reading tool of the custom panels.

It reads the project and shows a card, so it runs in the four modes, Respond included, as every tool that only reads;
it comes with the skill of the custom panels and is listed in the index meanwhile; no other application gets it (the
card is the chat's), and no recipe keeps it.
"""
import json

import pytest

from core.agent.families import CORE, bringing
from core.agent.permissions import RUN, PermissionPolicy
from core.agent.postures import POSTURES, posture_level
from core.agent.preoffer import Facts, RESPOND, decide
from core.agent.recipes import NOT_KEPT
from core.agent.session import tool_weight
from core.agent.skills import SKILLS
from core.agent.tool_catalog import CREATE_MODULE, PROPOSE_PANELS, chat_tools, family_of
from core.agent.tool_schema import for_model

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
VECTOR = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE}


def test_it_only_reads_belongs_to_the_chat_and_weighs_little():
    tool = TOOLS[PROPOSE_PANELS]
    assert tool.read_only and tool.chat_only and not tool.requires_confirmation
    assert tool.summary and family_of(PROPOSE_PANELS) == family_of(CREATE_MODULE)
    weight = len(json.dumps({"name": tool.name, "description": tool.description,
                             "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))
    assert weight < 450, weight  # 383 on 2026-12-13
    assert set(tool.input_schema["properties"]) == {"layer", "limit"} and not tool.input_schema.get("required")
    assert tool.input_schema["properties"]["limit"]["maximum"] == 8


@pytest.mark.parametrize("posture", POSTURES)
def test_it_runs_in_every_mode(posture):
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    assert policy.verdict(TOOLS[PROPOSE_PANELS], {}) == RUN


def test_it_comes_with_the_skill_of_the_custom_panels():
    assert PROPOSE_PANELS not in CORE
    assert PROPOSE_PANELS in SKILLS["modules"].tools and "propose_panels" in SKILLS["modules"].body
    # The skill that makes the panels, and the one that works them out with the user first (26/12/2026)
    assert bringing(list(TOOLS.values()), SKILLS.values())[PROPOSE_PANELS] == ["modules", "panel-studio"]


def test_no_recipe_keeps_it():
    assert PROPOSE_PANELS in NOT_KEPT


@pytest.mark.parametrize("text", [
    "Propose-moi des panneaux pour mon projet",
    "What panels would help here?",
    "Set up my project with a few panels",
    "Suggest some panels for this project",
    # 2026-12-18: an open request for a dashboard is answered by the card, which asks which one
    "fais moi un dashboard complet pour le projet",
    "Make me a dashboard",
    "Je veux un tableau de bord",
    # what « + » writes in AGENT, in English and in French
    "Offer me duos of panels for this project: ",
    "Propose-moi des duos de panneaux pour ce projet : ",
    # reviewed on 2026-12-18: the plural, and a duo asked for without the word « propose »
    "Crée-moi des duos de panneaux",
    "Make me some duos for this project",
    "Mets en place des duos pour ce projet",
    "Fais-moi des tableaux de bords",
    "Ajoute un tableau de bord pour ce projet",
])
def test_a_request_for_panels_offers_it(text):
    assert PROPOSE_PANELS in decide(text, VECTOR, HELD, weigh=tool_weight).tools


@pytest.mark.parametrize("text", [
    "Supprime le tableau de bord Zones",
    "Le tableau de bord ne se met pas à jour quand je filtre",
    "Ajoute un camembert des types au tableau de bord",
    "Add a pie chart of the types to the dashboard",
    "Remove the dashboard",
    "Why is my dashboard empty?",
    "Exporte le tableau de bord en PDF",
    "À propos du duo Sites, que montre-t-il ?",
])
def test_a_dashboard_that_is_there_does_not_offer_it(text):
    """Its words alone would bring the card for a request about the panels the project has."""
    assert PROPOSE_PANELS not in decide(text, VECTOR, HELD, weigh=tool_weight).tools


def test_respond_offers_it_too_and_a_panel_made_by_hand_does_not():
    answering = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture=RESPOND)
    assert PROPOSE_PANELS in decide("What panels would help here?", answering, HELD, weigh=tool_weight).tools
    made = decide("Crée un panneau avec un curseur de population", VECTOR, HELD, weigh=tool_weight)
    assert PROPOSE_PANELS not in made.tools and CREATE_MODULE in made.tools
