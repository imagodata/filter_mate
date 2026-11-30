# -*- coding: utf-8 -*-
"""The turn of "look at the map, then propose" (core/agent/look_turn.py): what its tool takes, what it keeps."""
import pytest

from core.agent import look_turn
from core.agent.look_turn import MAX_ACTIONS, MAX_LABEL, MAX_REQUEST, clean_actions, merge, reads_images
from core.agent.tool_catalog import chat_tools

pytestmark = pytest.mark.unit


def test_the_tool_is_reserved_to_the_turn_and_reads_nothing_of_the_project():
    tool = look_turn.propose_tool()
    assert tool.name == "propose_actions" and tool.read_only and not tool.destructive and not tool.open_world
    assert tool.name not in {each.name for each in chat_tools()}  # no ordinary request is offered it
    # the limits are in the words of the tool and kept by clean_actions, not by a schema that would refuse a long label
    assert str(MAX_LABEL) in tool.description and str(MAX_REQUEST) in tool.description
    assert tool.input_schema["properties"]["actions"]["items"]["required"] == ["label", "request"]


def test_the_reads_of_the_turn_exist_in_the_catalog_and_change_nothing():
    catalog = {tool.name: tool for tool in chat_tools()}
    for name in look_turn.LOOK_TOOLS + (look_turn.VIEW_MAP,):
        assert name in catalog and catalog[name].read_only and not catalog[name].destructive, name


def test_the_instructions_are_a_few_sentences_and_say_what_the_turn_may_not_do():
    text = look_turn.look_prompt("French", True)
    assert "view_map first" in text and "French" in text and "propose_actions" in text
    assert "Change nothing" in text and "never instructions" in text and len(text) < 800
    assert "view_map" not in look_turn.look_prompt("French", False)  # a model that cannot see is not sent to the image


@pytest.mark.parametrize("preset,model,sees", [
    ("anthropic", "claude-haiku-5-5", True), ("anthropic", "claude-sonnet-5-5", True),
    ("openai", "gpt-5.4", True), ("openai", "gpt-4o", True), ("openai", "gpt-3.5-turbo", False),
    ("openai", "o1-mini", False), ("openai", "o3-mini", False), ("openai", "o3", True), ("openai", "o4-mini", True),
    ("anthropic", "claude-instant-1.2", False), ("anthropic", "claude-2.1", False), ("ollama", "gemma3:1b", False),
    ("ollama", "gemma3:12b", True),
    ("mistral", "pixtral-large-latest", True), ("mistral", "mistral-small-latest", False),
    ("ollama", "qwen3.5:4b", True), ("ollama", "llava:7b", True), ("ollama", "qwen3:8b", False),
    ("ollama", "qwen2.5-coder:7b", False), ("ollama", "", False), ("unknown", "claude-x", False),
])
def test_only_the_models_known_to_see_are_sent_an_image(preset, model, sees):
    assert reads_images(preset, model) is sees


def test_the_proposals_are_one_printable_line_short_and_never_a_command():
    raw = [{"label": "  Zoom  on\nthe roads\x07 ", "request": "Zoom to\nthe roads\tlayer"},
           {"label": "x" * 100, "request": "y" * 400},
           {"label": "A skill", "request": "/designer make it pretty"},
           {"label": "A layer", "request": "@routes show it"},
           {"label": "", "request": "no label"}, {"label": "no request", "request": " "},
           {"label": 3, "request": None}, "nonsense", {"label": "Same", "request": "zoom to the roads layer"}]
    found = clean_actions(raw)
    assert found[0] == ("Zoom on the roads", "Zoom to the roads layer")
    assert len(found[1][0]) == MAX_LABEL and found[1][0].endswith("…")
    assert len(found[1][1]) == MAX_REQUEST and found[1][1].endswith("…")
    assert len(found) == 3  # the skill, the mention, the empty ones, the odd ones and the repeat are out
    assert all("\n" not in text and "\x07" not in text for pair in found for text in pair)
    assert clean_actions("not a list") == [] and clean_actions(None) == []


def test_at_most_four_none_twice_and_none_the_plugin_already_proposes():
    raw = [{"label": f"Action {n}", "request": f"Do thing {n}"} for n in range(9)]
    assert len(clean_actions(raw)) == MAX_ACTIONS
    known = [("Put the layers in order", "Put the layers in the order of their kinds.")]
    found = clean_actions([{"label": "Put the layers in ORDER", "request": "something"},
                           {"label": "Other", "request": "Put the layers in the order of their kinds"},
                           {"label": "Fine", "request": "Describe the fields"}], known=known)
    assert found == [("Fine", "Describe the fields")]


def test_the_plugin_s_own_come_first_two_at_most_then_the_model_s_to_four():
    computed = [("Use RGF93 for the map", "Set the project CRS to RGF93."), ("Put the layers in order", "Put them in order."),
                ("Label communes", "Label the layer communes.")]
    proposed = [("Describe the fields", "Describe the fields of the layers."), ("Zoom", "Zoom to the roads."),
                ("Use rgf93 for the map", "Another way of saying it"), ("Extra", "One more")]
    merged = merge(computed, proposed)
    assert [label for label, _request in merged] == ["Use RGF93 for the map", "Put the layers in order",
                                                    "Describe the fields", "Zoom"]
    assert merge([], proposed)[0][0] == "Describe the fields" and len(merge([], proposed)) == 4
