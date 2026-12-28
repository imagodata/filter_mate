# -*- coding: utf-8 -*-
"""What FilterMate Cloud needs to choose the model of a request, and what it says of its choice (28/12/2026): the
conversation a call belongs to, more power asked for one request, and why this model answered."""
import json
import uuid
from dataclasses import replace

import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.cloud_usage import KEPT, MODEL_REASONS
from core.agent.messages import (
    ROLE_ASSISTANT, STOP_END, STOP_TOOL_USE, Message, ProviderError, Served, StreamFailure, TextPart, ToolCallPart,
    ToolResultPart, TurnComplete,
)
from core.agent.providers import create_provider
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig, error_from_response
from core.agent.session import CAUSE_FAILED, AgentLimits, AgentSession
from core.agent.session_io import dump, parse
from core.agent.tool_executor import ToolExecutor

from .test_chat_engine import READ, Checkpoint, Listener, Transport, turn
from .test_settings_providers import CLOUD, agent_settings, fake_qgs_settings as _fake_qgs_settings

pytestmark = pytest.mark.unit
fake_qgs_settings = _fake_qgs_settings
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-6"
CONVERSATION, POWER = "X-Agent-Conversation", "X-Agent-Power"


def cloud(automatic=True, limits=AgentLimits()):
    """A conversation with FilterMate Cloud, made as the chat makes one: its own provider, its own session."""
    provider = create_provider(ProviderConfig(HAIKU, CLOUD, "token", model_by_service=automatic))
    return AgentSession(provider, [READ], "Instructions.", limits)


def headers(session):
    return session.next_request().headers


def answered(session, *parts, stop=STOP_END):
    session.accept_turn(TurnComplete(Message(ROLE_ASSISTANT, parts or (TextPart("done"),)), stop))


# --- the conversation --------------------------------------------------------------------------------------------------

def test_the_calls_of_a_conversation_share_an_identifier_drawn_at_random():
    session = cloud(limits=AgentLimits(max_history_chars=500))
    session.add_user_text("hello")
    first = headers(session)[CONVERSATION]
    assert str(uuid.UUID(first)) == first and uuid.UUID(first).version == 4
    answered(session, ToolCallPart("c1", "read", {}), stop=STOP_TOOL_USE)
    session.add_tool_results([ToolResultPart("c1", "{}")])
    assert headers(session)[CONVERSATION] == first
    answered(session)
    for text in ("w" * 400, "x" * 400, "y" * 400):  # summed up on the way: still the same conversation
        session.add_user_text(text)
        assert headers(session)[CONVERSATION] == first
        answered(session)
    assert session.summarized
    session.add_user_text("this one fails")
    session.interrupt_request(CAUSE_FAILED)
    session.add_user_text("hello")
    assert headers(session)[CONVERSATION] == first


def test_two_conversations_never_share_one_even_with_the_same_words_or_the_same_past():
    seen = []
    for _again in range(2):
        session = cloud()
        session.add_user_text("hello")
        seen.append(headers(session)[CONVERSATION])
        answered(session)
        resumed = cloud()  # opened again from what was kept, or the engine started again
        assert resumed.restore_history(parse(dump(session.messages)).messages)
        resumed.add_user_text("hello")
        seen.append(headers(resumed)[CONVERSATION])
    assert len(set(seen)) == 4


def test_the_identifier_goes_out_of_automatic_too_and_never_to_another_api():
    session = cloud(automatic=False)
    session.add_user_text("hello")
    assert uuid.UUID(headers(session)[CONVERSATION])
    other = AgentSession(AnthropicProvider(ProviderConfig(HAIKU, api_key="token")), [READ], "S")
    other.add_user_text("hello")
    assert not {CONVERSATION, POWER} & set(headers(other))


# --- more power for one request ------------------------------------------------------------------------------------------

def test_more_power_goes_with_every_call_of_its_request_and_not_with_the_next():
    session = cloud()
    session.add_user_text("hello")
    assert POWER not in headers(session)
    answered(session)
    session.add_user_text("the hard one", more_power=True)
    first = session.next_request()
    assert first.headers[POWER] == "more"
    assert session.next_request().headers == first.headers  # the same turn asked again
    answered(session, ToolCallPart("c1", "read", {}), stop=STOP_TOOL_USE)
    session.add_tool_results([ToolResultPart("c1", "{}")])
    session.add_followup_text("in metres")  # a word on the way is part of it
    assert headers(session)[POWER] == "more"
    answered(session)
    session.add_user_text("hello")
    assert POWER not in headers(session)


def test_a_failed_request_takes_its_power_with_it():
    session = cloud()
    session.add_user_text("the hard one", more_power=True)
    assert headers(session)[POWER] == "more"
    session.interrupt_request(CAUSE_FAILED)
    session.add_user_text("hello")
    assert POWER not in headers(session)


def test_more_power_is_never_asked_when_the_user_chose_the_model():
    session = cloud(automatic=False)
    session.add_user_text("the hard one", more_power=True)
    assert POWER not in headers(session)


def test_the_engine_hands_the_power_of_the_request():
    transport, listener = Transport(), Listener()
    engine = ChatEngine(cloud(), ToolExecutor([READ], {"read": lambda arguments: {}}), transport, listener, Checkpoint())
    assert engine.send("the hard one", more_power=True)
    transport.emit(turn(STOP_TOOL_USE, ToolCallPart("c1", "read", {})))
    transport.emit(StreamFailure(ProviderError("rate_limit", "busy", status=429)))  # asked again by itself
    transport.emit(turn(STOP_END, TextPart("done")))
    assert engine.send("hello")
    assert [request.headers.get(POWER) for request, _event, _handle in transport.starts] == ["more"] * 3 + [None]


