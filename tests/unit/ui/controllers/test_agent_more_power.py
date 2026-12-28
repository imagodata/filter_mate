# -*- coding: utf-8 -*-
"""More power asked for one request, and why a model answered (28/12/2026): what the controller offers, sends and says.
Nothing of it shows, nor leaves, before the service says it takes it (``power_more``)."""
import logging
import types
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.agent.cloud_usage import MODEL_REASONS
from core.agent.messages import ProviderError, Served
from core.agent.providers.base import error_from_response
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


def test_the_header_of_the_section_keeps_the_reason_when_it_is_written_again(ready):
    ready.on_served(Served(model=SONNET, why="skill"))
    ready._header_label, ready._parent_widget = MagicMock(), None
    refreshed(ready)
    ready._header_label.setText.assert_called_once_with("FilterMate Cloud · Automatic · sonnet-5-6")
    ready._header_label.setToolTip.assert_called_once_with(chat_controller.model_why_text("skill"))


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

class Line:
    """The line of the panel, as far as a request goes: what it holds."""

    def __init__(self):
        self.said = ""

    def text(self):
        return self.said

    def setText(self, text):  # noqa: N802 - Qt name
        self.said = text

    def forget(self):
        pass  # the requests that Up brings back


@pytest.fixture
def sending(ctrl_module, controller, monkeypatch):  # noqa: F811
    """The real ``_on_send`` over an engine that only notes what it is handed, and a panel whose line and pile keep the
    identifier of what they hold, as ``AgentPanel.take_request`` does."""
    offered = {"now": True}
    monkeypatch.setattr(ctrl_module, "offers_more_power", lambda values: offered["now"])
    sent = []

    def send(text, context, **fields):
        sent.append((text, fields.get("more_power", False), fields["request_id"]))
        return True
    controller._engine = SimpleNamespace(busy=False, summarized=0, usage=None, send=send, cancel=lambda: None,
                                         session=SimpleNamespace(messages=()))
    monkeypatch.setattr(controller, "_usage_spent", lambda: None)
    controller._engine_skills = controller._engine_chooses = None
    engine = controller._engine
    monkeypatch.setattr(controller, "_build_engine", lambda: engine)  # after a new conversation
    monkeypatch.setattr(controller, "_preoffer", lambda *args: ())
    monkeypatch.setattr(controller, "_offer_local_copy", lambda values: None)
    panel = controller.panel
    panel.input, panel.draft_request, panel.queued_requests = Line(), "", {}

    def take_request(text, queued=False):
        if queued:
            return panel.queued_requests.pop(text, "")
        request, panel.draft_request = panel.draft_request, ""
        return request
    panel.take_request = take_request
    panel.clear_input = lambda: panel.input.setText("")
    return controller, sent, offered


def enter(chat, text=None):  # noqa: F811
    """Enter in the line, after ``text`` was typed in it: what it holds goes."""
    if text is not None:
        chat.panel.input.setText(text)
    return chat._on_send(chat.panel.input.text())


def ended(chat, ctrl_module, status="done", **fields):  # noqa: F811
    """The request under way ends; for a failure, what its card does when « Send it again » is clicked."""
    if status == "failed":
        fields.setdefault("error", ProviderError("server", "inference_unavailable", status=502))
    chat.on_finished(ctrl_module.ChatOutcome(status, **fields))
    return chat.panel.show_error.call_args.args[4] if status == "failed" else None


NO_SESSION = ProviderError("auth", "Your session expired. Sign in again.", reason="session")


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


def _by_its_card(chat, again):  # noqa: F811
    again()


def _by_its_card_beside_a_draft(chat, again):  # noqa: F811
    chat.panel.input.setText("something else")
    again()


def _by_enter(chat, _again):  # noqa: F811
    enter(chat)


def _from_the_history(chat, _again):  # noqa: F811
    chat._on_resend("draw the parks")


WAYS = [_by_its_card, _by_its_card_beside_a_draft, _by_enter, _from_the_history]


