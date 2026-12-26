# -*- coding: utf-8 -*-
"""``GET /v1/usage`` read from the event loop of Qt, on a real local server (PyQt5, offscreen): nothing waits for it, it
never renews the session, and once stopped it says nothing."""
import http.server
import importlib
import json
import os
import pathlib
import sys
import threading
import time
import types

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtNetwork  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_cloud_usage_reader_test"
USAGE = {"limit_micro_usd": 15_000_000, "remaining_micro_usd": 1, "requests": []}


class Direct(QtNetwork.QNetworkProxyFactory):
    def queryProxy(self, _query=None):  # noqa: N802 - Qt name
        return [QtNetwork.QNetworkProxy(QtNetwork.QNetworkProxy.ProxyType.NoProxy)]


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtNetwork": QtNetwork}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        settings = types.ModuleType(_PKG + ".adapters.agent.settings")
        settings.KeyStoreError = type("KeyStoreError", (Exception,), {})
        settings.cloud_ref = settings.read_key = settings.remember_service = None  # given by each test
        sys.modules[settings.__name__] = settings
        return app, importlib.import_module(_PKG + ".adapters.agent.cloud_usage_reader")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, reader = _load()
bounded_http = sys.modules[_PKG + ".adapters.agent.bounded_http"]


def turn(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        _APP.processEvents()
        time.sleep(0.005)


@pytest.fixture
def service(monkeypatch):
    """A server on this computer; ``reply`` is what it answers, ``asked`` what it got."""
    state = types.SimpleNamespace(reply=(200, json.dumps(USAGE).encode()), asked=[], wait=0, remembered=[], document=None)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - name of http.server
            state.asked.append((self.path, self.headers.get("Authorization")))
            time.sleep(state.wait)
            reply = state.document if self.path == reader.DOCUMENT_ROUTE else state.reply
            try:
                self.send_response(reply[0])
                self.send_header("Content-Length", str(len(reply[1])))
                self.end_headers()
                self.wfile.write(reply[1])
            except OSError:  # the reader left
                pass

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.origin = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(bounded_http, "_qgis_proxy_factory", Direct)
    monkeypatch.setattr(reader, "cloud_ref", lambda origin: "ref")
    monkeypatch.setattr(reader, "remember_service",
                        lambda origin, said, account="": state.remembered.append((origin, said, account)))
    monkeypatch.setattr(reader, "_documents", {state.origin})  # read already, but for the test of it
    state.expires_at = time.time() + 200
    monkeypatch.setattr(reader, "read_key", lambda ref: json.dumps({
        "origin": state.origin, "issuer": state.origin + "/auth/realms/r", "client_id": "filtermate-qgis",
        "token_endpoint": state.origin + "/auth/realms/r/protocol/openid-connect/token",
        "access_token": "access-test", "refresh_token": "refresh-test", "expires_at": state.expires_at}))
    state.values = types.SimpleNamespace(authcfg="ref", target=state.origin)
    yield state
    server.shutdown()
    server.server_close()


def test_the_usage_comes_later_with_the_token_of_the_session(service):
    got = []
    reader.read_usage(service.values, got.append)
    assert not got and len(bounded_http._ACTIVE) == 1  # the call returned before the answer
    turn(5, lambda: got)
    assert got == [USAGE] and service.asked == [("/v1/usage", "Bearer access-test")]
    assert service.remembered == [(service.origin, USAGE, "ref")]  # the units of that account, for the next opening
    assert not bounded_http._ACTIVE


def test_the_limits_of_the_service_are_learned_with_the_usage_else_once_from_its_public_document(service):
    """An account signed in before the service said its limits never read them again, but for a look at its page."""
    reader._documents.clear()
    limits = {"max_output_tokens": {"claude-haiku-5-5": 16_000}}
    service.document = (200, json.dumps(limits).encode())
    for _request in range(2):
        got = []
        reader.read_usage(service.values, got.append)
        turn(5, lambda: got and not bounded_http._ACTIVE)
    assert [path for path, _token in service.asked] == ["/v1/usage", "/.well-known/filtermate-agent", "/v1/usage"]
    assert service.asked[1][1] is None  # public: the token of the session does not go with it
    assert service.remembered == [(service.origin, USAGE, "ref"), (service.origin, limits, ""),
                                  (service.origin, USAGE, "ref")]

    reader._documents.clear()
    service.reply = (200, json.dumps(dict(USAGE, **limits)).encode())
    got = []
    reader.read_usage(service.values, got.append)
    turn(5, lambda: got and not bounded_http._ACTIVE)
    assert len(service.asked) == 4 and not reader._documents  # said with the usage: nothing more to ask


@pytest.mark.parametrize("status, content", [
    (401, b"{}"), (500, b"oops"), (302, b""), (200, b"<html>"), (200, b"[1]"), (200, b"x" * (reader.MAX_BYTES + 1))])
def test_an_answer_that_is_not_the_usage_is_said_as_nothing(service, status, content):
    service.reply = (status, content)
    got = []
    reader.read_usage(service.values, got.append)
    turn(5, lambda: got)
    assert got == [None]


def test_a_reading_stopped_says_nothing(service):
    service.wait = 0.2
    got = []
    stop = reader.read_usage(service.values, got.append)
    turn(0.05)
    stop()
    stop()  # again: nothing to stop
    turn(0.5)
    assert not got and not bounded_http._ACTIVE


def test_the_stop_of_the_agent_ends_the_reading_as_a_failure(service):
    service.wait = 0.2
    got = []
    reader.read_usage(service.values, got.append)
    bounded_http.abort_active()
    turn(0.3, lambda: got)
    assert got == [None]


def test_a_session_that_expired_or_another_account_asks_nothing(service, monkeypatch):
    got = []
    service.expires_at = time.time() - 1
    reader.read_usage(service.values, got.append)()
    reader.read_usage(types.SimpleNamespace(authcfg="another", target=service.origin), got.append)()
    reader.read_usage(types.SimpleNamespace(authcfg="", target=service.origin), got.append)()

    def locked(_ref):
        raise reader.KeyStoreError("the password store is locked")
    monkeypatch.setattr(reader, "read_key", locked)
    reader.read_usage(service.values, got.append)()
    turn(0.1)
    assert got == [None] * 4 and not service.asked
