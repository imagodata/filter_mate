# -*- coding: utf-8 -*-
"""Units are left and do not cover a request (FilterMate Cloud says both numbers): the panel says so, with them, and
offers what may work (ui/controllers/agent_error_texts.py). Without the numbers, the words are those of before."""
import importlib
import sys
import types

import pytest

from tests.unit.ui.controllers import test_agent_error_words as base

pytestmark = pytest.mark.unit

texts, messages = base.texts, base.messages


class _Locale:
    def toString(self, value, _format, decimals):
        return "%.*f" % (decimals, value)


@pytest.fixture(autouse=True)
def gauge(monkeypatch):
    """The real formatting of the gauge, in plain numbers."""
    package = types.ModuleType(base._PKG + ".ui.widgets")
    package.__path__ = [str(base._ROOT / "ui" / "widgets")]
    monkeypatch.setitem(sys.modules, package.__name__, package)
    thread = types.ModuleType(package.__name__ + ".agent_thread")
    thread.plain_tooltip = lambda words: words
    monkeypatch.setitem(sys.modules, thread.__name__, thread)
    monkeypatch.delitem(sys.modules, package.__name__ + ".agent_units_gauge", raising=False)
    module = importlib.import_module(package.__name__ + ".agent_units_gauge")
    monkeypatch.setattr(module, "QLocale", _Locale)
    yield module
    sys.modules.pop(module.__name__, None)


def short(code="quota_exhausted", left=42_000, needed=188_000, **fields):
    return messages.ProviderError(messages.ERROR_QUOTA, code, status=402, code=code, left_micro_usd=left,
                                  needed_micro_usd=needed, **fields)


def test_the_words_give_both_numbers_and_offer_to_send_the_lighter_request_again():
    answer = texts.error_words(short(), model="claude-sonnet-5-6", lighter=True)
    assert answer.title == ("This request needs more units than are left in this period (needed: 18.8, left: 4.2).")
    assert answer.advice == ("The conversation is now lighter: try again. A new conversation or Claude Haiku ask for even "
                             "less.")
    assert (answer.action, answer.settings_too, answer.tab) == (texts.RETRY, True, texts.MODEL_TAB)


def test_nothing_to_lighten_is_not_promised():
    answer = texts.error_words(short(), model="claude-sonnet-5-6", lighter=False)
    assert answer.advice == "A new conversation or Claude Haiku ask for less."
    assert answer.action == texts.NEW


@pytest.mark.parametrize("lighter, advice", [
    (True, "The conversation is now lighter: try again. A new conversation asks for even less."),
    (False, "A new conversation asks for less.")])
def test_one_who_uses_haiku_is_not_sent_to_it(lighter, advice):
    assert texts.error_words(short(), model="claude-haiku-5-5", lighter=lighter).advice == advice
    trial = texts.error_words(short("trial_exhausted"), lighter=lighter)
    assert trial.advice == advice  # the trial has no other model
    assert trial.title == "This request needs more units than your trial has left (needed: 18.8, left: 4.2)."


def test_what_is_no_conversation_says_the_numbers_alone():
    answer = texts.error_words(short())
    assert "needed: 18.8, left: 4.2" in answer.title and answer.advice == ""


@pytest.mark.parametrize("left, needed, said", [
    (9_401, 9_402, "needed: 0.95, left: 0.94"),  # never the same number twice: the need is rounded up
    (1, 9_402, "needed: 0.95, left: < 0.01"),
    (999_999, 1_000_001, "needed: 101, left: 99.9"),
    (2_900, 10_000, "needed: 1, left: 0.29")])
def test_the_numbers_are_written_as_the_gauge_writes_them(left, needed, said):
    assert said in texts.error_words(short(left=left, needed=needed)).title


@pytest.mark.parametrize("left, needed", [(None, None), (0, 100), (None, 100), (100, None), (200, 100), (100, 100)])
def test_without_two_numbers_that_make_sense_the_words_are_those_of_before(left, needed):
    answer = texts.error_words(short(left=left, needed=needed), lighter=True)
    assert answer.title == "The units of this period of your subscription are used up."
    assert (answer.action, answer.tab) == (texts.SETTINGS, texts.ACCOUNT_TAB)


@pytest.mark.parametrize("body, numbers", [
    ({"left_micro_usd": 42_000, "needed_micro_usd": 188_000}, (42_000, 188_000)),
    ({}, (None, None)),
    ({"left_micro_usd": "42000", "needed_micro_usd": 1.5}, (None, None)),
    ({"left_micro_usd": True, "needed_micro_usd": -1}, (None, None)),
    ({"left_micro_usd": 10 ** 30, "needed_micro_usd": None}, (None, None))])
def test_the_numbers_of_a_refusal_are_read_as_bounded_integers(body, numbers):
    import json
    raw = json.dumps({"error": dict(body, code="quota_exhausted")}).encode()
    error = base.base.error_from_response(402, raw)
    assert (error.left_micro_usd, error.needed_micro_usd) == numbers
    assert error.code == "quota_exhausted" and error.kind == messages.ERROR_QUOTA
    assert error.short_of_units is (numbers[0] is not None)
