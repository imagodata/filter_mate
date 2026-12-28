# -*- coding: utf-8 -*-
"""The welcome of AGENT without a model, as the mockup draws it (2026-12-20), on real Qt widgets (PyQt6 or PyQt5,
offscreen): « Try it on this project » with a FilterMate Cloud account, a trial said only when the service offers
one, the other links, and « Without the agent ». What the click does (ui/controllers/agent_welcome_cloud.py)
runs on the real panel with a stand-in for the Cloud account page and for the controller: no browser, no network.

Loaded under a private package with ``qgis.PyQt`` pointing at the real Qt for the import only (the root conftest mocks
Qt for the other tests), and ``qgis.core`` mocked.
"""
import importlib
import json
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

try:
    from PyQt6 import QtCore, QtGui, QtTest, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    from PyQt5 import QtCore, QtGui, QtTest

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_welcome_cloud_test"
ORIGIN = "https://filtermate.cloud"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock(), "qgis.PyQt.QtXml": MagicMock()}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.controllers", _ROOT / "ui" / "controllers"), (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.agent_panel"),
                importlib.import_module(f"{_PKG}.ui.controllers.agent_welcome_cloud"),
                importlib.import_module(f"{_PKG}.adapters.agent.cloud_account"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, panel_module, welcome_module, account_module = _load()
_tr = panel_module._tr
REQUEST = welcome_module._tr("Read this project and propose the dashboards that fit it")


@pytest.fixture(autouse=True)
def real_qt_icons(monkeypatch):
    """The icon renderer imports Qt lazily; use real Qt for each test, including QtSvg."""
    qt_svg = importlib.import_module(QtWidgets.__package__ + ".QtSvg")
    for name, module in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets), ("QtSvg", qt_svg)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, module)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """The settings the panel keeps never touch those of the machine."""
    store = {}
    monkeypatch.setattr(panel_module, "QSettings", lambda: types.SimpleNamespace(
        value=lambda key, default="", **_kw: store.get(key, default), setValue=store.__setitem__))
    return store


@pytest.fixture(autouse=True)
def panels_deleted():
    yield
    for widget in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(widget, panel_module.AgentPanel):
            widget.close()
            widget.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _panel(ready=False, by_hand=True, width=380):
    panel = panel_module.AgentPanel()
    panel.set_ready(ready, "Test")
    panel.set_by_hand(by_hand)
    panel.resize(width, 900)
    panel.show()
    QtTest.QTest.qWait(20)
    return panel


def _settle():
    QtTest.QTest.qWait(20)  # the end of a sign-in goes on once the reply that brought it is done


# --- stand-ins: the Cloud account page and the controller ------------------------------------------------------------

class FakeLogin(QtCore.QObject):
    completed = QtCore.pyqtSignal(str)
    failed = QtCore.pyqtSignal(str)
    cancelled = QtCore.pyqtSignal()
    page_opened = QtCore.pyqtSignal()

    def __init__(self):
        super().__init__()
        self.active, self.address = False, ""
        self.trial_units = 0
        self.opened_again = 0

    def open_again(self):
        self.opened_again += 1
        return True


class FakeAccount(QtCore.QObject):
    """What the welcome reads of ``CloudAccountWidget``: the service is a dict, the browser a flag."""
    account_changed = QtCore.pyqtSignal()
    account_read = QtCore.pyqtSignal()
    sign_in_cancelled = QtCore.pyqtSignal()

    def __init__(self, signed_in=False, status=None, words="", expired=False, session_over=False):
        super().__init__()
        self.login = FakeLogin()
        self.note = QtWidgets.QLabel()
        self.note.setText(words)
        self.signed_in, self.expired = signed_in, expired
        self.session_over = session_over  # GET /v1/me answers that the session expired
        self.answer = dict(status or {})  # what GET /v1/me answers
        self._status, self.read, self.busy = {}, False, False
        self.during_read = None  # what the user does while the account is read (a nested event loop)
        self.sign_ins = self.refreshes = self.closed = self.cancels = 0

    @property
    def status(self):
        return dict(self._status)

    def forget_reading(self):
        if not self.login.active:
            self._status, self.expired, self.read = {}, False, False

    def sign_in(self):
        self.sign_ins += 1
        self.read = False
        self.note.setText(welcome_module._tr("Finish signing in in your browser, then return to QGIS."))
        self.login.active = True

    def _reading(self):
        if self.during_read is not None:
            self.busy = True
            try:
                self.during_read()
            finally:
                self.busy = False

    def refresh(self):
        self.refreshes += 1
        self.read = False
        self._reading()
        if self.session_over:
            self.expired, self._status = True, {}
            self.note.setText("Your Cloud session expired. Sign in again.")
            return False
        if self.answer is None:  # the service did not answer: the profile read before stays, the words say why
            self.note.setText("The Cloud account could not be refreshed. Try again.")
            return False
        self._status, self.read = dict(self.answer), True
        return True

    def finish_sign_in(self, status, words, read=True):
        """The browser came back: the widget stored the session and read the account, then said it."""
        self.login.active = False
        self.signed_in, self.expired, self.session_over = True, False, False
        self.account_changed.emit()
        self._reading()
        self._status, self.read = (dict(status), True) if read else ({}, False)
        self.note.setText(words)
        self.login.completed.emit("secret")

    def cancel(self):
        self.cancels += 1
        waited, self.login.active = self.login.active, False
        if waited:
            self.sign_in_cancelled.emit()

    def cancel_sign_in(self):
        self.cancel()

    def take_back(self, _origin):
        pass

    def close_account_page(self):
        self.closed += 1
        self.login.active = False


class FakeChat:
    """What the welcome asks of ``AgentChatController``: its moment, and the request on FilterMate Cloud, recorded."""

    def __init__(self, panel, busy=False):
        self.panel = panel
        self.sent, self.destinations, self.refreshed = [], [], 0
        self.busy, self.shown, self._settings_open, self.requests = busy, True, False, 0
        self.vector = True  # a vector layer with geometries in the project
        self.during_send = None  # what happens while the settings and the session are waited for

    def cloud_origin(self):
        return ORIGIN

    def welcome_moment(self):
        return self.shown, self.cloud_origin(), self.requests, self._settings_open

    def has_vector_layer(self):
        return self.vector

    def send_on_cloud(self, origin, text, holds=None):
        if self.busy:
            return False, "Wait for the end of the request, then try again."
        if self.during_send is not None:
            self.during_send()  # the settings that ask for the consent, the session refreshed: nested event loops
        if holds is not None and not holds():  # the click no longer holds once they are through: nothing goes
            return False, ""
        self.destinations.append(origin)
        self.sent.append(text)
        self.requests += 1
        return True, ""

    def chat_busy(self):
        return self.busy

    def _refresh_ready(self):
        self.refreshed += 1

    def _cloud_before_change(self, _origin):
        return True


def _wired(account, ready=False, by_hand=True):
    panel = _panel(ready=ready, by_hand=by_hand)
    chat = FakeChat(panel)
    welcome = welcome_module.WelcomeCloud(chat, account_factory=lambda: account)
    panel.try_cloud_requested.connect(welcome.try_it)  # as the controller wires them
    panel.cancel_cloud_requested.connect(welcome.cancel)
    return panel, chat, welcome


ACTIVE = {"email": "a@example.test", "subscription_status": "active", "plan": "essential", "remaining_units": 12}
SIGNED_IN = "Signed in as a@example.test\nSubscription: essential · 12 units remaining"


# --- the welcome as the mockup draws it ------------------------------------------------------------------------------

