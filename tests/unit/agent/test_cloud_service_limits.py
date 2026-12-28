# -*- coding: utf-8 -*-
"""What FilterMate Cloud says of itself, kept for the requests that follow: the longest answer it gives with each model,
which bounds what is asked and the levels of effort offered, whether it has a plan to sell, and what it last said of the
account: its units and its models (audit of 2026-12-26)."""
from dataclasses import replace
import json

import pytest

from core.agent.cloud_usage import (
    Balance, account_models, balance_kept, model_choices, offers_full, output_limits, plan_of_models, sales_closed,
)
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


@pytest.mark.parametrize("plans, full", [
    ([{"code": "a", "full": True}, {"code": "b", "full": True}], True),
    ([{"code": "a", "full": True}, {"code": "b", "full": False}], False),
    ([{"code": "a", "full": True}, {"code": "b"}], False), ([{"code": "a", "full": 1}], False),
    ([{"code": "a"}], False),  # a service that does not say: closed, as before
    ([], False), (None, False), ("full", False), ([None], False)])
def test_offers_are_full_only_when_the_service_says_so_of_each(plans, full):
    assert offers_full({"plans": plans}) is full and not offers_full(None)


# --- the account: its units and its models, from one reading to the next ----------------------------------------------

HAIKU_5_5, SONNET_5_5, SONNET_5_6 = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-sonnet-5-6"
SUGGESTED = (HAIKU_5_5, SONNET_5_6)
PLANS = [{"code": "essential", "name": "Essentiel", "models": [HAIKU_5_5]},
         {"code": "pro", "name": "Pro", "models": [HAIKU_5_5, SONNET_5_6, SONNET_5_5]}]
GIVEN_BY = {HAIKU_5_5: "Essentiel", SONNET_5_6: "Pro", SONNET_5_5: "Pro"}
TRIAL = {"subscription_status": "none", "limit_micro_usd": 0, "remaining_micro_usd": 0, "period_ends_at": None,
         "trial_limit_micro_usd": 250_000, "trial_remaining_micro_usd": 243_000, "models": [HAIKU_5_5], "plans": PLANS}
PRO = {"subscription_status": "active", "limit_micro_usd": 15_000_000, "remaining_micro_usd": 4_120_000,
       "renewal_pending": False, "period_ends_at": 2_000, "models": [HAIKU_5_5, SONNET_5_6, SONNET_5_5], "plans": PLANS}
SIGNED_IN = replace(HAIKU, authcfg="ref1", key_target=CLOUD)


def test_the_models_and_the_plans_are_read_without_trusting_them():
    assert account_models(PRO) == (HAIKU_5_5, SONNET_5_6, SONNET_5_5) and plan_of_models(PRO) == GIVEN_BY
    for document in (None, [], {}, {"models": "claude"}, {"models": [None, 3, ""]}):
        assert account_models(document) == () and plan_of_models(document) == {}
    for plans in (3, [None, 7, {}, {"name": 5, "models": [HAIKU_5_5]}, {"name": "Pro", "models": 3}]):
        assert plan_of_models({"plans": plans}) == {}


@pytest.mark.parametrize("models, current, offered, elsewhere", [
    ([HAIKU_5_5], HAIKU_5_5, [HAIKU_5_5], [(SONNET_5_6, "Pro")]),  # Essentiel, or a trial
    ([HAIKU_5_5, SONNET_5_6, SONNET_5_5], HAIKU_5_5, [HAIKU_5_5, SONNET_5_6], []),  # one Sonnet, by its name of now
    ([HAIKU_5_5, SONNET_5_6, SONNET_5_5], SONNET_5_5, [HAIKU_5_5, SONNET_5_6, SONNET_5_5], []),  # saved before: it stays
    ([HAIKU_5_5, SONNET_5_5], HAIKU_5_5, [HAIKU_5_5, SONNET_5_5], [(SONNET_5_6, "Pro")]),  # its only name there
    ([HAIKU_5_5], SONNET_5_5, [HAIKU_5_5, SONNET_5_5], [(SONNET_5_6, "Pro")]),
    ([HAIKU_5_5], "claude-opus-5-5", [HAIKU_5_5, "claude-opus-5-5"], [(SONNET_5_6, "Pro")]),  # typed in the settings
    ([], HAIKU_5_5, [HAIKU_5_5, SONNET_5_6], []),  # the service said nothing of them: as before
    ([], "", [HAIKU_5_5, SONNET_5_6], [])])
def test_the_models_proposed_are_those_of_the_account(models, current, offered, elsewhere):
    assert model_choices(tuple(models), GIVEN_BY, SUGGESTED, current) == (offered, elsewhere)


def test_a_model_no_plan_is_known_to_give_is_left_out():
    assert model_choices((HAIKU_5_5,), {}, SUGGESTED, HAIKU_5_5) == ([HAIKU_5_5], [])


