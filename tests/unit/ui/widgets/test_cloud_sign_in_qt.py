# -*- coding: utf-8 -*-
"""The sign-in to FilterMate Cloud from QGIS to the browser and back, on the real network of Qt (PyQt6 or PyQt5,
offscreen): the page of the account and the welcome of AGENT against a service of this computer, a browser that is a
thread, and the authentication database of QGIS as a dict.

Loaded under a private package with ``qgis.PyQt`` pointing at the real Qt for the import only (the root conftest mocks
Qt for the other tests), and ``qgis.core`` mocked.
"""
import base64
import http.client
import http.server
import importlib
import json
import os
import pathlib
import socket
import sys
import threading
import time
import types
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

pytestmark = pytest.mark.unit

try:
    from PyQt6 import QtCore, QtGui, QtNetwork, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    from PyQt5 import QtCore, QtGui, QtNetwork

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_cloud_sign_in_test"


class Direct(QtNetwork.QNetworkProxyFactory):
    def queryProxy(self, _query=None):  # noqa: N802 - Qt name
        return [QtNetwork.QNetworkProxy(QtNetwork.QNetworkProxy.ProxyType.NoProxy)]


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": QtNetwork, "qgis.PyQt.QtXml": MagicMock()}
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
bounded_http = sys.modules[f"{_PKG}.adapters.agent.bounded_http"]
settings_module = sys.modules[f"{_PKG}.adapters.agent.settings"]
Session = account_module.Session
FINISH = "Finish signing in in your browser, then return to QGIS."
FINISH_NEW = FINISH + "\nDid you confirm your e-mail on another device? Cancel, then connect again."
WORKING = "The agent is working: the account changes when it is done."
SIGNED_IN = "You are signed in to FilterMate Cloud"
NOT_SIGNED_IN = "You are not signed in to FilterMate Cloud"
UNREACHABLE = "FilterMate Cloud could not be reached. Check your connection, then try again."
EXPIRED = "Your Cloud session expired. Sign in again."


