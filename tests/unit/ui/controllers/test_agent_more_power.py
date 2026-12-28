# -*- coding: utf-8 -*-
"""More power asked for one request, and why a model answered (28/12/2026): what the controller offers, sends and says.
Nothing of it shows, nor leaves, before the service says it takes it (``power_more``)."""
import types
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.agent.cloud_usage import MODEL_REASONS
from core.agent.messages import Served
from .test_agent_chat_lifecycle import controller, ctrl_module, dock  # noqa: F401
from .test_agent_cloud_answers import HAIKU, SONNET, account, automatic, chat  # noqa: F401
from .test_agent_quick_options import Controller, chat_controller, host  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture
def ready(chat, account, monkeypatch):  # noqa: F811
    """The chat of an account under « Automatic », whose service takes more power."""
    monkeypatch.setattr(chat_controller, "qgis_databases", lambda: [])
    automatic(chat)
    account["account"]["power_more"] = True
    for name in ("_why_this_model", "_on_more_power_picked", "_fill_options"):
        setattr(chat, name, types.MethodType(getattr(Controller, name), chat))
    chat._panels, chat._more_power = lambda: None, False
    chat._show_units = MagicMock()
    return chat


def refreshed(chat):  # noqa: F811
    chat.panel.reset_mock()
    Controller._refresh_ready(chat)
    return chat.panel


# --- the menu ------------------------------------------------------------------------------------------------------------

def test_the_menu_offers_it_only_when_the_service_takes_it_under_automatic(ready, account):  # noqa: F811
    ready._fill_options()
    assert ready.panel.fill_options.call_args.kwargs["more_power"] is False
    ready._on_more_power_picked(True)
    ready._fill_options()
    assert ready.panel.fill_options.call_args.kwargs["more_power"] is True
    ready._on_more_power_picked(False)
    ready._fill_options()
    assert ready.panel.fill_options.call_args.kwargs["more_power"] is False
    ready.store["values"] = replace(ready.store["values"], model_auto=False)
    ready._fill_options()
    assert "more_power" not in ready.panel.fill_options.call_args.kwargs
    automatic(ready)
    del account["account"]["power_more"]  # the service of before
    ready._fill_options()
    assert "more_power" not in ready.panel.fill_options.call_args.kwargs


def test_the_levels_say_their_model_under_the_same_condition(ready, account):  # noqa: F811
    assert refreshed(ready).set_effort_options.call_args.kwargs == {"picks_model": True}
    del account["account"]["power_more"]
    assert refreshed(ready).set_effort_options.call_args.kwargs == {}


# --- why this model --------------------------------------------------------------------------------------------------------

def test_every_reason_has_its_sentence_and_the_close_ones_share_it(ready):
    said = {why: chat_controller.model_why_text(why) for why in MODEL_REASONS}
    assert all(said.values()) and len(set(said.values())) == 6
    assert said["skill"] == said["tool"] and said["balance"] == said["budget"]
    assert chat_controller.model_why_text("") == chat_controller.model_why_text("weather") == ""


def test_the_name_of_the_model_says_why_it_answered(ready):
    ready.on_served(Served(model=SONNET, why="skill"))
    skill, more = chat_controller.model_why_text("skill"), chat_controller.model_why_text("more")
    ready.panel.set_destination.assert_called_once_with("FilterMate Cloud · Automatic · sonnet-5-6", skill)
    ready.on_served(Served(model=SONNET, why="more"))  # the same model for another reason
    ready.panel.set_destination.assert_called_with("FilterMate Cloud · Automatic · sonnet-5-6", more)
    # The panel is said ready again (the settings, the mode): the reason stays with the name
    assert refreshed(ready).set_destination.call_args.args == ("FilterMate Cloud · Automatic · sonnet-5-6", more)
    ready._header_label = MagicMock()
    ready.on_served(Served(model=HAIKU, why="simple"))
    ready._header_label.setText.assert_called_once_with("FilterMate Cloud · Automatic · haiku-5-5")
    ready._header_label.setToolTip.assert_called_once_with(chat_controller.model_why_text("simple"))