@pytest.mark.parametrize("send_again", WAYS)
def test_ticked_before_going_on_with_a_request_it_is_another_one_for_the_service(sending, ctrl_module, send_again):  # noqa: F811
    """The service keeps the model of a request to its last call: sent again under its identifier, which came back with it
    in the line, the smaller one would answer again."""
    chat, sent, _offered = sending  # noqa: F811
    enter(chat, "draw the parks")
    again = ended(chat, ctrl_module, "failed")
    assert chat.panel.input.text() == "draw the parks" and chat.panel.draft_request == sent[0][2]
    chat._on_more_power_picked(True)
    send_again(chat, again)
    again = ended(chat, ctrl_module, "failed")
    again()  # the same one as the last, this time
    assert [(text, more) for text, more, _id in sent] == [
        ("draw the parks", False), ("draw the parks", True), ("draw the parks", True)]
    assert sent[0][2] != sent[1][2] == sent[2][2] and chat._more_power is False


@pytest.mark.parametrize("send_again", WAYS)
def test_a_request_sent_again_after_a_failure_keeps_its_power_whatever_sends_it(sending, ctrl_module, send_again):  # noqa: F811
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    enter(chat, "draw the parks")
    again = ended(chat, ctrl_module, "failed")
    assert chat._more_power is False
    send_again(chat, again)
    assert len(sent) == 2 and sent[0] == sent[1] and sent[0][1] is True


@pytest.mark.parametrize("asked", [True, False])
def test_a_request_sent_meanwhile_changes_nothing_of_the_one_in_the_line(sending, ctrl_module, asked):  # noqa: F811
    """A button sends its own request while the one that failed waits in the line, with its identifier."""
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(asked)
    enter(chat, "hard")
    ended(chat, ctrl_module, "failed")
    chat._send_suggestion("a request of a button")
    ended(chat, ctrl_module)
    chat._on_more_power_picked(not asked)
    enter(chat)
    assert [more for _text, more, _id in sent] == [asked, False, True]
    assert (sent[0][2] == sent[2][2]) is asked


def test_ticked_again_a_request_that_had_it_stays_the_same_one(sending, ctrl_module):  # noqa: F811
    """Its model is the larger one already: another identifier would only count it twice."""
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    enter(chat, "hard")
    again = ended(chat, ctrl_module, "failed")
    chat._on_more_power_picked(True)
    again()
    assert sent[0] == sent[1] and sent[1][1] is True and chat._more_power is False


def test_a_dictation_keeps_the_identifier_it_opened(sending, ctrl_module):  # noqa: F811
    """The service chose no model for it yet: the tick changes nothing of its identifier, until a first call left."""
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    chat.panel.draft_request = "dictated"
    enter(chat, "hard")
    ended(chat, ctrl_module)
    chat.panel.draft_request = "dictated too"
    enter(chat, "easy")
    ended(chat, ctrl_module, "failed")
    chat._on_more_power_picked(True)
    enter(chat)
    assert [(more, request) for _text, more, request in sent[:2]] == [(True, "dictated"), (False, "dictated too")]
    assert sent[2][1] is True and sent[2][2] not in ("", "dictated too")


# --- a request the service took no call of -----------------------------------------------------------------------------

def test_a_request_that_never_left_gives_the_tick_back(sending, ctrl_module):  # noqa: F811
    """The session to open again, the password of QGIS not given: signed in again, it goes as it was asked."""
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    chat.panel.draft_request = "dictated"
    enter(chat, "hard")
    ended(chat, ctrl_module, "failed", error=NO_SESSION, unsent=True)
    assert chat._more_power is True and chat.panel.input.text() == "hard"  # in sight in the menu
    enter(chat)
    ended(chat, ctrl_module, "failed", error=NO_SESSION, unsent=True)
    chat._on_more_power_picked(False)
    enter(chat)
    assert sent == [("hard", True, "dictated"), ("hard", True, "dictated"), ("hard", False, "dictated")]


def test_the_tick_given_back_goes_with_the_request_that_leaves_whichever_it_is(sending, ctrl_module):  # noqa: F811
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    enter(chat, "hard")
    chat.panel.input.setText("typed meanwhile")
    ended(chat, ctrl_module, "failed", error=NO_SESSION, unsent=True)
    enter(chat)
    enter(chat, "easy")
    assert [(text, more) for text, more, _id in sent] == [("hard", True), ("typed meanwhile", True), ("easy", False)]


