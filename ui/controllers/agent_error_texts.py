# -*- coding: utf-8 -*-
"""What the panel tells the user when the provider of the agent fails, and which button it offers (2026-11-29).

Until then a refused connection read as the raw text of Qt, a model missing from Ollama offered to send the request
again, a timeout said "could not be reached". Each failure now says what happened, what to do, and offers the one
button that helps: the settings, the download of the model, or sending the request again when that can work.

No QGIS here but the translation function: ``error_words`` takes what it needs to know of the provider.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent.providers.base import without_credentials
from ...core.agent.messages import (
    ERROR_AUTH, ERROR_NETWORK, ERROR_QUOTA, ERROR_RATE_LIMIT, ERROR_SERVER, ERROR_STREAM, REASON_CUT, REASON_EMPTY,
    REASON_HOST, REASON_MODEL, REASON_NOT_FOUND, REASON_REDIRECT, REASON_REFUSED, REASON_TIMEOUT, REASON_TLS,
    REASON_IDENTITY, REASON_SESSION, REASON_TOOL_SUPPORT, REASON_UNREADABLE, ProviderError,
)

# What the button of the error does.
RETRY = "retry"  # send the request again
SETTINGS = "settings"  # open the settings: what is wrong is there, sending again would fail the same way
DOWNLOAD = "download"  # open the Provider tab, which downloads a model into Ollama

# What FilterMate Cloud answers when it and this copy differ: a text it does not hold, instructions not its own, a
# route closed to this version (filtermate_cloud/agent_texts.py and app.py of the service).
CLOUD_MISMATCH = frozenset(("agent_text_unknown", "agent_instructions_required", "plugin_update_required"))

# The wait of the plugin when the transport does not say (core/agent: adapters/agent/qt_transport.IDLE_TIMEOUT_MS).
DEFAULT_WAIT_SECONDS = 180


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


@dataclass(frozen=True)
class ErrorWords:
    """``title``: what happened. ``advice``: what to do ("" when the panel's usual sentence for the button says it).
    ``action``: the button. ``settings_too``: a second button, the settings, beside "Send it again"."""

    title: str
    advice: str
    action: str
    settings_too: bool = False


def _host(address: str) -> str:
    """The host (and port) of an address: what an error names of the provider. Never a ``user:password@`` typed in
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


def error_words(error: ProviderError, ollama: bool = False, model: str = "", address: str = "", cloud: bool = False) -> ErrorWords:
    """The words and the button for a failure of the provider.

    ``ollama``: the provider is an Ollama (here or on another computer); ``model``: the model chosen; ``address``:
    where the provider is, as the settings hold it.
    """
    kind, reason = error.kind, error.reason
    model = (model or "").strip()
    if cloud and reason == REASON_SESSION and error.message:  # the account says it: expired, changed, signed out
        return ErrorWords(error.message, '', SETTINGS)
    if cloud and reason == REASON_IDENTITY and error.message:  # may pass: the identity service did not answer
        return ErrorWords(error.message, '', RETRY)
    code = (error.code or error.message or "").strip()
    if cloud and (code in CLOUD_MISMATCH or reason == REASON_NOT_FOUND):
        # The service composes the requests with its texts (core/agent/served.py): it and this copy differ.
        return ErrorWords(_tr("FilterMate Cloud and this version of FilterMate do not match."),
                          _tr("Update FilterMate in the plugin manager of QGIS, then send the request again."),
                          SETTINGS)
    refused = _refusal_words(code) if cloud else None
    if refused is not None:
        return refused
    if cloud and kind == ERROR_AUTH:
        return ErrorWords(_tr('Check your FilterMate session, subscription and selected model in the agent settings.'), '', SETTINGS)
    if kind == ERROR_AUTH:
        return ErrorWords(_tr("The provider refused the API key: check it in the agent settings."), "", SETTINGS)
    if kind == ERROR_QUOTA:
        return ErrorWords(_tr("The credit or quota of this account is used up."), "", SETTINGS)
    if kind == ERROR_RATE_LIMIT:
        return ErrorWords(_tr("Too many requests for now: try again in a moment."), "", RETRY)
    if reason == REASON_TOOL_SUPPORT:
        return ErrorWords(_tr("The provider rejected the Agent tool request."),
                          _tr("Check that the configured server and model support tool calls."), SETTINGS)
    if reason == REASON_MODEL:
        if ollama:
            return ErrorWords(_tr("The model {} is not installed in Ollama.").format(model or "?"),
                              _tr("The Provider tab downloads it into Ollama, or lets you pick a model you already "
                                  "have."), DOWNLOAD)
        return ErrorWords(_tr("The provider does not know the model {}.").format(model or "?"),
                          _tr("Choose another model in the settings."), SETTINGS)
    if reason == REASON_NOT_FOUND:
        return ErrorWords(_tr("The provider answered \"not found\" at this address."),
                          _tr("Check the address of the provider in the settings."), SETTINGS)
    if reason == REASON_REDIRECT:
        return ErrorWords(_tr("The provider answered with a redirection, which is not followed."),
                          _tr("Give the final address of the provider in the settings."), SETTINGS)
    if kind == ERROR_NETWORK:
        return _network_words(error, ollama, address)
    if kind == ERROR_SERVER:
        if ollama:
            said = " ".join((error.message or "").split())[:300]
            advice = (_tr("Ollama says: \"{}\". Send the request again, or choose a smaller model in the "
                          "settings.").format(said) if said
                      else _tr("Send the request again, or choose a smaller model in the settings."))
            return ErrorWords(_tr("Ollama could not answer (error {}).").format(error.status or "5xx"), advice, RETRY,
                              True)
        return ErrorWords(_tr("The provider has a problem on its side (error {}).").format(error.status or "5xx"),
                          _tr("Nothing is wrong on your side. Wait a moment, then send the request again."), RETRY)
    if kind == ERROR_STREAM:
        if reason == REASON_CUT:
            return ErrorWords(_tr("The answer was cut before its end."),
                              _tr("The connection stopped in the middle of the answer. Send the request again."),
                              RETRY)
        if reason == REASON_EMPTY:
            return ErrorWords(_tr("The model sent an empty answer."),
                              _tr("Send the request again, or choose another model in the settings."), RETRY, True)
        if reason == REASON_UNREADABLE:
            return ErrorWords(_tr("The answer of the provider could not be read."),
                              _tr("Send the request again; if it keeps happening, choose another model or provider "
                                  "in the settings."), RETRY, True)
    return ErrorWords(_tr("The provider reported a problem: {}").format(error.message), "", RETRY)


def _refusal_words(code: str):
    """What FilterMate Cloud refuses a request for, in words (the table « Refus de l'agent » of its README): the
    account, the plan or the month, which sending the request again does not change. None for another code."""
    plan = _tr("Choose a plan in the Cloud account tab of the agent settings.")
    if code == "subscription_required":
        return ErrorWords(_tr("FilterMate Cloud needs a subscription or a trial for the agent."), plan, SETTINGS)
    if code == "trial_exhausted":
        return ErrorWords(_tr("The trial credit of this account is used up."), plan, SETTINGS)
    if code == "trial_paused":
        return ErrorWords(_tr("The trials of FilterMate Cloud are paused until next month; your credit is kept."),
                          plan, SETTINGS)
    if code == "quota_exhausted":
        return ErrorWords(_tr("The units of this period of your subscription are used up."),
                          _tr("They come back with the next period of your subscription."), SETTINGS)
    if code == "renewal_pending":  # renewed, and Stripe charges the card about an hour later: a part is open until then
        return ErrorWords(_tr("The payment of this period of your subscription is not confirmed yet."),
                          _tr("The rest of its units opens with the payment, usually within an hour. Send the request "
                              "again then."), RETRY, True)
    if code == "model_not_in_plan":
        return ErrorWords(_tr("The model chosen is not in your plan."), _tr("Choose another model in the settings."),
                          SETTINGS)
    if code == "service_budget_exhausted":
        return ErrorWords(_tr("FilterMate Cloud has reached its limit for this month."),
                          _tr("Nothing is wrong on your side. The service comes back next month."), RETRY)
    if code == "account_suspended":
        return ErrorWords(_tr("This FilterMate Cloud account is suspended."), "", SETTINGS)
    return None


def _network_words(error: ProviderError, ollama: bool, address: str) -> ErrorWords:
    reason = error.reason
    if reason == REASON_TIMEOUT:
        minutes = _minutes(error.waited if error.waited is not None else DEFAULT_WAIT_SECONDS)
        if ollama:
            return ErrorWords(_tr("The local model took too long to answer."),
                              _tr("Nothing came back for {} min. A model too large for this computer is slow, most of "
                                  "all while it loads: choose a smaller one in the settings, or send the request "
                                  "again.").format(minutes), RETRY, True)
        return ErrorWords(_tr("The provider took too long to answer."),
                          _tr("Nothing came back for {} min. Check your connection, then send the request "
                              "again.").format(minutes), RETRY)
    if reason == REASON_REFUSED:
        if ollama:
            return ErrorWords(_tr("Nothing answers at {}.").format(_host(address) or "?"),
                              _tr("Is Ollama running? Start it, then send the request again, or check the address "
                                  "in the settings."), RETRY, True)
        return ErrorWords(_tr("The connection to {} was refused.").format(_host(address) or "?"),
                          _tr("Check the address of the provider in the settings."), SETTINGS)
    if reason == REASON_HOST:
        return ErrorWords(_tr("The address of the provider is not known: {}.").format(_host(address) or "?"),
                          _tr("Check the address in the settings, and your connection."), SETTINGS)
    if reason == REASON_TLS:
        return ErrorWords(_tr("The secure connection to the provider could not be made."),
                          _tr("Check the address in the settings, and the date and time of this computer."), SETTINGS)
    # What Qt says stays, untranslated, for a failure no case above knows: it is what a search finds.
    advice = _tr("Check your connection, then send the request again.")
    said = " ".join((error.message or "").split())[:200]
    return ErrorWords(_tr("The provider could not be reached."), f"{said}\n{advice}" if said else advice, RETRY,
                      ollama)
