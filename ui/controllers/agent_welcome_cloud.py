"""« Try it on this project » of the welcome of AGENT without a model: the agent with a FilterMate Cloud account.

Decided by Simon (18/12/2026): an account of FilterMate Cloud is needed for the agent, and its trial is a credit of units
given when the account is created, not a period. The click signs in when nobody is (the sign-in of « Connect
FilterMate » of the settings: the browser, the session kept in the QGIS authentication database) and makes FilterMate
Cloud where the requests go; once the account can be used, the agent reads the project and proposes its duos, the card
of « + » (``agent_panels.propose`` through the request « … dashboards … », core/agent/preoffer.py).

The account is read through the widget of the Cloud account page (adapters/agent/cloud_account.py), never shown here:
its sign-in, its storage of the session and its words are the ones of the settings. Nothing is sent to the model before
the account can be used, and never without the click; the consent to send the project to FilterMate Cloud is asked by
the settings before the first request, as for any provider (``AgentChatController._build_engine``).
"""
from __future__ import annotations

import logging

from qgis.PyQt.QtCore import QCoreApplication, QTimer

from ...core.agent.cloud_session import account_usable, remaining_units, trial_units

logger = logging.getLogger("FilterMate.agent")


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


def _account_page(chat):
    """The widget of the Cloud account page, for the welcome alone: hidden, without a parent (the panel lists its own
    buttons), closed with the controller."""
    from ...adapters.agent.cloud_account import CloudAccountWidget
    account = CloudAccountWidget(chat.cloud_origin, None, chat._cloud_before_change)
    account.hide()
    return account


class WelcomeCloud:
    """« Try it on this project »: sign in, read the account, then the duos proposed; or why not, and the way out."""

    def __init__(self, chat, account_factory=None) -> None:
        self._chat = chat
        self._factory = account_factory or (lambda: _account_page(chat))
        self._account = None
        self._signing_in = False  # a sign-in started by the welcome: its end goes on to the duos
        self._reading = False  # the account is being read: a second click meanwhile is the same one
        self._trial = 0  # what the service last said of its trial (cloud_session.trial_units); 0: nothing promised
        self._closed = False

    def account(self):
        """The account of the welcome, made at the first click (no Cloud object before anyone asks for one)."""
        if self._account is None:
            account = self._factory()
            account.account_changed.connect(self._chat._refresh_ready)  # as the settings do: a session came or went
            # Connected after the widget's own: it has stored the session and read the account when these run.
            account.login.completed.connect(self._signed_in)
            account.login.failed.connect(self._sign_in_ended)
            account.login.cancelled.connect(self._sign_in_ended)
            self._account = account
        return self._account

    def try_it(self) -> bool:
        """The click. Not signed in, or the session over: the sign-in in the browser (its end goes on). Signed in: the
        account read again, then the duos proposed when it can be used. True when a sign-in or a request started."""
        if self._closed or self._reading:
            return False
        account = self.account()
        if not account.signed_in or account.expired:
            self._signing_in = True
            account.sign_in()  # « Finish signing in in your browser, then return to QGIS. », or why it did not start
            self._show(account.note.text())
            return bool(account.login.active)
        self._reading = True
        try:
            # The profile (GET /v1/me), asked by this click; the events go on while it is read
            read = account.refresh()
        finally:
            self._reading = False
        if not read:  # never on what an earlier reading said: the words of the failure, the button stays
            self._show(account.note.text())
            return False
        return self._go_on()

    def _signed_in(self, _secret) -> None:
        """The session is stored and the account read (the widget did both before this runs): go on once the network
        reply that brought it is done, never inside it (the settings may open a dialog before the request)."""
        if self._signing_in:
            QTimer.singleShot(0, self._after_sign_in)

    def _after_sign_in(self) -> None:
        self._signing_in = False
        if self._closed:
            return
        account = self._account
        if account.signed_in:
            self._chat.use_cloud(self._chat.cloud_origin())  # the agent goes to FilterMate Cloud from now on
        self._go_on()

    def _sign_in_ended(self, *_args) -> None:
        """A sign-in that failed or was cancelled: the welcome says what the account page says, the button stays."""
        self._signing_in = False
        if not self._closed and self._account is not None:
            self._learn_trial()
            self._show(self._account.note.text())

    def _learn_trial(self) -> None:
        """What the service last said of its trial: the profile once read (this account's trial), else the public
        document a sign-in read (an account created gets it)."""
        status = self._account.status
        if status:
            self._trial = trial_units(status)
        else:
            self._trial = max(self._trial, trial_units({"trial_units": getattr(self._account.login, "trial_units", 0)}))

    def _go_on(self) -> bool:
        """After the account was read: the duos proposed when it can be used, else its words and the way out."""
        account, chat = self._account, self._chat
        self._learn_trial()
        status = account.status
        if not account_usable(status):
            words = account.note.text()
            units = remaining_units(status)
            if status.get("subscription_status") == "active" and status.get("plan") and units is not None and units <= 0:
                words = f"{words}\n{_tr('The quota is currently exhausted.')}"
            way_out = ("plans" if status.get("checkout_available") is True
                       else "account" if status.get("portal_available") is True else "")
            self._show(words, way_out)
            return False
        chat.use_cloud(chat.cloud_origin())
        if chat.chat_busy() or chat._mcp.busy:
            self._show(QCoreApplication.translate("AgentChat", "Wait for the end of the request, then try again."))
            return False
        self._show("")
        # The words of a user who asks for a dashboard: the agent reads the project, then shows the card of « + ».
        return bool(chat._on_send(_tr("Read this project and propose the dashboards that fit it")))

    def _show(self, words: str, way_out: str = "") -> None:
        panel = self._chat.panel
        panel.set_cloud_offer(self._trial > 0)
        panel.set_cloud_words(words, way_out)

    def close(self) -> None:
        """The controller shuts down: a sign-in under way stops, and nothing it brings later goes on."""
        self._closed = True
        account, self._account = self._account, None
        if account is not None:
            account.close_account_page()  # the local callback closes, a late answer is ignored
            account.deleteLater()