def turn(until=lambda: False, seconds=5.0):
    """The event loop, until ``until`` says so; what it said last."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        _APP.processEvents()
        time.sleep(0.002)
    return until()


def token(**claims):
    return "head." + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode() + ".sign"


class Service:
    """filtermate.cloud on this computer. ``account`` and ``sid`` are the ones of the next tokens; ``asked`` what it got;
    ``held`` keeps the answers of a path back until it is set."""

    def __init__(self):
        self.asked, self.account, self.sid, self.count = [], "anna", "s1", 0
        self.token_status, self.lasts, self.refresh_lasts = 200, 300, 1800
        self.says = {}  # what its public document says besides its addresses
        self.held = {}
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.issuer = self.origin + "/auth/realms/filtermate"

    def _handler(service):  # noqa: N805 - the handler below has its own self
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):  # noqa: N802 - name of http.server
                service.asked.append((self.path, self.headers.get("Authorization")))
                if self.path in service.held:
                    service.held[self.path].wait(10)
                if self.path == "/v1/me":
                    self.say({"email": "anna@example.test", "subscription_status": "active", "plan": "essential",
                              "remaining_units": 12})
                else:
                    connect = service.issuer + "/protocol/openid-connect"
                    self.say({"api_url": service.origin, "issuer": service.issuer, "client_id": "filtermate-plugin",
                              "authorization_endpoint": connect + "/auth", "token_endpoint": connect + "/token",
                              **service.says})

            def do_POST(self):  # noqa: N802 - name of http.server
                form = {key: values[0] for key, values in parse_qs(
                    self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
                what = self.path.rsplit("/", 1)[1]
                service.asked.append((what, form))
                if what in service.held:
                    service.held[what].wait(10)
                self.say(service.tokens() if what == "token" else {}, service.token_status if what == "token" else 204)

            def say(self, value, status=200):
                data = json.dumps(value).encode() if status != 204 else b""
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:  # QGIS left
                    pass
        return Handler

    def tokens(self):
        self.count += 1
        now = int(time.time())
        return {"token_type": "Bearer", "expires_in": self.lasts,
                "access_token": token(sub=self.account, sid=self.sid, exp=now + self.lasts, n=self.count),
                "refresh_token": token(exp=now + self.refresh_lasts, n=self.count)}

    def session(self, ago=0):
        """A session of the account as QGIS keeps it, opened ``ago`` seconds before now."""
        now = int(time.time()) - ago
        found = account_module.Discovery(self.origin, self.issuer, self.issuer + "/protocol/openid-connect/auth",
                                         self.issuer + "/protocol/openid-connect/token", "filtermate-plugin")
        self.count += 1
        return Session.from_tokens(found, {
            "token_type": "Bearer", "expires_in": self.lasts,
            "access_token": token(sub=self.account, sid=self.sid, exp=now + self.lasts, n=self.count),
            "refresh_token": token(exp=now + self.refresh_lasts, n=self.count)}, now=now)

    def of(self, what):
        """The forms posted to ``what``, or a line for each reading of it."""
        return [form or asked for asked, form in self.asked if asked == what]

    def close(self):
        for event in self.held.values():
            event.set()
        self.server.shutdown()
        self.server.server_close()


class Browser:
    """Opens the page of the sign-in (its address in ``pages``); ``comes_back`` as the identity service sends it back."""

    def __init__(self):
        self.pages = []

    def __call__(self, url):
        self.pages.append(url.toString())
        return True

    def port(self, page=-1):
        return urlsplit(parse_qs(urlsplit(self.pages[page]).query)["redirect_uri"][0]).port

    def comes_back(self, page=-1, **answer):
        answer.setdefault("state", parse_qs(urlsplit(self.pages[page]).query)["state"][0])
        port, got = self.port(page), types.SimpleNamespace(status=None, headers={}, page="", failed=None, done=False)

        def ask():
            try:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                connection.request("GET", "/?" + urlencode(answer))
                reply = connection.getresponse()
                got.status, got.headers, got.page = reply.status, dict(reply.getheaders()), reply.read().decode("utf-8")
            except (OSError, http.client.HTTPException) as exc:
                got.failed = exc
            got.done = True
        threading.Thread(target=ask, daemon=True).start()
        return got


class Store:
    """The authentication database: the sessions by reference, and the reference of each service."""

    def __init__(self):
        self.keys, self.refs, self.locked, self.made, self.on_store = {}, {}, False, 0, None
        self.damaged = set()  # the entries that cannot be read, the database open

    def cloud_ref(self, origin):
        return self.refs.get(origin, "")

    def set_cloud_ref(self, origin, ref):
        self.refs[origin] = ref

    def read_key(self, ref):
        if self.locked:
            raise settings_module.KeyStoreError("The QGIS authentication database is locked.")
        if ref in self.damaged:
            raise settings_module.KeyStoreError("The stored key could not be read.")
        return self.keys.get(ref, "")

    def key_store_open(self):
        return not self.locked

    def key_in_reach(self, ref):
        return "" if self.locked or ref in self.damaged else self.keys.get(ref, "")

    def store_key(self, key, ref=""):
        if self.on_store is not None:
            self.on_store()
        if ref not in self.keys:
            self.made += 1
            ref = f"ref{self.made}"
        self.keys[ref] = key
        return ref

    def delete_own_key(self, ref):
        return self.keys.pop(ref, None) is not None


@pytest.fixture
def cloud(monkeypatch):
    """The service, the browser and the store, and the pages of the account made on them (``page()``)."""
    made = types.SimpleNamespace(service=Service(), browser=Browser(), store=Store(), pages=[], alerts=[], window=None)
    for name in ("cloud_ref", "set_cloud_ref", "read_key", "key_in_reach", "key_store_open", "store_key",
                 "delete_own_key"):
        monkeypatch.setattr(account_module, name, getattr(made.store, name), raising=False)
    monkeypatch.setattr(bounded_http, "_qgis_proxy_factory", Direct)
    monkeypatch.setattr(account_module, "_qgis_proxy_factory", Direct)
    monkeypatch.setattr(account_module, "QgsApplication", types.SimpleNamespace(locale=lambda: "fr"), raising=False)
    monkeypatch.setattr(QtWidgets.QApplication, "activeWindow", staticmethod(lambda: made.window))
    monkeypatch.setattr(QtWidgets.QApplication, "alert", staticmethod(lambda widget, *_ms: made.alerts.append(widget)))
    made.before, made.changed = [], []
    made.works = False  # the agent works under the account kept

    def page(before_change=lambda origin: True, session=None):
        if session is not None:
            made.store.set_cloud_ref(made.service.origin, made.store.store_key(session.serialize()))
        widget = account_module.CloudAccountWidget(
            lambda: made.service.origin, None, lambda origin: made.before.append(origin) or before_change(origin),
            lambda origin: made.works)
        widget.login.browser = made.browser
        widget.account_changed.connect(lambda: made.changed.append(True))
        made.pages.append(widget)
        return widget

    made.page = page
    yield made
    for widget in made.pages:
        try:
            widget.close_account_page()
            widget.deleteLater()
        except RuntimeError:  # gone with its parent
            pass
    made.service.close()
    turn(seconds=0.02)
    account_module._Renewal.under_way.clear()  # left by a test that failed, the next ones would wait for it forever


def open_page(cloud, page):
    """Connect FilterMate: ``page`` waits for the browser, its page open there."""
    seen = len(cloud.browser.pages)
    page.connect_button.click()
    assert turn(lambda: len(cloud.browser.pages) > seen), page.note.text()
    return page


def kept(cloud, ref=None):
    ref = ref or cloud.store.cloud_ref(cloud.service.origin)
    return Session.load(cloud.store.keys[ref], cloud.service.origin) if ref else None


# --- the page of the browser says how the sign-in ended ---------------------------------------------------------------

def test_the_browser_is_told_of_the_success_once_the_session_is_kept_and_not_before(cloud):
    page = open_page(cloud, cloud.page())
    cloud.service.held["token"] = threading.Event()
    at_store = []
    cloud.store.on_store = lambda: at_store.append(turn(lambda: back.done, 0.4))  # what was announced has time to come
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: cloud.service.of("token"))
    assert not turn(lambda: back.done, 0.3)  # the code is being exchanged: nothing is announced yet
    assert not page.login.server.isListening() and page.login.active
    cloud.service.held["token"].set()
    assert turn(lambda: back.done)
    assert at_store == [False]
    assert back.status == 200 and SIGNED_IN in back.page and 'class="done"' in back.page
    assert '<html lang="fr">' in back.page and "You can close this page and return to QGIS." in back.page
    assert kept(cloud) is not None and cloud.changed == [True]
    assert turn(lambda: page.read)  # and the account was read


def test_a_session_that_qgis_cannot_keep_is_never_announced_as_a_success(cloud):
    page = open_page(cloud, cloud.page())

    def locked():
        raise settings_module.KeyStoreError("The QGIS authentication database is locked.")
    cloud.store.on_store = locked
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done)
    assert NOT_SIGNED_IN in back.page and "authentication database is locked" in back.page
    assert 'class="stopped"' in back.page and page.note.text() == "The QGIS authentication database is locked."
    assert kept(cloud) is None and not cloud.changed
    assert turn(lambda: cloud.service.of("logout"))  # opened for nothing: it would last for weeks at the service


def test_qgis_asking_its_master_password_sends_the_browser_back_to_it(cloud):
    """The question is behind the browser, whose page said nothing until it was answered."""
    page = open_page(cloud, cloud.page())
    seen = []

    def asked():  # the dialog of QGIS: an event loop
        assert turn(lambda: back.done)
        seen.append((back.page, kept(cloud), list(cloud.alerts)))
    cloud.store.on_store = asked
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: page.read, 8)
    shown, session, alerts = seen[0]
    assert "Return to QGIS to finish signing in" in shown and "master password" in shown and 'class="waiting"' in shown
    assert SIGNED_IN not in shown and session is None and alerts == [None]
    assert kept(cloud) is not None and "anna@example.test" in page.note.text()


@pytest.mark.parametrize("answer", [[], None, "x", {"token_type": None}, {"token_type": "Bearer"}])
def test_an_answer_that_is_no_session_ends_the_sign_in(cloud, answer):
    page = open_page(cloud, cloud.page())
    cloud.service.tokens = lambda: answer
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done) and NOT_SIGNED_IN in back.page
    assert not page.login.active and page.note.text() == "The identity service returned an invalid answer."


def test_an_exchange_the_service_refuses_is_said_in_the_browser_and_in_qgis(cloud):
    page = open_page(cloud, cloud.page())
    cloud.service.token_status = 400
    back = cloud.browser.comes_back(code="good")
    words = "Sign-in could not be completed. Check your connection and try again."
    assert turn(lambda: back.done)
    assert NOT_SIGNED_IN in back.page and words in back.page and page.note.text() == words
    assert not page.login.active and kept(cloud) is None


def test_an_error_of_the_identity_service_gives_a_page_and_ends_the_wait(cloud):
    page = open_page(cloud, cloud.page())
    back = cloud.browser.comes_back(error="server_error", error_description="<b>internal</b>")
    words = "The sign-in was not completed in the browser. Connect again."
    assert turn(lambda: back.done and not page.login.active)
    assert back.status == 200 and NOT_SIGNED_IN in back.page and words in back.page and "internal" not in back.page
    assert page.note.text() == words and page.connect_button.isEnabled() and page.cancel_button.isHidden()
    assert not page.login.server.isListening() and not cloud.service.of("token")


def test_refused_in_the_browser_the_sign_in_is_cancelled_with_a_page(cloud):
    page = open_page(cloud, cloud.page())
    back = cloud.browser.comes_back(error="access_denied")
    assert turn(lambda: back.done)
    assert back.status == 200 and "Sign-in cancelled" in back.page and 'class="stopped"' in back.page
    assert not page.login.active and not cloud.service.of("token") and FINISH not in page.note.text()


# --- fifteen minutes, one return, its own state -----------------------------------------------------------------------

def test_the_wait_is_of_fifteen_minutes_from_the_browser_and_says_what_to_do_when_it_passes(cloud):
    page, document = cloud.page(), "/.well-known/filtermate-agent"
    cloud.service.held[document] = threading.Event()
    page.connect_button.click()
    assert turn(lambda: cloud.service.of(document))
    assert not page.login.timer.isActive() and page.login.flow is None  # the service is slow: no browser yet
    cloud.service.held[document].set()
    assert turn(lambda: cloud.browser.pages)
    assert page.login.timer.isActive() and page.login.timer.interval() == 900_000
    page.login.timer.timeout.emit()
    assert page.note.text() == (
        "Sign-in timed out. If you created your account meanwhile, it may already exist: connect with it.")
    assert not page.login.active and not page.login.server.isListening() and page.connect_button.isEnabled()


def test_a_return_that_is_not_the_one_waited_for_changes_nothing_and_only_one_is_taken(cloud):
    page = open_page(cloud, cloud.page())
    for answer in ({"state": "wrong", "code": "stolen"}, {"state": "wrong", "error": "access_denied"}):
        stray = cloud.browser.comes_back(**answer)
        assert turn(lambda: stray.done)
        assert stray.status == 400 and "QGIS is not waiting for this page" in stray.page
        assert page.login.active and page.login.server.isListening() and page.note.text() == FINISH_NEW
    back, port = cloud.browser.comes_back(code="good"), cloud.browser.port()
    assert turn(lambda: back.done) and SIGNED_IN in back.page
    again = cloud.browser.comes_back(code="again")
    assert turn(lambda: again.done)
    assert again.failed is not None  # nothing listens any more
    assert [form["code"] for form in cloud.service.of("token")] == ["good"]
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


def test_only_this_computer_is_listened_to(cloud):
    page = open_page(cloud, cloud.page())
    assert page.login.server.serverAddress().toString() == "127.0.0.1" and page.login.server.serverPort() > 1024


def test_a_return_after_a_cancel_keeps_nothing(cloud):
    page = open_page(cloud, cloud.page())
    page.cancel_button.click()
    assert not page.login.active and page.cancel_button.isHidden() and FINISH not in page.note.text()
    back = cloud.browser.comes_back(code="late")
    assert turn(lambda: back.done)
    assert back.failed is not None and not cloud.service.of("token") and kept(cloud) is None


def test_cancelled_while_the_code_is_exchanged_nothing_is_kept_and_the_browser_says_so(cloud):
    page = open_page(cloud, cloud.page())
    cloud.service.held["token"] = threading.Event()
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: cloud.service.of("token"))
    page.cancel_button.click()
    cloud.service.held["token"].set()
    assert turn(lambda: back.done) and "Sign-in cancelled" in back.page
    assert turn(lambda: cloud.service.of("logout"))  # the service had opened it all the same
    assert kept(cloud) is None and not cloud.changed and not page.login.active


@pytest.mark.parametrize("sid, closed", [("s1", False), ("s2", True)])
def test_a_session_opened_too_late_is_closed_unless_the_sign_in_that_follows_has_the_same(cloud, sid, closed):
    """« Cancel » on a slow exchange, then a sign-in in the same browser: one session for the service."""
    page = open_page(cloud, cloud.page())
    slow = cloud.service.held["token"] = threading.Event()
    cloud.browser.comes_back(code="slow")
    assert turn(lambda: cloud.service.of("token"))
    page.cancel_button.click()
    del cloud.service.held["token"]
    open_page(cloud, page)
    slow.set()
    assert turn(lambda: page.login.unkept)
    late = page.login.unkept[0].refresh_token
    turn(seconds=0.1)
    assert not cloud.service.of("logout")  # not known yet: the browser is waited for
    cloud.service.sid = sid
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done and page.read) and SIGNED_IN in back.page
    turn(lambda: cloud.service.of("logout"), 5 if closed else 0.3)
    assert [form["refresh_token"] for form in cloud.service.of("logout")] == ([late] if closed else [])
    assert not page.login.unkept


def test_the_page_closed_before_its_answer_does_not_stop_the_sign_in(cloud):
    page = open_page(cloud, cloud.page())
    cloud.service.held["token"] = threading.Event()
    query = parse_qs(urlsplit(cloud.browser.pages[-1]).query)
    port = cloud.browser.port()
    tab = socket.create_connection(("127.0.0.1", port), timeout=5)
    tab.sendall(f"GET /?{urlencode({'state': query['state'][0], 'code': 'good'})} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n\r\n".encode())
    assert turn(lambda: cloud.service.of("token"))
    tab.close()
    turn(seconds=0.1)
    cloud.service.held["token"].set()
    assert turn(lambda: page.read) and kept(cloud) is not None


def test_opened_again_it_is_the_same_sign_in_and_the_first_page_stays_good(cloud):
    page = open_page(cloud, cloud.page())
    page.login.timer.start(1000)
    page.login.flow.created_at -= 1000  # opened first more than fifteen minutes ago
    assert page.login.open_again() is True
    assert cloud.browser.pages[0] == cloud.browser.pages[1]  # the same port, state and challenge
    assert page.login.timer.interval() == 900_000
    back = cloud.browser.comes_back(page=0, code="good")
    assert turn(lambda: back.done) and SIGNED_IN in back.page
    assert page.login.open_again() is False  # over: there is no page to open
    assert len(cloud.browser.pages) == 2


def test_opened_again_a_sign_up_leads_to_the_sign_in(cloud):
    """The account may have been created meanwhile, its e-mail confirmed on the phone: not the form once more."""
    page = cloud.page()
    page.register_button.click()
    assert turn(lambda: cloud.browser.pages) and page.login.open_again()
    first, second = (parse_qs(urlsplit(address).query) for address in cloud.browser.pages)
    assert first.pop("prompt") == ["create"] and first == second


def test_a_page_the_identity_service_let_expire_leaves_the_other_one_good(cloud):
    page = open_page(cloud, cloud.page())
    page.login.open_again()
    stale = cloud.browser.comes_back(page=0, error="temporarily_unavailable",
                                     error_description="authentication_expired")
    assert turn(lambda: stale.done)
    assert NOT_SIGNED_IN in stale.page and "The sign-in was not completed in the browser. Connect again." in stale.page
    assert page.login.active and page.login.server.isListening() and page.note.text() == FINISH_NEW
    back = cloud.browser.comes_back(page=1, code="good")
    assert turn(lambda: back.done and page.read) and SIGNED_IN in back.page


def test_silent_connections_are_counted_and_cut(cloud, monkeypatch):
    monkeypatch.setattr(account_module, "CALLER_SECONDS", 1)
    page = open_page(cloud, cloud.page())
    port, silent = cloud.browser.port(), []
    for _number in range(account_module.MAX_CALLERS):
        silent.append(socket.create_connection(("127.0.0.1", port), timeout=5))
    assert turn(lambda: len(page.login.buffers) == account_module.MAX_CALLERS)
    refused = cloud.browser.comes_back(code="one too many")
    assert turn(lambda: refused.done) and refused.failed is not None
    assert turn(lambda: not page.login.buffers) and page.login.active  # cut: they sent nothing
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done) and SIGNED_IN in back.page
    for one in silent:
        one.close()


@pytest.mark.parametrize("announced, asked", [
    (None, "openid profile email"), ("openid profile email offline_access", "openid profile email offline_access"),
    ("openid admin", "openid profile email")])
def test_the_session_that_lasts_is_asked_for_where_the_service_offers_it(cloud, announced, asked):
    cloud.service.says = {} if announced is None else {"scope": announced}
    open_page(cloud, cloud.page())
    assert parse_qs(urlsplit(cloud.browser.pages[-1]).query)["scope"] == [asked]


# --- the same account, another account --------------------------------------------------------------------------------

def _sign_in(cloud, page):
    open_page(cloud, page)
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done and page.read), page.note.text()
    return back


def test_signed_in_again_to_the_same_account_its_conversation_goes_on(cloud):
    old = cloud.service.session(ago=7200)
    page = cloud.page(session=old)
    ref = cloud.store.cloud_ref(cloud.service.origin)
    back = _sign_in(cloud, page)
    assert SIGNED_IN in back.page and parse_qs(urlsplit(cloud.browser.pages[-1]).query)["prompt"] == ["login"]
    assert cloud.store.cloud_ref(cloud.service.origin) == ref and list(cloud.store.keys) == [ref]
    assert cloud.before == []  # nothing archived, emptied nor forgotten
    assert kept(cloud).access_token != old.access_token and cloud.changed == [True]
    turn(seconds=0.1)
    assert not cloud.service.of("logout")  # one session for the service, the one just opened
    assert page.connect_button.text() == "Change account" and "anna@example.test" in page.note.text()


def test_the_same_account_in_another_browser_closes_the_session_it_replaces(cloud):
    old = cloud.service.session()
    page = cloud.page(session=old)
    cloud.service.sid = "s2"
    _sign_in(cloud, page)
    assert turn(lambda: cloud.service.of("logout"))
    assert [form["refresh_token"] for form in cloud.service.of("logout")] == [old.refresh_token]
    assert cloud.before == [] and kept(cloud).refresh_token != old.refresh_token


def test_another_account_archives_the_conversation_and_closes_the_session_of_before(cloud):
    old = cloud.service.session()
    page = cloud.page(session=old)
    ref = cloud.store.cloud_ref(cloud.service.origin)
    cloud.service.account, cloud.service.sid = "bernard", "s2"
    cloud.service.held["logout"] = threading.Event()  # the service is slow, or the network missing: nobody waits
    _sign_in(cloud, page)
    assert cloud.before == [cloud.service.origin] and cloud.changed == [True]
    new = cloud.store.cloud_ref(cloud.service.origin)
    assert new != ref and list(cloud.store.keys) == [new]
    assert turn(lambda: cloud.service.of("logout"))
    assert cloud.service.of("logout") == [{"client_id": "filtermate-plugin", "refresh_token": old.refresh_token}]
    assert page.connect_button.isEnabled() and not page.busy


@pytest.mark.parametrize("claims", [{}, {"sub": "bernard"}])
def test_a_session_whose_account_or_number_is_not_known_is_another_account_and_never_closed_by_mistake(cloud, claims):
    """Tokens that do not say: as before, a new conversation; closing the old session could close the new one."""
    page = cloud.page(session=cloud.service.session())
    cloud.service.tokens = lambda: {"token_type": "Bearer", "expires_in": 300, "access_token": token(**claims),
                                    "refresh_token": "opaque"}
    _sign_in(cloud, page)
    turn(seconds=0.1)
    assert cloud.before == [cloud.service.origin] and not cloud.service.of("logout")


def test_a_conversation_that_cannot_be_closed_keeps_the_account_and_its_session(cloud):
    old = cloud.service.session()
    page = cloud.page(before_change=lambda origin: False, session=old)
    cloud.service.account, cloud.service.sid = "bernard", "s2"
    open_page(cloud, page)
    back = cloud.browser.comes_back(code="good")
    words = "The current conversation could not be closed. Try again."
    assert turn(lambda: back.done)
    assert NOT_SIGNED_IN in back.page and words in back.page and page.note.text() == words
    assert turn(lambda: cloud.service.of("logout"))
    assert len(cloud.service.of("logout")) == 1 and cloud.service.of("logout")[0]["refresh_token"] != old.refresh_token
    assert kept(cloud) == old and not cloud.changed


# --- another account while the agent works ----------------------------------------------------------------------------

def _held_back(cloud):
    """Signed in to another account while the agent works: (the page, the session of before, what the browser got)."""
    old = cloud.service.session()
    page = cloud.page(session=old)
    cloud.works = True
    cloud.service.account, cloud.service.sid = "bernard", "s2"
    open_page(cloud, page)
    page.login.recheck.setInterval(3_600_000)  # asked again by the test
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done and page.login.session is not None)
    return page, old, back


def test_another_account_waits_for_the_end_of_the_request_and_nothing_is_lost(cloud):
    page, old, back = _held_back(cloud)
    assert "Return to QGIS to finish signing in" in back.page and WORKING in back.page and SIGNED_IN not in back.page
    assert page.note.text() == WORKING and not page.cancel_button.isHidden() and not page.connect_button.isEnabled()
    for works in (True, False, True, False):  # the request ends, a message queued goes, and ends
        cloud.works = works
        page.login._hold_again()
        assert page.login.active and page.login.recheck.isActive()
    assert kept(cloud) == old and cloud.before == [] and not cloud.changed
    page.login._hold_again()
    assert turn(lambda: page.read) and not page.login.active
    assert cloud.before == [cloud.service.origin] and cloud.changed == [True]
    assert turn(lambda: cloud.service.of("logout"))
    assert [form["refresh_token"] for form in cloud.service.of("logout")] == [old.refresh_token]
    assert kept(cloud).refresh_token != old.refresh_token and len(cloud.service.of("token")) == 1


def test_it_ends_by_itself(cloud):
    page, _old, _back = _held_back(cloud)
    cloud.works = False
    page.login.recheck.start(10)
    page.login.recheck.setInterval(10)
    assert turn(lambda: page.read) and not page.login.active and cloud.before == [cloud.service.origin]


def test_the_same_account_does_not_wait(cloud):
    page = cloud.page(session=cloud.service.session())
    cloud.works = True
    _sign_in(cloud, page)
    assert cloud.before == [] and cloud.changed == [True] and not page.login.active


@pytest.mark.parametrize("known, closed", [(True, True), (False, False)])
def test_cancelled_while_it_waits_the_new_session_is_closed_and_the_former_kept(cloud, monkeypatch, known, closed):
    """Not when the session kept does not say which one it is for the service: it may be the same."""
    if not known:
        monkeypatch.setattr(cloud.service, "sid", None)
    page, old, _back = _held_back(cloud)
    new = page.login.session
    page.cancel_button.click()
    turn(lambda: cloud.service.of("logout"), 3 if closed else 0.3)
    assert [form["refresh_token"] for form in cloud.service.of("logout")] == ([new.refresh_token] if closed else [])
    assert kept(cloud) == old and cloud.before == [] and not cloud.changed
    assert not page.login.active and not page.login.recheck.isActive() and page.note.text() != WORKING


def test_a_session_that_ends_while_it_waits_never_takes_the_place_of_the_one_in_use(cloud):
    page, old, _back = _held_back(cloud)
    page.login.session = cloud.service.session(ago=7200)
    cloud.works = False
    page.login._hold_again()
    assert not page.login.active and kept(cloud) == old and cloud.before == []
    assert page.note.text().startswith("Sign-in timed out.")


def test_another_address_set_up_during_the_exchange_closes_the_session(cloud):
    page = open_page(cloud, cloud.page())
    cloud.service.held["token"] = threading.Event()
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: cloud.service.of("token"))
    page._origin = lambda: "https://filtermate.cloud"
    cloud.service.held["token"].set()
    assert turn(lambda: back.done and cloud.service.of("logout")) and NOT_SIGNED_IN in back.page
    assert kept(cloud) is None and not cloud.changed


def test_the_master_password_refused_puts_nothing_away_and_closes_nothing_it_cannot_tell_apart(cloud):
    old = cloud.service.session()
    page = cloud.page(session=old)
    cloud.service.account, cloud.service.sid = "bernard", "s2"
    open_page(cloud, page)
    cloud.store.locked = True
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done) and "authentication database is locked" in back.page
    turn(seconds=0.2)
    assert cloud.before == [] and not cloud.changed and not cloud.service.of("logout")
    cloud.store.locked = False
    assert kept(cloud) == old


def test_a_former_session_that_cannot_be_read_keeps_nobody_from_signing_in(cloud):
    page = cloud.page(session=cloud.service.session())
    ref = cloud.store.cloud_ref(cloud.service.origin)
    cloud.store.damaged.add(ref)
    _sign_in(cloud, page)
    assert cloud.store.cloud_ref(cloud.service.origin) != ref and cloud.before == [cloud.service.origin]


def test_signing_out_still_closes_the_session_at_the_service(cloud):
    old = cloud.service.session()
    page = cloud.page(session=old)
    page.remove_button.click()
    assert [form["refresh_token"] for form in cloud.service.of("logout")] == [old.refresh_token]
    assert page.note.text() == "Signed out of FilterMate Cloud." and not cloud.store.keys


# --- a session being renewed ------------------------------------------------------------------------------------------

def _values(cloud):
    origin = cloud.service.origin
    return types.SimpleNamespace(target=origin, authcfg=cloud.store.cloud_ref(origin))


def test_a_request_sent_while_the_page_renews_the_session_waits_for_it(cloud):
    """The request runs in an event loop above the one of the page, which cannot go on before it."""
    page = cloud.page(session=cloud.service.session(ago=600))
    source = account_module.access_token_source(_values(cloud))
    got = []

    def ask():
        try:
            got.append(source())
        except ValueError as exc:
            got.append(exc)
    cloud.service.held["token"] = threading.Event()
    QtCore.QTimer.singleShot(0, ask)
    QtCore.QTimer.singleShot(0, ask)
    QtCore.QTimer.singleShot(150, cloud.service.held["token"].set)
    assert page.refresh() is True
    assert turn(lambda: len(got) == 2)
    assert got == [kept(cloud).access_token] * 2 and len(cloud.service.of("token")) == 1
    assert not account_module._Renewal.under_way


def test_stop_ends_the_wait_of_the_chat_never_the_renewal_the_page_waits_for(cloud):
    old = cloud.service.session(ago=600)
    page = cloud.page(session=old)
    got = []

    def ask():
        with bounded_http.owned_by("chat"):
            try:
                got.append(account_module.refreshed_secret(_values(cloud), old.serialize()))
            except ValueError as exc:
                got.append(str(exc))
    cloud.service.held["token"] = threading.Event()
    QtCore.QTimer.singleShot(0, ask)
    QtCore.QTimer.singleShot(100, lambda: bounded_http.abort_active("chat"))
    QtCore.QTimer.singleShot(200, cloud.service.held["token"].set)
    assert page.refresh() is True  # the page got its session, and the account
    assert got == ["Stopped."]
    assert kept(cloud).refresh_token != old.refresh_token and len(cloud.service.of("token")) == 1


def test_stop_never_cuts_the_renewal_the_chat_started(cloud):
    """Cut, the refresh token may be spent, and its successor lost: the user would have to sign in again."""
    old = cloud.service.session(ago=600)
    cloud.page(session=old)
    cloud.service.held["token"] = threading.Event()
    QtCore.QTimer.singleShot(100, lambda: bounded_http.abort_active("chat"))
    with bounded_http.owned_by("chat"), pytest.raises(ValueError) as said:
        account_module.refreshed_secret(_values(cloud), old.serialize())
    assert str(said.value) == "Stopped." and said.value.stopped is True  # nothing failed: the chat says no error
    assert kept(cloud) == old and account_module._Renewal.under_way
    cloud.service.held["token"].set()
    assert turn(lambda: not account_module._Renewal.under_way)
    assert kept(cloud).refresh_token != old.refresh_token and len(cloud.service.of("token")) == 1


def test_a_renewal_that_cannot_leave_is_waited_for_by_nobody(cloud, monkeypatch):
    old = cloud.service.session(ago=600)
    cloud.page(session=old)

    def broken(*_args, **_kwargs):
        raise RuntimeError("no network at all")
    with monkeypatch.context() as patched:
        patched.setattr(account_module, "fetch_later", broken)
        with pytest.raises(RuntimeError):
            account_module.refreshed_secret(_values(cloud), old.serialize())
    assert not account_module._Renewal.under_way
    assert account_module.refreshed_secret(_values(cloud), old.serialize()) != old.serialize()  # the next one leaves


@pytest.mark.parametrize("status, words", [(400, EXPIRED), (503, None)])
def test_a_renewal_that_fails_says_the_same_to_all_who_wait(cloud, status, words):
    old = cloud.service.session(ago=600)
    page = cloud.page(session=old)
    cloud.service.token_status = status
    got = []

    def ask():
        try:
            account_module.refreshed_secret(_values(cloud), old.serialize())
        except ValueError as exc:
            got.append(exc)
    QtCore.QTimer.singleShot(0, ask)
    assert page.refresh() is False and turn(lambda: got)
    assert len(cloud.service.of("token")) == 1 and str(got[0]) == page.note.text()
    if words:
        assert page.note.text() == words and page.connect_button.text() == "Reconnect"
    assert kept(cloud) == old and not account_module._Renewal.under_way  # the next one may be asked


def test_signed_in_again_while_the_former_session_is_renewed_the_new_one_is_used(cloud):
    old = cloud.service.session(ago=600)
    cloud.page(session=old)
    ref, new = cloud.store.cloud_ref(cloud.service.origin), cloud.service.session()
    QtCore.QTimer.singleShot(0, lambda: cloud.store.store_key(new.serialize(), ref))
    assert account_module.refreshed_secret(_values(cloud), old.serialize()) == new.serialize()
    assert kept(cloud) == new


def test_the_account_changed_while_its_session_is_renewed_keeps_nothing(cloud):
    old = cloud.service.session(ago=600)
    cloud.page(session=old)
    values = _values(cloud)
    QtCore.QTimer.singleShot(0, lambda: cloud.store.set_cloud_ref(cloud.service.origin, "another"))
    with pytest.raises(account_module.ReconnectRequired):
        account_module.refreshed_secret(values, old.serialize())
    assert cloud.store.keys == {values.authcfg: old.serialize()}


# --- without a network, and a session that is over --------------------------------------------------------------------

@pytest.mark.parametrize("ago", [0, 600])
def test_without_a_network_the_page_speaks_of_the_connection_not_of_the_account(cloud, ago):
    """With a token still good, then with one to renew first."""
    page = cloud.page(session=cloud.service.session(ago=ago))
    cloud.service.close()
    assert page.refresh() is False
    assert page.note.text() == UNREACHABLE and page.connect_button.text() == "Change account"
    for button in (page.usage_button, page.manage_button):
        page.note.clear()
        page._status = {"portal_available": True}
        page._actions()
        button.click()
        assert page.note.text() == UNREACHABLE, button.text()


def test_reconnect_is_offered_before_anything_failed(cloud):
    page = cloud.page(session=cloud.service.session(ago=7200))
    page.destination_changed()
    assert page.connect_button.text() == "Reconnect" and page.expired and page.note.text() == EXPIRED
    assert not page.usage_button.isEnabled()
    page.show()
    page.refresh_when_open()
    page.hide()
    assert not cloud.service.asked  # by its own dates: nothing was asked
    _sign_in(cloud, page)
    assert page.connect_button.text() == "Change account" and page.usage_button.isEnabled()


def test_a_session_that_only_needs_renewing_or_that_is_out_of_reach_is_not_said_expired(cloud):
    page = cloud.page(session=cloud.service.session(ago=600))
    page.destination_changed()
    assert page.connect_button.text() == "Change account" and page.refresh_button.isEnabled()


def test_the_master_password_is_never_asked_for_the_name_of_a_button(cloud, monkeypatch):
    """On the real reading of the settings, against the authentication manager of QGIS as an object."""
    page = cloud.page(session=cloud.service.session(ago=7200))
    asked, given = [], [False]
    monkeypatch.setattr(settings_module, "QgsApplication", types.SimpleNamespace(authManager=lambda: types.SimpleNamespace(
        isDisabled=lambda: False, masterPasswordIsSet=lambda: given[0], configIds=lambda: list(cloud.store.keys),
        setMasterPassword=lambda _verify: asked.append(given[0]) or True,
        loadAuthenticationConfig=lambda ref, config, _full: (True, types.SimpleNamespace(
            config=lambda _field: cloud.store.keys[ref])))))
    monkeypatch.setattr(account_module, "key_in_reach", settings_module.key_in_reach)
    page._actions()
    assert page.connect_button.text() == "Change account" and asked == [] and not settings_module.key_store_open()
    given[0] = True  # the user gave it for something else: the session is read, and is over
    page._actions()
    assert page.connect_button.text() == "Reconnect" and False not in asked and settings_module.key_store_open()


def test_a_clock_put_right_since_the_sign_in_leaves_the_account_to_be_read_again(cloud):
    """Two hours late at the sign-in (Windows and Linux on one computer): the dates of the session say it is over."""
    page = cloud.page(session=cloud.service.session())
    session = kept(cloud)
    ref = cloud.store.cloud_ref(cloud.service.origin)
    cloud.store.keys[ref] = Session(**dict(session.__dict__, expires_at=session.expires_at - 7200)).serialize()
    page._actions()
    assert page.connect_button.text() == "Reconnect" and page.refresh_button.isEnabled()
    page.refresh_button.click()
    assert page.read and page.connect_button.text() == "Change account" and page.usage_button.isEnabled()
    cloud.service.token_status = 400  # over for good: the service says so, and it is no longer asked
    cloud.store.keys[ref] = cloud.service.session(ago=7200).serialize()
    page._actions()
    page.refresh_button.click()
    assert page.note.text() == EXPIRED and not page.refresh_button.isEnabled()


@pytest.mark.parametrize("button", ["usage_button", "manage_button"])
def test_the_settings_closed_before_the_answer_open_nothing(cloud, monkeypatch, button):
    page, opened = cloud.page(session=cloud.service.session()), []
    monkeypatch.setattr(account_module.QDialog, "exec", lambda dialog: opened.append(dialog))
    monkeypatch.setattr(account_module, "QDesktopServices", types.SimpleNamespace(
        openUrl=lambda url: opened.append(url) or True))
    answer = {"url": "https://billing.stripe.com/p", "limit_micro_usd": 0, "spent_micro_usd": 0,
              "reserved_micro_usd": 0, "remaining_micro_usd": 0, "calls": []}
    closing = [True]

    def request(_path, _body=None):
        if closing:  # while the answer is waited for
            page.take_back(page._origin)
        return answer
    monkeypatch.setattr(page, "_account_request", request)
    page._status = {"portal_available": True}
    page._actions()
    getattr(page, button).click()
    assert opened == []
    closing.clear()
    page.lend(page._origin)  # open again: the same button opens it
    page._status = {"portal_available": True}
    page._actions()
    getattr(page, button).click()
    assert len(opened) == 1, page.note.text()


# --- the settings closed while the browser is open --------------------------------------------------------------------

@pytest.fixture
def agent(cloud, monkeypatch):
    """The panel, the welcome and the settings around the page of the account, as the controller ties them."""
    store = {}
    monkeypatch.setattr(panel_module, "QSettings", lambda: types.SimpleNamespace(
        value=lambda key, default="", **_kw: store.get(key, default), setValue=store.__setitem__))
    qt_svg = importlib.import_module(QtWidgets.__package__ + ".QtSvg")
    for name, module in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets), ("QtSvg", qt_svg)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, module)
    panel = panel_module.AgentPanel()
    panel.set_ready(False, "")
    panel.resize(380, 900)
    panel.show()
    chat = types.SimpleNamespace(
        panel=panel, _settings_open=False, cloud_origin=lambda: cloud.service.origin, sent=[], refreshed=[],
        welcome_moment=lambda: (cloud.service.origin, chat._settings_open), has_vector_layer=lambda: True,
        send_on_cloud=lambda origin, text, holds=None: (chat.sent.append(text) or True, ""),
        chat_busy=lambda: cloud.works,
        _refresh_ready=lambda: chat.refreshed.append(True))
    welcome = welcome_module.WelcomeCloud(chat, account_factory=cloud.page)
    panel.try_cloud_requested.connect(welcome.try_it)
    panel.cancel_cloud_requested.connect(welcome.cancel)
    boxes = []

    def settings():
        """The dialog of the settings, opened on its Cloud account page as ``_settings_dialog`` does."""
        chat._settings_open = True
        dialog = panel_module.AgentSettingsDialog(
            settings_module.AgentSettings(base_url=cloud.service.origin), settings_module.target_of, panel,
            cloud_account=welcome.account())
        dialog.select_tab("cloud")
        dialog.show()
        boxes.append(dialog)

        def close(how="reject"):
            getattr(dialog, how)()
            chat._settings_open = False
            welcome.settings_closed()
            dialog.deleteLater()
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        return types.SimpleNamespace(dialog=dialog, close=close)

    yield types.SimpleNamespace(panel=panel, chat=chat, welcome=welcome, settings=settings)
    welcome.close()
    panel.close()
    panel.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("how", ["accept", "reject"])
def test_a_sign_in_goes_on_once_the_settings_are_closed_and_its_end_is_kept_and_said(cloud, agent, how):
    box, account = agent.settings(), agent.welcome.account()
    assert account.isVisible()
    open_page(cloud, account)
    box.close(how)
    assert account.login.active and account.login.server.isListening() and not account.isVisible()
    assert agent.panel.account_words.text() == FINISH_NEW and agent.panel.plans_button.text() == "Cancel"
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done and account.read)
    assert SIGNED_IN in back.page and kept(cloud) is not None
    assert agent.panel.account_words.text().replace("\u200b", "").startswith("Signed in as anna@example.test")
    assert agent.panel.plans_button.isHidden()
    assert agent.chat.refreshed == [True, True]  # the session kept, then what the service says of the account
    turn(seconds=0.05)
    assert agent.chat.sent == []  # nobody clicked « Try it on this project »
    assert cloud.alerts == [None]  # the browser is in front: the windows of QGIS ask for attention, once


def test_out_of_sight_of_the_welcome_the_end_is_said_in_the_line_under_the_thread(cloud, agent):
    said = []
    agent.panel.set_status = lambda *args: said.append(args)
    agent.panel.set_ready(True, "Test")  # a session is there: « Reconnect » in the settings
    box, account = agent.settings(), agent.welcome.account()
    open_page(cloud, account)
    box.close()
    assert said == [(FINISH_NEW, False, "cloud")]
    back = cloud.browser.comes_back(error="server_error")
    assert turn(lambda: back.done and len(said) == 2)
    assert said[1] == ("The sign-in was not completed in the browser. Connect again.", True, "cloud")


def test_a_sign_in_left_in_the_browser_says_nothing_over_a_request_that_runs(cloud, agent):
    """Fifteen minutes after, its « timed out » took the line of the request, in red, and QGIS asked for attention."""
    said = []
    agent.panel.set_status = lambda *args: said.append(args)
    agent.panel.set_ready(True, "Test")
    box, account = agent.settings(), agent.welcome.account()
    open_page(cloud, account)
    box.close()
    cloud.works = True
    account.login.timer.timeout.emit()
    assert not account.login.active and len(said) == 1 and cloud.alerts == []


def test_the_settings_opened_again_show_the_sign_in_and_cancel_it(cloud, agent):
    box, account = agent.settings(), agent.welcome.account()
    open_page(cloud, account)
    box.close()
    box = agent.settings()
    assert account.isVisible() and account.login.active and len(cloud.browser.pages) == 1
    assert account.note.text() == FINISH_NEW and account.cancel_button.isVisible()
    account.cancel_button.click()
    box.close()
    assert not account.login.active and agent.panel.account_words.isHidden()
    back = cloud.browser.comes_back(code="late")
    assert turn(lambda: back.done) and back.failed is not None and kept(cloud) is None


def test_the_welcome_reopens_the_page_of_its_sign_in_and_cancels_it(cloud, agent):
    agent.panel.try_button.click()
    assert turn(lambda: cloud.browser.pages)
    agent.panel.try_button.click()
    assert len(cloud.browser.pages) == 1
    agent.welcome._asked_at -= welcome_module.SIGN_IN_PATIENCE + 1
    agent.panel.try_button.click()
    assert len(cloud.browser.pages) == 2 and cloud.browser.pages[0] == cloud.browser.pages[1]
    back = cloud.browser.comes_back(page=0, code="good")  # the first tab was the good one
    assert turn(lambda: back.done and agent.chat.sent) and SIGNED_IN in back.page
    assert len(agent.chat.sent) == 1


def test_cancel_under_the_button_of_the_welcome_stops_the_wait(cloud, agent):
    agent.panel.try_button.click()
    assert turn(lambda: cloud.browser.pages)
    assert agent.panel.plans_button.isVisible() and agent.panel.plans_button.text() == "Cancel"
    agent.panel.plans_button.click()
    assert agent.panel.account_words.isHidden() and agent.panel.plans_button.isHidden()
    back = cloud.browser.comes_back(code="late")
    assert turn(lambda: back.done) and back.failed is not None
    assert kept(cloud) is None and agent.chat.sent == []


def test_the_dock_closed_or_another_project_lets_the_sign_in_of_the_welcome_end(cloud, agent):
    agent.panel.try_button.click()
    assert turn(lambda: cloud.browser.pages)
    agent.welcome.stop()
    assert agent.panel.account_words.text() == FINISH_NEW and agent.panel.plans_button.text() == "Cancel"
    back = cloud.browser.comes_back(code="good")
    assert turn(lambda: back.done and agent.welcome.account().read)
    turn(seconds=0.05)
    assert SIGNED_IN in back.page and kept(cloud) is not None and agent.chat.sent == []  # nothing goes with it
    assert agent.panel.account_words.text().replace("\u200b", "").startswith("Signed in as anna@example.test")


def test_signed_out_after_a_cancel_nothing_says_signed_in(cloud, agent):
    cloud.store.set_cloud_ref(cloud.service.origin, cloud.store.store_key(cloud.service.session(ago=7200).serialize()))
    cloud.service.token_status = 400
    agent.panel.try_button.click()  # the session is over: its sign-in starts
    assert turn(lambda: cloud.browser.pages)
    box, account = agent.settings(), agent.welcome.account()
    account.cancel_button.click()
    assert agent.panel.account_words.isHidden()
    account.remove_button.click()
    assert not account.signed_in
    box.close()
    assert agent.panel.account_words.isHidden() and agent.panel.plans_button.isHidden()


def test_nothing_flashes_while_qgis_is_in_front(cloud, agent):
    cloud.window = agent.panel
    agent.panel.try_button.click()
    assert turn(lambda: cloud.browser.pages)
    back = cloud.browser.comes_back(error="server_error")
    assert turn(lambda: back.done)
    assert cloud.alerts == []


def test_another_address_kept_by_the_settings_stops_the_sign_in_to_the_one_typed(cloud, agent):
    box, account = agent.settings(), agent.welcome.account()
    open_page(cloud, account)
    agent.chat.cloud_origin = lambda: "https://filtermate.cloud"
    box.close()
    assert not account.login.active and agent.panel.account_words.isHidden()


def test_a_settings_dialog_of_its_own_ends_its_page_with_it(cloud):
    dialog = panel_module.AgentSettingsDialog(
        settings_module.AgentSettings(base_url=cloud.service.origin), settings_module.target_of)
    dialog.cloud_account.login.browser = cloud.browser
    cloud.pages.append(dialog.cloud_account)
    open_page(cloud, dialog.cloud_account)
    dialog.reject()
    assert not dialog.cloud_account.login.active
    dialog.deleteLater()
