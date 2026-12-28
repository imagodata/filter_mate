# -*- coding: utf-8 -*-
"""What the panel tells the user when a request to FilterMate Cloud fails, and which button it offers (2026-11-29).

Until then a refused connection read as the raw text of Qt, a timeout said "could not be reached". Each failure now
says what happened, what to do, and offers the one button that helps: the settings, or sending the request again when
that can work; none when neither does.

No QGIS here but the translation function: ``error_words`` takes what it needs to know of the settings.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent.cloud_session import PAYMENT_DUE
from ...core.agent.cloud_usage import MICRO_USD_PER_UNIT
from ...core.agent.providers.base import without_credentials
from ...core.agent.messages import (
    ERROR_AUTH, ERROR_BAD_REQUEST, ERROR_NETWORK, ERROR_QUOTA, ERROR_RATE_LIMIT, ERROR_SERVER, ERROR_STREAM,
    REASON_CUT, REASON_HOST, REASON_IDENTITY, REASON_MODEL, REASON_NOT_FOUND, REASON_REDIRECT, REASON_REFUSED,
    REASON_SESSION, REASON_TIMEOUT, REASON_TLS, REASON_UNREADABLE, ProviderError,
)

# What the button of the error does.
RETRY = "retry"  # send the request again
SETTINGS = "settings"  # open the settings: what is wrong is there, sending again would fail the same way
NEW = "new"  # start a new conversation: what is refused is in this one, and goes with each of its requests
NOTHING = ""  # no button: the service itself is out for a time, and a new try meets the same refusal

# The tab of the settings where it is put right.
MODEL_TAB = "provider"  # the model, the address of the service, the consent
ACCOUNT_TAB = "cloud"  # the session, the plan, the units
CONNECT_TAB = "connect"  # the one of the two where what the agent lacks is given: the session first, then the consent

# What FilterMate Cloud answers when it and this copy differ: a text it does not hold, instructions not its own.
CLOUD_MISMATCH = frozenset(("agent_text_unknown", "agent_instructions_required"))

# The wait of the plugin when the transport does not say (core/agent: adapters/agent/qt_transport.IDLE_TIMEOUT_MS).
DEFAULT_WAIT_SECONDS = 920


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


@dataclass(frozen=True)
class ErrorWords:
    """``title``: what happened. ``advice``: what to do ("" when the panel's usual sentence for the button says it).
    ``action``: the button. ``settings_too``: a second button, the settings, beside "Send it again". ``tab``: the tab
    either of them opens the settings on."""

    title: str
    advice: str
    action: str
    settings_too: bool = False
    tab: str = MODEL_TAB


def _host(address: str) -> str:
    """The host (and port) of an address: what an error names of the service. Never a ``user:password@`` typed in
    the address, nor the address whole when it cannot be read."""
    shown = without_credentials(address or "")
    try:
        parts = urlsplit(shown if "://" in shown else f"http://{shown}")
        host = parts.hostname or ""
        return f"{host}:{parts.port}" if host and parts.port else host
    except ValueError:
        return ""


def _minutes(seconds) -> int:
    try:
        return max(1, round(float(seconds) / 60))
    except (TypeError, ValueError):
        return max(1, round(DEFAULT_WAIT_SECONDS / 60))


def _code(error: ProviderError) -> str:
    return (error.code or error.message or "").strip()


def _named(error: ProviderError) -> str:
    """What the support asks of a refusal no words are for: its code, else its number. Never the body of the answer: a
    proxy answers with a page of its own."""
    return error.code or f"HTTP {error.status}"


def missing_words(values) -> str:
    """What the agent lacks to answer with the account connected, first things first: the consent to send it the project,
    then a model. "" when neither is missing. ``values``: the settings of the agent."""
    if not values.has_consent:
        return _tr("Agree to send your data to FilterMate Cloud to use the agent.")
    return "" if values.model else _tr("Choose a model in the agent settings to use the agent.")


def retry_words(error: ProviderError, seconds: int) -> str:
    """The line under the thread while the agent waits to ask again by itself."""
    if _code(error) == "rate_limit":
        return _tr("Many steps in one minute: the agent goes on in {} s…").format(seconds)
    if _code(error) == "account_busy":  # another answer runs, or holds the last units: they may come back with its end
        return _tr("Another request of this account is still running: trying again in {} s…").format(seconds)
    if error.kind == ERROR_NETWORK:
        return _tr("FilterMate Cloud could not be reached, trying again in {} s…").format(seconds)
    return _tr("FilterMate Cloud is busy, trying again in {} s…").format(seconds)


def error_words(error: ProviderError, model: str = "", address: str = "", sales_closed: Optional[bool] = None,
                subscription: str = "", offers_full: bool = False, first_payment: str = "",
                lighter: Optional[bool] = None) -> ErrorWords:
    """The words and the button for a failure of FilterMate Cloud.

    ``model``: the model chosen; ``address``: where the service is, as the settings hold it; ``sales_closed``: whether
    the service last said it has no plan to sell to this account, None when it never said; ``offers_full``: because none
    has a place left; ``subscription``: the state of the subscription of the account at its last reading, "" when it is
    not known; ``first_payment``: what it said of a first payment then (``settings.account_first_payment``);
    ``lighter``: whether the conversation refused lost some of its weight (``ChatOutcome.lightened``), None when what
    was refused is no conversation (a dictation, a look at the map).
    """
    kind, reason = error.kind, error.reason
    model = (model or "").strip()
    if reason == REASON_SESSION and error.message:  # the account says it: expired, changed, signed out
        return ErrorWords(error.message, '', SETTINGS, tab=ACCOUNT_TAB)
    if reason == REASON_IDENTITY and error.message:  # may pass: the identity service did not answer
        return ErrorWords(error.message, '', RETRY, tab=ACCOUNT_TAB)
    if error.status == 401:  # the service no longer knows the session, whatever the plugin believed of it
        return ErrorWords(QCoreApplication.translate("AgentPanel", "Your Cloud session expired. Sign in again."), "",
                          SETTINGS, tab=ACCOUNT_TAB)
    code = _code(error)
    if code == "plugin_update_required" or code in CLOUD_MISMATCH or reason == REASON_NOT_FOUND:
        # The service composes the requests with its texts (core/agent/served.py): it and this copy differ. Only a route
        # closed to this version says which of the two is behind: FilterMate may be up to date already, and the service
        # not ready for it yet. The settings hold the address, which a 404 may come from. The text not known may be one
        # this conversation read earlier (a skill), and carries in each request.
        advice = _tr("Update FilterMate in the plugin manager of QGIS, then send the request again.") \
            if code == "plugin_update_required" else \
            _tr("Install the update of FilterMate if the plugin manager of QGIS offers one. Otherwise the service may "
                "not be ready for this version yet: try again later.")
        if code == "agent_text_unknown":
            advice += " " + _tr("A new conversation may go through meanwhile.")
        return ErrorWords(_tr("FilterMate Cloud and this version of FilterMate do not match."), advice,
                          NEW if code == "agent_text_unknown" else NOTHING if code in CLOUD_MISMATCH else SETTINGS)
    if error.short_of_units:
        return _short_words(error, model, lighter)
    refused = _refusal_words(code, sales_closed, subscription, offers_full, first_payment)
    if refused is not None:
        return refused
    # The service refuses a name it does not hold with a 403, which is not about the session
    if reason == REASON_MODEL or code == "unsupported_model":
        return ErrorWords(_tr("FilterMate Cloud does not know the model {}.").format(model or "?"),
                          _tr("Choose another model in the settings."), SETTINGS)
    if error.status == 413:
        return ErrorWords(_tr("This request is too large for FilterMate Cloud."),
                          _tr("Make it shorter, or ask for less at once: fewer images of the map, fewer rows."), RETRY)
    if code == "inference_refused":
        # The provider of the model refused the request itself (the service answers 422, or 413 above): nothing the
        # plugin or the service wrote wrong, and no outage. The conversation has forgotten it (about_content).
        return ErrorWords(_tr("The model did not take this request."),
                          _tr("It may be too long for the model, or hold an image it cannot read. Ask for less at "
                              "once, or start a new conversation."), RETRY)
    if kind == ERROR_BAD_REQUEST and error.status:
        return ErrorWords(_tr("FilterMate Cloud could not read this request ({}).").format(_named(error)),
                          _tr("Send it again. If this comes back, start a new conversation, or update FilterMate in "
                              "the plugin manager of QGIS."), RETRY)
    if kind == ERROR_AUTH:
        return ErrorWords(_tr('Check your FilterMate session, subscription and selected model in the agent settings.'), '',
                          SETTINGS, tab=ACCOUNT_TAB)
    if kind == ERROR_QUOTA:
        return ErrorWords(_tr("The credit or quota of this account is used up."), "", SETTINGS, tab=ACCOUNT_TAB)
    if kind == ERROR_RATE_LIMIT:
        wait = error.retry_after
        if wait is not None and 90 < wait <= 86_400:  # the requests of a trial counted by the hour: not « a moment »
            return ErrorWords(_tr("Too many requests for now: try again in {} min.").format(math.ceil(wait / 60)), "",
                              RETRY)
        return ErrorWords(_tr("Too many requests for now: try again in a moment."), "", RETRY)
    if reason == REASON_REDIRECT:
        return ErrorWords(_tr("FilterMate Cloud answered with a redirection, which is not followed."),
                          _tr("Check the address in the settings, and your connection."), SETTINGS)
    if kind == ERROR_NETWORK:
        return _network_words(error, address)
    if kind == ERROR_SERVER:
        return ErrorWords(_tr("FilterMate Cloud has a problem on its side (error {}).").format(error.status or "5xx"),
                          _tr("Nothing is wrong on your side. Wait a moment, then send the request again."), RETRY)
    if kind == ERROR_STREAM:
        if reason == REASON_CUT:
            return ErrorWords(_tr("The answer was cut before its end. What was already received stays counted."),
                              _tr("The connection stopped in the middle of the answer. Send the request again."),
                              RETRY)
        if reason == REASON_UNREADABLE:
            return ErrorWords(_tr("The answer of FilterMate Cloud could not be read."),
                              _tr("Send the request again, or choose another model in the settings."), RETRY, True)
    return ErrorWords(_tr("FilterMate Cloud reported a problem: {}").format(
        _named(error) if error.status else error.message), "", RETRY)


def _short_words(error: ProviderError, model: str, lighter: Optional[bool]) -> ErrorWords:
    """Units are left, and this request needs more of them than that."""
    from ..widgets.agent_units_gauge import number_left, number_needed  # widgets, which these words do without else
    said = _tr("This request needs more units than your trial has left (needed: {0}, left: {1}).") \
        if error.code == "trial_exhausted" else \
        _tr("This request needs more units than are left in this period (needed: {0}, left: {1}).")
    title = said.format(number_needed(error.needed_micro_usd / MICRO_USD_PER_UNIT),
                        number_left(error.left_micro_usd / MICRO_USD_PER_UNIT))
    if lighter is None:
        return ErrorWords(title, "", SETTINGS, tab=ACCOUNT_TAB)
    # The trial has Claude Haiku only, and one who uses it already is not sent to it
    haiku = error.code == "trial_exhausted" or "haiku" in model.lower()
    if lighter:
        advice = _tr("The conversation is now lighter: try again. A new conversation asks for even less.") if haiku \
            else _tr("The conversation is now lighter: try again. A new conversation or Claude Haiku ask for even less.")
        return ErrorWords(title, advice, RETRY, True)
    advice = _tr("A new conversation asks for less.") if haiku else _tr("A new conversation or Claude Haiku ask for less.")
    return ErrorWords(title, advice, NEW)


def _refusal_words(code: str, sales_closed: Optional[bool] = None, subscription: str = "", offers_full: bool = False,
                   first_payment: str = ""):
    """What FilterMate Cloud refuses a request for, in words (the table « Refus de l'agent » of its README): the
    account, the plan or the month, which sending the request again does not change. None for another code."""
    if code == "subscription_required" and first_payment:  # the words of the account page, which names where to go
        page = QCoreApplication.translate
        if first_payment == "processing":  # nothing to do on the payment: no attention asked for it
            return ErrorWords(page("AgentPanel", "Payment is being confirmed. Refresh your account after Checkout."), "",
                              SETTINGS, tab=ACCOUNT_TAB)
        return ErrorWords(_tr("The payment of your FilterMate Cloud subscription needs your attention."),
                          page("AgentPanel", "The first payment of your subscription is not finished. Go on with it or "
                                             "give it up in your account on the FilterMate Cloud site."),
                          SETTINGS, tab=ACCOUNT_TAB)
    if code == "subscription_required" and subscription in PAYMENT_DUE:  # it has one: paying it is what to do
        return ErrorWords(_tr("The payment of your FilterMate Cloud subscription needs your attention."),
                          _tr("Check your payment in the billing portal, from the Cloud account tab of the agent "
                              "settings."), SETTINGS, tab=ACCOUNT_TAB)
    # A plan is advised only to an account read without a subscription, or never read, once the sales are known.
    if sales_closed is None or subscription not in ("", "none", "canceled", "incomplete_expired"):
        plan = _tr("The Cloud account tab of the agent settings shows your account and what it offers.")
    elif sales_closed and offers_full:
        plan = _tr("The offers are full for now. The Cloud account tab of the agent settings will offer them again once "
                   "there is a place left.")
    elif sales_closed:
        plan = _tr("New subscriptions are closed for now. The Cloud account tab of the agent settings will show the "
                   "plans once they open.")
    else:
        plan = _tr("Choose a plan in the Cloud account tab of the agent settings.")
    if code == "subscription_required":
        return ErrorWords(_tr("FilterMate Cloud needs a subscription or a trial for the agent."), plan, SETTINGS,
                          tab=ACCOUNT_TAB)
    if code == "trial_exhausted":
        return ErrorWords(_tr("The trial credit of this account is used up."), plan, SETTINGS, tab=ACCOUNT_TAB)
    if code == "trial_paused":
        paused = _tr("The trials of FilterMate Cloud are paused until next month; your credit is kept.")
        return ErrorWords(paused, "", NOTHING) if sales_closed else ErrorWords(paused, plan, SETTINGS, tab=ACCOUNT_TAB)
    if code == "quota_exhausted":
        return ErrorWords(_tr("The units of this period of your subscription are used up."),
                          _tr("They come back with the next period of your subscription."), SETTINGS, tab=ACCOUNT_TAB)
    if code == "renewal_pending":  # renewed, and Stripe charges the card about an hour later: a part is open until then
        return ErrorWords(_tr("The payment of this period of your subscription is not confirmed yet."),
                          _tr("The rest of its units opens with the payment, usually within an hour. Send the request "
                              "again then."), RETRY, True, ACCOUNT_TAB)
    if code == "model_not_in_plan":
        return ErrorWords(_tr("The model chosen is not in your plan."), _tr("Choose another model in the settings."),
                          SETTINGS)
    if code == "service_budget_exhausted":
        return ErrorWords(_tr("FilterMate Cloud has reached its limit for this month."),
                          _tr("Nothing is wrong on your side. The service comes back next month."), NOTHING)
    if code == "inference_not_configured":
        return ErrorWords(_tr("The agent of FilterMate Cloud is out of service for now."),
                          _tr("Nothing is wrong on your side. Try again later."), NOTHING)
    if code == "request_already_submitted":  # the first send had arrived: only its answer was lost
        return ErrorWords(_tr("The answer was lost on the way. FilterMate Cloud had received your request, and counted "
                              "it."), _tr("Sent again, it is a new request, counted as well."), RETRY)
    if code == "account_busy":
        return ErrorWords(_tr("Another request of this account is still running."),
                          _tr("Wait for its end, then send the request again."), RETRY)
    if code == "account_suspended":  # the service answers the same of an account being closed
        return ErrorWords(_tr("This FilterMate Cloud account is suspended or being closed."),
                          _tr("If you did not ask to close it, contact support."), SETTINGS, tab=ACCOUNT_TAB)
    if code == "request_no_longer_authorized":  # taken, then given up: the subscription changed, or it was lost
        return ErrorWords(_tr("FilterMate Cloud gave this request up before the model answered."),
                          _tr("Your subscription may have changed meanwhile. Check it in the Cloud account tab of the "
                              "agent settings, then send the request again."), SETTINGS, tab=ACCOUNT_TAB)
    return None


def _network_words(error: ProviderError, address: str) -> ErrorWords:
    reason = error.reason
    if reason == REASON_TIMEOUT:
        minutes = _minutes(error.waited if error.waited is not None else DEFAULT_WAIT_SECONDS)
        return ErrorWords(_tr("FilterMate Cloud took too long to answer."),
                          _tr("Nothing came back for {} min. Check your connection, then send the request "
                              "again.").format(minutes), RETRY)
    if reason == REASON_REFUSED:
        return ErrorWords(_tr("The connection to {} was refused.").format(_host(address) or "?"),
                          _tr("Check the address in the settings, and your connection."), SETTINGS)
    if reason == REASON_HOST:
        return ErrorWords(_tr("The address of FilterMate Cloud is not known: {}.").format(_host(address) or "?"),
                          _tr("Check the address in the settings, and your connection."), SETTINGS)
    if reason == REASON_TLS:
        return ErrorWords(_tr("The secure connection to FilterMate Cloud could not be made."),
                          _tr("Check the address in the settings, and the date and time of this computer."), SETTINGS)
    # What Qt says stays, untranslated, for a failure no case above knows: it is what a search finds.
    advice = _tr("Check your connection, then send the request again.")
    said = _named(error) if error.status else " ".join((error.message or "").split())[:200]
    return ErrorWords(_tr("FilterMate Cloud could not be reached."), f"{said}\n{advice}" if said else advice, RETRY)
