# -*- coding: utf-8 -*-
"""What FilterMate Cloud says since 28/12/2026 and the plugin reads: what it asked of the model (the headers of an
answer), the model it chose itself (« Automatic »), and what the account says of a first payment. The service in
production says none of it: each reading holds without it."""
from dataclasses import replace

import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.cloud_usage import AUTOMATIC_MODEL
from core.agent.messages import ERROR_QUOTA, Served, TextDelta
from core.agent.providers.base import ProviderConfig, error_from_response
from core.agent.providers.filtermate_cloud import FilterMateCloudProvider
from core.agent.session import AgentSession
from core.agent.tool_executor import ToolExecutor
from .test_chat_engine import Checkpoint, Listener, Transport
from .test_settings_providers import CLOUD, agent_settings, fake_qgs_settings as _fake_qgs_settings, stored_session

pytestmark = pytest.mark.unit
fake_qgs_settings = _fake_qgs_settings
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-6"
PRO = {"model_by_request": True, "models": [HAIKU, SONNET], "subscription_status": "active"}


def provider(**fields):
    return FilterMateCloudProvider(ProviderConfig(HAIKU, base_url=CLOUD, api_key="token", **fields))


def built(made):
    return made.build_request("", [], [])


# --- the headers of an answer ----------------------------------------------------------------------------------------

def test_what_the_service_asked_of_the_model_is_read_beside_what_was_asked():
    made = provider(effort="high")
    built(made)
    served = made.new_parser().served({"X-FilterMate-Effort": "medium", "x-filtermate-max-tokens": "2048",
                                       "X-FilterMate-Model": SONNET})
    assert served == [Served(SONNET, "medium", 2048, "high", 16000)]


def test_a_service_that_says_nothing_of_it_adds_nothing():
    made = provider(effort="high")
    built(made)
    assert made.new_parser().served({"Content-Type": "text/event-stream"}) == []
    assert made.new_parser().served({"X-FilterMate-Max-Tokens": "many", "X-FilterMate-Model": "not a name"}) == []


def test_a_refusal_names_the_model_the_service_chose():
    body = b'{"error": {"code": "quota_exhausted"}}'
    named = error_from_response(402, body, {"X-FilterMate-Model": SONNET})
    assert (named.kind, named.model) == (ERROR_QUOTA, SONNET)
    assert error_from_response(402, body, {}).model == ""


def test_the_engine_tells_its_listener_what_was_served_and_the_answer_goes_on():
    class Told(Listener):
        def on_served(self, served):
            self.log.append(("served", served.effort))

    session = AgentSession(provider(effort="high"), [], "")
    transport, listener = Transport(), Told()
    engine = ChatEngine(session, ToolExecutor([], {}), transport, listener, Checkpoint())
    assert engine.send("hello")
    transport.emit(Served(effort="medium"), TextDelta("hi"))
    assert listener.log == [("served", "medium"), ("text", "hi")] and engine.busy
    # A listener of before (« Look at the map ») is not told, and nothing fails.
    other = ChatEngine(AgentSession(provider(), [], ""), ToolExecutor([], {}), transport, Listener(), Checkpoint())
    assert other.send("hello")
    transport.emit(Served(effort="medium"))
    assert other.busy


# --- « Automatic » ----------------------------------------------------------------------------------------------------

def test_the_header_goes_with_a_real_model_name_only_when_the_service_is_left_to_choose():
    chosen = built(provider(model_by_service=True))
    assert chosen.headers["X-Agent-Model"] == AUTOMATIC_MODEL == "auto"
    assert b'"model":"claude-haiku-5-5"' in chosen.body
    assert "X-Agent-Model" not in built(provider()).headers


def read(fake_settings, account, **values):
    """The settings, an account of which was read as ``account``."""
    made = agent_settings.AgentSettings(model=HAIKU, authcfg="key1", key_target=CLOUD, **values)
    agent_settings.remember_service(CLOUD, account, "key1")
    return made


def test_automatic_holds_only_while_the_account_says_the_service_can_choose(fake_qgs_settings):
    values = read(fake_qgs_settings, PRO, model_auto=True)
    assert agent_settings.offers_automatic(values) and agent_settings.chooses_model(values)
    assert agent_settings.provider_config(values, stored_session()).model_by_service
    # The service of today says nothing of it, or no more: the model chosen answers, and no header goes.
    agent_settings.remember_service(CLOUD, {"models": [HAIKU], "subscription_status": "active"}, "key1")
    assert not agent_settings.offers_automatic(values) and not agent_settings.chooses_model(values)
    config = agent_settings.provider_config(values, stored_session())
    assert (config.model, config.model_by_service) == (HAIKU, False)