def test_never_left_a_request_the_smaller_model_had_answered_is_still_another_one(sending, ctrl_module):  # noqa: F811
    chat, sent, _offered = sending  # noqa: F811
    enter(chat, "hard")
    ended(chat, ctrl_module, "failed")
    chat._on_more_power_picked(True)
    enter(chat)
    ended(chat, ctrl_module, "failed", error=NO_SESSION, unsent=True)
    enter(chat)
    assert [more for _text, more, _id in sent] == [False, True, True] and sent[0][2] != sent[1][2] == sent[2][2]


def test_without_the_tick_a_request_that_never_left_ticks_nothing(sending, ctrl_module):  # noqa: F811
    chat, sent, _offered = sending  # noqa: F811
    enter(chat, "easy")
    ended(chat, ctrl_module, "failed", error=NO_SESSION, unsent=True)
    assert chat._more_power is False and sent[0][1] is False


# --- where the tick ends -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("leave", [
    lambda chat: chat.new_conversation(), lambda chat: chat._on_project_cleared(),
    lambda chat: chat._cloud_before_change(chat.cloud_origin())], ids=["conversation", "project", "account"])
def test_another_conversation_project_or_account_drops_the_tick(sending, ctrl_module, leave):  # noqa: F811
    chat, sent, _offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    enter(chat, "hard")
    ended(chat, ctrl_module, "failed")
    chat._on_more_power_picked(True)
    leave(chat)
    assert chat._more_power is False
    enter(chat, "hard")  # the request that came back is still in the line: nothing says any more that it has the power
    ended(chat, ctrl_module, "failed")
    chat._on_more_power_picked(True)
    enter(chat)
    assert [more for _text, more, _id in sent] == [True, False, True] and sent[1][2] != sent[2][2]


def test_ticked_in_another_conversation_the_request_in_the_line_is_another_one_too(sending, ctrl_module):  # noqa: F811
    """It keeps its identifier there, and the service the smaller model it chose for it."""
    chat, sent, _offered = sending  # noqa: F811
    enter(chat, "easy")
    ended(chat, ctrl_module, "failed")
    chat.new_conversation()
    chat._on_more_power_picked(True)
    enter(chat, "easy")
    assert [more for _text, more, _id in sent] == [False, True] and sent[0][2] != sent[1][2]


def test_a_message_that_waited_before_the_tick_goes_without_it(sending):
    chat, sent, _offered = sending  # noqa: F811
    chat.panel.queued_texts, chat.panel.queued_requests = ("waiting",), {"waiting": "dictated"}
    chat._on_more_power_picked(True)
    chat._on_queued_send("waiting", "act")
    assert chat._more_power is True
    chat._on_queued_send("queued since", "act")
    assert [(text, more) for text, more, _id in sent] == [("waiting", False), ("queued since", True)]
    assert sent[0][2] == "dictated" and chat._more_power is False


def test_send_again_of_the_history_carries_the_tick(sending):
    chat, sent, _offered = sending  # noqa: F811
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


def test_gone_on_with_once_the_account_no_longer_has_it_a_request_asks_for_nothing(sending):
    chat, sent, offered = sending  # noqa: F811
    chat._on_more_power_picked(True)
    chat._on_send("hard")
    offered["now"] = False
    chat._on_send("Go on with what is left of the request.", continues=True)
    assert [more for _text, more, _id in sent] == [True, False] and sent[0][2] == sent[1][2]


# --- the log -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body, why, said", [
    (b'{"error": {"code": "inference_refused", "because": "thinking"}}', "skill",
     "code inference_refused, because thinking, reason none, model claude-sonnet-5-6, chosen for skill: "),
    (b'{"error": {"code": "inference_refused", "because": "my parcels"}}', "my parcels",
     "code inference_refused, reason none, model claude-sonnet-5-6: "),
    (b'{"error": {"code": "inference_refused"}}', "", "code inference_refused, reason none, model claude-sonnet-5-6: ")])
def test_a_failure_logs_why_the_model_refused_and_why_it_was_the_one_asked(controller, caplog, body, why, said):  # noqa: F811
    """Two words of closed lists, or nothing: never one the service made up."""
    headers = {"X-FilterMate-Model": SONNET, "X-FilterMate-Model-Why": why}
    with caplog.at_level(logging.WARNING, logger="FilterMate.agent"):
        controller._log_failure(error_from_response(422, body, headers))
    line, = [record.getMessage() for record in caplog.records if "request failed" in record.getMessage()]
    assert line.startswith("Agent: request failed: bad_request, status 422, " + said) and "parcels" not in line