def test_without_a_model_and_signed_out_the_welcome_is_the_one_of_the_mockup():
    panel = _panel()
    assert not hasattr(panel, "welcome_note")  # « It needs an AI provider… » contradicted the mockup
    assert panel.welcome_title.text() == _tr("The agent reads your project and builds your dashboards")
    assert panel.welcome_text.text() == _tr(
        "It finds the links between your layers, picks the right widgets and combines buildings, imagery and LiDAR. "
        "It also runs processing, looks for plugins and data, and prepares print layouts.")
    assert panel.try_button.text() == _tr("Try it on this project") and panel.try_button.isVisible()
    assert panel.try_button.objectName() == "pushButton_agent_try_cloud" and panel.try_button.toolTip()
    assert panel.cloud_note.text() == _tr("With a FilterMate Cloud account.") and panel.cloud_note.isVisible()
    assert panel.offer_label.objectName() == "label_agent_welcome_offer"
    assert panel.offer_label.isHidden()  # the service has said nothing of a trial: nothing is promised
    assert panel.account_words.isHidden() and panel.plans_button.isHidden()
    assert not hasattr(panel, "configure_button")  # « Other ways to connect… »: the account is the only one
    assert panel.setup_button.isVisible() and panel.setup_button.toolTip()
    assert panel.plans_button.objectName() == "pushButton_agent_cloud_plans"
    assert panel.hand_title.objectName() == "label_agent_without_agent"
    assert panel.hand_title.text() == _tr("Without the agent")
    assert panel.hand_text.text() == _tr("Filter, explore, export and build your panels by hand: free, no account.")
    assert panel.hand_button.text() == _tr("Build a duo by hand")
    # In the order of the mockup, top to bottom
    order = [panel.welcome_title, panel.welcome_text, panel.try_button, panel.cloud_note, panel.setup_button,
             panel.hand_line, panel.hand_title, panel.hand_text, panel.hand_button, panel.tour_button]
    assert all(widget.isVisible() for widget in order)
    tops = [widget.mapTo(panel, QtCore.QPoint(0, 0)).y() for widget in order]
    assert tops == sorted(tops), tops
    # The main button stands out: the width of the welcome, the accent colour of the dock
    assert panel.try_button.width() > panel.setup_button.width()
    # No model: nothing to ask in the line, and the requests of the welcome wait for one
    assert panel.try_label.isHidden() and all(button.isHidden() for button in panel.example_buttons)


def test_the_keyboard_reaches_the_main_button_first():
    panel = _panel()
    page = panel.try_button.parentWidget()
    tab = (QtCore.Qt.FocusPolicy.TabFocus, QtCore.Qt.FocusPolicy.StrongFocus, QtCore.Qt.FocusPolicy.WheelFocus)
    first, widget = None, panel
    for _step in range(500):
        widget = widget.nextInFocusChain()
        if page.isAncestorOf(widget) and widget.isVisible() and widget.focusPolicy() in tab:
            first = widget
            break
    assert first is panel.try_button  # the first thing of the welcome the Tab key reaches
    wanted = [panel.try_button, panel.plans_button, panel.setup_button, panel.hand_button]
    seen, widget = [], panel.try_button
    for _step in range(500):
        if widget in wanted and widget not in seen:
            seen.append(widget)
        widget = widget.nextInFocusChain()
        if widget is panel.try_button:
            break
    assert seen == wanted


@pytest.mark.parametrize("dark", [False, True])
def test_the_look_keeps_to_the_palette_of_the_dock(dark):
    panel = _panel()
    panel._dark = lambda: dark
    panel._refresh_look()
    sheet = panel.styleSheet()
    palette = panel._tokens()
    assert "QPushButton#pushButton_agent_try_cloud { padding: 8px 16px; font-weight: 600;" in sheet
    assert f"background: {palette['fm_accent']}; color: {palette['fm_accent_text']}" in sheet
    for name in ("label_agent_welcome_cloud", "label_agent_welcome_offer", "label_agent_without_agent",
                 "label_agent_welcome_account", "pushButton_agent_cloud_plans", "frame_agent_welcome_line"):
        assert name in sheet, name
    assert "label_agent_welcome_note" not in sheet and "pushButton_agent_other_providers" not in sheet


def test_a_narrow_dock_wraps_every_text_and_cuts_none():
    panel = _panel(width=300)
    panel.set_cloud_offer(True)
    words = ("Signed in as someone.with.a.long.address@example.test\nConnected. Choose an offer to activate the hosted "
             "agent.")
    panel.set_cloud_words(words, "plans")
    QtTest.QTest.qWait(30)
    # A long address gets places to wrap, invisible: the words read the same
    assert panel.account_words.text().replace("\u200b", "") == words != panel.account_words.text()
    scroll = panel.stack.widget(0)
    room = scroll.viewport().width()
    wide = [(child.objectName() or type(child).__name__, child.minimumSizeHint().width(), child.sizeHint().width())
            for child in scroll.widget().findChildren(QtWidgets.QWidget) if child.isVisible()
            and child.minimumSizeHint().width() > room - 32]
    assert scroll.horizontalScrollBar().maximum() == 0, (room, wide)  # nothing wider than the dock
    for label in (panel.welcome_title, panel.welcome_text, panel.cloud_note, panel.offer_label, panel.account_words,
                  panel.hand_title, panel.hand_text):
        assert label.isVisible() and label.wordWrap(), label.objectName()
        assert label.width() <= scroll.viewport().width()
    for button in (panel.try_button, panel.plans_button, panel.setup_button, panel.hand_button):
        assert button.isVisible()
        assert button.width() >= button.sizeHint().width(), (button.objectName(), button.width(), button.sizeHint())
        assert button.mapTo(scroll.viewport(), QtCore.QPoint(button.width(), 0)).x() <= scroll.viewport().width()


def test_the_trial_is_said_only_when_the_service_offers_one():
    panel = _panel()
    assert panel.offer_label.isHidden()
    panel.set_cloud_offer(True)
    assert not panel.offer_label.isHidden()
    assert panel.offer_label.text() == _tr("One analysis and one duo free.")
    # Under the note of the account, above the links
    assert panel.cloud_note.geometry().bottom() <= panel.offer_label.mapTo(panel.cloud_note.parentWidget(),
                                                                           QtCore.QPoint(0, 0)).y()
    panel.set_cloud_offer(False)
    assert panel.offer_label.isHidden()
    panel.set_cloud_offer(True)
    panel.set_ready(True, "Test")
    assert panel.offer_label.isHidden()  # a model set up: the welcome keeps to its requests


def test_with_a_ready_model_the_welcome_is_as_before():
    panel = _panel(ready=True)
    panel.set_cloud_offer(True)
    panel.set_cloud_words("Signed in", "plans")
    assert panel.welcome_title.text() == _tr("What should the agent do?")
    for widget in (panel.welcome_icon, panel.try_button, panel.cloud_note, panel.offer_label, panel.account_words,
                   panel.plans_button, panel.setup_button, panel.hand_line, panel.hand_title, panel.hand_text,
                   panel.hand_button):
        assert widget.isHidden(), widget.objectName()
    assert not panel.try_label.isHidden() and not panel.reconfigure_button.isHidden()
    assert any(not button.isHidden() for button in panel.example_buttons)
    # What the account said before the model was ready never comes back when the model goes
    panel.set_ready(False, "")
    panel.set_cloud_words("Signed in", "plans")
    panel.set_ready(True, "Test")
    panel.set_ready(False, "")
    assert panel.account_words.isHidden() and panel.plans_button.isHidden()