def test_left_to_choose_the_service_is_not_named_a_model_of_another_plan(fake_qgs_settings):
    """Saved with Pro, the larger model is not one the smaller plan may name: the service would refuse the request, while
    the menu says « Automatic ». It may still choose that model itself."""
    smaller = {"model_by_request": True, "models": [HAIKU], "subscription_status": "active"}
    values = replace(read(fake_qgs_settings, smaller, model_auto=True), model=SONNET)
    config = agent_settings.provider_config(values, stored_session())
    assert (config.model, config.model_by_service) == (HAIKU, True)
    request = built(FilterMateCloudProvider(config))
    assert request.headers["X-Agent-Model"] == "auto" and b'"model":"claude-haiku-5-5"' in request.body
    # The answer is asked no longer than the model named gives.
    agent_settings.remember_service(CLOUD, {"max_output_tokens": {HAIKU: 4096, SONNET: 32000}})
    agent_settings.remember_service(CLOUD, smaller, "key1")
    assert agent_settings.provider_config(values, stored_session()).max_tokens == 4096
    # A model the account may name stays the one named.
    agent_settings.remember_service(CLOUD, PRO, "key1")
    assert agent_settings.provider_config(values, stored_session()).model == SONNET
    # Chosen by name, it stays too: the refusal says which plan gives it.
    agent_settings.remember_service(CLOUD, smaller, "key1")
    assert agent_settings.provider_config(replace(values, model_auto=False), stored_session()).model == SONNET
    # An account that says no model leaves nothing to name in its place.
    agent_settings.remember_service(CLOUD, {"model_by_request": True, "subscription_status": "active"}, "key1")
    assert agent_settings.provider_config(values, stored_session()).model == SONNET


def test_it_is_not_chosen_for_the_user(fake_qgs_settings):
    values = read(fake_qgs_settings, PRO)
    assert agent_settings.offers_automatic(values) and not agent_settings.chooses_model(values)
    assert not agent_settings.provider_config(values, stored_session()).model_by_service


def effort_sent(values):
    made = FilterMateCloudProvider(agent_settings.provider_config(values, stored_session()))
    body = built(made).body
    return next((level for level in ("low", "medium", "high") if b'"effort":"%s"' % level.encode() in body), "")


def test_under_automatic_a_level_is_sent_only_when_the_user_chose_one(fake_qgs_settings):
    """The Haiku profile sends « low » of itself, which would win over the level a skill asks (README of the service,
    « Le modèle selon la demande »)."""
    named = read(fake_qgs_settings, PRO, haiku_optimized=True)
    automatic = replace(named, model_auto=True)
    assert effort_sent(named) == "low"  # as before, out of « Automatic »
    assert effort_sent(automatic) == ""
    agent_settings.write_effort(named, "medium")
    assert (effort_sent(named), effort_sent(automatic)) == ("medium", "")  # chosen for that model, not under it
    agent_settings.write_effort(automatic, "high")
    assert (effort_sent(named), effort_sent(automatic)) == ("medium", "high")
    agent_settings.write_effort(automatic, "")
    assert effort_sent(automatic) == ""


def test_the_choice_of_automatic_is_kept_in_the_settings(fake_qgs_settings):
    agent_settings.save_settings(agent_settings.AgentSettings(model=HAIKU))
    assert agent_settings.load_settings().model_auto is False
    agent_settings.save_settings(agent_settings.AgentSettings(model=HAIKU, model_auto=True))
    assert agent_settings.load_settings().model_auto is True


# --- a first payment --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("account, said", [
    ({"subscription_status": "incomplete", "checkout_pending": True}, "unfinished"),
    ({"subscription_status": "incomplete", "checkout_processing": True}, "processing"),
    ({"subscription_status": "incomplete"}, ""),
    ({"subscription_status": "none", "checkout_pending": True}, ""),
    ({"subscription_status": "past_due"}, "")])
def test_what_the_account_said_of_a_first_payment_is_kept_for_the_words_of_a_refusal(fake_qgs_settings, account, said):
    assert agent_settings.account_first_payment(read(fake_qgs_settings, account)) == said


def test_a_number_that_is_not_one_of_ascii_is_no_length():
    provider = FilterMateCloudProvider(ProviderConfig("claude-haiku-5-5", api_key="token"))
    provider.build_request("", [], [])
    [served] = provider.new_parser().served({"X-FilterMate-Max-Tokens": "\u00b2", "X-FilterMate-Effort": "low"})
    assert (served.max_tokens, served.effort) == (None, "low")


def test_a_service_left_to_choose_that_names_no_model_is_heard_too():
    provider = FilterMateCloudProvider(ProviderConfig("claude-haiku-5-5", api_key="token", model_by_service=True))
    provider.build_request("", [], [])
    [served] = provider.new_parser().served({})
    assert served.model == ""
