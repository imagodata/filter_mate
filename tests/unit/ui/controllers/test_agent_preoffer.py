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
    permissions = import_module(f"{_PKG}.core.agent.permissions")
    tool_catalog = import_module(f"{_PKG}.core.agent.tool_catalog")
    families = import_module(f"{_PKG}.core.agent.families")
    tools = {tool.name: tool for tool in tool_catalog.chat_tools()}
    held = {name: tool for name, tool in tools.items() if name not in families.CORE and name not in tool_catalog.DISABLED_TOOLS}
    offered = []
    state = types.SimpleNamespace(offered=offered, turned_off=set(), rules={})
    controller._engine = types.SimpleNamespace(offer_tools=lambda found: offered.extend(tool.name for tool in found),
                                               session=types.SimpleNamespace(messages=()))
    controller._later, controller._by_name = dict(held), tools
    controller._policy = permissions.PermissionPolicy()
    controller._policy.turned_off = lambda name: name in state.turned_off
    controller._policy.rules = state.rules
    facts = preoffer.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"overpass_fr"}), posture="act")
    monkeypatch.setattr(controller, "_preoffer_facts", lambda values, posture: facts, raising=False)
    monkeypatch.setattr(module, "load_settings", lambda: types.SimpleNamespace())
    controller.panel.example_in = lambda text: ("", text)  # typed by the user, no request of the welcome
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
    values = _types.SimpleNamespace(tool_families=False, rules={})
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


def _loader(chat):
    """The real ``_families`` of the controller on the real tools: its load_skill, and the tools it offers when asked."""
    from importlib import import_module
    skills = import_module(f"{_PKG}.core.agent.skills")
    tool_catalog = import_module(f"{_PKG}.core.agent.tool_catalog")
    ctrl = chat.controller
    tools = [tool for tool in ctrl._by_name.values() if tool.name != "use_tools"]
    tools = tool_catalog.with_skill_tool(tools, {tool.name for tool in tools})
    raw = lambda arguments: skills.load(arguments["name"], {tool.name for tool in tools})  # noqa: E731
    values = types.SimpleNamespace(tool_families=True, rules={})
    _tools, handlers, _held = ctrl._families(values, tools, {tool_catalog.LOAD_SKILL: raw}, ())
    chat.use_tools = handlers[tool_catalog.USE_TOOLS]
    offered = chat.state.offered
    ctrl._engine = types.SimpleNamespace(offer_tools=lambda found: offered.extend(tool.name for tool in found),
                                         session=types.SimpleNamespace(messages=()))
    return ctrl, handlers[tool_catalog.LOAD_SKILL], offered


def test_bathymetry_offers_tools_for_the_current_mode(chat):
    ctrl, load, offered = _loader(chat)
    ctrl._policy.set_posture("respond")
    answer = load({"name": "bathymetry"})
    assert "search_open_data" in answer["tools_now_offered"]
    assert "add_service_layer" in ctrl._later and "add_service_layer" not in offered
    failure = sys.modules[f"{_PKG}.core.agent.tool_executor"].ToolFailure
    with pytest.raises(failure, match="unavailable in Respond mode"):
        chat.use_tools({"names": ["add_service_layer"]})
    ctrl._joined_skills.add("bathymetry")
    assert "add_service_layer" not in load({"name": "bathymetry"}).get("tools_to_add_with_use_tools", [])
    ctrl._policy.set_posture("propose")
    assert "add_service_layer" in load({"name": "bathymetry"})["tools_to_add_with_use_tools"]
    assert chat.use_tools({"names": ["add_service_layer"]})["added"] == ["add_service_layer"]


def test_a_skill_joined_by_its_words_and_loaded_again_brings_no_family_but_names_what_is_left(chat):
    """Tranche 2: cartography joined to a request with the one tool of its words, loaded again by the model: the short
    answer and the names of the tools still to add, not 18,000 characters of tools."""
    ctrl, load, offered = _loader(chat)
    ctrl._joined_skills.add("cartography")
    answer = load({"name": "cartography"})
    assert offered == [] and "tools_now_offered" not in answer
    assert "set_labels" in answer["tools_to_add_with_use_tools"]


def test_a_skill_the_model_loaded_itself_brings_its_family_again_when_a_tool_was_taken_out(chat):
    """The conversation taken up again, a tool dropped as idle, a body changed by an update: the family comes as it always
    did (the review of 2026-11-29 found the short answer there would leave the model without its tools)."""
    ctrl, load, offered = _loader(chat)
    load({"name": "cartography"})
    assert "set_layer_style" in offered
    offered.clear()
    ctrl._later["set_labels"] = ctrl._by_name["set_labels"]  # taken out as idle, held again
    answer = load({"name": "cartography"})
    assert offered == ["set_labels"] and answer["tools_now_offered"] == ["set_labels"]


def test_the_joined_skills_are_forgotten_by_the_next_conversation(chat):
    ctrl, _load, _offered = _loader(chat)
    ctrl._joined_skills.add("cartography")
    _loader(chat)  # _families again, as a new conversation does
    assert ctrl._joined_skills == set()


def test_tools_are_not_offered_beforehand_when_use_tools_is_set_to_ask(chat):
    """Audit of 2026-11-30 (L11): "Always ask" on use_tools held only for "Never"; the words offered without a question."""
    chat.state.rules["use_tools"] = "ask"
    assert chat.controller._preoffer("Colore les communes par population.", "act") == ()
    assert chat.state.offered == [] and "set_layer_style" in chat.controller._later


@pytest.mark.parametrize("rule", ["ask", "never"])
def test_a_held_tool_called_is_not_offered_without_use_tools(chat, rule):
    """The model calling a held tool offers its family as use_tools would: never past the rule of use_tools."""
    chat.state.rules["use_tools"] = rule
    chat.state.turned_off = {"use_tools"} if rule == "never" else set()
    assert chat.controller._auto_offer_held("set_layer_style") is False
    assert chat.state.offered == [] and "set_layer_style" in chat.controller._later


def test_a_held_tool_called_is_offered_when_use_tools_runs_alone(chat):
    assert chat.controller._auto_offer_held("set_layer_style") is True
    assert chat.state.offered == ["set_layer_style"]


def test_a_request_of_the_welcome_brings_its_line_of_the_catalog_in_any_language(chat, monkeypatch):
    """27/12/2026: the words of the table are French and English; the panel says which request of the welcome this is."""
    asked = "京都 (JP) の周辺 5 km: ここのカフェを OpenStreetMap から追加"
    panel = types.SimpleNamespace(example_in=lambda text: ("osm_cafes", text.replace(asked, "").strip()))
    monkeypatch.setattr(chat.controller, "panel", panel, raising=False)
    assert chat.controller._preoffer(asked, "act") == ("openstreetmap",)
    assert chat.state.offered == ["find_place", "add_osm_features"]
