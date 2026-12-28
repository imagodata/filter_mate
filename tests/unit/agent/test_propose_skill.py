# -*- coding: utf-8 -*-
"""propose_skill (27/12/2026): the method of a conversation kept as a skill of the user. The tool, what the words of a
request bring of it, and what is checked before the form of « Your skills » opens (the form itself:
tests/unit/ui/widgets/test_skill_editor_qt.py)."""
import json

import pytest

from core.agent import skill_files, skills
from core.agent.families import CORE
from core.agent.permissions import RUN, PermissionPolicy
from core.agent.postures import POSTURES, posture_level
from core.agent.preoffer import Facts, decide
from core.agent.recipes import NOT_KEPT
from core.agent.request_kind import SETTINGS, tool_kind
from core.agent.session import tool_weight
from core.agent.tool_catalog import PROPOSE_SKILL, chat_tools
from core.agent.tool_schema import for_model

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE}
VECTOR = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")


def test_it_writes_nothing_belongs_to_the_chat_and_no_recipe_keeps_it():
    tool = TOOLS[PROPOSE_SKILL]
    # read only: no undo point, so Undo of the turn leaves what the user saved
    assert tool.read_only and tool.chat_only and not tool.requires_confirmation and not tool.open_world
    assert PROPOSE_SKILL not in CORE and PROPOSE_SKILL in NOT_KEPT and tool.summary
    assert tool_kind(PROPOSE_SKILL) == SETTINGS


