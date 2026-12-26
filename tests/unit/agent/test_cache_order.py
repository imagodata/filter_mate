# -*- coding: utf-8 -*-
"""The start of a request stays the same for the prompt cache of the model (token diet, lot 4, 2026-11-16)."""
import json

import pytest

from core.agent.chat_setup import SETTING_TOOLS, chat_instructions, stable_order
from core.agent.messages import ROLE_USER, Message, TextPart
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession
from core.agent.sources import BUILT_IN
from core.agent.system_prompt import SYSTEM_PROMPT
from core.agent.tool_catalog import ToolSpec, chat_tools
from core.agent.tool_index import index_block

pytestmark = pytest.mark.unit


def hello(text="hi"):
    return [Message(ROLE_USER, (TextPart(text),))]


def test_what_a_setting_says_comes_after_the_index():
    """The way of working and the index first: two conversations of other sources start alike up to there."""
    index = [tool for tool in chat_tools() if tool.name not in SETTING_TOOLS][:5]
    plain = chat_instructions([], available=index)
    every = chat_instructions(list(BUILT_IN), available=index)
    start = SYSTEM_PROMPT + index_block(index)
    assert plain.startswith(start) and every.startswith(start) and plain != every


def test_the_tools_a_setting_brings_come_last():
    tools = chat_tools()
    ordered = stable_order(tools)
    names = [tool.name for tool in ordered]
    assert sorted(names) == sorted(tool.name for tool in tools)
    first_setting = next(i for i, name in enumerate(names) if name in SETTING_TOOLS)
    assert all(name in SETTING_TOOLS for name in names[first_setting:])
    kept = [tool.name for tool in tools if tool.name not in SETTING_TOOLS]
    assert names[:len(kept)] == kept  # the others keep their order


def test_a_setting_moves_only_what_comes_after_the_constant_tools():
    """The values not shared, the expert mode, a source ticked: the tools of the other settings keep their place."""
    tools = chat_tools()
    constant = [tool.name for tool in stable_order(tools) if tool.name not in SETTING_TOOLS]
    for left_out in ({"field_values", "layer_statistics"}, {"run_pyqgis"}, {"find_place"}, {"load_skill"}):
        names = [tool.name for tool in stable_order([tool for tool in tools if tool.name not in left_out])]
        assert names[:len(constant)] == constant, left_out


def test_a_tool_added_goes_at_the_end():
    a, b, c = (ToolSpec(name, name, {"type": "object", "properties": {}}) for name in "abc")
    session = AgentSession(provider=None, tools=[a, b], system="S", core={"a", "b"})
    session.offer([c, a])
    assert session.tool_names == ("a", "b", "c")


def test_anthropic_reads_the_tools_and_the_instructions_again():
    """Two breakpoints of the same TTL: the instructions (after the tools) and the end of the request."""
    provider = AnthropicProvider(ProviderConfig("m", api_key="k"))
    body = json.loads(provider.build_request("SYS", hello(), []).body)
    assert body["cache_control"] == {"type": "ephemeral"}
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert json.dumps(body).count('"cache_control"') == 2  # 4 at most
