# -*- coding: utf-8 -*-
"""The recipes go with an account of FilterMate Cloud in the published plugin (decided on 18/12/2026): a run by hand, a
live one and a Processing run prepared in AGENT stop before anything is done, and say how to connect it."""
import sys
import types

import pytest

from .test_agent_chat_lifecycle import (  # noqa: F401
    _PKG, _load, _module, controller, ctrl_module, dock,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def account(ctrl_module, monkeypatch):  # noqa: F811
    """The published plugin; ``signed_in`` is what the account of this computer says."""
    monkeypatch.setattr(sys.modules[f"{_PKG}.core.agent.served"], "CLOUD_ONLY", True)
    state = _module(monkeypatch, ".adapters.agent.speech_settings", signed_in=False)
    state.cloud_signed_in = lambda: state.signed_in
    return state


@pytest.fixture
def recipe(ctrl_module, controller, monkeypatch):  # noqa: F811
    """A recipe of one step; ``ran`` counts its runs."""
    catalog = sys.modules[f"{_PKG}.core.agent.tool_catalog"]
    write = catalog.ToolSpec("write", "Change something here.", {"type": "object", "properties": {}})
    ran = []
    monkeypatch.setattr(controller, "tools_and_handlers",
                        lambda values, for_chat=True: ([write], {"write": lambda arguments: ran.append(1) or {"ok": True}}, []))
    ctrl_module._test_recipes.recipes = [{"id": "r1", "name": "R", "request": "", "live": True, "steps": [
        {"tool": "write", "arguments": {}, "label": "one"}]}]
    controller.panel.reset_mock()
    return ran


def _said(controller):  # noqa: F811
    return [call.args for call in controller.panel.set_status.call_args_list if "FilterMate Cloud account" in str(call.args[0])]


def test_a_recipe_waits_for_an_account(controller, account, recipe):  # noqa: F811
    assert controller.run_recipe("r1") is False
    assert recipe == [] and len(_said(controller)) == 1
    assert _said(controller)[0][1:] == (True, "cloud")  # an error, with the button that opens the account
    controller.panel.add_user.assert_not_called()  # nothing is written in the conversation
    account.signed_in = True
    assert controller.run_recipe("r1") is True and recipe == [1]


def test_the_repository_runs_it_without_one(controller, recipe):  # noqa: F811
    assert controller.run_recipe("r1") is True and recipe == [1] and _said(controller) == []


def test_a_live_recipe_says_it_once(ctrl_module, controller, account, recipe, monkeypatch):  # noqa: F811
    layer = types.SimpleNamespace(id=lambda: "L1")
    monkeypatch.setattr(controller, "_armed_recipes", lambda: ctrl_module._test_recipes.recipes)
    monkeypatch.setattr(controller, "_armed", lambda each: True)
    monkeypatch.setattr(controller, "_source_layer", lambda reference: layer)
    monkeypatch.setattr(ctrl_module, "followed_sources", lambda each: ["L1"])
    monkeypatch.setattr(controller, "_live_busy", lambda: "")
    monkeypatch.setattr(controller, "_editing", lambda each: "")
    for _save in range(3):  # three saves of its source
        controller._live_pending.add("L1")
        controller._run_live()
        assert controller._live_pending == set()  # nothing left to run later, by surprise, once signed in
    assert recipe == [] and len(_said(controller)) == 1
    account.signed_in = True
    controller._live_pending.add("L1")
    controller._run_live()
    assert recipe == [1]
    account.signed_in = False  # signed out again: said again
    controller._live_pending.add("L1")
    controller._run_live()
    assert recipe == [1] and len(_said(controller)) == 2
    controller._on_project_cleared()  # another project, with a live recipe of its own: said there too
    controller._live_pending.add("L1")
    controller._run_live()
    assert recipe == [1] and len(_said(controller)) == 3


def test_a_recipe_is_not_made_live_without_an_account(ctrl_module, controller, account, recipe, monkeypatch):  # noqa: F811
    written = []
    monkeypatch.setattr(ctrl_module, "write_recipes", written.append)
    monkeypatch.setattr(ctrl_module, "with_live", lambda recipes, recipe_id, on: recipes)
    refreshed = []
    monkeypatch.setattr(controller, "_refresh_recipes", lambda: refreshed.append(1))
    controller._on_live_toggled("r1", True)
    assert written == [] and refreshed == [1] and len(_said(controller)) == 1
    controller._on_live_toggled("r1", False)  # turning it off asks for nothing
    assert len(written) == 1


def test_a_processing_run_prepared_in_agent_waits_for_an_account(controller, account, recipe, monkeypatch):  # noqa: F811
    _module(monkeypatch, ".adapters.public_api.processing_catalogue", catalogue=None)
    names = ("available_layout_name", "from_run", "layer_fingerprint", "prepare", "prepare_chain", "recipe_steps", "reviewed",
             "revise", "revise_chain", "service_area")
    _module(monkeypatch, ".adapters.public_api.processing_proposals", **dict.fromkeys(names))
    processing = _load(monkeypatch, "ui.controllers.agent_processing", "ui/controllers/agent_processing.py")
    assert processing.processing_closed(controller) is True and len(_said(controller)) == 1
    account.signed_in = True
    assert processing.processing_closed(controller) is False and len(_said(controller)) == 1
