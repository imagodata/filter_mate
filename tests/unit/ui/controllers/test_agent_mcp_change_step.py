# -*- coding: utf-8 -*-
"""A change another application asks through the MCP server of the plugin ends its step before the turn is kept
(review of #672, 2026-11-30): without ``end_call`` what came during the call was not closed, and the CRS QGIS gives an
empty project with its first layer was not undone with it."""
from types import SimpleNamespace

import pytest

from core.agent.messages import ToolCallPart, ToolResultPart

from .test_agent_guards import mcp_bridge

pytestmark = pytest.mark.unit


class Checkpoint:
    events = []

    def __init__(self):
        self.describe, self.label = None, ""

    def begin(self, call):
        self.events.append(("begin", call.name))

    def end_call(self, call, result):
        self.events.append(("end_call", call.name, result.is_error))

    def commit(self):
        self.events.append(("commit",))
        return ()


def test_the_step_of_a_change_ends_before_its_turn_is_kept(monkeypatch):
    Checkpoint.events = []
    monkeypatch.setattr(mcp_bridge, "TurnCheckpoint", Checkpoint)
    bridge = object.__new__(mcp_bridge.AgentMcpBridge)
    bridge._host = SimpleNamespace(describe_call=str, label_of=lambda call, client: call.name,
                                   history_changed=lambda: None)
    bridge._executor = SimpleNamespace(execute=lambda call: ToolResultPart(call.call_id, "{}"))
    result = bridge._change(ToolCallPart("c1", "add_basemap", {"platform": "osm_tiles"}), "client")
    assert not result.is_error
    assert Checkpoint.events == [("begin", "add_basemap"), ("end_call", "add_basemap", False), ("commit",)]


def test_the_policy_for_another_application_keeps_always_ask_and_never(monkeypatch):
    """Found 2026-11-30: the exceptions were passed as the second positional parameter of ``PermissionPolicy``, which is
    what was granted for the conversation: "Always ask" was read as a yes for another application."""
    from core.agent.permissions import ASK, TURNED_OFF
    from core.agent.tool_catalog import chat_tools

    monkeypatch.setattr(mcp_bridge, "load_settings", lambda: SimpleNamespace(
        rules={"export_layers": "ask", "remove_layers": "never", "export_layout": "allow"}))
    bridge = object.__new__(mcp_bridge.AgentMcpBridge)
    bridge._host = SimpleNamespace(_posture="act")
    policy = bridge._policy()
    tools = {tool.name: tool for tool in chat_tools()}
    assert policy.verdict(tools["export_layers"], {"layers": ["A"]}) == ASK
    assert policy.verdict(tools["remove_layers"], {"layers": ["A"]}) == TURNED_OFF
    assert policy.verdict(tools["export_layout"], {"name": "Map"}) == ASK  # Always allow takes nothing away here
    assert not policy.rest and policy.standing == frozenset()
