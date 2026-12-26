# -*- coding: utf-8 -*-
"""describe_module in the catalog of the chat, and the review of a panel it serves (26/12/2026).

A light tool that only reads: it runs in the four modes, comes with the skill panel-review, is listed in the index
meanwhile, and no recipe keeps it. A request that asks what is wrong with a panel there is offers it and joins the
skill; one that designs, or that only looks like one, does not.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from core.agent.families import CORE, bringing
from core.agent.json_schema import validate
from core.agent.permissions import RUN, PermissionPolicy
from core.agent.postures import POSTURES, posture_level
from core.agent.preoffer import ADVISING, Facts, RESPOND, decide
from core.agent.recipes import NOT_KEPT
from core.agent.request_kind import PANEL, _BY_KIND
from core.agent.session import tool_weight
from core.agent.skills import SKILLS
from core.agent.tool_catalog import DESCRIBE_MODULE, PROPOSE_PANELS, chat_tools, family_of
from core.agent.tool_schema import for_model

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TOOLS = {tool.name: tool for tool in chat_tools()}
VECTOR = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE}
SIZES = {name: len(skill.body) for name, skill in SKILLS.items() if skill.trust == "builtin"}
CHANGES = {"set_widget", "set_module", "remove_widget", "remove_module", "create_widget", "create_module",
           "split_module"}


def offer(text, facts=VECTOR):
    return decide(text, facts, HELD, skills=SIZES, weigh=tool_weight)


def test_it_only_reads_belongs_to_the_chat_and_weighs_little():
    tool = TOOLS[DESCRIBE_MODULE]
    assert tool.read_only and tool.chat_only and not tool.requires_confirmation
    assert tool.summary and family_of(DESCRIBE_MODULE) == family_of(PROPOSE_PANELS)
    weight = len(json.dumps({"name": tool.name, "description": tool.description,
                             "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))
    assert weight < 450, weight  # 376 on 26/12/2026
    assert tool.input_schema["required"] == ["module_id"] and set(tool.input_schema["properties"]) == {"module_id"}


@pytest.mark.parametrize("arguments, valid", [
    ({"module_id": "m1"}, True), ({"module_id": "Sites"}, True), ({}, False), ({"module_id": ""}, False),
    ({"module_id": "x" * 21}, False), ({"module_id": "m1", "fix": True}, False),
])
def test_its_arguments(arguments, valid):
    assert (validate(arguments, TOOLS[DESCRIBE_MODULE].input_schema) == []) is valid


@pytest.mark.parametrize("posture", POSTURES)
def test_it_runs_in_every_mode(posture):
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    assert policy.verdict(TOOLS[DESCRIBE_MODULE], {"module_id": "m1"}) == RUN


def test_it_comes_with_the_skill_that_reviews_a_panel_and_no_recipe_keeps_it():
    assert DESCRIBE_MODULE not in CORE and DESCRIBE_MODULE in NOT_KEPT and DESCRIBE_MODULE in _BY_KIND[PANEL]
    assert bringing(list(TOOLS.values()), SKILLS.values())[DESCRIBE_MODULE] == ["panel-review"]
    skill = SKILLS["panel-review"]
    assert skill.trust == "builtin" and "panel-review" in ADVISING
    assert set(skill.tools) == {"describe_module", "describe_layer", "set_widget", "set_module", "remove_widget",
                                "create_widget", "split_module", "ask_user"}
    assert all(name in TOOLS for name in skill.tools)


def test_the_skill_reads_first_says_little_and_changes_one_thing_at_a_time():
    body = SKILLS["panel-review"].body
    for words in ("describe_module on that panel, once", "three findings at most", "ask_user", "one thing at a time",
                  "options.position", "split_module without parts", "remove_widget on the other only once",
                  "Never remove a widget and make it again", "no finding of taste", "Propose nothing"):
        assert words in body, words
    assert len(body) < 4200, len(body)


@pytest.mark.parametrize("text", [
    "Relis mon panneau Sites",
    "Peux-tu relire mon tableau de bord ?",
    "Critique le panneau Zones et dis-moi quoi changer",
    "Que penses-tu de mon panneau Sites ?",
    "Qu’est-ce qui ne va pas dans mon tableau de bord ?",
    "What's wrong with my dashboard?",
    "Review my panel Sites and tell me what to fix",
    "What do you think of the panel Zones?",
    "Fais-moi une revue du panneau Explore",
    "Mon tableau de bord, qu'en penses-tu ?",
    "Mon panneau Sites, critique-le",
    "What would you improve in my dashboard?",
    "Audite mon tableau de bord",
    "Passe en revue le panneau Sites",
    "Relis mon tableau de bord et améliore-le",  # reads first: before the conversation that designs
    # Named by its menu (« Ask the agent about … »): the words that judge are enough
    "Panneau « Sites » (m1) : qu'en penses-tu ?",
    "Panneau « Sites » (m1) : relis-le",
    "Panel “Sites” (m1): what's wrong?",
    "Widget « Usages » (m1.w3) : que penses-tu de ce widget ?",
])
def test_a_request_that_judges_a_panel_there_is_reads_it_with_the_skill(text):
    found = offer(text)
    assert found.tools[0] == DESCRIBE_MODULE and found.skills == ("panel-review",), found


@pytest.mark.parametrize("text", [
    "What's wrong with my dashboard?", "Panel “Sites” (m1): what's wrong?", "What do you think of the panel Zones?",
])
def test_a_question_reads_and_is_offered_nothing_that_changes(text):
    found = offer(text)
    assert DESCRIBE_MODULE in found.tools and not CHANGES & set(found.tools), found


def test_in_the_mode_that_only_answers_it_reads_without_the_skill():
    found = offer("Relis mon panneau Sites", Facts(kinds=frozenset({"vector"}), layers=2, posture=RESPOND))
    assert found.tools == (DESCRIBE_MODULE,) and found.skills == (), found


@pytest.mark.parametrize("text, skill", [
    ("Améliore mon tableau de bord", "panel-studio"),  # a verb of design
    ("Revois mon panneau Sites avec moi", "panel-studio"),
    ("Crée un panneau Zones avec une liste des communes", "modules"),
    ("Ajoute les sites critiques dans le panneau Sites", "modules"),  # an adjective, not the verb
    ("Mets le niveau critique dans le panneau Sites", "modules"),
    ("Widget « Surface » (m1.w3) : évalue la moyenne plutôt que la somme", "modules"),
    ("Widget « Sites » (m1.w3) : montre seulement les sites critiques", "modules"),
])
def test_a_request_that_designs_or_makes_is_not_a_review(text, skill):
    found = offer(text)
    assert DESCRIBE_MODULE not in found.tools and found.skills == (skill,), found


@pytest.mark.parametrize("text", [
    "Évalue la surface des panneaux solaires de la commune", "Review the layer panel",
    "Évalue le nombre de panneaux nécessaires", "Que penses-tu de créer un panneau pour les sites ?",
    "Relis la table des parcelles et corrige les codes", "What's wrong with the layer roads?",
])
def test_what_only_looks_like_a_review_of_a_panel_reads_none(text):
    found = offer(text)
    assert DESCRIBE_MODULE not in found.tools and "panel-review" not in found.skills, found


# --- on the bench of the eval cases: the real models of the panels, no Qt ------------------------------------------

@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("panel_review_bench", ROOT / "scripts" / "agent_eval.py")
    module = importlib.util.module_from_spec(spec)
    original = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = original
    return module


@pytest.mark.parametrize("families", [False, True])
def test_the_cases_of_the_skill_run_without_tool_errors_and_check_the_result(bench, families):
    cases = [case for case in bench.load_cases() if case.get("skill") == "panel-review"]
    assert len(cases) == 3 and all("modules" in case.get("project_after", {}) for case in cases)
    for case in cases:
        provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
        result = bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(case)), families=families)
        assert result["passed"] and not result["tool_errors"], (case["id"], result)


def test_the_bench_reads_a_panel_as_the_tool_does(bench):
    case = next(case for case in bench.load_cases() if case["id"] == "panel_review_reads_before_it_says")
    project = bench.SimulatedProject(case["setup"])
    answer = project.handlers()["describe_module"]({"module_id": "Sites"})
    assert [(row["id"], row.get("field", "")) for row in answer["module"]["rows"]] == [
        ("m1.w1", "dept"), ("m1.w2", "dept"), ("m1.w3", "population"), ("m1.w4", "")]
    remark, = answer["remarks"]
    assert remark.startswith("m1.w2 (chooses) stands under m1.w1 (a chart or a list of features), and 2 more do")
    with pytest.raises(bench.ToolFailure, match="No unambiguous custom panel"):
        project.handlers()["describe_module"]({"module_id": "Zones"})
    assert [row["id"] for row in project.custom_panels.modules[0]["rows"]] == ["m1.w1", "m1.w2", "m1.w3", "m1.w4"]