def test_the_links_open_the_setup_and_the_cloud_account():
    panel = _panel()
    seen = []
    panel.setup_requested.connect(lambda: seen.append("setup"))
    panel.settings_tab_requested.connect(seen.append)
    panel.setup_button.click()
    panel.set_cloud_words("Connected. Choose an offer to activate the hosted agent.", "plans")
    assert panel.plans_button.text() == _tr("See the plans") and panel.plans_button.toolTip()
    panel.plans_button.click()
    panel.set_cloud_words("Check your payment in the billing portal.", "account")
    assert panel.plans_button.text() == _tr("Cloud account…")
    assert seen == ["setup", "cloud"]


# --- « Try it on this project » ---------------------------------------------------------------------------------------

def test_signed_out_the_click_starts_the_sign_in_and_sends_nothing():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    QtTest.QTest.mouseClick(panel.try_button, QtCore.Qt.MouseButton.LeftButton)
    assert account.sign_ins == 1 and account.refreshes == 0
    assert panel.account_words.text() == welcome_module._tr("Finish signing in in your browser, then return to QGIS.")
    assert not panel.account_words.isHidden()
    assert panel.plans_button.isVisible() and panel.plans_button.text() == _tr("Cancel")  # at any moment
    assert not panel.plans_button.toolTip()
    _settle()
    assert chat.sent == [] and chat.destinations == []  # nothing before the account can be used


def test_signed_in_and_usable_the_duos_are_proposed_once_on_cloud():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    assert chat.sent == []  # not inside the reply that brought the session
    _settle()
    assert chat.destinations[0] == ORIGIN  # FilterMate Cloud is where the requests go now
    assert chat.sent == [REQUEST]
    assert chat.refreshed == 1  # the session came: the controller reads its settings again
    assert panel.account_words.isHidden()
    # Already signed in, a second click reads the account again and asks once more, never twice per click
    account.answer = ACTIVE
    panel.try_button.click()
    assert account.refreshes == 1 and chat.sent == [REQUEST, REQUEST]


def test_signed_in_without_a_subscription_says_so_and_leads_to_the_plans():
    words = "Signed in as a@example.test\nConnected. Choose an offer to activate the hosted agent."
    account = FakeAccount(signed_in=True, words=words,
                          status={"subscription_status": "none", "checkout_available": True, "plans": []})
    panel, chat, welcome = _wired(account)
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    panel.try_button.click()
    assert account.refreshes == 1 and account.sign_ins == 0
    assert panel.account_words.text() == words and not panel.account_words.isHidden()
    assert not panel.plans_button.isHidden() and panel.plans_button.text() == _tr("See the plans")
    panel.plans_button.click()
    assert tabs == ["cloud"]
    _settle()
    assert chat.sent == [] and chat.destinations == []


def test_sales_closed_leaves_the_duo_by_hand_as_the_way_out():
    words = "Signed in as a@example.test\nNew subscriptions are currently closed."
    account = FakeAccount(signed_in=True, words=words,
                          status={"subscription_status": "none", "checkout_available": False})
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert panel.account_words.text() == words
    assert panel.plans_button.isHidden()
    assert panel.hand_button.isVisible() and panel.try_button.isVisible()  # never a dead end
    assert chat.sent == []


CONSENT = "Agree to send your data to FilterMate Cloud to use the agent."
MODEL = "Choose a model in the agent settings to use the agent."


@pytest.mark.parametrize("missing", [CONSENT, MODEL])
def test_connected_without_the_agreement_or_a_model_the_welcome_says_it_and_leads_to_it(missing):
    """The line stayed grey on « Connect to FilterMate Cloud to start » for who was connected, a subscriber even, and
    without a vector layer nothing led to the agreement (audit of 27/12/2026)."""
    account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
    panel, chat, welcome = _wired(account)
    panel.set_ready(False, "", missing)
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    assert not panel.input.isEnabled() and panel.input.placeholderText() == missing
    assert panel.input.toolTip() == panel.input.accessibleDescription() == panel.cloud_note.text() == missing
    assert panel.plans_button.isVisible() and panel.plans_button.text() == "Open the settings"
    chat.vector = False
    panel.try_button.click()  # no duo to make: the way to the agreement stays under the reason
    assert "Add a vector layer" in panel.account_words.text() and panel.plans_button.text() == "Open the settings"
    panel.plans_button.click()
    label, tip, run = panel.activity_entries()[0]
    assert (label, tip) == ("Open the settings", missing)
    run()
    assert tabs == ["connect", "connect"]  # the tab of what is missing (AgentChatController._settings_dialog)
    panel.set_cloud_words(missing)  # refused in the settings the click opened: said once
    assert panel.account_words.isVisible() and panel.cloud_note.isHidden()
    panel.set_cloud_words("Connected. Choose an offer to activate the hosted agent.", "plans")
    assert panel.plans_button.text() == "See the plans"  # what the account needs first
    panel.set_ready(True, "Cloud")
    assert panel.plans_button.isHidden() and panel.input.isEnabled()
    panel.set_ready(False, "")  # signed out
    assert panel.input.placeholderText() == "Connect to FilterMate Cloud to start" and panel.plans_button.isHidden()
    assert panel.cloud_note.text() == "With a FilterMate Cloud account."


def test_words_of_a_session_that_is_over_lead_to_the_account_not_to_the_agreement_missing_too():
    """« Open the settings » under « Your Cloud session expired. » opened the page of the agreement (review of
    28/12/2026)."""
    account = FakeAccount(signed_in=True, session_over=True)
    panel, _chat, welcome = _wired(account)
    panel.set_ready(False, "", CONSENT)
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    panel.try_button.click()  # the session is over: its sign-in, which fails
    account.login.active = False
    account.note.setText("The identity service did not answer.")
    account.login.failed.emit("The identity service did not answer.")
    assert panel.account_words.text() == "The identity service did not answer."
    panel.plans_button.click()
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    panel.set_cloud_words("")
    panel.plans_button.click()  # signed in again: what is missing is the agreement
    assert tabs == ["cloud", "connect"]


def test_the_quota_reached_is_said_with_the_billing_of_the_account():
    words = "Signed in as a@example.test\nSubscription: essential · 0 units remaining"
    status = dict(ACTIVE, remaining_units=0, portal_available=True)
    account = FakeAccount(signed_in=True, words=words, status=status)
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert panel.account_words.text() == words + "\n" + welcome_module._tr("The quota is currently exhausted.")
    assert not panel.plans_button.isHidden() and panel.plans_button.text() == _tr("Cloud account…")
    assert chat.sent == []


@pytest.mark.parametrize("trial, offered", [(25, True), (0, False), (None, False), ("25", False), (True, False)])
def test_the_trial_of_the_profile_lets_the_agent_answer_and_is_said_while_unused(trial, offered):
    status = {"subscription_status": "none", "checkout_available": True}
    if trial is not None:
        status["trial_units"] = trial
    account = FakeAccount(signed_in=True, words="Signed in", status=status)
    panel, chat, welcome = _wired(account)
    consent = "Agree to send your data to FilterMate Cloud to use the agent."
    real = chat.send_on_cloud
    chat.send_on_cloud = lambda origin, text, holds=None: (False, consent)  # the consent refused
    panel.try_button.click()
    assert panel.offer_label.isHidden() is not offered  # said beside why nothing went
    assert chat.sent == []
    chat.send_on_cloud = real
    panel.try_button.click()
    assert chat.sent == ([REQUEST] if offered else [])
    assert panel.offer_label.isHidden()  # sent: the trial is being used, never promised again from this reading


def test_the_trial_of_the_public_document_is_said_after_a_sign_in_that_did_not_end():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.login.trial_units = 25  # the public document the sign-in read offers a trial to an account created
    account.note.setText("The browser could not be opened.")
    account.login.active = False
    account.login.failed.emit("The browser could not be opened.")
    assert not panel.offer_label.isHidden()
    assert panel.account_words.text() == "The browser could not be opened."
    # The profile is this account's own: once read, it is the one that says
    account.answer = {"subscription_status": "none", "checkout_available": True}
    account.signed_in = True
    panel.try_button.click()
    assert panel.offer_label.isHidden() and chat.sent == []


