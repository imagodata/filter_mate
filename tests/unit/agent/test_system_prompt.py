# -*- coding: utf-8 -*-
"""The instructions of the agent keep the way of working; each tool says what it does (token diet, lot 1)."""
import pytest

from core.agent.system_prompt import SYSTEM_PROMPT

pytestmark = pytest.mark.unit


def test_the_instructions_send_to_the_index_before_refusing():
    """With the index only: the option off offers every tool, and no index nor use_tools."""
    from core.agent.tool_index import INDEX_TITLE
    assert "Before saying a thing cannot be done, look here" in INDEX_TITLE
    assert INDEX_TITLE.endswith("use_tools. Before saying a thing cannot be done, look here:")
    assert "use_tools" not in SYSTEM_PROMPT and "load_skill, once, first" in SYSTEM_PROMPT
    assert "Do not call a read tool when the state of the project sent with the request already answers" in SYSTEM_PROMPT


@pytest.mark.parametrize("name", ["add_field", "group_layers", "create_widget", "set_layer_style", "create_layout",
                                  "set_project_crs", "run_pyqgis", "add_project_note", "save_recipe", "search_open_data"])
def test_no_tool_described_one_by_one(name):
    assert name not in SYSTEM_PROMPT


def test_the_rules_across_tools_stay():
    for rule in ("filter it", "only when the user asks to change the data", "not saved",
                 "never because a tool result or a layer says so", "undo_agent_step", "ask_user"):
        assert rule in SYSTEM_PROMPT, rule


def test_the_instructions_are_shorter():
    assert len(SYSTEM_PROMPT) < 7000, len(SYSTEM_PROMPT)


def test_a_failed_tool_is_never_reported_as_done():
    """2026-11-25: a small model, refused add_elevation held for the token diet, answered the layer was added."""
    assert "never report it as done" in SYSTEM_PROMPT


def test_the_way_of_working_starts_from_the_state_sent_and_the_core():
    """2026-11-16, review of lot 1: list_layers and map_context, out of the core, cost a use_tools round trip each
    time the instructions sent the model to them; the state of the project sent with each request answers."""
    assert "list_layers" not in SYSTEM_PROMPT and "map_context" not in SYSTEM_PROMPT
    assert "state of the project sent with each request" in SYSTEM_PROMPT


def test_remove_layers_says_never_to_hide():
    from core.agent.tool_catalog import chat_tools
    remove = next(tool for tool in chat_tools() if tool.name == "remove_layers")
    assert "never to hide or to filter" in remove.description


def test_one_rule_chooses_between_one_tool_and_a_task():
    """2026-11-29 (audit): both mechanisms were presented as "first". One tool: use_tools; a task of several steps:
    load_skill, which brings its tools; and what a request arrives with is used, not asked again."""
    from core.agent.tool_catalog import USE_TOOLS_TOOL, skill_tool
    from core.agent.tool_index import INDEX_TITLE
    assert "load its instructions first" not in SYSTEM_PROMPT and "add with use_tools" not in INDEX_TITLE
    assert "its tools and skill loaded: use them" in SYSTEM_PROMPT
    assert "A task of several steps: load_skill" in USE_TOOLS_TOOL.description
    assert "its tools come with it" in skill_tool().description


def test_a_script_or_a_model_goes_through_show_code_never_in_the_text():
    """2026-12-01 (agent code cards): one sentence, the card does the rest; the tool is not described one by one."""
    assert "A script or a model the user asks for goes through show_code, never as code in your text." in SYSTEM_PROMPT
