# -*- coding: utf-8 -*-
"""What the chat shows of what FilterMate Cloud says since 28/12/2026: the model the service chose, where the model is
shown, a reasoning effort lowered for lack of units, once, and « Automatic » in the menu of the models."""
from dataclasses import replace
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.agent.messages import Served
from .test_agent_quick_options import Controller, agent_settings, chat_controller, host  # noqa: F401

pytestmark = pytest.mark.unit

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-6"


@pytest.fixture
def account(monkeypatch):
    """What the service last said of the account signed in to."""
    said = {"account": {"ref": "key1", "models": [HAIKU, SONNET], "model_by_request": True},
            "max_output_tokens": {HAIKU: 16_000, SONNET: 16_000}}
    monkeypatch.setattr(agent_settings, "_announced", lambda origin: said)
    return said


@pytest.fixture
def chat(host, account, monkeypatch):  # noqa: F811
    monkeypatch.setattr(chat_controller, "QCoreApplication", SimpleNamespace(translate=lambda _context, text: text))
    host._abandoned, host._served_model, host._effort_said, host._posture = False, "", False, ""
    host._header_label, host._answer = None, []
    host.panel = MagicMock()
    host.panel._effort_label = lambda level: level.title()
    host._record = MagicMock()
    for name in ("on_served", "_answered_by", "_destination", "_say_lower_effort", "_flush_answer"):
        setattr(host, name, MethodType(getattr(Controller, name), host))
    return host


def automatic(chat):
    chat.store["values"] = replace(chat.store["values"], model_auto=True)


def test_the_model_that_answered_is_said_where_the_model_is_shown(chat):
    automatic(chat)
    assert chat._destination(chat.store["values"]) == "FilterMate Cloud · Automatic"
    chat.on_served(Served(model=SONNET))
    chat.panel.set_destination.assert_called_once_with("FilterMate Cloud · Automatic · sonnet-5-6")
    chat.on_served(Served(model=SONNET))
    chat.panel.set_destination.assert_called_once()
    chat._header_label = MagicMock()
    chat.on_served(Served(model=HAIKU))
    chat._header_label.setText.assert_called_once_with("FilterMate Cloud · Automatic · haiku-5-5")


def test_nothing_of_it_shows_when_the_model_was_chosen_by_the_user(chat):
    chat.on_served(Served(model=SONNET))
    chat.panel.set_destination.assert_not_called()
    assert chat._destination(chat.store["values"]) == "FilterMate Cloud · haiku-5-5"


def lowered(**fields):
    return Served(**dict({"effort": "medium", "asked_effort": "high", "asked_tokens": 16_000, "max_tokens": 4_000}, **fields))


def test_a_level_the_units_no_longer_cover_is_said_once(chat):
    chat.on_served(lowered())
    chat.on_served(lowered(max_tokens=3_000))
    note = "The last units no longer cover the reasoning effort “High”: this answer uses “Medium”."
    chat.panel.add_note.assert_called_once_with(note)
    chat._record.assert_called_once_with("note", note)
    chat.on_served(lowered(effort="high", max_tokens=16_000))  # covered again (units added): said again after
    chat.on_served(lowered())
    assert chat.panel.add_note.call_count == 2


@pytest.mark.parametrize("served", [
    Served(effort="high", asked_effort="high", asked_tokens=16_000, max_tokens=16_000),
    Served(effort="low", asked_effort="", asked_tokens=16_000, max_tokens=4_000),  # no level was asked
    Served(max_tokens=4_000, asked_effort="high", asked_tokens=16_000),  # the service does not say the level
    lowered(max_tokens=16_000)])  # the ceiling of the model, not the units
def test_nothing_is_said_when_the_units_are_not_the_cause(chat, served):
    chat.on_served(served)
    chat.panel.add_note.assert_not_called()


def test_the_menu_lists_automatic_only_when_the_account_says_so(chat, account, monkeypatch):
    monkeypatch.setattr(chat_controller, "qgis_databases", lambda: [])
    Controller._fill_options(chat)
    assert chat.panel.fill_options.call_args.kwargs["automatic"] is False
    assert chat.panel.fill_options.call_args.args[1] == [(HAIKU, True), (SONNET, False)]
    automatic(chat)
    Controller._fill_options(chat)
    assert chat.panel.fill_options.call_args.kwargs["automatic"] is True
    assert chat.panel.fill_options.call_args.args[1] == [(HAIKU, False), (SONNET, False)]
    del account["account"]["model_by_request"]  # the service of today
    Controller._fill_options(chat)
    assert "automatic" not in chat.panel.fill_options.call_args.kwargs
    assert chat.panel.fill_options.call_args.args[1] == [(HAIKU, True), (SONNET, False)]


def test_automatic_keeps_the_model_and_the_conversation(chat):
    before = chat.store["values"]
    Controller._on_model_chosen(chat, "auto")
    assert chat.store["values"] == replace(before, model_auto=True)
    chat._restart_engine.assert_called_once()
    chat._reset_view.assert_not_called()
    Controller._on_model_chosen(chat, HAIKU)  # the one that answered when the service did not choose: taken back
    assert chat.store["values"] == before and chat._restart_engine.call_count == 2
    chat._say.assert_not_called()


def test_another_model_under_automatic_takes_the_choice_back(chat):
    automatic(chat)
    Controller._on_model_chosen(chat, SONNET)
    assert (chat.store["values"].model, chat.store["values"].model_auto) == (SONNET, False)
