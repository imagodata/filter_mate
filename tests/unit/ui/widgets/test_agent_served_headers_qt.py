# -*- coding: utf-8 -*-
"""The headers of an answer of FilterMate Cloud through the real network of Qt (PyQt6 or PyQt5, offscreen), against a
service of this computer: what it says it asked of the model comes before the first words, and a service that says
nothing adds nothing (adapters/agent/qt_transport.py)."""
import http.server
import importlib
import os
import pathlib
import sys
import threading
import time
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

try:
    from PyQt6 import QtCore, QtNetwork
except ImportError:
    pytest.importorskip("PyQt5.QtNetwork")
    from PyQt5 import QtCore, QtNetwork

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_served_headers_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtNetwork": QtNetwork}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return (app, importlib.import_module(f"{_PKG}.adapters.agent.qt_transport"),
                importlib.import_module(f"{_PKG}.core.agent.providers.filtermate_cloud"),
                importlib.import_module(f"{_PKG}.core.agent.providers.base"),
                importlib.import_module(f"{_PKG}.core.agent.messages"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, transport, cloud, base, messages = _load()

ANSWER = (b'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
          b'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"hi"}}\n\n'
          b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}\n\n'
          b'data: {"type":"message_stop"}\n\n')


@pytest.fixture
def service(monkeypatch):
    made = types.SimpleNamespace(status=200, headers={}, body=ANSWER, pieces=False)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):  # noqa: N802 - name of http.server
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(made.status)
            for name, value in made.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(made.body)))
            self.end_headers()
            for piece in made.body.split(b"\n\n") if made.pieces else [made.body]:
                self.wfile.write(piece + (b"\n\n" if made.pieces and piece else b""))
                self.wfile.flush()
                if made.pieces:
                    time.sleep(0.03)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    made.origin = f"http://127.0.0.1:{server.server_port}"
    manager = QtNetwork.QNetworkAccessManager()
    manager.setProxy(QtNetwork.QNetworkProxy(QtNetwork.QNetworkProxy.ProxyType.NoProxy))
    monkeypatch.setattr(transport, "QgsNetworkAccessManager", types.SimpleNamespace(instance=lambda: manager))
    yield made
    server.shutdown()
    server.server_close()


def asked(service):
    provider = cloud.FilterMateCloudProvider(base.ProviderConfig("claude-haiku-5-5", base_url=service.origin,
                                                                 api_key="token", effort="high"))
    request = provider.build_request("", [], [])
    events = []
    handle = transport.QtTransport().start(request, provider.new_parser(), events.append)  # kept: it has no parent
    end = time.monotonic() + 5
    while time.monotonic() < end and not any(isinstance(event, (messages.TurnComplete, messages.StreamFailure))
                                             for event in events):
        _APP.processEvents()
        time.sleep(0.002)
    del handle
    return events


def test_what_was_asked_of_the_model_comes_once_before_the_first_words(service):
    service.headers = {"X-FilterMate-Effort": "medium", "X-FilterMate-Max-Tokens": "4096",
                       "X-FilterMate-Model": "claude-sonnet-5-6"}
    events = asked(service)
    assert events[0] == messages.Served("claude-sonnet-5-6", "medium", 4096, "high", 16000)
    assert [type(event).__name__ for event in events] == ["Served", "TextDelta", "TurnComplete"]


def test_the_service_of_today_says_none_of_it(service):
    assert [type(event).__name__ for event in asked(service)] == ["TextDelta", "TurnComplete"]


def test_a_refusal_keeps_the_model_it_names(service):
    service.status, service.body = 402, b'{"error": {"code": "quota_exhausted"}}'
    service.headers = {"X-FilterMate-Model": "claude-sonnet-5-6", "X-FilterMate-Effort": "low"}
    events = asked(service)
    assert [type(event).__name__ for event in events] == ["StreamFailure"]
    assert events[0].error.model == "claude-sonnet-5-6"


def test_an_answer_in_several_pieces_announces_once(service):
    service.pieces = True
    service.headers = {"X-FilterMate-Effort": "low"}
    assert [type(event).__name__ for event in asked(service)] == ["Served", "TextDelta", "TurnComplete"]


def test_an_answer_read_whole_at_its_end_is_announced_too(service, monkeypatch):
    """The bytes may all be there when the reply ends, with no readyRead before."""
    monkeypatch.setattr(transport.QtStreamingRequest, "_on_ready_read", lambda self: None)
    service.headers = {"X-FilterMate-Effort": "low"}
    assert [type(event).__name__ for event in asked(service)] == ["Served", "TextDelta", "TurnComplete"]
