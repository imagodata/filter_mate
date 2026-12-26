# -*- coding: utf-8 -*-
"""A tool of the index the model calls before use_tools added it, through the real gate of the controller
(``AgentChatController._auto_offer_held``) and a real engine, executor and policy (2026-11-30).

core/agent tests the engine with a gate written for them; here the gate is the one the chat runs: never a tool turned
off, never past use_tools set to ask or turned off."""
import types
from importlib import import_module

import pytest

from .test_agent_chat_lifecycle import _PKG, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit


def _core(name):
    return import_module(f"{_PKG}.core.agent.{name}")


class _Listener:
    def __init__(self):
        self.asked = []
        self.outcomes = []

    def on_text(self, text):
        pass

    def on_tool_start(self, call):
        pass

    def on_tool_end(self, call, result):
        pass

    def confirm(self, call):
        self.asked.append(call.name)
        return True

    def on_finished(self, outcome):
        self.outcomes.append(outcome)


@pytest.fixture
def chat(ctrl_module, controller):  # noqa: F811
    catalog, messages, permissions = _core("tool_catalog"), _core("messages"), _core("permissions")
    tools = {tool.name: tool for tool in catalog.chat_tools()}
    core = [tools["describe_layer"]]
    session = _core("session").AgentSession(
        _core("providers.anthropic_messages").AnthropicProvider(_core("providers.base").ProviderConfig("m")), core, "S")
    ran = []
    executor = _core("tool_executor").ToolExecutor(core, {"sample_features": lambda arguments: ran.append(arguments) or {}})
    executor.hold({"sample_features": ["open-data"]})

    class Transport:
        def __init__(self):
            self.starts = []

        def start(self, request, parser, on_event):
            self.starts.append(on_event)
            return types.SimpleNamespace(abort=lambda: None)

    def play(rules=None):
        policy = permissions.PermissionPolicy(level="standard", rules=rules)
        policy.set_posture("act")
        policy.sources = {}
        controller._policy = policy
        controller._later = {"sample_features": tools["sample_features"]}
        transport, listener = Transport(), _Listener()
        engine = _core("chat_engine").ChatEngine(session, executor, transport, listener, controller._checkpoint,
                                                 policy=policy, auto_offer=controller._auto_offer_held)
        controller._engine = engine
        engine.send("go")
        call = messages.ToolCallPart("c1", "sample_features", {"layer": "Parcelles", "limit": "5"})
        transport.starts[-1](messages.TurnComplete(messages.Message(messages.ROLE_ASSISTANT, (call,)),
                                                   messages.STOP_TOOL_USE))
        return session.messages[2].parts[0], ran, session, listener

    return play


def test_the_real_gate_offers_and_the_call_runs_once(chat):
    answer, ran, session, _listener = chat()
    assert not answer.is_error and ran == [{"layer": "Parcelles", "limit": 5, "fields": None, "expression": "",
                                            "selected_only": False, "geometry": False}]
    assert "sample_features" in [tool.name for tool in session.tools]


def test_the_real_gate_never_offers_a_tool_turned_off(chat):
    answer, ran, session, _listener = chat(rules={"sample_features": "never"})
    assert answer.is_error and "turned the tool 'sample_features' off" in answer.content and ran == []
    assert "sample_features" not in [tool.name for tool in session.tools]


@pytest.mark.parametrize("rule", ["ask", "never"])
def test_the_real_gate_never_offers_past_use_tools(chat, rule):
    answer, ran, session, listener = chat(rules={"use_tools": rule})
    assert answer.is_error and 'call use_tools with "sample_features" first' in answer.content and ran == []
    assert "sample_features" not in [tool.name for tool in session.tools] and listener.asked == []


def test_the_real_gate_leaves_a_tool_set_to_always_ask_to_its_card(chat):
    answer, ran, _session, listener = chat(rules={"sample_features": "ask"})
    assert listener.asked == ["sample_features"] and not answer.is_error and ran[0]["limit"] == 5


def test_the_tool_leaves_what_use_tools_may_still_add(controller, chat):  # noqa: F811
    chat()
    assert "sample_features" not in controller._later  # use_tools answers "already", it does not offer it twice