def test_a_sign_in_that_fails_says_why_and_the_button_tries_again():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.login.active = False
    account.note.setText("The browser could not be opened.")
    account.login.failed.emit("The browser could not be opened.")
    _settle()
    assert panel.account_words.text() == "The browser could not be opened." and chat.sent == []
    panel.try_button.click()
    assert account.sign_ins == 2


def test_a_session_found_over_signs_in_again():
    account = FakeAccount(signed_in=True, status=ACTIVE, session_over=True)
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert account.refreshes == 1 and account.sign_ins == 1 and chat.sent == []
    assert panel.account_words.text() == welcome_module._tr("Finish signing in in your browser, then return to QGIS.")


def test_what_an_earlier_reading_said_is_read_again_never_believed():
    """The session expired at a click before, and the settings signed in again since: no sign-in for nothing."""
    account = FakeAccount(signed_in=True, expired=True, status=ACTIVE, words=SIGNED_IN)
    account._status = {"subscription_status": "past_due"}  # and a profile of before
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert account.sign_ins == 0 and account.refreshes == 1 and chat.sent == [REQUEST]


def test_a_reading_that_fails_never_goes_on_what_an_earlier_one_said():
    account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert chat.sent == [REQUEST]
    account.answer = None  # the network is gone: the profile of the click before is still in ``status``
    panel.try_button.click()
    assert chat.sent == [REQUEST]
    assert panel.account_words.text() == "The Cloud account could not be refreshed. Try again."


def test_a_request_under_way_is_waited_for():
    account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
    panel, chat, welcome = _wired(account)
    chat.busy = True
    panel.try_button.click()
    assert chat.sent == [] and not panel.account_words.isHidden()


def test_after_shutdown_a_late_sign_in_goes_nowhere():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    welcome.close()
    assert account.closed == 1
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.sent == [] and chat.destinations == []
    assert welcome.try_it() is False


def test_a_second_click_while_the_browser_waits_starts_no_second_sign_in():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    panel.set_cloud_words("something else")
    panel.try_button.click()
    assert account.sign_ins == 1
    assert panel.account_words.text() == welcome_module._tr("Finish signing in in your browser, then return to QGIS.")


# --- a sign-in or a reading that ends in another moment sends nothing ------------------------------------------------

@pytest.mark.parametrize("meanwhile", ["dock closed", "request sent", "settings open", "address changed"])
def test_a_sign_in_that_ends_in_another_moment_sends_nothing_and_says_the_account(meanwhile):
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    if meanwhile == "dock closed":
        chat.shown = False
    elif meanwhile == "request sent":
        chat.requests += 1  # a request of the user, another way: the click is not answered by a second one
    elif meanwhile == "address changed":
        chat.cloud_origin = lambda: "https://test.example"  # the settings name another address of the service
    else:
        chat._settings_open = True
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.destinations == [] and chat.sent == []
    assert panel.account_words.text() == SIGNED_IN  # not « Finish signing in… » any more: the button tries again


def test_stopped_while_the_browser_waits_the_sign_in_goes_on_and_nothing_is_sent_at_its_end():
    """The dock closed or another project (AgentChatController calls ``stop``): the account may be being created."""
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    welcome.stop()
    assert account.cancels == 0 and account.login.active
    assert not panel.account_words.isHidden() and panel.plans_button.text() == "Cancel"  # still to be cancelled
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.sent == [] and chat.destinations == [] and panel.account_words.text() == SIGNED_IN
    account.answer = ACTIVE  # a click again is a click of its own
    panel.try_button.click()
    assert chat.sent == [REQUEST]


def test_a_reading_stopped_or_closed_meanwhile_sends_nothing():
    for end in ("stop", "close"):
        account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
        panel, chat, welcome = _wired(account)
        read = account.refresh

        def refresh(read=read, welcome=welcome, end=end):
            getattr(welcome, end)()  # another project opened, or the plugin unloaded, while GET /v1/me was read
            return read()
        account.refresh = refresh
        assert welcome.try_it() is False
        assert chat.sent == [] and chat.destinations == [], end


def test_a_sign_in_whose_account_was_not_read_says_why_and_sends_nothing():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.finish_sign_in({}, "The Cloud account could not be refreshed. Try again.", read=False)
    _settle()
    assert chat.sent == [] and panel.account_words.text() == "The Cloud account could not be refreshed. Try again."


def test_a_sign_in_of_an_account_that_cannot_be_used_switches_nothing():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.finish_sign_in({"subscription_status": "none", "checkout_available": True}, "Signed in")
    _settle()
    assert chat.destinations == [] and chat.sent == []
    assert not panel.plans_button.isHidden()


@pytest.mark.parametrize("status", [{"subscription_status": "past_due", "trial_units": 25},
                                    {"subscription_status": "none", "checkout_pending": True, "trial_units": 25}])
def test_a_trial_never_covers_a_payment_to_check(status):
    account = FakeAccount(signed_in=True, words="Check your payment in the billing portal.", status=status)
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert chat.sent == [] and panel.account_words.text() == "Check your payment in the billing portal."


def test_what_the_welcome_sends_is_what_the_controller_says_of_it():
    account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
    panel, chat, welcome = _wired(account)
    chat.send_on_cloud = lambda origin, text, **_kwargs: (
        False, "Agree to send your data to FilterMate Cloud to use the agent.")
    assert welcome.try_it() is False
    assert panel.account_words.text() == "Agree to send your data to FilterMate Cloud to use the agent."


# --- the trial said: never once the service no longer says it --------------------------------------------------------

def test_the_trial_is_never_said_again_once_a_model_came_and_went():
    panel = _panel()
    panel.set_cloud_offer(True)
    panel.set_ready(True, "Cloud")
    panel.set_ready(False, "")
    assert panel.offer_label.isHidden()


def test_the_trial_withdrawn_by_the_service_is_no_longer_said():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.login.trial_units, account.login.active = 25, False
    account.login.failed.emit("x")
    assert not panel.offer_label.isHidden()
    panel.try_button.click()
    account.login.trial_units, account.login.active = 0, False  # the document of this sign-in offers none
    account.login.failed.emit("y")
    assert panel.offer_label.isHidden()


# --- places to wrap: an address, never a word of letters -------------------------------------------------------------

def _never_before_a_mark(shown):
    import unicodedata
    return all(not unicodedata.category(shown[index + 1]).startswith("M")
               for index, char in enumerate(shown) if char == "\u200b")


def test_places_to_wrap_go_after_the_punctuation_of_an_address_else_by_length_never_before_a_mark():
    breakable = panel_module.breakable
    assert breakable("someone.with.a.long.address@example.test") == (
        "someone.\u200bwith.\u200ba.\u200blong.\u200baddress@\u200bexample.\u200btest")
    assert breakable("Donaudampfschifffahrtsgesellschaftskapitän") == "Donaudampfschifffahrtsge\u200bsellschaftskapitän"
    assert breakable("short.words@here") == "short.words@here"
    assert breakable("Les bâtiments à moins de 100 m") == "Les bâtiments à moins de 100 m"
    # A full stop before a mark, in a long word: the place moves on past the mark
    marked = "ภาษาไทยเป็นภาษาที่มีเครื่องหมายกำกับเสียง.\u0e31ตัวอย่าง"
    assert breakable(marked).replace("\u200b", "") == marked and _never_before_a_mark(breakable(marked))


