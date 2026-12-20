"""« Try it on this project » of the welcome of AGENT without a model: the agent with a FilterMate Cloud account.

Decided by Simon (18/12/2026): an account of FilterMate Cloud is needed for the agent, and its trial is a credit of
units given when the account is created, not a period. The click signs in when nobody is (the sign-in of « Connect
FilterMate » of the settings: the browser, the session kept in the QGIS authentication database), then reads the
account; once it can be used, FilterMate Cloud becomes where the requests go and the agent reads the project and
proposes its duos, the card of « + » (``AgentChatController.send_on_cloud``).

The account is read through the widget of the Cloud account page (adapters/agent/cloud_account.py), never shown here:
its sign-in, its storage of the session and its words are the ones of the settings. Nothing is sent before the account
can be used, never without a click, and once per click at most; the consent to send the project to FilterMate Cloud
is asked by the settings before the request, as for any provider (``AgentChatController._build_engine``).

A sign-in or a reading ends later than the click, in another moment: it goes on only in the moment of its click
(``AgentChatController.welcome_moment``: no other provider set up, the dock shown, the same FilterMate Cloud, no
request sent another way, the settings closed), asked again once the settings and the session are through
(``send_on_cloud``), and never after ``stop`` (the dock closed, another project, another provider set up) or
``close``. A click while the account is signed in to or read is the same click; after ``SIGN_IN_PATIENCE`` seconds in
the browser, a click starts the sign-in again.
"""
from __future__ import annotations

import logging
import time

from qgis.PyQt.QtCore import QCoreApplication, QTimer

from ...core.agent.cloud_session import SUBSCRIBED, account_usable, remaining_units, trial_units, trial_usable

logger = logging.getLogger("FilterMate.agent")
# Seconds a sign-in in the browser is waited for before a click starts it again (the sign-in itself gives up later):
# a browser closed, or its page lost, never leaves the button waiting.
SIGN_IN_PATIENCE = 30


def _tr(text):
    return QCoreApplication.translate("AgentPanel", text)


