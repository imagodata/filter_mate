# -*- coding: utf-8 -*-
"""What an account of FilterMate Cloud opens in the plugin, besides the agent itself.

Decided by Simon on 18/12/2026: the recipes and the algorithms FilterMate adds to Processing go with the account.
Filtering, exploring, exporting and the panels made by hand stay free, without any account.

The rule is the one of the published plugin alone (``served.CLOUD_ONLY``): a copy of the repository, which works with
other providers too, asks for nothing. It asks whether FilterMate is signed in, never the service: nothing is sent,
nothing is counted, no password of QGIS is asked for, and what is open stays open without a network. A subscription is
not asked for either: an account is enough.

The plugin is under the GPL: this says what goes with the account, it does not protect it. What must stay out of reach
is on the server.
"""
from __future__ import annotations

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent import served


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


def account_missing() -> bool:
    """Whether what goes with the account is closed here: the published plugin, not signed in to FilterMate Cloud."""
    if not served.CLOUD_ONLY:
        return False
    from .speech_settings import cloud_signed_in
    return not cloud_signed_in()


def algorithms_refusal() -> str:
    """Why an algorithm of FilterMate does not run in Processing; "" when it does."""
    return _tr("The FilterMate algorithms need a FilterMate Cloud account. Connect it in the AGENT section of FilterMate, "
               "then run the algorithm again.") if account_missing() else ""


def recipes_refusal() -> str:
    """Why a recipe does not run, by a click or by itself (a live one); "" when it does."""
    return _tr("Recipes need a FilterMate Cloud account. Connect it, then run the recipe again.") if account_missing() else ""


def processing_refusal() -> str:
    """Why a Processing run prepared in AGENT is neither reviewed nor run; "" when it is."""
    return _tr("Running Processing from AGENT needs a FilterMate Cloud account. Connect it, then start "
               "again.") if account_missing() else ""