def test_the_thai_words_of_the_consent_wrap_without_a_mark_cut_from_its_letter():
    """The Thai translation of « Choose a model and agree to send your data to use the agent. » (FilterMate_th.ts):
    one word of 52 characters, ten of them combining marks."""
    import unicodedata
    thai = "เลือกโมเดลและยอมรับการส่งข้อมูลของคุณเพื่อใช้เอเจนต์"
    assert sum(unicodedata.category(char).startswith("M") for char in thai) == 10
    shown = panel_module.breakable(thai)
    assert shown.replace("\u200b", "") == thai and shown.count("\u200b") >= 2  # a dock of 300 px can wrap it
    assert _never_before_a_mark(shown)
    panel = _panel(width=300)
    panel.set_cloud_words(thai)
    QtTest.QTest.qWait(30)
    assert panel.stack.widget(0).horizontalScrollBar().maximum() == 0


# --- third review (2026-12-20): the trial promised, the clicks while signing in or reading, the layers ---------------

def test_the_trial_is_not_said_again_once_its_request_went_and_the_model_goes():
    trial = {"email": "a@example.test", "subscription_status": "none", "trial_units": 25}
    account = FakeAccount(signed_in=True, words="Signed in", status=trial)
    panel, chat, welcome = _wired(account)
    chat.during_send = lambda: panel.set_ready(True, "FilterMate Cloud")  # the consent given: Cloud is ready
    panel.try_button.click()
    assert chat.sent == [REQUEST] and not panel._cloud_offer
    panel.set_ready(False, "")  # signed out later, or the consent withdrawn
    assert panel.offer_label.isHidden() and panel.account_words.isHidden()


@pytest.mark.parametrize("status", [{"subscription_status": "past_due", "trial_units": 25},
                                    {"subscription_status": "none", "checkout_pending": True, "trial_units": 25},
                                    {"subscription_status": "canceled", "trial_units": 25}])
def test_a_trial_that_cannot_be_used_is_never_promised(status):
    account = FakeAccount(signed_in=True, words="Check your payment in the billing portal.", status=status)
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert chat.sent == [] and panel.offer_label.isHidden()


def test_nothing_of_the_account_is_kept_while_a_model_is_set_up():
    panel = _panel(ready=True)
    panel.set_cloud_words("Signed in", "plans")  # a reading that ended once the model was ready
    panel.set_cloud_offer(True)
    panel.set_ready(False, "")
    assert panel.account_words.isHidden() and panel.plans_button.isHidden() and panel.offer_label.isHidden()


def test_a_project_without_a_vector_layer_is_said_before_anyone_signs_in():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    chat.vector = False
    panel.try_button.click()
    assert account.sign_ins == 0 and account.refreshes == 0 and chat.sent == []
    assert panel.account_words.text() == "Add a vector layer to the project to create a widget."


def test_a_click_while_the_account_is_read_after_its_sign_in_is_the_same_click():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.note.setText("Cloud session saved. Refresh your account.")
    account.during_read = panel.try_button.click  # GET /v1/me after the sign-in: the events go on meanwhile
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    account.during_read = None
    _settle()
    assert account.refreshes == 0 and account.sign_ins == 1  # no second reading beside the first, no sign-in
    assert chat.sent == [REQUEST]  # once, for the first click


def test_a_click_while_this_button_reads_the_account_is_the_same_click():
    account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
    panel, chat, welcome = _wired(account)
    account.during_read = panel.try_button.click
    panel.try_button.click()
    assert account.refreshes == 1 and chat.sent == [REQUEST]


def test_a_sign_in_left_in_the_browser_is_opened_again_by_a_click_after_a_while():
    """The same sign-in, never another: a second one closed the first tab's way back to QGIS."""
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    panel.try_button.click()  # at once: the browser is waited for
    assert account.sign_ins == 1 and account.login.opened_again == 0
    welcome._asked_at -= welcome_module.SIGN_IN_PATIENCE + 1
    panel.try_button.click()  # the browser was closed, or its page lost
    panel.try_button.click()  # and again at once: opened once
    assert account.login.opened_again == 1 and account.cancels == 0 and account.sign_ins == 1
    assert panel.account_words.text() == welcome_module._tr("Finish signing in in your browser, then return to QGIS.")
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.sent == [REQUEST]


def test_cancel_under_the_button_stops_the_wait_and_sends_nothing():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    panel.try_button.click()
    panel.plans_button.click()
    assert account.cancels == 1 and tabs == []  # never the settings
    assert panel.account_words.isHidden() and panel.plans_button.isHidden()
    account.finish_sign_in(ACTIVE, SIGNED_IN)  # what a browser brings later
    _settle()
    assert chat.sent == []


def test_a_click_while_the_settings_sign_in_is_waited_for_goes_on_with_it():
    """« Connect FilterMate » in the settings, closed since, then « Try it on this project »: one sign-in for both."""
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    welcome.account().sign_in()
    welcome.settings_closed()
    assert panel.account_words.text() == welcome_module._tr("Finish signing in in your browser, then return to QGIS.")
    panel.try_button.click()
    assert account.sign_ins == 1 and account.login.opened_again == 0  # its page has just been opened
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.sent == [REQUEST]


def test_a_sign_in_cancelled_in_the_settings_then_started_there_is_not_the_one_of_the_click():
    """Review of 2026-12-26: the request of a click cancelled since was sent at the end of the next sign-in."""
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    account.cancel_sign_in()  # its « Cancel » on the page of the account
    account.sign_in()
    welcome.settings_closed()
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.sent == [] and panel.account_words.text() == SIGNED_IN


@pytest.mark.parametrize("end", ["cancelled", "signed in", "failed"])
@pytest.mark.parametrize("in_line", [False, True])
def test_what_ended_in_the_settings_opened_again_is_no_longer_waited_for_in_the_panel(end, in_line):
    """Review of 2026-12-26: « Finish signing in in your browser » stayed, with a « Cancel » that cancelled nothing."""
    account = FakeAccount()
    panel, chat, welcome = _wired(account, ready=in_line)
    waiting = welcome_module._tr("Finish signing in in your browser, then return to QGIS.")
    welcome.account().sign_in()
    welcome.settings_closed()
    assert (panel.status.text() if in_line else panel.account_words.text()) == waiting
    chat._settings_open = True
    if end == "cancelled":
        account.cancel_sign_in()
    elif end == "signed in":
        account.finish_sign_in(ACTIVE, SIGNED_IN)
    else:
        account.login.active = False
        account.login.failed.emit("The browser could not be opened.")
    chat._settings_open = False
    welcome.settings_closed()
    assert waiting not in (panel.status.text(), panel.account_words.text()) and panel.plans_button.isHidden()


def test_the_line_that_says_something_else_since_is_left_as_it_is():
    account = FakeAccount()
    panel, chat, welcome = _wired(account, ready=True)
    welcome.account().sign_in()
    welcome.settings_closed()
    panel.set_status("Working…")
    account.cancel_sign_in()
    welcome.settings_closed()
    assert panel.status.text() == "Working…"


def test_signed_out_in_the_settings_the_welcome_never_says_signed_in():
    """A sign-in cancelled there, then « Sign out »: the panel still waited for the browser, and said the contrary."""
    account = FakeAccount(signed_in=True, session_over=True)
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    assert account.login.active and panel.plans_button.text() == "Cancel"
    chat._settings_open = True
    account.cancel_sign_in()
    assert panel.account_words.isHidden() and panel.plans_button.isHidden()
    account.signed_in = False
    account.account_changed.emit()
    chat._settings_open = False
    welcome.settings_closed()
    assert panel.account_words.isHidden() and panel.plans_button.isHidden()