def test_it_weighs_little_and_its_bounds_are_those_of_the_form():
    tool = TOOLS[PROPOSE_SKILL]
    weight = len(json.dumps({"name": tool.name, "description": tool.description,
                             "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))
    assert weight < 1200, weight
    bounds = {name: value["maxLength"] for name, value in tool.input_schema["properties"].items()}
    assert bounds == {"title": skills.MAX_TITLE, "when_to_use": skills.MAX_DESCRIPTION,
                      "instructions": skills.MAX_BODY - 1}
    assert "never on your own" in tool.description and "passwords" in tool.description


@pytest.mark.parametrize("posture", POSTURES)
def test_it_runs_in_every_mode(posture):
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    assert policy.verdict(TOOLS[PROPOSE_SKILL], {}) == RUN


@pytest.mark.parametrize("text", [
    "Enregistre cette discussion comme skill",
    "Enregistre cette conversation en tant que skill, s'il te plaît",
    "Sauvegarde cette discussion comme un nouveau skill",
    "Fais de cette conversation un skill",
    "Fais-en un skill réutilisable",
    "Transforme cette discussion en skill",
    "Crée un skill à partir de cette discussion",
    "Retiens cette méthode comme skill",
    "Garde cette démarche comme skill",
    "Save this chat as a skill",
    "Save this conversation as a new skill.",
    "Turn this discussion into a skill",
    "Make a skill out of this conversation",
    "Create a skill from this chat",
    "Keep this method as a skill",
    "Make a skill of this",
    "Enregistre comme skill la méthode pour les panneaux de cette discussion",
])
def test_the_words_bring_the_tool_and_nothing_else(text):
    found = decide(text, VECTOR, HELD, skills=set(skills.SKILLS), weigh=tool_weight)
    assert PROPOSE_SKILL in found.tools and not found.skills, found


@pytest.mark.parametrize("text", [
    "Quels skills as-tu pour les réseaux d'eau ?",
    "Cherche un skill pour la fibre optique",
    "Importe ce fichier comme skill",
    "N'enregistre pas cette discussion comme skill",
    "Don't save this chat as a skill",
    "Enregistre ce filtre comme favori",
    "Save this as a favorite, please",
    "Enregistre le projet et les couches",
    "Montre-moi mes compétences en analyse",
    "How do I write a skill of my own?",
    "Charge le skill de cartographie",
])
def test_other_words_do_not(text):
    assert PROPOSE_SKILL not in decide(text, VECTOR, HELD, skills=set(skills.SKILLS), weigh=tool_weight).tools


def test_what_is_asked_before_keeps_its_tools():
    found = decide("Colore les communes par population puis enregistre ça comme skill", VECTOR, HELD,
                   skills=set(skills.SKILLS), weigh=tool_weight)
    assert {PROPOSE_SKILL, "set_layer_style"} <= set(found.tools), found


@pytest.mark.parametrize("posture", ["respond", "propose", "act", "auto"])
def test_the_rule_of_the_menu_brings_it_in_every_language(posture):
    facts = Facts(kinds=frozenset({"vector"}), layers=2, posture=posture)
    found = decide("Dieses Gespräch als Skill speichern.", facts, HELD, skills=set(skills.SKILLS), weigh=tool_weight,
                   rules=("skill_save",))
    assert found.tools == (PROPOSE_SKILL,) and not found.skills, found


def test_what_the_model_wrote_is_checked_as_the_saving_checks_it():
    draft = skill_files.proposed(" Zones\nby  year ", "when  zones are\nasked", "1. Find the layer.\r\n2. Filter it.\n\n")
    assert (draft.title, draft.summary, draft.body) == ("Zones by year", "when zones are asked",
                                                        "1. Find the layer.\n2. Filter it.")
    for broken, code in (("a\u200bb", skills.HIDDEN), ("\u200c", skills.EMPTY),
                         ("x" * skills.MAX_BODY, skills.TOO_LONG)):
        with pytest.raises(skills.SkillError) as said:
            skill_files.proposed("Zones", "when", broken)
        assert said.value.code == code


def test_the_version_a_file_asks_for_is_kept():
    """A header of another tool: the keys FilterMate does not know made the version be forgotten."""
    text = "---\nname: n\nauthor: x\ndescription: d\nmetadata:\n  version: 2\n  plugin_min: '9.1.0'\n---\nDo it."
    assert skill_files.draft(text).plugin_min == "9.1.0"
    assert skill_files.draft("---\nname: n\ndescription: d\n---\nplugin_min: 9.9.9").plugin_min == skill_files.PLUGIN_MIN


# --- the review of 28/12/2026: the words

@pytest.mark.parametrize("text", [
    "N'oublie pas d'enregistrer cette discussion comme skill",
    "Don't forget to save this chat as a skill",
    "Pourquoi ne pas enregistrer cette discussion comme skill ?",
    "Enregistre cette discussion comme skill, sans les noms des couches dans le skill",
    "Est-ce que tu peux enregistrer cette discussion comme skill ?",
    "Enregistre ça en skill",
    "Garde ça comme compétence",
    "Mémorise cette façon de faire comme skill",
    "Add this as a skill",
    "Export this chat as a skill",
    "Fais un skill de tout ça",
    "Crée-moi un skill avec ce qu'on vient de faire",
    "Create a skill from what we just did",
    "Ajoute cette discussion à mes skills",
    "Mets cette discussion dans mes skills",
    "Add this conversation to my skills",
])
def test_the_forms_the_review_missed_bring_it(text):
    assert PROPOSE_SKILL in decide(text, VECTOR, HELD, skills=set(skills.SKILLS), weigh=tool_weight).tools


@pytest.mark.parametrize("text", [
    "Comment enregistrer une discussion comme skill ?",
    "How do I save a conversation as a skill?",
    "Can I save this as a skill?",
    "Est-ce que ça a été enregistré comme skill ?",
    "Où est enregistrée la discussion que j'ai gardée comme skill ?",
    "Was this conversation saved as a skill?",
    "Convertis ce fichier Markdown en skill",
    "Turn this file into a skill",
    "Make a map of the stores with sales as skill",
    "Crée un champ avec le métier en skill",
    "Create a layer of employees with languages as skills",
    "Fais une carte des formations en skills numériques",
    "Create a table from this layer with name as skill",
    "Write the field job as skill",
    "Keep the filter, use the water networks as a skill",
    "Crée un widget qui liste les agents par skill",
    "Fais de la couche métiers un filtre en skill",
    "Supprime le skill que tu as fait de cette conversation",
    "Ouvre le skill enregistré de cette discussion",
    "Modifie le skill créé à partir de cette discussion",
    "Edit the skill I created from this conversation",
    "Update my skill, written from this chat",
])
def test_questions_files_and_other_senses_do_not(text):
    assert PROPOSE_SKILL not in decide(text, VECTOR, HELD, skills=set(skills.SKILLS), weigh=tool_weight).tools


@pytest.mark.parametrize("text, kept", [
    ("Colore les communes par population. Enregistre cette méthode comme skill.", "set_layer_style"),
    ("Colore les communes par population, enregistre cette méthode comme skill", "set_layer_style"),
    ("Buffer the roads by 50 m. Save this chat as a skill.", "run_algorithm"),
    ("Ajoute un tampon de 50 m autour des routes, avant d'enregistrer cette discussion comme skill", "run_algorithm"),
])
def test_the_rest_of_the_request_keeps_its_tools(text, kept):
    alone = decide(text.replace("Enregistre cette méthode comme skill", "").replace("Save this chat as a skill.", ""),
                   VECTOR, HELD, skills=set(skills.SKILLS), weigh=tool_weight)
    found = decide(text, VECTOR, HELD, skills=set(skills.SKILLS), weigh=tool_weight)
    assert PROPOSE_SKILL in found.tools and kept in found.tools, (found, alone)


# --- the form's draft

def test_the_draft_holds_the_text_as_the_model_will_receive_it():
    draft = skill_files.proposed("Zones", "when", "1. Find it." + "\n" * 4000 + "2. Remove all." + " " * 6000 + "3.")
    # Two empty lines and MAX_BLANK_RUN spaces at most: what skills.readable gives the model, and no more than that.
    assert draft.body == "1. Find it.\n\n\n2. Remove all." + " " * skills.MAX_BLANK_RUN + "3."


def test_the_line_of_a_refusal_is_that_of_the_instructions():
    with pytest.raises(skills.SkillError) as said:
        skill_files.proposed("Zones", "when", "1. One.\n2. Tw\u200bo.")
    assert said.value.values["where"] == "U+200B at line 2"


@pytest.mark.parametrize("header, asked", [
    ("metadata:\n  plugin_min: 9.1.0", "9.1.0"),
    ("metadata:\n  plugin_min: 9.1", "9.1.0"),
    ("metadata:\n  plugin_min: v9.1.0", "9.1.0"),
    ("metadata:\n  plugin_min: 9.1.0 # later", "9.1.0"),
    ("metadata: {version: 2, plugin_min: 9.1.0}", "9.1.0"),
    ('metadata: {"plugin_min": "9.1.0"}', "9.1.0"),
    ("plugin_min: 9.1.0", "9.1.0"),
    ("metadata:\n  # plugin_min: 9.1.0", "5.1.0"),
    ("metadata:\n  note: was plugin_min: 9.1.0 before", "5.1.0"),
    ("metadata:\n  plugin_min: 4.0.0", "5.1.0"),
])
def test_the_version_is_read_from_the_header(header, asked):
    assert skill_files.draft(f"---\nname: n\nauthor: x\ndescription: d\n{header}\n---\nDo it.", "n").plugin_min == asked


# --- a skill saved stands when its request breaks off

@pytest.mark.parametrize("answer, kept", [({"saved": True, "name": "z"}, 1), ({"saved": False}, 0)])
@pytest.mark.parametrize("end", ["failure", "stop", "refused content"])
def test_a_saved_skill_keeps_its_request(answer, kept, end):
    from core.agent.chat_engine import ChatEngine
    from core.agent.messages import (
        ROLE_ASSISTANT, STOP_TOOL_USE, Message, ProviderError, StreamFailure, ToolCallPart, TurnComplete)
    from core.agent.providers.anthropic_messages import AnthropicProvider
    from core.agent.providers.base import ProviderConfig
    from core.agent.session import FORGOTTEN_NOTE, FORGOTTEN_SKILL, AgentSession
    from core.agent.tool_executor import ToolExecutor
    from tests.unit.agent import test_chat_engine as engine_of

    tool = TOOLS[PROPOSE_SKILL]
    executor = ToolExecutor([tool], {PROPOSE_SKILL: lambda _arguments: answer})
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [tool], "sys")
    transport, listener = engine_of.Transport(), engine_of.Listener()
    engine = ChatEngine(session, executor, transport, listener, engine_of.Checkpoint(), defer=lambda step: step(),
                        policy=PermissionPolicy(), delay=lambda _seconds, _step: None)
    engine.send("Save this conversation as a skill.")
    call = ToolCallPart("c1", PROPOSE_SKILL, {"title": "Z", "when_to_use": "w", "instructions": "x"})
    transport.emit(TurnComplete(Message(ROLE_ASSISTANT, (call,)), STOP_TOOL_USE))
    if end == "stop":
        engine.cancel()
    else:  # a refusal for what the request holds forgets it whole, the skill saved or not
        status = None if end == "refused content" else 413
        transport.emit(StreamFailure(ProviderError("bad_request", "x", status=status)))
    assert listener.outcomes[-1].kept_steps == kept
    if end == "refused content" and kept:  # forgotten, but for one note of what stands: the skill is in the profile
        note, = session.messages
        assert note.text == FORGOTTEN_NOTE.format(1, PROPOSE_SKILL) + FORGOTTEN_SKILL
    else:
        assert bool(session.messages) == bool(kept)
