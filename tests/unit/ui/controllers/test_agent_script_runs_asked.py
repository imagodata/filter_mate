# -*- coding: utf-8 -*-
"""Each run of a Processing script the agent wrote is asked (decided by Simon, 2026-12-01): by the chat, a recipe and
another application, alone and in words that say it is a script the agent wrote, with no wider yes to give."""
import sys
from types import SimpleNamespace

import pytest

from .test_agent_chat_lifecycle import (  # noqa: F401
    _PKG, _recipe_tools, controller, ctrl_module, dock,
)
from .test_agent_guards import mcp_bridge

pytestmark = pytest.mark.unit

WARNING = "This is a script the agent wrote: it runs with your rights."
MINE = {"algorithm_id": "script:mine", "parameters": {}}
BUFFER = {"algorithm_id": "native:buffer", "parameters": {}}


def written_by_the_agent(algorithm_id):
    return algorithm_id == "script:mine"


def _call(name, arguments, call_id="1"):
    return sys.modules[f"{_PKG}.core.agent.messages"].ToolCallPart(call_id, name, dict(arguments))


def test_the_chat_judges_each_run_with_the_check_of_the_scripts_installed(ctrl_module, controller):  # noqa: F811
    assert controller._policy.agent_script is ctrl_module._agent_script
    # Here Processing cannot be imported: what cannot be told is asked, never run alone.
    assert controller._policy.runs_agent_script("run_algorithm", MINE)


def test_its_question_says_it_is_a_script_the_agent_wrote(ctrl_module, controller):  # noqa: F811
    controller._policy.agent_script = written_by_the_agent
    assert WARNING in controller._confirm_text(_call("run_algorithm", MINE))
    assert WARNING not in controller._confirm_text(_call("run_algorithm", BUFFER))


def test_its_card_never_says_undo_takes_it_back(ctrl_module, controller):  # noqa: F811
    """Undo removes the layers the run made; what the code of the script did (files, settings, data) stays."""
    controller._policy.agent_script = written_by_the_agent
    mine = _call("run_algorithm", MINE)
    assert "Undoable" not in controller._reversibility_text(mine)
    assert "not what the code of the script did" in controller._reversibility_text(mine)
    text = controller._confirm_text(mine)
    assert "Undoable" not in text and "not what the code of the script did" in text
    assert "Undoable" in controller._reversibility_text(_call("run_algorithm", BUFFER))


def test_its_card_offers_yes_and_no_only(ctrl_module, controller):  # noqa: F811
    controller._policy.agent_script = written_by_the_agent
    assert controller._card_options(_call("run_algorithm", MINE)) == []
    assert controller._card_options(_call("run_algorithm", BUFFER)) != []


def test_a_wider_yes_is_never_asked_for_it(ctrl_module, controller):  # noqa: F811
    """The question is Yes or No: a "yes for this conversation" would be a yes the policy then ignores."""
    controller._policy.agent_script = written_by_the_agent
    asked = []
    controller._ask_choice = lambda title, text: asked.append("choice") or "conversation"
    controller._ask_user = lambda title, text: asked.append(text) or True
    controller._card_questions = False
    assert controller.confirm(_call("run_algorithm", MINE)) is True
    assert len(asked) == 1 and WARNING in asked[0]
    assert controller._policy.granted == frozenset()


def test_a_recipe_asks_a_script_of_the_agent_alone_with_its_warning(ctrl_module, controller, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ctrl_module, "_agent_script", written_by_the_agent)
    controller._policy.agent_script = written_by_the_agent
    asked, ran = [], []
    controller._ask_user = lambda title, text: asked.append(text) or True
    _recipe_tools(monkeypatch, controller, ran, names=("remove_layers", "export_layers", "run_algorithm"))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": ["A"]}, "label": "x"},
        {"tool": "export_layers", "arguments": {"layers": ["B"]}, "label": "y"},
        {"tool": "run_algorithm", "arguments": dict(MINE), "label": "z"},
        {"tool": "run_algorithm", "arguments": dict(BUFFER), "label": "w"}]}]
    assert controller.run_recipe("r1") is True
    assert ran == ["remove_layers", "export_layers", "run_algorithm", "run_algorithm"]
    together, alone = asked
    assert "script:mine" not in together and WARNING not in together
    assert "script:mine" in alone and WARNING in alone


@pytest.mark.parametrize("mode, confirmations", [("respond", 0), ("propose", 1), ("act", 0), ("auto", 0)])
def test_processing_proposal_follows_the_current_mode(ctrl_module, controller, monkeypatch, mode, confirmations):
    ran, asked, checked = [], [], []
    monkeypatch.setattr(ctrl_module, "_agent_script", written_by_the_agent)
    controller._posture = mode
    controller._ask_user = lambda title, text: asked.append(text) or True
    _recipe_tools(monkeypatch, controller, ran, names=("run_algorithm",))
    controller._protection = SimpleNamespace(name_of=lambda _reference: "Parcels", names=lambda: ["Parcels"])
    arguments = dict(BUFFER, parameters={"INPUT": "Parcels"})
    proposal = {"id": "test", "name": "Buffer", "steps": [
        {"tool": "run_algorithm", "arguments": arguments, "label": "Buffer"}]}

    success = controller._run_steps(proposal, validate=lambda _call: checked.append(True))
    assert len(asked) == confirmations
    assert success == (mode != "respond")
    assert ran == (["run_algorithm"] if success else [])
    assert len(checked) == int(success)
    if success:
        assert controller._last_steps[0]["tool"] == "run_algorithm"