def test_a_model_without_a_reason_is_said_as_before(ready):
    ready.on_served(Served(model=SONNET))
    ready.panel.set_destination.assert_called_once_with("FilterMate Cloud · Automatic · sonnet-5-6")
    refreshed(ready).set_destination.assert_not_called()


def test_a_reason_of_a_service_that_takes_no_more_power_is_not_shown(ready, account):  # noqa: F811
    del account["account"]["power_more"]
    ready.on_served(Served(model=SONNET, why="skill"))
    ready.panel.set_destination.assert_called_once_with("FilterMate Cloud · Automatic · sonnet-5-6")


def test_another_conversation_forgets_the_reason(ready):
    ready.on_served(Served(model=SONNET, why="skill"))
    ready._engine = None
    Controller._drop_engine(ready)
    assert (ready._served_model, ready._served_why) == ("", "")


# --- what leaves -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def sending(ctrl_module, controller, monkeypatch):  # noqa: F811
    """The real ``_on_send`` over an engine that only notes what it is handed."""
    offered = {"now": True}
    monkeypatch.setattr(ctrl_module, "offers_more_power", lambda values: offered["now"])
    sent = []

    def send(text, context, **fields):
        sent.append((text, fields.get("more_power", False), fields["request_id"]))
        return True
    controller._engine = SimpleNamespace(busy=False, summarized=0, usage=None, send=send,
                                         session=SimpleNamespace(messages=()))
    controller._engine_skills = controller._engine_chooses = None
    monkeypatch.setattr(controller, "_preoffer", lambda *args: ())
    monkeypatch.setattr(controller, "_offer_local_copy", lambda values: None)
    return controller, sent, offered


def test_ticked_it_goes_with_the_next_request_and_the_tick_goes_with_it(sending):
    chat, sent, _offered = sending  # noqa: F811
    assert chat._on_send("easy") and chat._on_more_power_picked(True) is None
    assert chat._on_send("hard") and chat._more_power is False
    assert chat._on_send("easy again")
    assert [(text, more) for text, more, _id in sent] == [("easy", False), ("hard", True), ("easy again", False)]


def test_the_same_request_sent_again_after_a_failure_keeps_it(sending):
    """« Continue » and « Send it again » go on with the request of the same identifier: the service keeps its model."""
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    chat._on_send("hard")
    chat._on_send("hard", continues=True)
    chat._on_send("easy")
    chat._on_send("easy", continues=True)
    assert [more for _text, more, _id in sent] == [True, True, False, False]
    assert sent[0][2] == sent[1][2] != sent[2][2]


def test_ticked_before_going_on_with_a_request_it_is_another_one_for_the_service(sending):
    """The service keeps the model of a request to its last call: gone on with under its identifier, the smaller one
    would answer again."""
    chat, sent, _offered = sending  # noqa: F811
    chat._on_send("easy")
    chat._on_more_power_picked(True)
    chat._on_send("easy", continues=True)
    chat._on_send("easy", continues=True)
    assert [more for _text, more, _id in sent] == [False, True, True]
    assert sent[0][2] != sent[1][2] == sent[2][2]


def test_send_again_of_the_history_carries_the_tick(sending):
    chat, sent, _offered = sending  # noqa: F811
    chat.panel.input.text.return_value = ""
    chat._on_more_power_picked(True)
    chat._on_resend("draw the parks")
    assert [(text, more) for text, more, _id in sent] == [("draw the parks", True)]


def test_a_request_that_does_not_leave_keeps_the_tick(sending):
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    assert chat._on_send("hard", still=lambda: False) is False
    assert chat._more_power is True and sent == []


def test_nothing_leaves_when_the_service_no_longer_takes_it(sending):
    chat, sent, offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    offered["now"] = False
    assert chat._on_send("hard") and chat._more_power is False
    offered["now"] = True
    chat._on_send("hard", continues=True)
    assert [more for _text, more, _id in sent] == [False, False] and sent[0][2] == sent[1][2]