def test_a_sign_in_that_ends_during_a_request_leaves_its_line_alone():
    account = FakeAccount()
    panel, chat, welcome = _wired(account, ready=True)
    welcome.account().sign_in()
    welcome.settings_closed()
    chat.busy = True
    panel.set_status("Working…")
    account.login.active = False
    account.note.setText("Sign-in timed out.")
    account.login.failed.emit("Sign-in timed out.")
    assert panel.status.text() == "Working…" and panel.fix_button.isHidden()
    chat.busy = False  # the same end, nothing running: it is said
    account.login.failed.emit("Sign-in timed out.")
    assert panel.status.text() == "Sign-in timed out." and not panel.fix_button.isHidden()


def test_signed_in_the_welcome_says_so_while_the_account_is_read():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    seen = []
    account.during_read = lambda: seen.append((panel.account_words.text(), panel.plans_button.isHidden(), welcome.busy))
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    assert seen == [("You are signed in to FilterMate Cloud", True, True)] and not welcome.busy
    _settle()
    assert chat.sent == [REQUEST]


def test_without_a_layer_a_sign_in_under_way_can_still_be_cancelled():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    panel.try_button.click()
    chat.vector = False
    panel.try_button.click()
    assert panel.account_words.text() == "Add a vector layer to the project to create a widget."
    panel.plans_button.click()
    assert account.cancels == 1


def test_the_dock_closed_lets_a_sign_in_of_the_settings_go_on():
    account = FakeAccount()
    panel, chat, welcome = _wired(account)
    welcome.account().sign_in()
    welcome.settings_closed()
    welcome.stop()  # it sends nothing: only its session is kept
    assert account.cancels == 0 and account.login.active and not panel.account_words.isHidden()
    account.finish_sign_in(ACTIVE, SIGNED_IN)
    _settle()
    assert chat.sent == [] and panel.account_words.text() == SIGNED_IN


@pytest.mark.parametrize("meanwhile", ["stopped", "dock closed", "closed"])
def test_the_click_is_asked_again_once_the_settings_and_the_session_are_through(meanwhile):
    account = FakeAccount(signed_in=True, words=SIGNED_IN, status=ACTIVE)
    panel, chat, welcome = _wired(account)
    chat.during_send = {"stopped": welcome.stop, "dock closed": lambda: setattr(chat, "shown", False),
                        "closed": welcome.close}[meanwhile]
    assert welcome.try_it() is False
    assert chat.sent == []


def test_a_price_no_float_holds_never_breaks_the_account_page(monkeypatch):
    """A faulty profile: the buttons of the offers say nothing of it, and cancel, stop and the end of a request of
    the page still run (they all update the buttons)."""
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    page = account_module.CloudAccountWidget(lambda: ORIGIN)
    for price in (10 ** 400, float("inf")):
        page._status = {"checkout_available": True,
                        "plans": [{"code": "essential", "name": "Essential", "monthly_eur_cents_ex_tax": price}]}
        page._actions()
        page.cancel()
        assert page.essential_button.isHidden()
    assert page.busy is False
    page.deleteLater()


PRO = {"code": "pro", "name": "Pro", "monthly_eur_cents_ex_tax": 2900}
FULL_OFFER = "This offer has no place left for now. Try again later."


@pytest.mark.parametrize("says, text, offered, tip", [
    ({"full": True}, "Pro · full for now", False, FULL_OFFER),
    ({"full": False}, "Pro · €29.00/month excl. tax", True, ""),
    ({}, "Pro · €29.00/month excl. tax", True, "")])  # a service of before says nothing of it
def test_an_offer_with_no_place_left_is_said_in_its_place_and_not_offered(monkeypatch, says, text, offered, tip):
    """Its button led to a refusal of the service (``sales_full``, 27/12/2026). The other offer is not touched."""
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    monkeypatch.setattr(account_module.CloudAccountWidget, "_over", lambda self: False)
    before = QtCore.QLocale()
    QtCore.QLocale.setDefault(QtCore.QLocale("en_US"))
    try:
        page = account_module.CloudAccountWidget(lambda: ORIGIN)
        asked = []
        monkeypatch.setattr(page, "_billing", asked.append)
        page._status = {"checkout_available": True, "plans": [
            {"code": "essential", "name": "Essential", "monthly_eur_cents_ex_tax": 900, "full": False}, dict(PRO, **says)]}
        page._actions()
        button = page.pro_button
        assert not button.isHidden() and (button.text(), button.isEnabled(), button.toolTip()) == (text, offered, tip)
        assert page.essential_button.isEnabled() and page.essential_button.text().startswith("Essential · €9.00")
        button.click()
        assert asked == (["pro"] if offered else [])
        page.deleteLater()
    finally:
        QtCore.QLocale.setDefault(before)


def _said(monkeypatch, status):
    """What the account page says of the profile ``status`` of ``GET /v1/me``."""
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    page = account_module.CloudAccountWidget(lambda: ORIGIN)
    monkeypatch.setattr(page, "_account_request", lambda path: status)
    assert page.refresh() is True
    words = page.note.text()
    page.deleteLater()
    return words


@pytest.mark.parametrize("state", ["incomplete", "past_due", "unpaid", "paused"])
def test_a_subscription_held_by_its_payment_sends_to_the_portal(monkeypatch, state):
    """Never « New subscriptions are currently closed »: the account has one, and the way out is its payment."""
    assert _said(monkeypatch, {"subscription_status": state, "plan": None, "checkout_available": False,
                               "portal_available": True}) == "Check your payment in the billing portal."


@pytest.mark.parametrize("free_ends_at, day", [(None, "2027-01-10"), (1802952000, "2027-02-18")])
def test_a_cancellation_is_dated_at_the_end_of_the_time_offered(monkeypatch, free_ends_at, day):
    words = _said(monkeypatch, {
        "subscription_status": "trialing" if free_ends_at else "active", "plan": "essential", "remaining_units": 12,
        "cancel_at_period_end": True, "period_ends_at": 1799582400, "free_ends_at": free_ends_at})
    assert words.splitlines()[1].startswith(f"Cancellation scheduled for {day} ")


RENEWAL = "Renewal under way: part of the units of the month are open, the rest follow once it is paid."


@pytest.mark.parametrize("pending", [True, False, None])
def test_a_renewal_that_waits_for_its_payment_is_said(monkeypatch, pending):
    words = _said(monkeypatch, {"subscription_status": "active", "plan": "essential", "remaining_units": 20,
                                **({} if pending is None else {"renewal_pending": pending})})
    assert words.splitlines() == ["Subscription: essential · 20 units remaining"] + [RENEWAL] * bool(pending)


@pytest.mark.parametrize("pending, said", [(True, RENEWAL), (False, "You have used at least 90% of your quota.")])
def test_the_usage_never_takes_the_part_opened_for_the_quota_of_the_month(monkeypatch, pending, said):
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    page = account_module.CloudAccountWidget(lambda: ORIGIN)
    monkeypatch.setattr(page, "_account_request", lambda path: {
        "limit_micro_usd": 200_000, "spent_micro_usd": 190_000, "reserved_micro_usd": 0, "remaining_micro_usd": 10_000,
        "period_ends_at": 1799582400, "renewal_pending": pending, "calls": []})
    shown = []
    monkeypatch.setattr(account_module.QDialog, "exec", lambda dialog: shown.extend(
        label.text() for label in dialog.findChildren(account_module.QLabel)))
    page._usage()
    page.deleteLater()
    assert [text.splitlines()[-1] for text in shown] == [said]


# --- the account said as it is: a trial, a plan by its name, the numbers of the language ------------------------------

PLANS = [{"code": "essential", "name": "Essentiel", "models": ["claude-haiku-5-5"]},
         {"code": "pro", "name": "Pro", "models": ["claude-haiku-5-5", "claude-sonnet-5-6"]}]


