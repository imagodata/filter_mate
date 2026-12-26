# -*- coding: utf-8 -*-
"""What FilterMate Cloud says of itself, kept for the requests that follow: the longest answer it gives with each model,
which bounds what is asked and the levels of effort offered, and whether it has a plan to sell (audit of 2026-12-26)."""
from dataclasses import replace
import json

import pytest

from core.agent.cloud_usage import output_limits, sales_closed
from .test_settings_providers import CLOUD, agent_settings, fake_qgs_settings as _fake_qgs_settings, stored_session

pytestmark = pytest.mark.unit
fake_qgs_settings = _fake_qgs_settings
ANNOUNCED = {"max_output_tokens": {"claude-haiku-5-5": 16_000, "claude-sonnet-5-6": 8_192}}
HAIKU = agent_settings.AgentSettings(model="claude-haiku-5-5")
SONNET = agent_settings.AgentSettings(model="claude-sonnet-5-6")


@pytest.mark.parametrize("document, limits", [
    (ANNOUNCED, ANNOUNCED["max_output_tokens"]),
    ({"max_output_tokens": {}}, {}),
    ({"max_output_tokens": {"a": 0, "b": -5, "c": True, "d": "9", "e": 1.5, "f": None, "g": 10}}, {"g": 10}),
    ({"max_output_tokens": 4096}, None), ({"trial_units": 3}, None), (None, None), ([], None)])
def test_the_limits_are_read_without_trusting_them(document, limits):
    assert output_limits(document) == limits


@pytest.mark.parametrize("status, closed", [
    ({"checkout_available": True, "subscription_status": "none"}, False),
    ({"checkout_available": False, "subscription_status": "none"}, True),
    ({"checkout_available": False, "subscription_status": "canceled"}, True),
    ({"checkout_available": False, "subscription_status": "active"}, None),  # it has a plan: none is offered to it
    ({"checkout_available": False, "subscription_status": "none", "checkout_pending": True}, None),
    ({"checkout_available": "no", "subscription_status": "none"}, None), ({}, None), (None, None)])
def test_closed_sales_are_not_guessed(status, closed):
    assert sales_closed(status) is closed


def _asked(values):
    return agent_settings.provider_config(values, stored_session()).max_tokens


def test_the_request_asks_what_the_service_announces_for_its_model(fake_qgs_settings):
    optimized = replace(HAIKU, haiku_optimized=True)
    assert (_asked(SONNET), _asked(optimized)) == (16_000, 4096)  # nothing said yet: as before
    agent_settings.remember_service(CLOUD, ANNOUNCED)
    assert (_asked(HAIKU), _asked(SONNET)) == (16_000, 8_192)
    assert _asked(replace(SONNET, model="claude-other")) == 16_000  # not named
    assert _asked(optimized) == 16_000  # its low effort keeps the answers short, not a limit that cuts them
    other = replace(SONNET, base_url="https://cloud.example.org")
    assert agent_settings.provider_config(other, stored_session("https://cloud.example.org")).max_tokens == 16_000


def test_what_the_service_does_not_say_this_time_stays_and_nothing_is_written_twice(fake_qgs_settings, monkeypatch):
    agent_settings.remember_service(CLOUD, ANNOUNCED)
    agent_settings.remember_service(CLOUD, {"max_output_tokens": {"claude-haiku-5-5": 20_000}})  # the plan of the account
    agent_settings.remember_service(CLOUD, {"checkout_available": False, "subscription_status": "none"})
    assert (_asked(HAIKU), _asked(SONNET)) == (20_000, 8_192) and agent_settings.sales_are_closed(CLOUD)
    before = dict(fake_qgs_settings)
    monkeypatch.setattr(agent_settings.QgsSettings, "setValue", lambda *_args: pytest.fail("written again"))
    for document in (None, [], {}, {"checkout_available": False, "subscription_status": "active"}):
        agent_settings.remember_service(CLOUD, document)
    assert fake_qgs_settings == before


def test_sales_that_open_are_said_open(fake_qgs_settings):
    assert not agent_settings.sales_are_closed(CLOUD)  # never said
    agent_settings.remember_service(CLOUD, {"checkout_available": False, "subscription_status": "none"})
    agent_settings.remember_service(CLOUD, {"checkout_available": True, "subscription_status": "none"})
    assert not agent_settings.sales_are_closed(CLOUD)


def test_only_the_efforts_that_leave_room_for_an_answer_are_offered(fake_qgs_settings):
    everything = ("low", "medium", "high", "xhigh", "max")
    assert agent_settings.effort_choices(HAIKU) == agent_settings.effort_choices(SONNET) == everything
    agent_settings.write_effort(SONNET, "max")
    agent_settings.write_effort(HAIKU, "max")
    agent_settings.remember_service(CLOUD, ANNOUNCED)
    assert agent_settings.effort_choices(HAIKU) == ("low", "medium", "high")
    assert agent_settings.effort_choices(SONNET) == ("low", "medium")
    assert agent_settings.effort_choices(replace(HAIKU, haiku_optimized=True)) == ("low", "medium", "high")
    # A level saved before the service said its limit: the highest one that holds in it.
    assert (agent_settings.read_effort(HAIKU), agent_settings.read_effort(SONNET)) == ("high", "medium")
    assert agent_settings.provider_config(SONNET, stored_session()).effort == "medium"
    with pytest.raises(ValueError, match="Unsupported"):
        agent_settings.write_effort(SONNET, "high")
    # The choice itself is kept, for the day the limit is raised.
    agent_settings.remember_service(CLOUD, {"max_output_tokens": {"claude-sonnet-5-6": 64_000}})
    assert agent_settings.read_effort(SONNET) == "max"


@pytest.mark.parametrize("raw", ["{bad", "null", "[]", '{"max_output_tokens": 3, "sales_closed": "yes"}'])
def test_a_record_that_cannot_be_read_is_no_announcement(fake_qgs_settings, raw):
    agent_settings.remember_service(CLOUD, ANNOUNCED)
    (key, value), = [(key, value) for key, value in fake_qgs_settings.items() if "cloud_service" in key]
    assert "haiku" in value and json.loads(value)
    fake_qgs_settings[key] = raw
    assert _asked(SONNET) == 16_000 and not agent_settings.sales_are_closed(CLOUD)
    assert len(agent_settings.effort_choices(SONNET)) == 5


def test_an_address_that_is_not_one_does_not_break_the_panel(fake_qgs_settings):
    assert len(agent_settings.effort_choices(replace(SONNET, base_url="not an address"))) == 5