def test_units_kept_are_those_of_their_period():
    kept, left = dict(PRO), Balance(1500, 412)
    assert balance_kept(kept, 1_999) == left and balance_kept(kept, 2_000) is None  # renewed since, by how much is not known
    assert balance_kept(TRIAL, 10 ** 12) == Balance(25, 24.3)  # given once, without an end
    assert balance_kept({}, 0) is None and balance_kept(None, 0) is None


def test_the_units_and_the_models_last_said_are_those_of_that_account_alone(fake_qgs_settings, monkeypatch):
    """The gauge of the next opening: read from the settings, neither the service nor the master password are asked."""
    paid, given = agent_settings.Balance(1500, 412), agent_settings.Balance(25, 24.3)
    monkeypatch.setattr(agent_settings.time, "time", lambda: 1_000.7)
    monkeypatch.setattr(agent_settings, "read_key", lambda _ref: pytest.fail("the authentication database was opened"))
    assert agent_settings.account_units(SIGNED_IN) == (None, None)
    assert agent_settings.models_offered(SIGNED_IN, SUGGESTED) == ([HAIKU_5_5, SONNET_5_6], [])
    agent_settings.remember_service(CLOUD, PRO, "ref1")
    assert agent_settings.account_units(SIGNED_IN) == (paid, 1_000)
    assert agent_settings.models_offered(SIGNED_IN, SUGGESTED) == ([HAIKU_5_5, SONNET_5_6], [])
    agent_settings.remember_service(CLOUD, {"plans": PLANS, **ANNOUNCED})  # the public document: of no account
    assert agent_settings.account_units(SIGNED_IN)[0] == paid
    for other in (replace(SIGNED_IN, authcfg="ref2"), replace(SIGNED_IN, authcfg=""), replace(SIGNED_IN, key_target=""),
                  replace(SIGNED_IN, base_url="https://cloud.example.org", key_target="https://cloud.example.org")):
        assert agent_settings.account_units(other) == (None, None)
        assert agent_settings.models_offered(other, SUGGESTED)[0] == [HAIKU_5_5, SONNET_5_6]
    agent_settings.remember_service(CLOUD, TRIAL, "ref2")  # another account signed in: the one of before is forgotten
    assert agent_settings.account_units(SIGNED_IN) == (None, None)
    trial = replace(SIGNED_IN, authcfg="ref2")
    assert agent_settings.account_units(trial) == (given, 1_000)
    assert agent_settings.models_offered(trial, SUGGESTED) == ([HAIKU_5_5], [(SONNET_5_6, "Pro")])
    monkeypatch.setattr(agent_settings.time, "time", lambda: 3_000)
    agent_settings.remember_service(CLOUD, PRO, "ref1")
    assert agent_settings.account_units(SIGNED_IN) == (None, None)  # its period was over at the reading: nothing to show


def test_nothing_personal_is_kept_with_the_units(fake_qgs_settings):
    agent_settings.remember_service(CLOUD, dict(TRIAL, email="a@example.test", account_reference="acc_1", calls=[{}]), "ref1")
    (value,) = [value for key, value in fake_qgs_settings.items() if "cloud_service" in key]
    assert not any(word in value for word in ("example.test", "acc_1", "calls"))


@pytest.mark.parametrize("account", [3, [], {"ref": "ref1"}, {"ref": "ref1", "limit_micro_usd": "x", "read_at": "y", "models": 4}])
def test_units_that_cannot_be_read_are_not_known(fake_qgs_settings, account):
    agent_settings.remember_service(CLOUD, PRO, "ref1")
    (key,) = [key for key in fake_qgs_settings if "cloud_service" in key]
    fake_qgs_settings[key] = json.dumps({"account": account, "plan_of_models": 5})
    assert agent_settings.account_units(SIGNED_IN) == (None, None)
    assert agent_settings.models_offered(SIGNED_IN, SUGGESTED) == ([HAIKU_5_5, SONNET_5_6], [])


# --- the requests and the efforts -------------------------------------------------------------------------------------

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


def test_offers_that_are_full_are_kept_apart_from_sales_that_are_closed(fake_qgs_settings):
    none_left = {"checkout_available": False, "subscription_status": "none", "plans": [{"code": "pro", "full": True}]}
    assert not agent_settings.offers_are_full(CLOUD)  # never said
    agent_settings.remember_service(CLOUD, none_left)
    assert agent_settings.sales_are_closed(CLOUD) and agent_settings.offers_are_full(CLOUD)
    agent_settings.remember_service(CLOUD, {"trial_units": 0, "sales_open": False})  # the public document: it does not say
    assert agent_settings.offers_are_full(CLOUD)
    agent_settings.remember_service(CLOUD, dict(none_left, plans=[]))
    assert agent_settings.sales_are_closed(CLOUD) and not agent_settings.offers_are_full(CLOUD)
    agent_settings.remember_service(CLOUD, dict(none_left, checkout_available=True))
    assert not agent_settings.sales_are_closed(CLOUD) and not agent_settings.offers_are_full(CLOUD)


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