@pytest.fixture
def numbers_of():
    """Choose the language of the numbers of QGIS."""
    before = QtCore.QLocale()
    yield lambda name: QtCore.QLocale.setDefault(QtCore.QLocale(name))
    QtCore.QLocale.setDefault(before)


def _trial(remaining=243_000, **says):
    """``GET /v1/me`` of an account created and never paid for: 25 units given once."""
    return {"subscription_status": "none", "plan": None, "limit_micro_usd": 0, "spent_micro_usd": 0,
            "reserved_micro_usd": 0, "remaining_micro_usd": 0, "remaining_units": 0, "period_ends_at": None,
            "trial_limit_micro_usd": 250_000, "trial_spent_micro_usd": 250_000 - remaining,
            "trial_remaining_micro_usd": remaining, "trial_paused": False, "trial_units": remaining / 10_000,
            "checkout_available": False, "checkout_pending": False, "plans": PLANS, "calls": [], **says}


LEFT, USED_UP = "Trial: 24.3 units left of 25.", "The trial credit of this account is used up."
CLOSED, CONFIRMING = ("New subscriptions are currently closed. Your account already opens the recipes and the Processing "
                      "algorithms of FilterMate.",
                      "Payment is being confirmed. Refresh your account after Checkout.")
TRIALS = [(_trial(), [LEFT, "Once they are used, the agent stops until new subscriptions open."]),
          (_trial(checkout_available=True), [LEFT, "Once they are used, the agent stops until you choose a plan."]),
          (_trial(trial_paused=True, trial_units=0),
           [LEFT, "The trials of FilterMate Cloud are paused until next month; your credit is kept."]),
          (_trial(plans=[{"code": "pro", "name": "Pro", "full": True}]),
           [LEFT, "Once they are used, the agent stops until an offer has a place left."]),
          (_trial(checkout_pending=True), [LEFT, CONFIRMING]),
          (_trial(0, trial_units=0), [USED_UP, CLOSED]),
          (_trial(0, trial_units=0, checkout_available=True), [USED_UP, "Choose a plan to go on with the agent."])]


def _usage_said(monkeypatch, usage):
    """What « View usage… » says of ``usage``: the words above the calls, then the units of each call."""
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    page, shown, rows = account_module.CloudAccountWidget(lambda: ORIGIN), [], []
    monkeypatch.setattr(page, "_account_request", lambda path: usage)
    monkeypatch.setattr(account_module, "QTreeWidgetItem", lambda _table, columns: rows.append(columns))
    monkeypatch.setattr(account_module.QDialog, "exec", lambda dialog: shown.extend(
        label.text() for label in dialog.findChildren(account_module.QLabel)))
    page._usage()
    page.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert len(shown) == 1, page.note.text()
    return shown[0].splitlines(), [columns[2] for columns in rows]


@pytest.mark.parametrize("status, words", TRIALS)
def test_an_account_on_trial_reads_its_trial(monkeypatch, numbers_of, status, words):
    """It read « New subscriptions are currently closed. », then « There is no current paid quota. »: that it had nothing,
    while its trial answered (audit of 26/12/2026). The page and the window of the usage say the same."""
    numbers_of("en_US")
    assert _said(monkeypatch, status).splitlines() == words
    assert _usage_said(monkeypatch, status) == (words, [])


def test_an_account_without_a_trial_reads_as_before(monkeypatch):
    """A service of before the trials, or an account whose subscription ended: no trial to speak of."""
    for status in ({"subscription_status": "none", "checkout_available": False, "limit_micro_usd": 0},
                   _trial(0, subscription_status="canceled", trial_limit_micro_usd=None, trial_remaining_micro_usd=0)):
        assert _said(monkeypatch, status) == CLOSED
    assert _said(monkeypatch, dict(status, checkout_available=True)) == "Connected. Choose an offer to activate the hosted agent."
    assert _said(monkeypatch, dict(status, checkout_pending=True)) == CONFIRMING


def test_the_offers_all_full_are_not_said_closed(monkeypatch):
    """The service then has none to sell (``checkout_available`` false), as when the sales are closed."""
    opens = " Your account already opens the recipes and the Processing algorithms of FilterMate."
    status = {"subscription_status": "none", "checkout_available": False}
    full, free = dict(PRO, full=True), dict(PRO, full=False)
    assert _said(monkeypatch, dict(status, plans=[full, dict(full, code="essential")])) == (
        "The offers are full for now. Try again later." + opens)
    for plans in ([full, free], [free], [PRO], []):  # closed by the operator; a service of before says no ``full``
        assert _said(monkeypatch, dict(status, plans=plans)) == CLOSED
    used_up = _said(monkeypatch, _trial(0, trial_units=0, plans=[full]))
    assert used_up.splitlines() == [USED_UP, "The offers are full for now. Try again later." + opens]


CHANGING = "The billing of this account is changing. Wait a moment, refresh your account, then try again."
CLOSING = ("This FilterMate Cloud account is suspended or being closed. If you did not ask to close it, contact support.\n"
           "This does not stop a subscription: cancel it in your account on the FilterMate Cloud site.")
TOO_LARGE = "This item exceeds the library limits or uses unsupported content."
GENERIC = "The service could not complete this request. Check your account and try again."


@pytest.mark.parametrize("status, code, words", [
    (503, "sales_not_open", CLOSED),
    (403, "account_suspended", CLOSING), (409, "account_closing", CLOSING),
    (409, "another_checkout_is_pending", "The payment of another offer is still open. Finish it or give it up in your "
                                         "account on the FilterMate Cloud site, then try again."),
    (409, "checkout_payment_pending", CONFIRMING),
    (409, "use_billing_portal_for_existing_subscription",
     "This account already has a subscription. Refresh your account, then open “Manage billing”."),
    (409, "billing_portal_not_available", "This account has no billing page yet."),
    (409, "billing_customer_missing", "This account no longer has a billing page: there is nothing to manage there. A new "
                                      "subscription opens another one."),
    (503, "sales_full", "This offer has no place left for now. Try again later."),
    (409, "customer_mismatch", CHANGING), (409, "checkout_changed", CHANGING), (409, "checkout_expired", CHANGING),
    (409, "plan_change_in_progress", CHANGING), (409, "plan_change_not_available", CHANGING),
    (404, "library_item_missing", "This item is no longer in your Cloud library. Refresh the library."),
    (422, "invalid_library_content", TOO_LARGE), (413, "request_body_too_large", TOO_LARGE), (413, None, TOO_LARGE),
    (429, "rate_limit", "Too many requests for now: try again in a moment."),
    (409, "library_version_conflict", "This item changed on another device. Refresh the library before updating it."),
    (409, "another_code", GENERIC), (403, None, GENERIC),
    (409, ["not", "a code"], GENERIC), (409, {"not": "a code"}, GENERIC), (409, 7, GENERIC)])
def test_a_refusal_of_the_service_says_what_it_is(status, code, words):
    """All read « The service could not complete this request. » (audit of 27/12/2026)."""
    with pytest.raises(account_module.CloudAccountError) as refused:
        account_module._json(types.SimpleNamespace(status=status, content=json.dumps(
            {"error": {"code": code}} if code else {"detail": "a sentence"}).encode()))
    assert str(refused.value) == words


@pytest.mark.parametrize("path, words", [
    ("/v1/library/items", "The Cloud library does not take this name. Give the item a shorter one, on one line and without "
                          "invisible characters (some emoji hold some), then send it again."),
    ("/v1/billing/checkout", GENERIC), ("", GENERIC)])
