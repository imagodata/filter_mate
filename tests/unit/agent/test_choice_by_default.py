# -*- coding: utf-8 -*-
"""What the user chooses to filter other layers is a pick above FILTERING, by default (26/12/2026).

Asked for « un choose pour la commune, simple et multiple » that filters every layer, a model made a spatial list with
28 targets: its panel left FILTERING, and the user had a list of checks where they wanted the card Choose of
EXPLORING (One · Several · Expression) with FILTERING and its list of the layers to filter under it. Asked again for
« un widget choose comme dans EXPLORING », it set EXPLORING itself. The skill of the panels says the default now, and
the other form (the list of the layers under the choice, a spatial) only when asked.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

from core.agent.skills import MAX_BODY, SKILLS

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
CASES = ("panel_choice_above_filtering_by_default", "panel_layers_under_the_choice_when_asked")


def test_the_skill_of_the_panels_says_the_default_and_when_the_other_form_is_made():
    skill = SKILLS["modules"]
    body = " ".join(skill.body.split())
    for words in (
            'never set EXPLORING in its place: a choice "like EXPLORING" is a pick',
            "What the user chooses to filter other layers (a commune, a zone) is a pick there, and FILTERING below "
            "lists the layers to filter",
            "say that this list can go under the choice instead (a spatial, only when asked)",
            "pick: the Choose of EXPLORING, a list where the user switches One, Several, Expression",
            "its panel leaves FILTERING: only when asked, or when the user says what each list filters"):
        assert words in body, words
    assert "set_layer_options" in skill.tools and len(skill.body) <= MAX_BODY
    assert "lists of zones that filter other layers" not in body  # what a panel was said to be first


def test_the_conversation_that_designs_panels_offers_filtering_below_first():
    body = " ".join(SKILLS["panel-studio"].body.split())
    assert ("a panel above FILTERING (above, a choice; below, FILTERING and its list of the layers to filter), first "
            "when what is chosen filters other layers; that list under the choice itself, in the panel") in body


def test_the_skill_of_the_sections_sends_a_choice_asked_in_a_panel_to_the_widgets():
    body = " ".join(SKILLS["panels"].body.split())
    assert 'a choice asked in a custom panel, even "like EXPLORING", is a widget, a pick' in body


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("choice_bench", ROOT / "scripts" / "agent_eval.py")
    module = importlib.util.module_from_spec(spec)
    original = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = original
    return module


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("families", [False, True])
def test_the_cases_of_the_default_run_on_the_bench(bench, name, families):
    case = next(case for case in bench.load_cases() if case["id"] == name)
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    result = bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(case)), families=families)
    assert result["passed"] and not result["tool_errors"], result


def test_a_list_made_where_a_choice_is_asked_fails_the_case(bench):
    """The case bites: the calls of the conversation of 26/12/2026 (a spatial with its targets) do not pass it."""
    case = next(case for case in bench.load_cases() if case["id"] == CASES[0])
    wrong = dict(case, expect=[[step if step["tool"] != "create_widget" else dict(step, call_args={
        "kind": "spatial", "layer": "communes", "module": "m1", "display": "nom", "title": "Commune",
        "targets": ["batiments", "routes", "cours_eau"], "options": {"mode": "multiple_selection"}})
        for step in case["expect"][0]]])
    provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
    result = bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(wrong)))
    assert not result["passed"], result


def test_the_panel_of_a_choice_stays_above_filtering_and_the_one_of_a_list_leaves_it(bench):
    """As the tool says in its note: a spatial with targets filters by itself, a pick leaves it to FILTERING."""
    setup = next(case for case in bench.load_cases() if case["id"] == CASES[1])["setup"]
    chosen = bench.SimulatedProject(setup).handlers()
    assert chosen["create_module"]({"title": "POP"})["module"]["duo"] == "filtering"
    answer = chosen["create_widget"]({"kind": "pick", "layer": "POP", "module": "m1", "field": "nom"})
    assert answer["module"]["duo"] == "filtering" and answer["widget"]["kind"] == "pick"
    listed = bench.SimulatedProject(setup).handlers()
    listed["create_module"]({"title": "POP"})
    answer = listed["create_widget"]({"kind": "spatial", "layer": "POP", "module": "m1", "display": "nom",
                                      "targets": ["MRO", "cables"]})
    assert "duo" not in answer["module"], answer["module"]
