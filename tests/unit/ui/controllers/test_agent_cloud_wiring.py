# -*- coding: utf-8 -*-
"""Where what FilterMate Cloud says is wired in the chat (review of 28/12/2026): the words of a refusal, the end of a
request, the next one, the settings saved, the dictation."""
import sys
import types
from unittest.mock import MagicMock

import pytest

from .test_agent_chat_lifecycle import SETTINGS, _module, controller, ctrl_module, dock  # noqa: F401
from .test_agent_quick_options import _PKG, agent_settings, chat_controller  # noqa: F401

pytestmark = pytest.mark.unit

SONNET = "claude-sonnet-5-6"
UNFINISHED = ("The first payment of your subscription is not finished. Go on with it or give it up in your account "
              "on the FilterMate Cloud site.")


def refusal(messages, **fields):
    return messages.ProviderError(messages.ERROR_AUTH, "x", status=403, code="subscription_required", **fields)


def outcome(error):
    return types.SimpleNamespace(status="failed", error=error, kept_steps=0, unsent=False)


def test_the_chat_says_a_first_payment_as_the_account_page_does(ctrl_module, controller, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ctrl_module, "account_first_payment", lambda values: "unfinished")
    messages = sys.modules[ctrl_module.__package__.rsplit(".", 2)[0] + ".core.agent.messages"]
    assert controller._error_words(refusal(messages)).advice == UNFINISHED


def test_the_dictation_says_a_first_payment_as_the_account_page_does(monkeypatch):
    import importlib
    speech = importlib.import_module(f"{_PKG}.ui.controllers.agent_speech")
    texts = importlib.import_module(f"{_PKG}.ui.controllers.agent_error_texts")
    words = types.SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setattr(texts, "QCoreApplication", words)
    monkeypatch.setattr(agent_settings, "load_settings",
                        lambda: agent_settings.AgentSettings(authcfg="key1", key_target="https://filtermate.cloud"))
    monkeypatch.setattr(agent_settings, "_announced", lambda origin: {
        "account": {"ref": "key1", "subscription_status": "incomplete", "checkout_pending": True}})
    from core.agent.messages import ERROR_AUTH, ProviderError
    said = speech.cloud_refusal(ProviderError(ERROR_AUTH, "x", status=403, code="subscription_required"))
    assert UNFINISHED in said


@pytest.fixture
def ended(controller, monkeypatch):  # noqa: F811
    """A request that ends, its view and the reading of its cost stood in."""
    for name in ("_finish_turn_view", "_answered_by", "read_cost", "_set_activity", "_tokens_words"):
        monkeypatch.setattr(controller, name, MagicMock())
    controller._engine = MagicMock()
    return controller


def test_the_model_a_refusal_names_is_said(ctrl_module, ended):  # noqa: F811
    error = types.SimpleNamespace(model=SONNET, model_why="level", kind="quota", code="quota_exhausted")
    ended.on_finished(outcome(error))
    ended._answered_by.assert_called_once_with(SONNET, "level")
    ended._engine.session.forget_thoughts.assert_not_called()


def test_the_reasoning_of_another_model_leaves_the_conversation_once_the_request_is_over(ended):
    ended._other_model_answered = True
    ended.on_finished(types.SimpleNamespace(status="done", error=None, kept_steps=0, unsent=False))
    ended._engine.session.forget_thoughts.assert_called_once_with()
    assert ended._other_model_answered is False


@pytest.mark.parametrize("code, read", [("subscription_required", 1), ("account_suspended", 0), ("", 0)])
def test_a_subscription_asked_for_reads_the_account_again(ended, code, read):
    ended.on_finished(outcome(types.SimpleNamespace(model="", kind="auth", code=code)))
    assert ended.read_cost.call_count == read


@pytest.mark.parametrize("made_with, now, restarts", [(False, True, 1), (True, False, 1), (True, True, 0)])
def test_the_conversation_follows_what_the_account_says_of_the_choice(ctrl_module, controller, monkeypatch, made_with,  # noqa: F811
                                                                      now, restarts):
    monkeypatch.setattr(ctrl_module, "chooses_model", lambda values: now)
    restarted = MagicMock(side_effect=lambda: setattr(controller, "_engine", None))
    monkeypatch.setattr(controller, "_restart_engine", restarted)
    monkeypatch.setattr(controller, "_refresh_ready", MagicMock())
    monkeypatch.setattr(controller, "_build_engine", lambda: None)
    controller._engine, controller._engine_chooses = MagicMock(busy=False), made_with
    controller._engine_skills = None
    assert controller._on_send("go", still=lambda: False) is False  # nothing is sent: what counts is the engine let go of
    assert restarted.call_count == restarts


def test_another_thread_may_be_told_again_of_a_lowered_level(controller, monkeypatch):  # noqa: F811
    controller._effort_said = True
    controller._reset_view()
    assert controller._effort_said is False


@pytest.mark.parametrize("chosen, was, restarts", [(True, False, 1), (False, True, 1), (True, True, 0)])
def test_automatic_saved_in_the_settings_is_kept_and_takes_another_conversation(ctrl_module, controller, monkeypatch,  # noqa: F811
                                                                                chosen, was, restarts):
    values = types.SimpleNamespace(**{**vars(SETTINGS), "model": "m", "base_url": "", "consent": True,
                                      "consent_target": "t", "tool_families": True, "model_auto": was})
    saved = []
    monkeypatch.setattr(ctrl_module, "load_settings", lambda: values)
    monkeypatch.setattr(ctrl_module, "save_settings", saved.append)
    monkeypatch.setattr(ctrl_module, "AgentSettings", lambda **fields: types.SimpleNamespace(**fields))
    _module(monkeypatch, ".ui.styles", accent_color=MagicMock())
    dialog = MagicMock()
    dialog.exec.return_value = ctrl_module.QDialog.DialogCode.Accepted
    dialog.chosen_target.return_value, dialog.chosen_model.return_value = "t", "m"
    dialog.base_url.text.return_value = ""
    dialog.consent.isChecked.return_value = dialog.send_values.isChecked.return_value = True
    dialog.tool_families.isChecked.return_value = True
    dialog.expert_python.isChecked.return_value = dialog.haiku_optimized.isChecked.return_value = False
    dialog.chosen_sources.return_value, dialog.chosen_custom_sources.return_value = [], "[]"
    dialog.chosen_automatic.return_value = chosen
    dialog.chosen_tool_rules.return_value = dialog.chosen_standing.return_value = []
    dialog.memory_changes.return_value = []
    monkeypatch.setattr(ctrl_module, "AgentSettingsDialog", lambda *args, **kwargs: dialog)
    controller._welcome_cloud = types.SimpleNamespace(busy=False, account=lambda: "page", settings_closed=lambda: None)
    for name in ("_restart_engine", "_reset_view", "_refresh_ready", "_on_designer_mode_changed"):
        monkeypatch.setattr(controller, name, MagicMock())
    assert controller._settings_dialog() is True
    assert saved[0].model_auto is chosen
    assert controller._restart_engine.call_count == restarts
    controller._reset_view.assert_not_called()