def test_a_form_refused_speaks_of_a_name_only_for_the_library(path, words):
    """Refused before the service looks at it, it has no code: the body is the one of FastAPI. The same was said of the
    billing and of the session (review of 28/12/2026)."""
    body = json.dumps({"detail": [{"loc": ["body", "name"], "type": "string_too_long"}]}).encode()
    with pytest.raises(account_module.CloudAccountError) as refused:
        account_module._json(types.SimpleNamespace(status=422, content=body), path)
    assert str(refused.value) == words


WITHDRAWN = "You withdrew from this subscription: the agent no longer answers for it."
UNFINISHED = ("The first payment of your subscription is not finished. Go on with it or give it up in your account on the "
              "FilterMate Cloud site.")


@pytest.mark.parametrize("status, words", [
    # The contract is over for the service while Stripe still says active: « its units open with the payment » was said
    (dict(subscription_status="active", plan=None, withdrawn=True), WITHDRAWN),
    (dict(subscription_status="active", plan=None, withdrawn=False), None),
    # The first payment waits in Checkout, which the billing portal does not show
    (dict(subscription_status="incomplete", checkout_pending=True, checkout_available=True), UNFINISHED),
    (dict(subscription_status="none", checkout_processing=True, checkout_available=True), CONFIRMING),
    (dict(subscription_status="incomplete", checkout_processing=True), CONFIRMING)])
def test_what_the_account_waits_for_is_read_before_the_state_of_its_subscription(monkeypatch, status, words):
    said = _said(monkeypatch, status)
    assert said == words if words else said.startswith("The payment of this period of your subscription is not confirmed")


def test_the_usage_of_a_subscription_withdrawn_from_waits_for_no_payment(monkeypatch):
    usage = dict(_trial(), subscription_status="active", withdrawn=True)
    assert _usage_said(monkeypatch, usage)[0] == [WITHDRAWN]


@pytest.mark.parametrize("plans", [None, 3, [None, {"name": "Pro"}, {"code": ["pro"]}]])
def test_a_profile_whose_offers_cannot_be_read_never_breaks_the_page(monkeypatch, plans):
    """Kept as it came, it broke every update of the buttons that followed: a sign-out, a cancel."""
    assert _said(monkeypatch, {"subscription_status": "none", "checkout_available": False, "plans": plans}) == CLOSED


@pytest.mark.parametrize("language, left, amounts, call", [
    ("en_US", "42.5", ("412.50", "500.00", "85.25", "2.25"), "1.2345"),
    ("fr_FR", "42,5", ("412,50", "500,00", "85,25", "2,25"), "1,2345")])
def test_the_plan_goes_by_its_name_and_the_units_by_the_language(monkeypatch, numbers_of, language, left, amounts, call):
    """« essential · 42.5 » was read in French too (audit of 26/12/2026)."""
    numbers_of(language)
    status = {"subscription_status": "active", "plan": "essential", "plans": PLANS, "remaining_units": 42.5}
    assert _said(monkeypatch, status) == f"Subscription: Essentiel · {left} units remaining"
    assert _said(monkeypatch, dict(status, plans=[None, {"code": "pro"}])).startswith("Subscription: essential · ")
    words, calls = _usage_said(monkeypatch, {
        "limit_micro_usd": 5_000_000, "remaining_micro_usd": 4_125_000, "spent_micro_usd": 852_500,
        "reserved_micro_usd": 22_500, "period_ends_at": 1799582400,
        "calls": [{"state": "settled", "charged_amount": 12_345, "reserved_amount": 0, "usage_confirmed": True,
                   "created_at": 1799000000, "model": "claude-haiku-5-5"}]})
    assert words[0] == "{} units available out of {} · {} used · {} reserved".format(*amounts) and calls == [call]


def test_the_account_read_is_kept_and_told_to_the_agent(monkeypatch):
    """The gauge and the menu of the models follow the page of the account, whatever the user read it for."""
    kept, told = [], []
    monkeypatch.setattr(account_module, "remember_service", lambda *said: kept.append(said))
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    monkeypatch.setattr(account_module.QDialog, "exec", lambda dialog: None)
    page, answer = account_module.CloudAccountWidget(lambda: ORIGIN), _trial()
    page.account_read.connect(lambda: told.append(len(kept)))
    monkeypatch.setattr(page, "_account_request", lambda path: answer)
    page.refresh()
    page._usage()
    assert kept == [(ORIGIN, answer, "cloud-session")] * 2 and told == [1, 2]  # kept first: they read what is kept
    page.deleteLater()


@pytest.mark.parametrize("state", ["active", "trialing"])
def test_a_subscription_whose_period_is_not_paid_yet_says_the_payment_is_awaited(monkeypatch, state):
    """The service names no plan until the period is paid: never « New subscriptions are currently closed. »."""
    assert _said(monkeypatch, {"subscription_status": state, "plan": None, "checkout_available": False}) == (
        "The payment of this period of your subscription is not confirmed yet.\n"
        "Its units open with the payment, usually within an hour. Refresh your account then.")


def test_the_usage_window_says_the_same_of_a_period_not_paid_yet(monkeypatch, numbers_of):
    usage = {"subscription_status": "active", "plan": None, "limit_micro_usd": 0, "spent_micro_usd": 0,
             "reserved_micro_usd": 0, "remaining_micro_usd": 0, "calls": []}
    assert _usage_said(monkeypatch, usage)[0][0] == "The payment of this period of your subscription is not confirmed yet."


OUT_OF_SERVICE = ("The agent of FilterMate Cloud is out of service for now. Nothing is wrong on your side. "
                  "Try again later.")


@pytest.mark.parametrize("says", [{}, {"checkout_available": True}, {"checkout_pending": True}])
def test_a_trial_the_service_has_no_model_for_is_said_out_of_service(monkeypatch, numbers_of, says):
    """Without the key of its provider the service announces no unit to answer with, beside a balance that is there."""
    status = _trial(trial_units=0, **says)
    assert _said(monkeypatch, status).splitlines()[-2:] == [LEFT, OUT_OF_SERVICE]
    usage = dict(status, limit_micro_usd=0, spent_micro_usd=0, reserved_micro_usd=0, remaining_micro_usd=0, calls=[])
    assert _usage_said(monkeypatch, usage)[0] == [LEFT, OUT_OF_SERVICE]


def test_a_service_that_announces_no_trial_units_is_not_said_out_of_service(monkeypatch, numbers_of):
    status = _trial()
    del status["trial_units"]
    assert "out of service" not in _said(monkeypatch, status)


@pytest.mark.parametrize("code", [500, 502, 503])
def test_an_error_of_the_service_is_not_put_on_the_account(code):
    reply = types.SimpleNamespace(status=code, content=b"<html>Bad gateway</html>")
    with pytest.raises(account_module.CloudAccountError) as raised:
        account_module._json(reply)
    assert str(raised.value) == ("FilterMate Cloud has a problem on its side (error {}). Nothing is wrong on your side. "
                                 "Try again later.").format(code)


@pytest.mark.parametrize("language, price", [("fr_FR", "9,50"), ("en_US", "9.50")])
def test_the_price_of_an_offer_is_written_in_the_language_of_qgis(monkeypatch, language, price):
    monkeypatch.setattr(account_module, "cloud_ref", lambda origin: "cloud-session")
    before = QtCore.QLocale()
    QtCore.QLocale.setDefault(QtCore.QLocale(language))
    try:
        page = account_module.CloudAccountWidget(lambda: ORIGIN)
        page._status = {"checkout_available": True,
                        "plans": [{"code": "essential", "name": "Essential", "monthly_eur_cents_ex_tax": 950}]}
        page._actions()
        assert page.essential_button.text() == f"Essential · €{price}/month excl. tax"
        page.deleteLater()
    finally:
        QtCore.QLocale.setDefault(before)
