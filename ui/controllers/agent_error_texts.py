# -*- coding: utf-8 -*-
"""What the panel tells the user when a request to FilterMate Cloud fails, and which button it offers (2026-11-29).

Until then a refused connection read as the raw text of Qt, a timeout said "could not be reached". Each failure now
says what happened, what to do, and offers the one button that helps: the settings, or sending the request again when
that can work.

No QGIS here but the translation function: ``error_words`` takes what it needs to know of the settings.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent.providers.base import without_credentials
from ...core.agent.messages import (
    ERROR_AUTH, ERROR_NETWORK, ERROR_QUOTA, ERROR_RATE_LIMIT, ERROR_SERVER, ERROR_STREAM, REASON_CUT, REASON_HOST,
    REASON_IDENTITY, REASON_MODEL, REASON_NOT_FOUND, REASON_REDIRECT, REASON_REFUSED, REASON_SESSION, REASON_TIMEOUT,
    REASON_TLS, REASON_UNREADABLE, ProviderError,
)

# What the button of the error does.
RETRY = "retry"  # send the request again
SETTINGS = "settings"  # open the settings: what is wrong is there, sending again would fail the same way

# The tab of the settings where it is put right.
MODEL_TAB = "provider"  # the model, the address of the service, the consent
ACCOUNT_TAB = "cloud"  # the session, the plan, the units
CONNECT_TAB = "connect"  # the one of the two where what the agent lacks is given: the session first, then the consent

# What FilterMate Cloud answers when it and this copy differ: a text it does not hold, instructions not its own, a
# route closed to this version.
CLOUD_MISMATCH = frozenset(("agent_text_unknown", "agent_instructions_required", "plugin_update_required"))

# The wait of the plugin when the transport does not say (core/agent: adapters/agent/qt_transport.IDLE_TIMEOUT_MS).
DEFAULT_WAIT_SECONDS = 180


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


def error_words(error: ProviderError, model: str = "", address: str = "") -> ErrorWords:
    """The words and the button for a failure of FilterMate Cloud.

    ``model``: the model chosen; ``address``: where the service is, as the settings hold it.
    """
    kind, reason = error.kind, error.reason
    model = (model or "").strip()
    if reason == REASON_SESSION and error.message:  # the account says it: expired, changed, signed out
        return ErrorWords(error.message, '', SETTINGS, tab=ACCOUNT_TAB)
    if reason == REASON_IDENTITY and error.message:  # may pass: the identity service did not answer
        return ErrorWords(error.message, '', RETRY, tab=ACCOUNT_TAB)
    code = (error.code or error.message or "").strip()
    if code in CLOUD_MISMATCH or reason == REASON_NOT_FOUND:
        # The service composes the requests with its texts (core/agent/served.py): it and this copy differ.
        return ErrorWords(_tr("FilterMate Cloud and this version of FilterMate do not match."),
                          _tr("Update FilterMate in the plugin manager of QGIS, then send the request again."),
                          SETTINGS)
    refused = _refusal_words(code)
    if refused is not None:
        return refused
    # The service refuses a name it does not hold with a 403, which is not about the session
    if reason == REASON_MODEL or code == "unsupported_model":
        return ErrorWords(_tr("FilterMate Cloud does not know the model {}.").format(model or "?"),
                          _tr("Choose another model in the settings."), SETTINGS)
    if kind == ERROR_AUTH:
        return ErrorWords(_tr('Check your FilterMate session, subscription and selected model in the agent settings.'), '',
                          SETTINGS, tab=ACCOUNT_TAB)
    if kind == ERROR_QUOTA:
        return ErrorWords(_tr("The credit or quota of this account is used up."), "", SETTINGS, tab=ACCOUNT_TAB)
    if kind == ERROR_RATE_LIMIT:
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
            return ErrorWords(_tr("The answer was cut before its end."),
                              _tr("The connection stopped in the middle of the answer. Send the request again."),
                              RETRY)
        if reason == REASON_UNREADABLE:
            return ErrorWords(_tr("The answer of FilterMate Cloud could not be read."),
                              _tr("Send the request again, or choose another model in the settings."), RETRY, True)
    return ErrorWords(_tr("FilterMate Cloud reported a problem: {}").format(error.message), "", RETRY)


def _refusal_words(code: str):
    """What FilterMate Cloud refuses a request for, in words (the table « Refus de l'agent » of its README): the
    account, the plan or the month, which sending the request again does not change. None for another code."""
    plan = _tr("Choose a plan in the Cloud account tab of the agent settings.")
    if code == "subscription_required":
        return ErrorWords(_tr("FilterMate Cloud needs a subscription or a trial for the agent."), plan, SETTINGS,
                          tab=ACCOUNT_TAB)
    if code == "trial_exhausted":
        return ErrorWords(_tr("The trial credit of this account is used up."), plan, SETTINGS, tab=ACCOUNT_TAB)
    if code == "trial_paused":
        return ErrorWords(_tr("The trials of FilterMate Cloud are paused until next month; your credit is kept."),
                          plan, SETTINGS, tab=ACCOUNT_TAB)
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
                          _tr("Nothing is wrong on your side. The service comes back next month."), RETRY)
    if code == "account_suspended":
        return ErrorWords(_tr("This FilterMate Cloud account is suspended."), "", SETTINGS, tab=ACCOUNT_TAB)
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
    said = " ".join((error.message or "").split())[:200]
    return ErrorWords(_tr("FilterMate Cloud could not be reached."), f"{said}\n{advice}" if said else advice, RETRY)