def _signed_in(answers):
    """The engine of a conversation whose session is read as ``answers`` say, one a call: its token, or why it has none."""
    session = cloud()
    session._provider.set_access_token_source(lambda *_refused: answers.pop(0)())
    transport, listener = Transport(), Listener()
    engine = ChatEngine(session, ToolExecutor([READ], {"read": lambda arguments: {}}), transport, listener, Checkpoint())
    return engine, transport, listener


def _token():
    return "token"


def _no_session(sign_in_again):
    def refuse():
        error = ValueError("Your session expired. Sign in again.")
        error.sign_in_again = sign_in_again
        raise error
    return refuse


REFUSED = StreamFailure(ProviderError("auth", "Session expired or invalid", status=401))
READS = turn(STOP_TOOL_USE, ToolCallPart("c1", "read", {}))


@pytest.mark.parametrize("answers, events, unsent", [
    ([_no_session(True)], [], True),  # the session is over
    ([_no_session(False)], [], True),  # the password of QGIS was not given
    ([_token, _no_session(True)], [REFUSED], True),  # refused at the door, and over once renewed
    ([_token, _token], [REFUSED, REFUSED], True),  # refused again: only signing in again helps
    ([_token], [StreamFailure(ProviderError("server", "inference_unavailable", status=502))], False),
    ([_token], [StreamFailure(ProviderError("network", "cut"))], False),  # it may have arrived
    ([_token, _no_session(True)], [READS], False)])  # over on the way: the service has chosen its model
def test_a_request_the_service_took_no_call_of_says_so(answers, events, unsent):
    engine, transport, listener = _signed_in(list(answers))
    engine.send("hello", more_power=True)
    for event in events:
        transport.emit(event)
    assert [(outcome.status, outcome.unsent) for outcome in listener.outcomes] == [("failed", unsent)]


def test_a_request_answered_or_stopped_is_none_of_those():
    engine, transport, listener = _signed_in([_token, _token, _no_session(True)])
    engine.send("hello")
    transport.emit(turn(STOP_END, TextPart("done")))
    engine.send("again")
    engine.cancel()
    engine.send("once more")  # each request says it of itself
    assert [(outcome.status, outcome.unsent) for outcome in listener.outcomes] == [
        ("done", False), ("cancelled", False), ("failed", True)]


def test_a_provider_of_before_is_told_nothing_new():
    """A double, or another provider, whose ``begin_request`` takes nothing: as it was without more power."""
    class Plain:
        def __init__(self):
            self.begun = 0

        def begin_request(self):
            self.begun += 1
    session = AgentSession(Plain(), [], "S")
    session.add_user_text("hello")
    assert session._provider.begun == 1


PRO = {"model_by_request": True, "power_more": True, "models": [HAIKU, SONNET]}


@pytest.mark.parametrize("account, automatic, offered", [
    (PRO, True, True),
    (PRO, False, False),  # a model chosen by name answers, whatever is asked
    (dict(PRO, power_more=False), True, False), (dict(PRO, power_more="yes"), True, False),
    ({"model_by_request": True}, True, False),  # the service of before
    ({"power_more": True}, True, False)])
def test_more_power_is_offered_when_the_service_takes_it_and_chooses_the_model(fake_qgs_settings, account, automatic,
                                                                               offered):
    values = agent_settings.AgentSettings(model=HAIKU, authcfg="key1", key_target=CLOUD, model_auto=automatic)
    assert agent_settings.offers_more_power(values) is False  # nothing read of the account yet
    agent_settings.remember_service(CLOUD, account, "key1")
    assert agent_settings.offers_more_power(values) is offered
    assert agent_settings.offers_more_power(replace(values, authcfg="key2")) is False  # another account


def test_what_the_account_says_of_it_is_kept_until_the_next_reading(fake_qgs_settings):
    values = agent_settings.AgentSettings(model=HAIKU, authcfg="key1", key_target=CLOUD, model_auto=True)
    assert "power_more" in KEPT
    agent_settings.remember_service(CLOUD, PRO, "key1")
    agent_settings.remember_service(CLOUD, {"model_by_request": True}, "key1")
    assert agent_settings.chooses_model(values) and not agent_settings.offers_more_power(values)


# --- why this model ------------------------------------------------------------------------------------------------------

REASONS = ("simple", "skill", "tool", "level", "more", "stuck", "balance", "budget")


@pytest.mark.parametrize("said, why", [(reason, reason) for reason in REASONS] + [("", ""), ("weather", ""), ("SIMPLE", "")])
def test_why_the_service_chose_a_model_is_read_from_a_closed_list(said, why):
    session = cloud()
    session.add_user_text("hello")
    session.next_request()
    named = {"X-FilterMate-Model": SONNET, "x-filtermate-model-why": said}
    assert session.new_parser().served(named) == [Served(SONNET, asked_tokens=16000, why=why)]
    error = error_from_response(402, b'{"error": {"code": "quota_exhausted"}}', named)
    assert (error.model, error.model_why) == (SONNET, why)
    assert MODEL_REASONS == REASONS


def test_a_reason_without_a_model_says_nothing():
    session = cloud()
    session.add_user_text("hello")
    session.next_request()
    alone = {"X-FilterMate-Model-Why": "skill"}
    assert [served.why for served in session.new_parser().served(alone)] == [""]
    assert error_from_response(402, b"{}", alone).model_why == ""
    assert error_from_response(402, json.dumps({"why": "skill"}).encode(), {"X-FilterMate-Model": SONNET}).model_why == ""