@pytest.mark.parametrize("interrupt", ["inputs", "refusal"])
def test_processing_proposal_preserves_an_intermediate_on_interruption(ctrl_module, controller, monkeypatch, interrupt):
    from .test_agent_chat_lifecycle import SETTINGS

    ran = []
    controller._posture = "act"
    controller._protection = SimpleNamespace(name_of=lambda reference: reference, names=lambda: ["Buildings", "Zoning"])
    monkeypatch.setattr(ctrl_module, "_agent_script", written_by_the_agent)
    _recipe_tools(monkeypatch, controller, ran, names=("run_algorithm", "create_layout"))
    proposal = {"id": "study", "name": "Study", "steps": [
        {"tool": "run_algorithm", "arguments": {"algorithm_id": "native:intersection",
         "parameters": {"INPUT": "Buildings", "OVERLAY": "Zoning"}}, "label": "Intersection"},
        {"tool": "create_layout", "arguments": {"name": "Study map"}, "label": "Study map"}]}
    if interrupt == "refusal":
        monkeypatch.setattr(SETTINGS, "rules", {"create_layout": "ask"})
        controller._ask_user = lambda *_: False

    def validate(_call):
        if ran and interrupt == "inputs":
            raise ValueError("The study inputs changed")

    assert controller._run_steps(proposal, validate=validate) is False
    assert ran == ["run_algorithm"]
    assert [step["tool"] for step in controller._last_steps] == ["run_algorithm"]
    note = controller.panel.add_note.call_args[0][0]
    reason = "The study inputs changed" if interrupt == "inputs" else "Step 2 was not run"
    assert reason in note and "The 1 steps before stay" in note


def test_a_recipe_asks_again_a_script_installed_while_its_list_was_asked(ctrl_module, controller,  # noqa: F811
                                                                         monkeypatch):
    from .test_agent_chat_lifecycle import SETTINGS
    installed = []

    def check(algorithm_id):
        return bool(installed) and algorithm_id == "script:mine"

    monkeypatch.setattr(ctrl_module, "_agent_script", check)
    controller._policy.agent_script = check
    monkeypatch.setattr(SETTINGS, "rules", {"run_algorithm": "ask"})  # asked in the list before it is installed
    asked, ran = [], []

    def answer(title, text):
        asked.append(text)
        installed.append(True)  # Install clicked while the list waited
        return len(asked) == 1  # yes to the list, no to the question asked alone

    controller._ask_user = answer
    _recipe_tools(monkeypatch, controller, ran, names=("remove_layers", "run_algorithm"))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": ["A"]}, "label": "x"},
        {"tool": "run_algorithm", "arguments": dict(MINE), "label": "z"}]}]
    controller.run_recipe("r1")
    assert ran == ["remove_layers"]
    together, alone = asked
    assert "script:mine" in together and WARNING not in together
    assert "script:mine" in alone and WARNING in alone


def test_a_recipe_asks_again_a_script_installed_while_its_own_question_waited(ctrl_module, controller,  # noqa: F811
                                                                            monkeypatch):
    from .test_agent_chat_lifecycle import SETTINGS
    installed = []

    def check(algorithm_id):
        return bool(installed) and algorithm_id == "script:mine"

    monkeypatch.setattr(ctrl_module, "_agent_script", check)
    controller._policy.agent_script = check
    monkeypatch.setattr(SETTINGS, "rules", {"run_algorithm": "ask"})
    asked, ran = [], []

    def answer(title, text):
        asked.append(text)
        installed.append(True)  # Install clicked while the question waited
        return len(asked) == 1  # yes to the question without its warning, no to the one with it

    controller._ask_user = answer
    _recipe_tools(monkeypatch, controller, ran, names=("run_algorithm",))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "steps": [
        {"tool": "run_algorithm", "arguments": dict(MINE), "label": "z"}]}]
    controller.run_recipe("r1")
    assert ran == []
    first, again = asked
    assert WARNING not in first and WARNING in again


def test_another_application_is_asked_it_too(monkeypatch):
    from core.agent.permissions import ASK, REFUSE, RUN
    from core.agent.tool_catalog import chat_tools

    run_algorithm = next(tool for tool in chat_tools() if tool.name == "run_algorithm")
    monkeypatch.setattr(mcp_bridge, "load_settings", lambda: SimpleNamespace(rules={}))
    monkeypatch.setattr(mcp_bridge, "agent_script", written_by_the_agent)
    bridge = object.__new__(mcp_bridge.AgentMcpBridge)
    for posture, mine in (("act", ASK), ("auto", ASK), ("respond", REFUSE), (None, ASK)):
        bridge._host = SimpleNamespace(_posture=posture)
        policy = bridge._policy()
        assert policy.verdict(run_algorithm, MINE) == mine, posture
    bridge._host = SimpleNamespace(_posture="act")
    assert bridge._policy().verdict(run_algorithm, BUFFER) == RUN