def _account_page(chat):
    """The widget of the Cloud account page, for the welcome alone: hidden, without a parent (the panel lists its own
    buttons), let go with the controller."""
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
        self._turn = 0  # each click, and each stop, starts another: what an earlier one brings later goes nowhere
        self._pending = None  # (turn, moment) of the sign-in a click started, until it ends
        self._asked_at = 0.0  # time.monotonic() when that sign-in started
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
        """The click. Not signed in: the sign-in in the browser, its end goes on. Signed in: the account read again,
        then the duos proposed when it can be used (or the sign-in again when the session is over). True when a
        sign-in or a request started."""
        if self._closed:
            return False
        account = self.account()
        if account.login.active:  # the browser waits for the sign-in this button started: never a second one
            if self._pending is None or time.monotonic() - self._asked_at < SIGN_IN_PATIENCE:
                self._show(_tr("Finish signing in in your browser, then return to QGIS."))
                return False
            self._pending = None  # left in the browser: this click signs in again
            account.cancel()
        elif self._reading or account.busy:  # the account is being read, after its sign-in or for this button
            self._show(account.note.text())
            return False
        if not self._chat.has_vector_layer():  # the duos are made from them: nobody is asked to sign in for nothing
            self._show(QCoreApplication.translate("AgentWidgets",
                                                  "Add a vector layer to the project to create a widget."))
            return False
        self._turn += 1
        turn, moment = self._turn, self._chat.welcome_moment()
        account.forget_reading()  # the settings may have signed in or out since the last click
        if not account.signed_in:
            return self._sign_in(turn, moment)
        self._reading = True
        try:
            read = account.refresh()  # GET /v1/me, asked by this click; the events go on while it is read
        finally:
            self._reading = False
        if self._closed or turn != self._turn:  # let go of, or stopped, while it was read
            return False
        if self._chat.welcome_moment() != moment:  # another provider, another request, the dock closed meanwhile
            self._show(account.note.text())
            return False
        if not read:
            if account.expired:  # the session is over: signing in again is what the click needs
                return self._sign_in(turn, moment)
            self._show(account.note.text())  # never on what an earlier reading said: the button stays
            return False
        return self._go_on(turn, moment)

    def stop(self) -> None:
        """The dock closes, another project, another provider set up: a sign-in this button started stops, and
        nothing a sign-in or a reading brings later goes on. What the account said goes with it."""
        self._turn += 1
        pending, self._pending = self._pending, None
        if pending is not None and self._account is not None:
            self._account.cancel()  # the local callback closes: a late answer of the browser is ignored
        if not self._closed:
            try:
                self._chat.panel.set_cloud_words("")
            except RuntimeError:  # the panel is gone with its dock
                pass

    def _sign_in(self, turn, moment) -> bool:
        account = self._account
        self._pending, self._asked_at = (turn, moment), time.monotonic()
        account.sign_in()  # « Finish signing in in your browser, then return to QGIS. », or why it did not start
        if not account.login.active:  # it did not start: its failure has been said (_sign_in_ended)
            self._pending = None
        self._show(account.note.text())
        return bool(account.login.active)

    def _signed_in(self, _secret) -> None:
        """The session is stored and the account read (the widget did both before this runs): go on once the network
        reply that brought it is done, never inside it (the settings may open a dialog before the request)."""
        if self._pending is not None:
            QTimer.singleShot(0, self._after_sign_in)

    def _after_sign_in(self) -> None:
        pending, self._pending = self._pending, None
        if pending is None or self._closed:
            return
        turn, moment = pending
        if turn != self._turn:  # stopped, or another click since
            return
        account = self._account
        if self._chat.welcome_moment() != moment:  # signed in, but in another moment: nothing is sent
            self._show(account.note.text())
            return
        if not account.signed_in or not account.read:  # the session not stored, or the account not read: why
            self._learn_trial()
            self._show(account.note.text())
            return
        self._go_on(turn, moment)

    def _sign_in_ended(self, *_args) -> None:
        """A sign-in that failed or was cancelled: the welcome says what the account page says, the button stays."""
        if self._pending is None or self._closed:
            return
        self._pending = None
        self._learn_trial()
        self._show(self._account.note.text())

    def _learn_trial(self) -> None:
        """What the service last said of its trial: the profile once read (this account's trial), else the public
        document the last sign-in read (an account created gets it; 0 once it no longer says so). Promised only when
        it makes the account usable (``trial_usable``: not with a payment to check or being confirmed)."""
        status = self._account.status
        status = status if status else {"trial_units": getattr(self._account.login, "trial_units", 0)}
        self._trial = trial_units(status) if trial_usable(status) else 0

    def _go_on(self, turn, moment) -> bool:
        """After the account was read: the duos proposed when it can be used, else its words and the way out. The
        click is asked again once the settings and the session are through (``send_on_cloud``)."""
        account, chat = self._account, self._chat
        self._learn_trial()
        status = account.status
        if not account_usable(status):
            words = account.note.text()
            units = remaining_units(status)
            if (status.get("subscription_status") in SUBSCRIBED and status.get("plan") and units is not None
                    and units <= 0):
                words = f"{words}\n{_tr('The quota is currently exhausted.')}"
            way_out = ("plans" if status.get("checkout_available") is True
                       else "account" if status.get("portal_available") is True else "")
            self._show(words, way_out)
            return False
        # The words of a user who asks for a dashboard, in the language of QGIS: the agent reads the project, then
        # shows the card of « + » (asked for whatever the language: send_on_cloud).
        sent, words = chat.send_on_cloud(
            chat.cloud_origin(), _tr("Read this project and propose the dashboards that fit it"),
            holds=lambda: not self._closed and turn == self._turn and chat.welcome_moment() == moment)
        if not self._closed:
            self._show(words, offer=not sent)  # sent: the trial is being used, never promised again from this reading
        return sent

    def _show(self, words: str, way_out: str = "", offer: bool = True) -> None:
        """Under the button; the panel keeps none of it while a model is set up (``set_cloud_words``)."""
        panel = self._chat.panel
        panel.set_cloud_offer(offer and self._trial > 0)
        panel.set_cloud_words(words, way_out)

    def close(self) -> None:
        """The controller shuts down: a sign-in under way stops, and nothing it brings later goes on. The page is let
        go of, never deleted here: a reading under way (a nested event loop) still holds it, and it goes after."""
        self._closed = True
        self._pending = None
        account, self._account = self._account, None
        if account is not None:
            account.close_account_page()  # the local callback closes, a late answer is ignored
