# -*- coding: utf-8 -*-
"""The conversation kept as a skill, on the controller of the chat (27/12/2026): when the entry of the library is
greyed and why, the request it sends, the tools it brings, and the search of the library that stays."""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import _PKG, controller, ctrl_module, dock  # noqa: F401 (fixtures)

pytestmark = pytest.mark.unit


ASKED = [{"kind": "user", "text": "Filtre les zones"}, {"kind": "text", "text": "Fait."}]


@pytest.fixture
def chat(ctrl_module, controller, monkeypatch):  # noqa: F811
    module = sys.modules[f"{_PKG}.ui.controllers.agent_chat_controller"]
    state = types.SimpleNamespace(ready=True, busy=False, sent=[], rules={}, full=False)
    monkeypatch.setattr(module, "load_settings", lambda: types.SimpleNamespace(ready=state.ready, rules=state.rules))
    store = types.ModuleType(f"{_PKG}.adapters.agent.skill_sources")
    store.full = lambda: state.full
    monkeypatch.setitem(sys.modules, store.__name__, store)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.agent"], "skill_sources", store, raising=False)
    monkeypatch.setattr(controller, "chat_busy", lambda: state.busy, raising=False)
    monkeypatch.setattr(controller, "_on_send", lambda text, **given: state.sent.append((text, given)) or True,
                        raising=False)
    controller._transcript, controller._recap_from = list(ASKED), 0
    return types.SimpleNamespace(controller=controller, state=state, module=module)


def test_the_request_is_an_ordinary_one_that_brings_the_tool_whatever_its_language(chat):
    assert chat.controller.why_no_skill_from_chat() == "" and chat.controller.save_chat_as_skill()
    assert chat.state.sent == [("Save this conversation as a skill.", {"rules": ("skill_save",)})]


@pytest.mark.parametrize("change, words", [
    (dict(ready=False), "Connect to FilterMate in the agent settings."),
    (dict(busy=True), "Wait for the end of the request, then try again."),
    (dict(rules={"propose_skill": "never"}), "turned off in the Tools tab"),
    (dict(full=True), "You have 20 skills"),
    (dict(transcript=[]), "this conversation is empty"),
    (dict(transcript=[{"kind": "note", "text": "How FilterMate works"}]), "this conversation is empty"),
    (dict(recap_from=2), "no longer remembers the conversation above"),  # another model: a full thread above
    (dict(transcript=[{"kind": "user", "text": "Filtre les zones"}, {"kind": "note", "text": "Stopped."}]),
     "has not answered yet"),
])
def test_it_is_refused_with_its_reason_and_nothing_is_sent(chat, change, words):
    if "transcript" in change:
        chat.controller._transcript = change["transcript"]
    chat.controller._recap_from = change.get("recap_from", 0)
    for name in ("ready", "busy", "rules", "full"):
        setattr(chat.state, name, change.get(name, getattr(chat.state, name)))
    assert words in chat.controller.why_no_skill_from_chat()
    assert not chat.controller.save_chat_as_skill() and chat.state.sent == []


@pytest.mark.parametrize("use_tools", ["", "ask", "never"])
def test_the_request_of_the_menu_joins_the_tool_whatever_use_tools_is_set_to(chat, use_tools):
    offered = []
    tool = types.SimpleNamespace(name="propose_skill")
    chat.controller._later = {"propose_skill": tool}
    chat.controller._engine = types.SimpleNamespace(offer_tools=offered.extend)
    rules = {"use_tools": use_tools} if use_tools else {}
    chat.controller._policy = types.SimpleNamespace(rules=rules, turned_off=lambda name: rules.get(name) == "never")
    assert chat.controller._preoffer("Dieses Gespräch als Skill speichern.", "act", ("skill_save",)) == ()
    assert offered == [tool] and chat.controller._later == {}
