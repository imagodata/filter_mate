# -*- coding: utf-8 -*-
"""The chat offers, before the first request, the tools and the skill the words of the request call for (2026-11-29).

The decision is core/agent/preoffer.py (tests/unit/agent/test_preoffer.py); here, what the controller does with it: it
takes the tools out of what is held back, offers them to the conversation, hands the skill to the engine, and leaves
the request as it was when the families are off, a tool is turned off, or the words say nothing.
"""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import _PKG, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit


@pytest.fixture
def chat(ctrl_module, controller, monkeypatch):  # noqa: F811
    module = sys.modules[f"{_PKG}.ui.controllers.agent_chat_controller"]
    from importlib import import_module
    preoffer = import_module(f"{_PKG}.core.agent.preoffer")
    tool_catalog = import_module(f"{_PKG}.core.agent.tool_catalog")
    families = import_module(f"{_PKG}.core.agent.families")
    tools = {tool.name: tool for tool in tool_catalog.chat_tools()}
    held = {name: tool for name, tool in tools.items() if name not in families.CORE and name not in tool_catalog.DISABLED_TOOLS}
    offered = []
    state = types.SimpleNamespace(offered=offered, turned_off=set(), rules={})
    controller._engine = types.SimpleNamespace(offer_tools=lambda found: offered.extend(tool.name for tool in found),
                                               session=types.SimpleNamespace(messages=()))
    controller._later, controller._by_name = dict(held), tools
    controller._policy = types.SimpleNamespace(turned_off=lambda name: name in state.turned_off, rules=state.rules)
    facts = preoffer.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"overpass_fr"}), posture="act")
    monkeypatch.setattr(controller, "_preoffer_facts", lambda values, posture: facts, raising=False)
    monkeypatch.setattr(module, "load_settings", lambda: types.SimpleNamespace(preset="anthropic"))
    return types.SimpleNamespace(controller=controller, state=state, held=held)


def test_the_tools_of_the_words_are_offered_and_the_skill_is_handed_to_the_engine(chat):
    joined = chat.controller._preoffer("Colore les communes par population.", "act")
    assert chat.state.offered == ["set_layer_style"] and joined == ("cartography",)
    assert "set_layer_style" not in chat.controller._later  # use_tools will not offer it twice


def test_a_request_the_words_say_nothing_of_goes_as_it_did(chat):
    assert chat.controller._preoffer("Ne garde que les communes de Haute-Garonne (département 31).", "act") == ()
    assert chat.state.offered == []


def test_with_the_families_off_there_is_nothing_held_and_nothing_offered(chat):
    chat.controller._later = {}
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()
    assert chat.state.offered == []


def test_a_tool_the_user_turned_off_is_not_offered(chat):
    chat.state.turned_off = {"set_layer_style"}
    chat.controller._preoffer("Colore les communes par population.", "act")
    assert chat.state.offered == []


def test_a_skill_the_user_turned_off_is_not_joined(chat):
    chat.state.turned_off = {"load_skill"}
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()
    assert chat.state.offered == ["set_layer_style"]


def test_no_conversation_no_offer_and_no_error(chat):
    chat.controller._engine = None
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()


def test_a_failure_of_the_decision_leaves_the_request_as_it_was(chat, monkeypatch):
    def broken(values, posture):
        raise RuntimeError("no project")
    monkeypatch.setattr(chat.controller, "_preoffer_facts", broken, raising=False)
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()
    assert chat.state.offered == []


def test_a_skill_the_user_set_to_ask_is_not_joined_without_the_question(chat):
    chat.state.rules["load_skill"] = "ask"
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()
    assert chat.state.offered == ["set_layer_style"]


def test_the_pools_of_an_earlier_conversation_are_forgotten_by_the_families_of_the_next(chat):
    """Review 2026-11-29: a conversation without families (a local model with the filtering tools) kept the held tools of
    the one before it, and the words of a request offered what its settings had left out."""
    import types as _types
    values = _types.SimpleNamespace(tool_families=False, rules={}, preset="anthropic", local_filtering_only=False)
    tools = [tool for tool in chat.controller._by_name.values() if tool.name in ("describe_layer", "load_skill")]
    chat.controller._families(values, tools, {}, ())
    assert chat.controller._later == {} and chat.controller._by_name == {}
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()
    assert chat.state.offered == []


def test_a_turn_of_its_own_can_send_without_the_words_bringing_anything(chat):
    """``_on_send(text, preoffer=False)``: the caller that brings its own tools skips the decision of the words."""
    import inspect
    parameter = inspect.signature(type(chat.controller)._on_send).parameters["preoffer"]
    assert parameter.default is True and parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    source = inspect.getsource(type(chat.controller)._on_send)
    assert "if preoffer else ()" in source


def test_a_skill_in_the_conversation_loaded_again_brings_no_family(chat):
    """Tranche 2: a skill joined to the request by its words, loaded again by the model, answers short and offers not one
    of the tools it names (cartography names 18,000 characters of them)."""
    from importlib import import_module
    skills = import_module(f"{_PKG}.core.agent.skills")
    tool_catalog = import_module(f"{_PKG}.core.agent.tool_catalog")
    messages = import_module(f"{_PKG}.core.agent.messages")
    ctrl = chat.controller
    tools = [tool for tool in ctrl._by_name.values() if tool.name != "use_tools"]
    tools = tool_catalog.with_skill_tool(tools, {tool.name for tool in tools})
    raw = lambda arguments: skills.load(arguments["name"], {tool.name for tool in tools})  # noqa: E731
    values = types.SimpleNamespace(tool_families=True, rules={}, preset="anthropic", local_filtering_only=False)
    tools_now, handlers, _held = ctrl._families(values, tools, {tool_catalog.LOAD_SKILL: raw}, ())
    load = handlers[tool_catalog.LOAD_SKILL]
    offered = chat.state.offered
    ctrl._engine = types.SimpleNamespace(offer_tools=lambda found: offered.extend(tool.name for tool in found),
                                         session=types.SimpleNamespace(messages=()))
    load({"name": "cartography"})
    assert "set_layer_style" in offered  # the first load brings its family, as it always did
    offered.clear()
    body = skills.load("cartography", set())
    call = messages.ToolCallPart("c", "load_skill", {"name": "cartography"})
    import json
    history = (messages.Message("user", (messages.TextPart("go"),)), messages.Message(messages.ROLE_ASSISTANT, (call,)),
               messages.Message("user", (messages.ToolResultPart("c", json.dumps(body)),)))
    ctrl._engine = types.SimpleNamespace(offer_tools=lambda found: offered.extend(tool.name for tool in found),
                                         session=types.SimpleNamespace(messages=history))
    ctrl._later = {tool.name: tool for tool in ctrl._by_name.values() if tool.name not in ("use_tools",)}
    ctrl._families(values, tools, {tool_catalog.LOAD_SKILL: raw}, ())
    again = ctrl._families(values, tools, {tool_catalog.LOAD_SKILL: raw}, ())[1][tool_catalog.LOAD_SKILL]
    ctrl._engine = types.SimpleNamespace(offer_tools=lambda found: offered.extend(tool.name for tool in found),
                                         session=types.SimpleNamespace(messages=history))
    answer = again({"name": "cartography"})
    assert offered == [] and "tools_now_offered" not in answer
