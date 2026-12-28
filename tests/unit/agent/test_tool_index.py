# -*- coding: utf-8 -*-
"""The one-line summary of each tool, and the index of the tools a conversation may add (token diet, lot 1)."""
import pytest

from core.agent.tool_catalog import ToolSpec, chat_tools
from core.agent.tool_index import INDEX_TITLE, MAX_INDEX, MAX_SUMMARY, SUMMARIES, index_block

pytestmark = pytest.mark.unit


def test_every_tool_of_the_chat_has_a_summary():
    for tool in chat_tools():
        assert tool.summary, tool.name
        assert len(tool.summary) <= MAX_SUMMARY == 60, (tool.name, len(tool.summary))
        assert not tool.summary.endswith(".") and "\n" not in tool.summary, tool.name


def test_no_summary_of_a_tool_that_is_gone():
    assert set(SUMMARIES) <= {tool.name for tool in chat_tools()} | {"use_tools"}


def test_index_lists_the_tools_in_order():
    tools = [ToolSpec("a", "A tool.", summary="Do a"), ToolSpec("b", "B tool.", summary="Do b")]
    assert index_block(tools) == INDEX_TITLE + "\n- a: Do a\n- b: Do b"


def test_index_of_every_tool_stays_small():
    # 5,100 until 2026-11-26, 5,500 until 2026-12-01 (show_code), 5,600 until 2026-12-13 (propose_panels), 5,700
    # until 2026-12-23 (set_widget), 5,750 until 2026-12-26 (describe_module); show_plan the same day: 5,783;
    # propose_skill on 2026-12-27: 5,816
    assert len(index_block(chat_tools())) <= MAX_INDEX == 5850


def test_no_index_without_tool():
    assert index_block([]) == ""
