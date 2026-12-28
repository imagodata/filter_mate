# -*- coding: utf-8 -*-
"""The chat in a real QGIS: real network stack, authentication database, layers and widgets, a fake FilterMate Cloud.

The service is a local server that speaks the streaming format of the Messages API, with the session of an account
opened on it (cloud_fixture.py): no model is called.
Run inside a qgis/qgis image, on a writable copy of the repository (the plugin writes its log there):

    docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/tmp/copy qgis/qgis:ltr bash -c \\
        'mkdir /tmp/copy; cp -r /src/. /tmp/copy; python3 /tmp/copy/tests/qgis_headless/check_agent_chat.py'

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = HOME
os.environ["QGIS_AUTH_DB_DIR_PATH"] = HOME
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cloud_fixture  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsAuthMethodConfig, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsSettings,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QModelIndex, QPoint, QSettings, Qt, QTimer  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import (  # noqa: E402
    QFileDialog, QFrame, QLabel, QPushButton, QToolBox, QToolButton, QWidget,
)


def _link(source, target):
    """A link to the plugin folder: a symlink, or a junction on Windows (no privilege needed)."""
    try:
        os.symlink(source, target)
    except OSError:
        if os.name != "nt":
            raise
        import subprocess
        subprocess.run(["cmd", "/c", "mklink", "/J", target, source], check=True, capture_output=True)


RESULTS = []
SECRET = "sk-test-do-not-log-0123456789"


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {detail}" if not condition else ""), flush=True)


def wait(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def sse(*events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode("utf-8")


def text_turn(text):
    return sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 5, "output_tokens": 0}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
        {"type": "message_stop"})


def tool_turn(name, arguments, call_id="toolu_1"):
    return sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 5, "output_tokens": 0}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": call_id, "name": name, "input": {}}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": json.dumps(arguments)}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 3}},
        {"type": "message_stop"})


def tools_turn(*calls):
    """One turn calling several tools: ``(name, arguments)`` each."""
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 5, "output_tokens": 0}}}]
    for index, (name, arguments) in enumerate(calls):
        events += [{"type": "content_block_start", "index": index,
                    "content_block": {"type": "tool_use", "id": f"toolu_m{index}", "name": name, "input": {}}},
                   {"type": "content_block_delta", "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(arguments)}},
                   {"type": "content_block_stop", "index": index}]
    events += [{"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 3}},
               {"type": "message_stop"}]
    return sse(*events)


class Provider:
    """FilterMate Cloud: answers each POST with the next scripted response, (status, headers, body) or "hang", and says
    what the last request cost."""

    def __init__(self):
        self.script = []
        self.requests = []
        self.last = ""  # the request of the user the last call was part of
        self.document = {}  # the public document of the service
        self.identity = (400, b'{"error":"invalid_grant"}')  # asked to renew a session: over there too
        self.renewals = 0
        self.release = threading.Event()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path.endswith("/protocol/openid-connect/token"):
                    provider.renewals += 1
                    self.send_response(provider.identity[0])
                    self.end_headers()
                    self.wfile.write(provider.identity[1])
                    return
                body = cloud_fixture.composed(raw)
                provider.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                          "body": body, "size": int(self.headers["Content-Length"])})
                provider.last = self.headers.get("X-Agent-Request", "")
                step = provider.script.pop(0) if provider.script else (500, {}, b"{}")
                if step == "hang":
                    provider.release.wait(30)
                    return
                status, headers, payload = step
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                try:  # by pieces, cutting lines and characters anywhere
                    for start in range(0, len(payload), 37):
                        self.wfile.write(payload[start:start + 37])
                        self.wfile.flush()
                        time.sleep(0.001)
                except OSError:
                    pass

            def do_GET(self):
                # Asked by themselves a moment after an answer, not by a request
                own = {"/v1/usage": lambda: cloud_fixture.usage(provider.last),
                       "/.well-known/filtermate-agent": lambda: json.dumps(provider.document).encode()}.get(self.path)
                if own is None:
                    provider.requests.append({"path": self.path, "headers": {}, "body": None})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(own() if own is not None else b"")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reset(self, *script):
        self.script = list(script)
        self.requests = []
        self.release.clear()


def make_layer(path):
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=pop:integer", "m", "memory")
    features = []
    for index in range(1, 61):
        feature = QgsFeature(memory.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + index, 6860000)))
        feature.setAttributes([index * 100])
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    return QgsVectorLayer(path, "communes", "ogr")


def check_transport(provider, pkg):
    from filter_mate.adapters.agent.qt_transport import QtTransport
    from filter_mate.core.agent.messages import StreamFailure, TextDelta, TurnComplete
    from filter_mate.core.agent.providers import create_provider
    from filter_mate.core.agent.providers.base import ProviderConfig

    client = create_provider(ProviderConfig("m", base_url=provider.url, api_key=SECRET))

    def run(*script, idle=30000, url=None):
        provider.reset(*script)
        request = client.build_request("S", [], [])
        if url:
            request = type(request)(url, request.headers, request.body)
        events = []
        handle = QtTransport(idle_timeout_ms=idle).start(request, client.new_parser(), events.append)
        finished = wait(lambda: any(isinstance(e, (TurnComplete, StreamFailure)) for e in events))
        return events, handle, finished

    events, _, finished = run((200, {"Content-Type": "text/event-stream"}, text_turn("Bonjour é")))
    check("stream: a turn arrives", finished and isinstance(events[-1], TurnComplete), events)
    check("stream: text rebuilt from cut pieces", "".join(e.text for e in events if isinstance(e, TextDelta)) == "Bonjour é", events)
    check("stream: one final event", sum(isinstance(e, (TurnComplete, StreamFailure)) for e in events) == 1, events)
    check("stream: the session sent in its header", provider.requests[0]["headers"].get("authorization") == "Bearer " + SECRET
          and "x-api-key" not in provider.requests[0]["headers"])
    check("stream: valid body", provider.requests[0]["body"]["model"] == "m"
          and provider.requests[0]["path"] == "/v1/agent/messages")
    from qgis.PyQt.QtNetwork import QNetworkReply
    from filter_mate.adapters.agent.qt_transport import _transient
    check("transport: a reset connection is tried again, a refused one is not",
          _transient(QNetworkReply.NetworkError.RemoteHostClosedError)
          and not _transient(QNetworkReply.NetworkError.ConnectionRefusedError))
    wait(lambda: False, 0.1)
    from qgis.PyQt.QtCore import QObject
    parent = QObject()
    provider.reset((200, {}, text_turn("x")))
    seen = []
    QtTransport(parent).start(client.build_request("S", [], []), client.new_parser(), seen.append)
    wait(lambda: any(isinstance(e, TurnComplete) for e in seen))
    wait(lambda: False, 0.3)
    QCoreApplication.sendPostedEvents(None, 52)  # DeferredDelete
    wait(lambda: False, 0.1)
    check("stream: nothing kept after the response", len(parent.children()) == 0, parent.children())

    events, _, _ = run((401, {"Content-Type": "application/json"}, b'{"error":{"message":"invalid x-api-key"}}'))
    check("401 is an auth error", isinstance(events[-1], StreamFailure) and events[-1].error.kind == "auth", events)
    check("401 carries the message", events[-1].error.message == "invalid x-api-key", events)

    events, _, _ = run((429, {"Retry-After": "7"}, b'{"error":{"message":"slow"}}'))
    check("429 with its delay", events[-1].error.kind == "rate_limit" and events[-1].error.retry_after == 7.0, events)

    events, _, _ = run((529, {}, b'{"error":{"message":"overloaded"}}'))
    check("529 is a server error", events[-1].error.kind == "server", events)

    events, _, _ = run((302, {"Location": provider.url + "/elsewhere"}, b""))
    check("a redirection is not followed", isinstance(events[-1], StreamFailure) and len(provider.requests) == 1, provider.requests)

    events, _, _ = run(url="http://127.0.0.1:9/v1/messages")
    check("connection refused is a network error", isinstance(events[-1], StreamFailure) and events[-1].error.kind == "network", events)

    events, _, finished = run("hang", idle=300)
    check("silence ends the request", finished and events[-1].error.kind == "network", events)
    provider.release.set()

    provider.reset("hang")
    events = []
    handle = QtTransport().start(client.build_request("S", [], []), client.new_parser(), events.append)
    wait(lambda: provider.requests, 3)
    handle.abort()
    wait(lambda: False, 0.3)
    check("abort: no event afterwards", events == [], events)
    provider.release.set()

    events, _, finished = run((200, {}, b'{"not":"a stream"}'))
    check("a response that is no stream is a failure", finished and isinstance(events[-1], StreamFailure), events)


def bounded_http_too_long():
    from filter_mate.adapters.agent.bounded_http import TOO_LONG
    return TOO_LONG


def check_hostile_connector():
    """What a remote server should not be able to do to QGIS."""
    from filter_mate.adapters.agent.bounded_http import HttpFailure, fetch
    from filter_mate.adapters.agent.mcp_connection import McpConnection
    from filter_mate.core.agent.mcp_client import McpError
    from filter_mate.core.agent.sources import make_source

    seen = []
    plan = {}

    class Hostile(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

        def _send(self, status, payload=b"", headers=()):
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            seen.append(("GET", self.path))
            self._send(200, b"ok")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = body.get("method")
            seen.append((self.path, method, self.headers.get("Mcp-Session-Id")))
            if self.path == "/redirect":
                self._send(307, b"", [("Location", "/target")])
                return
            if self.path == "/slow":
                time.sleep(0.6)
            if self.path == "/stall" and method == "initialize" and not plan.get("stalled"):
                plan["stalled"] = True
                time.sleep(1.5)
            if "id" not in body:
                self._send(202)
                return

            def rpc(result):
                return ("data: " + json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}) + "\n\n").encode()
            if method == "initialize":
                self._send(200, rpc({"protocolVersion": "2025-06-18", "capabilities": {}}), [("mcp-session-id", "lower-sess")])
                return
            if method == "tools/list":
                if self.path == "/drip":
                    self.send_response(200)
                    self.end_headers()
                    try:
                        for _ in range(60):
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            time.sleep(0.1)
                    except OSError:
                        pass
                    return
                if self.path == "/huge":
                    self.send_response(200)
                    self.end_headers()
                    try:
                        for _ in range(4000):
                            self.wfile.write(b"x" * 65536)
                    except OSError:
                        pass
                    return
                if self.path == "/open":  # answers, and never closes the stream
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(rpc({"tools": []}))
                    self.wfile.flush()
                    time.sleep(3)
                    return
                self._send(200, rpc({"tools": [
                    {"name": "bad", "inputSchema": {"required": 5, "properties": 3}},
                    {"name": "ok", "inputSchema": {"type": "object"}}]}))
                return
            if method == "tools/call":
                if plan.get("mode") == "error":
                    self._send(200, ("data: " + json.dumps({"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32603, "message": "boom"}}) + "\n\n").encode())
                    return
                if plan.get("mode") == "lost" and not plan.get("lost_once"):
                    plan["lost_once"] = True
                    self._send(404)
                    return
                self._send(200, rpc({"content": [{"type": "text", "text": "done\u2028line"}]}))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Hostile)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def connection(path):
        return McpConnection(make_source(base + path, "mcp", "T"))

    seen.clear()
    try:
        connection("/redirect").connect()
        check("hostile: a redirect is refused", False)
    except McpError as exc:
        check("hostile: a redirect is refused", "redirect" in str(exc) and not any(item[0] == "/target" for item in seen), seen)

    link = connection("/ok")
    tools = link.list_tools()
    check("hostile: a session in lower case is kept", any(item[2] == "lower-sess" for item in seen if item[0] == "/ok"), seen)
    check("hostile: a malformed schema is cleaned", tools[0].spec.input_schema["type"] == "object" and len(tools) == 2, tools)
    plan["mode"] = "error"
    seen.clear()
    try:
        link.call_tool("ok", {})
        check("hostile: an error is not sent again", False)
    except McpError:
        check("hostile: an error is not sent again", sum(item[1] == "tools/call" for item in seen) == 1, seen)
    plan.update(mode="lost")
    seen.clear()
    text = link.call_tool("ok", {})
    check("hostile: a lost session is resumed", sum(item[1] == "tools/call" for item in seen) == 2 and "done" in text, seen)
    plan.clear()
    check("hostile: U+2028 does not break an answer", "\u2028" in link.call_tool("ok", {}))

    dripping = connection("/drip")
    dripping.timeout_ms = 800
    started = time.monotonic()
    try:
        dripping.list_tools()
        check("hostile: a dripping stream is cut", False)
    except McpError:
        check("hostile: a dripping stream is cut", time.monotonic() - started < 3, time.monotonic() - started)

    started = time.monotonic()
    try:
        connection("/huge").list_tools()
        check("hostile: an endless answer is cut", False)
    except McpError as exc:
        check("hostile: an endless answer is cut", "too much" in str(exc) and time.monotonic() - started < 15, (str(exc), time.monotonic() - started))

    started = time.monotonic()
    connection("/open").list_tools()
    check("hostile: an answered stream that stays open does not hold QGIS", time.monotonic() - started < 2, time.monotonic() - started)

    # 2026-11-14: one connector after the other, each that stalled or was down was waited for in turn.
    # Durations are read on time.monotonic(): under load the wall clock of a container is set again, and a wait of two
    # seconds read -0.01 s on time.time() (2026-11-16, latest, with other benches and a local model running).
    from filter_mate.adapters.agent.bounded_http import BoundedReply, fetch_together
    from filter_mate.adapters.agent.mcp_connection import list_tools_together
    from filter_mate.core.agent.mcp_client import McpTimeout
    down = McpConnection(make_source("http://127.0.0.1:9/mcp", "mcp", "Down"))
    started = time.monotonic()
    found = list_tools_together([connection("/slow"), down, connection("/slow"), connection("/ok")])
    took = time.monotonic() - started
    check("together: slow connectors are waited for at once, one that is down beside them",
          [isinstance(item, McpError) for item in found] == [False, True, False, False] and 1.7 < took < 3.2
          and all(len(item) == 2 for item in found if not isinstance(item, McpError)), (found, took))
    plan.pop("stalled", None)
    seen.clear()
    started = time.monotonic()
    found = list_tools_together([connection("/stall")], timeouts_ms=(500, 5000))
    took = time.monotonic() - started
    check("together: a connector that stalled once is tried again and answers",
          not isinstance(found[0], McpError) and sum(item[1] == "initialize" for item in seen) == 2 and took < 3,
          (found, seen, took))
    found = list_tools_together([connection("/drip")], timeouts_ms=(300, 600))
    check("together: one that never answers ends as too long, after two tries", isinstance(found[0], McpTimeout), found)
    started = time.monotonic()
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}).encode()
    replies = fetch_together([{"url": base + "/slow", "body": body}, {"url": "http://127.0.0.1:9/x"},
                              {"url": base + "/drip", "body": json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), "timeout_ms": 400},
                              {"url": base + "/get"}])
    check("together: each request keeps its own outcome and its own bounds",
          isinstance(replies[0], BoundedReply) and replies[0].status == 200 and isinstance(replies[1], HttpFailure)
          and str(replies[2]) == bounded_http_too_long() and isinstance(replies[3], BoundedReply)
          and replies[3].content == b"ok" and time.monotonic() - started < 1.5, (replies, time.monotonic() - started))

    from filter_mate.adapters.agent import bounded_http
    timer_hits = []
    QTimer.singleShot(100, lambda: timer_hits.append(1) or bounded_http.abort_active())
    started = time.monotonic()
    try:
        fetch(base + "/drip", body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), timeout_ms=5000)
        check("stop: it interrupts a wait", False)
    except HttpFailure:
        check("stop: it interrupts a wait", time.monotonic() - started < 2 and timer_hits, time.monotonic() - started)
    server.shutdown()
    server.server_close()


def check_key_store():
    from filter_mate.adapters.agent import settings as agent_settings

    manager = QgsApplication.authManager()
    check("auth database ready", not manager.isDisabled() and manager.setMasterPassword("fm-test-master", True))
    authcfg = agent_settings.store_key(SECRET)
    check("key stored", bool(authcfg) and authcfg in manager.configIds(), authcfg)
    check("key read back", agent_settings.read_key(authcfg) == SECRET)
    check("key replaced in place", agent_settings.store_key("other-key", authcfg) == authcfg and
          agent_settings.read_key(authcfg) == "other-key")
    agent_settings.store_key(SECRET, authcfg)
    check("unknown id reads empty", agent_settings.read_key("nope123") == "")
    origin = agent_settings.target_of("")
    agent_settings.set_cloud_ref(origin, authcfg)
    values = agent_settings.AgentSettings(model="m", consent=True, send_values=False, authcfg=authcfg, key_target=origin)
    agent_settings.save_settings(values)
    check("settings round trip", agent_settings.load_settings() == values, agent_settings.load_settings())
    agent_settings.set_cloud_ref(origin, "")
    QgsSettings().sync()
    leaked = []
    for folder, _, names in os.walk(HOME):
        for name in names:
            if name.endswith((".ini", ".json", ".conf")):
                with open(os.path.join(folder, name), "rb") as stream:
                    if SECRET.encode() in stream.read():
                        leaked.append(name)
    check("the key is in no settings file", not leaked, leaked)
    with open(os.path.join(HOME, "qgis-auth.db"), "rb") as stream:
        check("the key is encrypted at rest", SECRET.encode() not in stream.read())
    disposable = agent_settings.store_key("x")
    check("key deleted", agent_settings.delete_own_key(disposable) and disposable not in manager.configIds())
    # Only a configuration FilterMate made is deleted.
    own = agent_settings.store_key("y")
    foreign = QgsAuthMethodConfig("Basic")
    foreign.setName("My own login")
    foreign.setConfig("username", "someone")
    foreign.setConfig("password", "theirs")
    stored, foreign = manager.storeAuthenticationConfig(foreign)
    check("own key deleted by its owner", agent_settings.delete_own_key(own) and own not in manager.configIds())
    check("a configuration of the user is not deleted", stored and not agent_settings.delete_own_key(foreign.id())
          and foreign.id() in manager.configIds())
    lookalike = QgsAuthMethodConfig("Basic")  # the name of ours, not the user name FilterMate sets
    lookalike.setName("FilterMate agent key")
    lookalike.setConfig("username", "someone")
    lookalike.setConfig("password", "theirs")
    stored_like, lookalike = manager.storeAuthenticationConfig(lookalike)
    check("a configuration with our name but not our user name is not deleted", stored_like
          and not agent_settings.delete_own_key(lookalike.id()) and lookalike.id() in manager.configIds())
    manager.removeAuthenticationConfig(lookalike.id())
    check("an unknown or empty place deletes nothing", not agent_settings.delete_own_key("nope123")
          and not agent_settings.delete_own_key(""))
    manager.removeAuthenticationConfig(foreign.id())


def check_undo_point_of_a_call():
    """A call the executor refuses (malformed arguments) answers its mistake, not 'undo point failed'; a valid call
    whose undo point cannot be made is refused and its tool does not run."""
    from unittest.mock import MagicMock, patch
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder
    from filter_mate.core.agent.chat_engine import ChatEngine
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor

    ran = []
    spec = next(tool for tool in chat_tools() if tool.name == "set_layer_options")
    executor = ToolExecutor([spec], {"set_layer_options": lambda arguments: ran.append(arguments) or {"ok": True}})
    engine = ChatEngine(MagicMock(), executor, MagicMock(), MagicMock(), TurnCheckpoint())
    for index, arguments in enumerate(({"layers": 5}, {"layers": True}, {"layers": "communes"})):
        result = engine._run_one(ToolCallPart(f"m{index}", "set_layer_options", arguments))
        check(f"undo point: malformed arguments {arguments} get the validation message",
              result.is_error and "Invalid arguments" in result.content and not ran, result.content)
    valid = ToolCallPart("v1", "set_layer_options", {"layers": [{"layer": "communes", "exploring": {"is_tracking": True}}]})
    with patch.object(EffectsRecorder, "before_call", side_effect=ValueError("not serialisable")):
        result = engine._run_one(valid)
    check("undo point: a valid call whose undo point fails is refused, its tool does not run",
          result.is_error and "undo point could not be made" in result.content and not ran, result.content)


def check_checkpoint(layer):
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint

    checkpoint = TurnCheckpoint()
    layer.setSubsetString('"pop" = 100')
    checkpoint.begin()
    layer.setSubsetString('"pop" > 1000')
    checkpoint.begin()  # a later change of the same turn keeps the first state
    layer.setSubsetString('"pop" > 2000')
    check("commit names what changed", list(checkpoint.commit()) == ["communes"])
    restored, skipped = checkpoint.undo()
    check("undo restores the first state", layer.subsetString() == '"pop" = 100' and restored == ["communes"] and not skipped,
          (layer.subsetString(), restored, skipped))
    checkpoint.begin()
    check("a turn without change records nothing", list(checkpoint.commit()) == [])
    checkpoint.begin()
    layer.setSubsetString('"pop" > 3000')
    checkpoint.commit()
    layer.setSubsetString('"pop" > 4000')  # the user filters afterwards
    restored, skipped = checkpoint.undo()
    check("newer work is left alone", layer.subsetString() == '"pop" > 4000' and skipped == ["communes"],
          (layer.subsetString(), skipped))
    layer.setSubsetString("")
    check("the commit outside a turn is harmless", list(TurnCheckpoint().commit()) == [])
    check_undo_point_of_a_call()
    layer.setSubsetString('"pop" = 100')
    checkpoint.begin()
    layer.setSubsetString('"pop" > 1000')
    checkpoint.commit()
    layer.startEditing()  # a layer being edited refuses a filter
    restored, left = checkpoint.undo()
    check("a layer that refuses is not reported as restored", restored == [] and left == ["communes"], (restored, left))
    check("and the turn can be tried again", checkpoint.can_undo())
    layer.rollBack()
    restored, left = checkpoint.undo()
    check("once it can be restored", layer.subsetString() == '"pop" = 100' and restored == ["communes"],
          (layer.subsetString(), restored, left))
    # 2026-11-13: a turn that also added a layer. Refused, the undo removed that layer first, then loaded it again
    # from its definition: a layer in memory did not come back, a file layer came back without its style nor its edits.
    from filter_mate.core.agent.messages import ToolCallPart
    project = QgsProject.instance()
    layer.setSubsetString('"pop" = 100')
    checkpoint.begin(ToolCallPart("made", "run_algorithm", {"algorithm": "native:buffer"}))
    made = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", "made by the turn", "memory")
    feature = QgsFeature(made.fields())
    feature.setAttributes(["kept"])
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 1)))
    made.dataProvider().addFeatures([feature])
    project.addMapLayer(made)
    checkpoint.end()
    made_id = made.id()
    checkpoint.begin(ToolCallPart("filter", "apply_filter", {"layer": "communes"}))
    layer.setSubsetString('"pop" > 1000')
    checkpoint.end()
    names = list(checkpoint.commit())
    check("the turn filtered a layer and added one", sorted(names) == ["communes", "made by the turn"], names)
    layer.startEditing()
    restored, left = checkpoint.undo()
    still = project.mapLayer(made_id)
    check("an undo a layer refuses leaves the layer the turn added, with its features",
          still is made and still.featureCount() == 1 and left == ["communes"] and checkpoint.can_undo()
          and layer.subsetString() == '"pop" > 1000',
          (still.featureCount() if still is not None else None, restored, left, layer.subsetString()))
    layer.rollBack()
    restored, left = checkpoint.undo()
    check("once it can be restored, the filter goes back and the layer the turn added leaves",
          project.mapLayer(made_id) is None and layer.subsetString() == '"pop" = 100' and not left
          and sorted(restored) == ["communes", "made by the turn"], (restored, left, layer.subsetString()))
    checkpoint.redo()  # a layer in memory does not come back (#302): its turn's filter does
    checkpoint.undo()
    # A file layer comes back on redo, before its turn's filter; a redo or an undo refused leaves the layers as they were.
    layer.setSubsetString('"pop" = 100')
    checkpoint.begin(ToolCallPart("made", "run_algorithm", {"algorithm": "native:buffer"}))
    saved = make_layer(os.path.join(tempfile.mkdtemp(), "made.gpkg"))
    saved.setName("saved by the turn")
    project.addMapLayer(saved)
    checkpoint.end()
    saved_id = saved.id()
    checkpoint.begin(ToolCallPart("filter", "apply_filter", {"layer": "communes"}))
    layer.setSubsetString('"pop" > 1000')
    checkpoint.end()
    checkpoint.commit()
    checkpoint.undo()
    check("an undo removes the file layer the turn added", project.mapLayer(saved_id) is None
          and layer.subsetString() == '"pop" = 100', layer.subsetString())
    layer.startEditing()
    restored, left = checkpoint.redo()
    check("a redo a layer refuses takes back the layer it brought back",
          project.mapLayer(saved_id) is None and left == ["communes"] and checkpoint.can_redo()
          and layer.subsetString() == '"pop" = 100', (restored, left, layer.subsetString()))
    layer.rollBack()
    restored, left = checkpoint.redo()
    again = project.mapLayer(saved_id)
    check("redo brings the layer back before its turn's filter", again is not None and again.featureCount() == 60
          and layer.subsetString() == '"pop" > 1000', (restored, left, layer.subsetString()))
    layer.startEditing()
    restored, left = checkpoint.undo()
    check("refused again, the layer redo brought back stays", project.mapLayer(saved_id) is again and left == ["communes"],
          (restored, left))
    layer.rollBack()
    checkpoint.undo()
    layer.setSubsetString("")


def check_families(chat, provider, settings, ask):
    """The tools of a task are left out of the first request and offered from the next turn once its skill is loaded."""
    from filter_mate.adapters.agent.settings import AgentSettings, target_of
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog

    settings(tool_families=True)
    provider.reset((200, {}, tool_turn("load_skill", {"name": "cartography"})), (200, {}, text_turn("ok")))
    check("families: a request that loads a skill ends", ask("what can you do with maps?"))

    def names(index):
        return [tool["name"] for tool in provider.requests[index]["body"]["tools"]]

    check("families: the first request leaves the styles out",
          len(provider.requests) == 2 and "set_layer_style" not in names(0) and "load_skill" in names(0),
          [len(provider.requests)] + names(0))
    check("families: the skill offers them from the next turn, after the others",
          len(provider.requests) == 2 and "set_layer_style" in names(1) and names(1)[:len(names(0))] == names(0),
          names(1)[:5])
    check("families: on by default in the dialog",
          AgentSettingsDialog(AgentSettings(), target_of).tool_families.isChecked())
    # Token diet, lot 1: the core, the index of the others in the instructions, and use_tools adds what is named.
    settings(tool_families=True)  # a new conversation: the skill loaded above brought tools of its own
    provider.reset((200, {}, tool_turn("use_tools", {"names": ["sample_features"]})), (200, {}, text_turn("ok")))
    check("families: a request that adds a tool ends", ask("I need one of the other tools"))
    system = provider.requests[0]["body"]["system"][0]["text"] if provider.requests else ""
    check("families: the first request carries the core, use_tools and the index",
          len(provider.requests) == 2 and "use_tools" in names(0) and "sample_features" not in names(0)
          and "apply_filter" in names(0) and "\n- sample_features: " in system, names(0))
    check("families: use_tools offers the tool from the next turn, at the end",
          len(provider.requests) == 2 and names(1)[-1] == "sample_features" and names(1)[:len(names(0))] == names(0),
          names(1)[-3:])
    settings(tool_families=False)
    provider.reset((200, {}, text_turn("ok")))
    ask("hello")
    check("families off: every tool, no use_tools, no index",
          provider.requests and "use_tools" not in names(0) and "sample_features" in names(0)
          and "One tool more: use_tools" not in provider.requests[0]["body"]["system"][0]["text"])

    settings(posture="respond", tool_families=True, enabled_sources=("emodnet_bathymetry",))
    provider.reset((200, {}, text_turn("Je peux vérifier cet aperçu.")))
    check("families in Respond: the slash skill brings map inspection tools only",
          ask("/bathymetry Vérifie un aperçu cartographique") and len(provider.requests) == 1
          and "search_open_data" in names(0) and "add_service_layer" not in names(0) and "apply_filter" not in names(0)
          and "\n- add_service_layer: " not in provider.requests[0]["body"]["system"][0]["text"])
    engine = chat._engine
    chat.panel.set_mode("propose")
    chat._on_posture_changed("propose")
    provider.reset((200, {}, text_turn("Je peux préparer l’ajout.")))
    check("families in Propose: the same conversation offers the tool to add the map",
          ask("/bathymetry Prépare l’ajout du fond") and chat._engine is engine
          and "search_open_data" in names(0) and "add_service_layer" in names(0) and "apply_filter" in names(0))
    settings()


def check_preoffer(chat, provider, settings, ask):
    """2026-11-29: the words of a request bring its tools and its skill to the first request, with no request to the
    model more (core/agent/preoffer.py), and a request the words say nothing of goes as it did."""
    def names(index):
        return [tool["name"] for tool in provider.requests[index]["body"]["tools"]]

    def history(index):
        return json.dumps(provider.requests[index]["body"]["messages"], ensure_ascii=False)

    settings(tool_families=True)
    provider.reset((200, {}, text_turn("ok")))
    check("preoffer: a request to color ends in one request to the model", ask("Colore les communes par population.")
          and len(provider.requests) == 1)
    check("preoffer: its first request carries set_layer_style, after the core, and not the tools of the others",
          provider.requests and "set_layer_style" in names(0) and "use_tools" in names(0)
          and "show_chart" not in names(0) and "add_osm_features" not in names(0), names(0)[-4:] if provider.requests else [])
    check("preoffer: and the instructions of the skill of cartography, as a load_skill the model made",
          provider.requests and '"load_skill"' in history(0) and "cartography" in history(0), history(0)[-300:])
    settings(tool_families=True)  # a new conversation
    provider.reset((200, {}, text_turn("ok")))
    ask("Ne garde que les communes de Haute-Garonne.")
    check("preoffer: in a new conversation, nothing offered and no skill joined",
          provider.requests and "set_layer_style" not in names(0) and "tool_use" not in history(0),
          names(0)[-3:] if provider.requests else [])
    settings()


def check_memory(chat, provider, settings, ask, layer):
    """The notes kept from one project to the next (core/agent/memory.py) with a real profile and real layers: the file
    is in the profile, a note of a source comes with any layer of that source, and a conversation carries them once."""
    from filter_mate.adapters.agent.memory_store import change_memory, memory_path, read_memory, source_signature
    from filter_mate.core.agent.memory import ADD, HEADER, SCOPE_SOURCE, SCOPE_USER

    def said(index=0):
        """What the last message of the request ``index`` holds: the request of the user and its context."""
        return json.dumps(provider.requests[index]["body"]["messages"][-1], ensure_ascii=False)

    def hello():
        settings()  # a new conversation: its first request carries the whole context
        provider.reset((200, {}, text_turn("Bonjour.")), (200, {}, text_turn("Encore.")), (200, {}, text_turn("Oui.")))
        return ask("bonjour")

    path = memory_path()
    in_bench = (path is not None and path.name == "agent_memory.json" and path.parent.name == "FilterMate"
                and str(path).startswith(HOME))
    check("memory: its file is in the profile, next to the skills", in_bench, path)
    if not in_bench:  # never a file of a real profile: what follows writes and removes it
        return
    signature = source_signature(layer)
    check("memory: a GeoPackage layer has the signature of the favorites", signature.startswith("ogr::"), signature)
    scratch = QgsVectorLayer("Point?crs=EPSG:2154", "scratch", "memory")
    check("memory: a layer held in memory has none", source_signature(scratch) == "")
    if path.exists():
        path.unlink()
    hello()
    check("memory: nothing kept, nothing sent", HEADER[:40] not in said(), said()[-300:])
    change_memory([(ADD, SCOPE_USER, "", "", "RD = route départementale"),
                   (ADD, SCOPE_SOURCE, signature, layer.name(), "pop compte les habitants")])
    check("memory: the notes are written in the profile", path.exists() and len(read_memory().notes) == 2)
    check("memory: the layer is in the project", QgsProject.instance().mapLayer(layer.id()) is not None)
    hello()
    first = said()
    check("memory: a conversation starts with the notes for every project",
          HEADER[:40] in first and "RD = route départementale" in first, first[-700:])
    check("memory: and those of the source of a layer of the project, under its name",
          f"For the layer {layer.name()}:" in first and "pop compte les habitants" in first, first[-700:])
    ask("encore")
    check("memory: they are sent once", HEADER[:40] not in said(1), said(1)[-300:])
    # Another layer on the same data, as another project would hold it: another id, the same source.
    again = QgsVectorLayer(layer.source(), "communes_bis", "ogr")
    QgsProject.instance().addMapLayer(again)
    ask("et maintenant ?")
    parts = json.loads(said(2)).get("content")  # the request, then its context
    texts = [part.get("text", "") for part in parts if isinstance(part, dict)] if isinstance(parts, list) else [str(parts)]
    titles = [line for text in texts for line in text.splitlines() if line.startswith("For the layers ")]
    check("memory: a second layer of the same source is named with the first, and the notes are sent again",
          len(titles) == 1 and layer.name() in titles[0] and "communes_bis" in titles[0], said(2)[-700:])
    QgsProject.instance().removeMapLayer(again.id())
    settings(memory=False)
    provider.reset((200, {}, text_turn("Bonjour.")))
    ask("bonjour")
    check("memory: off, nothing is sent and the file stays", HEADER[:40] not in said() and path.exists(), said()[-300:])
    path.write_text("{ not json", encoding="utf-8")
    hello()
    check("memory: a file that cannot be read, and the request goes without it", HEADER[:40] not in said())
    check("memory: that file is left as it is", path.read_text(encoding="utf-8") == "{ not json")
    try:
        change_memory([(ADD, SCOPE_USER, "", "", "a")])
        refused = False
    except ValueError:
        refused = True
    check("memory: and nothing is written to it", refused and path.read_text(encoding="utf-8") == "{ not json")
    path.unlink()
    settings()


def check_agent_options(chat, provider, settings, ask):
    """The agent turns its sources on or off once the request ends (2026-11-16), each asked in Act: Undo takes neither
    back (28/12/2026)."""
    from qgis.PyQt.QtCore import QCoreApplication
    from filter_mate.adapters.agent.settings import load_settings

    settings(enabled_sources=("datagouv",))
    asked = []
    answer_before = chat._ask_user
    for agreed in (False, True):
        chat._ask_user = lambda title, text: asked.append(text) or agreed
        provider.reset((200, {}, tool_turn("turn_off_agent_options", {"sources": ["datagouv"]})),
                       (200, {}, text_turn("ok")))
        check("options: a request that turns a source off ends", ask("coupe data.gouv"))
        for _ in range(5):
            QCoreApplication.processEvents()
        check(f"options: turning off is asked, {'then applies after the request' if agreed else 'and declined changes nothing'}",
              len(asked) == 1 and "data.gouv" in asked.pop()
              and ("datagouv" in load_settings().enabled_sources) is not agreed, load_settings().enabled_sources)
    chat._ask_user = lambda title, text: asked.append(text) or False  # declined
    provider.reset((200, {}, tool_turn("turn_on_agent_options", {"sources": ["datagouv"]})), (200, {}, text_turn("ok")))
    ask("remets data.gouv")
    for _ in range(5):
        QCoreApplication.processEvents()
    check("options: turning on is asked, and declined changes nothing",
          asked and "datagouv" not in load_settings().enabled_sources, asked)
    chat._ask_user = answer_before  # the checks after expect the answers they set
    settings()


def check_ask_user(panel, provider, ask):
    """ask_user (lot D): the card in the thread, clicked while the request waits; the answer comes back in the turn."""
    from qgis.PyQt.QtCore import QTimer

    from filter_mate.ui.widgets.agent_thread import QuestionCard

    questions = {"questions": [
        {"question": "Quelles routes ?", "header": "Routes",
         "options": [{"label": "Principales (Recommended)"}, {"label": "Toutes"}]},
        {"question": "Quels extras ?", "header": "Extras", "multi_select": True,
         "options": [{"label": "Noms"}, {"label": "Zoom"}]}]}

    def when_card(action, tries=60):
        card = next((item.widget for item in reversed(panel.thread._items)
                     if isinstance(item.widget, QuestionCard) and not item.widget.done), None)
        if card is not None:
            action(card)
        elif tries:
            QTimer.singleShot(100, lambda: when_card(action, tries - 1))
        else:  # never hang the bench on a card that did not come: stop the request, the checks below fail aloud
            panel.stop_requested.emit()

    def result_of(index=1):
        return provider.requests[index]["body"]["messages"][-1]["content"][0]["content"]

    provider.reset((200, {}, tool_turn("ask_user", questions)), (200, {}, text_turn("Entendu.")))

    def answer_both(card):
        card._groups[0][0][0][0].click()
        card._groups[1][0][0][0].click()
        card._groups[1][0][1][0].click()
        card.answer_button.click()

    when_card(answer_both)
    check("ask_user: a request that asks ends", ask("filtre les routes, demande-moi lesquelles"))
    names = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    check("ask_user: offered to the model", "ask_user" in names, names[:5])
    given = result_of() if len(provider.requests) > 1 else ""
    check("ask_user: the clicks come back in the same turn",
          "Principales (Recommended)" in given and "Noms" in given and "Zoom" in given, given)
    frozen = next(item.widget for item in reversed(panel.thread._items) if isinstance(item.widget, QuestionCard))
    check("ask_user: the card freezes with the choices, kept in the thread",
          frozen.done and "Routes: Principales (recommended)" in panel.thread.toPlainText(),  # the card words the mark
          panel.thread.toPlainText()[-300:])

    # A request typed and sent while the card waits (2026-11-24): it waits in view, then goes once the turn ended. Enter
    # pushes into the running request by default since 2026-11-27 (fe267b3ce): the queue is the other choice, set here.
    check("follow-up: Enter pushes into the running request by default", panel.followup_mode == "push", panel.followup_mode)
    panel.set_followup_mode("queue")
    provider.reset((200, {}, tool_turn("ask_user", {"questions": questions["questions"][:1]})),
                   (200, {}, text_turn("Entendu.")), (200, {}, text_turn("Et voici la suite.")))

    def queue_then_answer(card):
        panel.input.setText("et ensuite ?")
        panel.input.returnPressed.emit()
        queued.append((panel.queued, panel.queue_row.isVisibleTo(panel)))
        card._groups[0][0][0][0].click()
        card.answer_button.click()

    queued = []
    when_card(queue_then_answer)
    check("queue: a request that asks ends", ask("filtre les routes"))
    check("queue: the request sent meanwhile waits in view", queued == [("et ensuite ?", True)], queued)
    check("queue: it goes once the turn ended", wait(lambda: "Et voici la suite." in panel.thread.toPlainText()
                                                     and not panel._working, 10) and panel.queued == ""
          and len(provider.requests) == 3, (panel.queued, len(provider.requests), panel.thread.toPlainText()[-200:]))
    check("queue: its line is emptied once sent", panel.input.text() == "", panel.input.text())
    panel.set_followup_mode("push")

    provider.reset((200, {}, tool_turn("ask_user", {"questions": questions["questions"][:1]})),
                   (200, {}, text_turn("Entendu.")))

    def answer_other(card):
        card._groups[0][1].click()
        card._groups[0][2].setText("les pistes forestières")
        card._groups[0][2].returnPressed.emit()

    when_card(answer_other)
    ask("et lesquelles alors ?")
    given = result_of() if len(provider.requests) > 1 else ""
    check("ask_user: the free text of Other comes back as other",
          '"other": "les pistes forestières"' in given, given)

    # A question asked while the history page is shown, with an & in a choice: the thread comes back in view (the
    # turn waits for the answer), and the choice reads whole.
    odd = {"questions": [{"question": "Quel service ?", "header": "Service",
                          "options": [{"label": "R&D"}, {"label": "Voirie"}]}]}
    provider.reset((200, {}, tool_turn("ask_user", odd)), (200, {}, text_turn("Entendu.")))
    seen = {}

    def answer_odd(card):
        seen["page"] = panel.history_shown
        seen["text"] = card._groups[0][0][0][0].text()
        card._groups[0][0][0][0].click()
        card.answer_button.click()

    QTimer.singleShot(0, panel.show_history)  # once the request left: the user looks at the history meanwhile
    when_card(answer_odd)
    ask("et pour quel service ?")
    given = result_of() if len(provider.requests) > 1 else ""
    check("ask_user: the thread is shown when a question comes during the history", seen.get("page") is False, seen)
    check("ask_user: an & of a choice is shown and answered whole",
          seen.get("text") == "R&&D" and "R&D" in given and "R&&D" not in given, (seen, given))

    provider.reset((200, {}, tool_turn("ask_user", {"questions": questions["questions"][:1]})),
                   (200, {}, text_turn("Comme vous voulez.")))
    when_card(lambda card: card.close_button.click())
    ask("demande encore")
    given = result_of() if len(provider.requests) > 1 else ""
    check("ask_user: closing the card declines", '"declined": true' in given, given)

    provider.reset((200, {}, tool_turn("ask_user", {"questions": questions["questions"][:1]})),
                   (200, {}, text_turn("jamais lu")))
    when_card(lambda card: panel.send_button.click())  # Stop, while the card waits
    ask("demande, je vais arrêter")
    frozen = next(item.widget for item in reversed(panel.thread._items) if isinstance(item.widget, QuestionCard))
    check("ask_user: Stop ends the wait and the request, the card says no answer",
          len(provider.requests) == 1 and frozen.done and frozen.result.text() == "No answer",
          (len(provider.requests), frozen.result.text()))


def check_facts_of_real_layers(chat, work):
    """What the facts read of real layers (2026-11-22): a terrain model, a picture, a layer that is not valid, a GDAL
    description of a WMS, an XYZ basemap, a polygon layer, a layer of a web service that is not reachable."""
    from osgeo import gdal
    from qgis.core import QgsRasterLayer
    project = QgsProject.instance()

    def raster_file(name, bands, data_type):
        path = os.path.join(work, name)
        dataset = gdal.GetDriverByName("GTiff").Create(path, 4, 4, bands, data_type)
        dataset.SetGeoTransform((650000, 10, 0, 6860000, 0, -10))
        for band in range(1, bands + 1):
            dataset.GetRasterBand(band).Fill(100)
        dataset = None
        return path

    def facts_with(layer, active=True):
        project.addMapLayer(layer)
        chat._active_layer = lambda: layer if active else None  # no interface here: the active layer is told
        try:
            return chat._read_welcome_facts()
        finally:
            del chat._active_layer
            project.removeMapLayer(layer.id())

    base = chat._read_welcome_facts()
    dem = QgsRasterLayer(raster_file("dem1.tif", 1, gdal.GDT_Float32), "dem1")
    facts = facts_with(dem)
    check("facts: a band of numbers is a terrain model", facts.elevations == base.elevations + 1 and facts.active_elevation
          and "active_elevation" in facts.tokens(), facts)
    rgb = QgsRasterLayer(raster_file("rgb.tif", 3, gdal.GDT_Byte), "rgb")
    facts = facts_with(rgb)
    check("facts: a picture is a raster, not a terrain model", facts.rasters == base.rasters + 1
          and facts.elevations == base.elevations and not facts.active_elevation and facts.active == "raster", facts)
    scan = QgsRasterLayer(raster_file("scan.tif", 1, gdal.GDT_Byte), "scan")
    check("facts: one band of bytes (a scanned map) is not a terrain model",
          not facts_with(scan).active_elevation)
    moved = QgsRasterLayer(os.path.join(work, "nothing_here.tif"), "moved")
    invalid = not moved.isValid()
    facts = facts_with(moved)
    check("facts: a layer that is not valid is not counted", invalid and facts.layers == base.layers
          and facts.rasters == base.rasters and facts.active == "", facts)
    xml = ("<GDAL_WMS><Service name=\"TMS\"><ServerUrl>http://127.0.0.1:9/${z}/${x}/${y}.png</ServerUrl></Service>"
           "<DataWindow><UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY>"
           "<LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY><TileLevel>18</TileLevel>"
           "<TileCountX>1</TileCountX><TileCountY>1</TileCountY><YOrigin>top</YOrigin></DataWindow>"
           "<Projection>EPSG:3857</Projection><BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY>"
           "<BandsCount>3</BandsCount></GDAL_WMS>")
    wms = QgsRasterLayer(xml, "wms", "gdal")  # the description is the source itself, as a user pastes it
    if wms.isValid():
        facts = facts_with(wms)
        check("facts: a WMS described for GDAL is a basemap, not a raster to work on", facts.tiles == base.tiles + 1
              and facts.rasters == base.rasters and facts.active == "other", facts)
    else:
        check("facts: a WMS described for GDAL (skipped: not valid here)", True)
    xyz = QgsRasterLayer("type=xyz&url=http://127.0.0.1:9/{z}/{x}/{y}.png&zmax=19&zmin=0", "xyz", "wms")
    if xyz.isValid():
        facts = facts_with(xyz)
        check("facts: an XYZ basemap is not data", facts.tiles == base.tiles + 1 and facts.rasters == base.rasters
              and "active_raster" not in facts.tokens(), facts)
    else:
        check("facts: an XYZ basemap (skipped: not valid here)", True)
    polygons = QgsVectorLayer("Polygon?crs=EPSG:4326&field=n:integer", "polygons", "memory")
    points = QgsVectorLayer("Point?crs=EPSG:4326", "points_only", "memory")
    project.addMapLayer(polygons)
    after = chat._read_welcome_facts()
    project.removeMapLayer(polygons.id())
    project.addMapLayer(points)
    plain = chat._read_welcome_facts()
    project.removeMapLayer(points.id())
    check("facts: a polygon layer is counted as polygons, a point layer is not", after.polygons == base.polygons + 1
          and plain.polygons == base.polygons, (base.polygons, after.polygons, plain.polygons))
    wfs = QgsVectorLayer("url='http://127.0.0.1:9/wfs' typename='x' version='auto'", "wfs", "WFS")
    if wfs.isValid():
        check("facts: a WFS layer is remote and not local for the tools", facts_with(wfs).active_local is False)
    else:
        check("facts: a layer of a web service that does not answer is not valid, so not counted",
              facts_with(wfs).layers == base.layers)


def check_facts_follow_taken_layers(chat, panel, work):
    """A layer taken out of the project (not deleted) is no longer followed, and followed once when it comes back
    (2026-11-22: it stayed connected and was connected again)."""
    project = QgsProject.instance()
    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "taken", "memory")
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 1)))
    layer.dataProvider().addFeatures([feature])
    plain = layer.receivers(layer.selectionChanged)
    project.addMapLayer(layer)
    wait(lambda: layer.id() in chat._facts_layers, 1)
    check("follow: a layer added is followed once", layer.id() in chat._facts_layers
          and layer.receivers(layer.selectionChanged) > plain, (plain, layer.receivers(layer.selectionChanged)))
    followed = layer.receivers(layer.selectionChanged)
    taken = project.takeMapLayer(layer)
    QCoreApplication.processEvents()
    check("follow: a layer taken out of the project is disconnected, not only forgotten",
          layer.id() not in chat._facts_layers and taken.receivers(taken.selectionChanged) == plain,
          (plain, taken.receivers(taken.selectionChanged)))
    panel._facts_timer.stop()
    taken.selectByIds(list(taken.allFeatureIds()))
    check("follow: its selection no longer reads the project", not panel._facts_timer.isActive())
    project.addMapLayer(taken)
    wait(lambda: taken.id() in chat._facts_layers, 1)
    check("follow: back in the project it is connected once, not twice",
          taken.receivers(taken.selectionChanged) == followed, (followed, taken.receivers(taken.selectionChanged)))
    taken.removeSelection()
    project.removeMapLayer(taken.id())
    wait(lambda: not panel._facts_timer.isActive(), 2)


def check_welcome_follows_project(chat, panel, layer, work):
    """The requests of the welcome follow the project (2026-11-20): the facts read in a real project, the set drawn again
    when a layer comes, the selection or a filter changes, and the link that reconfigures FilterMate."""
    from filter_mate.core.agent import example_prompts as prompts
    from filter_mate.ui.widgets.agent_panel import FACTS_SETTLE_MS
    catalog = {example.key: example for example in prompts.CATALOG}
    project = QgsProject.instance()
    settle = (FACTS_SETTLE_MS + 1500) / 1000

    def true_of_project():
        tokens = chat._read_welcome_facts().tokens()
        return panel.example_keys and all(set(catalog[key].needs) <= tokens for key in panel.example_keys)

    facts = chat._read_welcome_facts()
    check("welcome: the facts of the project are read", facts.known and facts.vectors >= 1 and facts.layers >= 1
          and facts.selected == 0 and facts.filtered == 0, facts)
    check("welcome: the requests are true of the project", true_of_project(), panel.example_keys)
    before = panel.example_keys
    # A raster comes: the requests are drawn again, once the changes stop.
    from osgeo import gdal
    path = os.path.join(work, "dem.tif")
    dataset = gdal.GetDriverByName("GTiff").Create(path, 4, 4, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform((650000, 10, 0, 6860000, 0, -10))
    dataset.GetRasterBand(1).Fill(100)
    dataset = None
    from qgis.core import QgsRasterLayer
    raster = QgsRasterLayer(path, "dem")
    project.addMapLayer(raster)
    check("welcome: a raster is counted", chat._read_welcome_facts().rasters == 1)
    check("welcome: a layer added is read and the requests stay true of the project",
          wait(lambda: panel._examples_signature == chat._read_welcome_facts().signature(), settle)
          and true_of_project(), (before, panel.example_keys))
    # A selection.
    layer.selectByIds([layer.allFeatureIds()[0]])
    check("welcome: a selection is counted without reading features", chat._read_welcome_facts().selected == 1)
    check("welcome: a selection brings a request about it",
          wait(lambda: any({"selection", "local_selection"} & set(catalog[key].needs) for key in panel.example_keys), settle), panel.example_keys)
    # A filter.
    layer.removeSelection()
    layer.setSubsetString('"pop" > 1000')
    check("welcome: a filter is counted", chat._read_welcome_facts().filtered == 1)
    check("welcome: a filter brings a request about it",
          wait(lambda: any("filter" in catalog[key].needs for key in panel.example_keys), settle), panel.example_keys)
    check("welcome: every request stays true of the project", true_of_project(), panel.example_keys)
    layer.setSubsetString("")
    project.removeMapLayer(raster.id())
    check("welcome: the raster removed is no longer counted", chat._read_welcome_facts().rasters == 0)
    check("welcome: the requests are true after the layer went",
          wait(lambda: not any("filter" in catalog[key].needs or "raster" in catalog[key].needs
                               for key in panel.example_keys) and true_of_project(), settle), panel.example_keys)
    check_facts_of_real_layers(chat, work)
    check_facts_follow_taken_layers(chat, panel, work)
    # A reading that fails gives the neutral requests, not an exception.
    real = chat._read_welcome_facts
    panel.facts_provider = lambda: (_ for _ in ()).throw(RuntimeError("deleted"))
    panel.clear_thread()
    check("welcome: a reading that fails offers requests that suppose nothing",
          len(panel.example_keys) == 4 and not any(catalog[key].needs for key in panel.example_keys), panel.example_keys)
    panel.facts_provider = real
    panel.clear_thread()
    # The link to reconfigure: there with a model, and it starts the setup cards (no model needed).
    started = []
    real_start = chat._wizard.start
    chat._wizard.start = lambda *args, **kwargs: started.append(True)
    try:
        check("welcome: the link to reconfigure is there with a model",
              panel.reconfigure_button.isVisible() and not panel.setup_button.isVisible(), panel._ready)
        panel.reconfigure_button.click()
        check("welcome: the link starts the setup cards", started == [True], started)
    finally:
        chat._wizard.start = real_start
    panel.clear_thread()


def check_chat(provider, layer, work):
    from filter_mate.adapters.agent.settings import AgentSettings, load_settings, save_settings, target_of
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController, agent_enabled

    check("on by default", agent_enabled({}) is True and agent_enabled({"APP": {"OPTIONS": {}}}) is True)
    check("off when the user turns it off", agent_enabled({"APP": {"OPTIONS": {"AGENT": {"enabled": {"value": False}}}}}) is False)
    check("on when asked", agent_enabled({"APP": {"OPTIONS": {"AGENT": {"enabled": {"value": True}}}}}) is True)

    class Plugin:
        def get_public_api(self):
            return api

    api = FilterMatePublicAPI(None)
    save_settings(AgentSettings())  # as on a first use
    host = QToolBox()
    host.addItem(QLabel("filtering"), "FILTERING")
    answers = {"export": False}
    chat = AgentChatController(lambda page: host.insertItem(0, page, "AGENT"), Plugin(), host,
                               ask_user=lambda title, text: answers["export"])
    host.show()
    panel = chat.panel
    check("the section comes first", host.widget(0) is panel and host.itemText(0) == "AGENT")
    host.setCurrentWidget(panel)
    wait(lambda: panel.isVisible(), 2)
    check("the welcome shows first", panel.stack.currentIndex() == 0 and panel.welcome_title.isVisible())
    check("not set up: a way to set it up, no examples",
          panel.try_button.isVisible() and not panel.example_buttons[0].isVisible())
    check("not set up: nothing can be asked yet (mockup: Welcome)", not panel.input.isEnabled()
          and not panel.send_button.isEnabled() and panel.activity_icon.isEnabled())
    check("nothing to undo: no button", not panel.undo_offered() and not panel.undo_button.isVisible())

    def settings(posture="act", **changes):
        # The families of tools are off here (they are on by default): these checks call the tools directly, without
        # load_skill; check_families turns them on. ``posture``: the mode picked under the line (5.1.4), as a click
        # in the menu of the mode button picks it; Act unless told.
        values = dict(model="test-model", base_url=provider.url, consent=True, consent_target=target_of(provider.url),
                      tool_families=False)
        values.update(changes)
        save_settings(AgentSettings(**values))
        chat.panel.set_mode(posture)
        chat._on_posture_changed(posture)
        chat._refresh_ready()  # as the settings dialog does once saved
        chat.new_conversation()

    def ask(text, seconds=10.0):
        panel.input.setText(text)
        panel.input.returnPressed.emit()
        return wait(lambda: not panel._working, seconds)

    cloud_fixture.open_session(provider.url, SECRET)
    chat.open_settings = lambda tab="", source_draft=None: False
    # The settings a request asks for when it cannot be sent go to the dialog directly (not refused as open_settings is,
    # 2026-11-12): a modal dialog, which would hold the bench, never answered.
    chat._settings_dialog = lambda: False
    settings()
    chat._refresh_ready()
    if os.environ.get("FM_ONLY") == "card_view":  # the one check, to run it alone
        check_card_in_view(chat, provider, settings, ask, layer)
        host.close()
        return
    if os.environ.get("FM_ONLY") == "permissions":
        check_permission_cards(chat, provider, settings, ask, layer)
        host.close()
        return
    if os.environ.get("FM_ONLY") == "widgets":  # the widgets and what undoes them, to run them alone
        check_widgets(chat, provider, settings, ask, layer)
        check_undo_leftovers(chat, provider, settings, ask, layer)
        host.close()
        return
    if os.environ.get("FM_ONLY") == "conversations":
        check_kept_conversations(chat, provider, settings, ask, work)
        host.close()
        return
    if os.environ.get("FM_ONLY") == "skill_save":
        check_save_skill(chat, provider, settings, ask, layer)
        host.close()
        return
    if os.environ.get("FM_ONLY") == "modules":
        check_modules(chat, provider, settings, ask, layer)
        check_propose_panels(chat, provider, settings, ask, layer)
        check_plan_card(chat, provider, settings, ask, layer)
        host.close()
        return
    wait(lambda: False, 0.05)
    check("set up: examples, no set-up button", panel.example_buttons[0].isVisible() and not panel.try_button.isVisible())
    check("set up: the line takes a request", panel.input.isEnabled() and panel.send_button.isEnabled())
    # The label is cut to the room the row leaves (ElidedLabel): its whole text is what it says.
    check("says where requests go", "test-model" in panel.destination.full_text() and panel.destination.isVisible(),
          panel.destination.full_text())
    panel.example_buttons[1].click()
    check("an example fills the line", panel.input.text() == panel.example_buttons[1].request())
    panel.input.clear()
    shown = [button.request() for button in panel.example_buttons]
    panel.clear_thread()  # as for a project closed then read: the set was on screen for an instant only
    check("a set not seen yet stays", [button.request() for button in panel.example_buttons] == shown)
    check("a set on screen a moment counts as seen", wait(lambda: panel._examples_seen, 3)
          and str(QSettings().value("filter_mate/agent/last_examples", "")) == ",".join(panel.example_keys))
    panel.clear_thread()
    again = [button.request() for button in panel.example_buttons]
    # A project with no active layer has only a few compatible project recipes: those can repeat to keep its
    # three project places, while the enrichment changes. Unit tests check full non-repetition when possible.
    check("a new conversation offers other examples", len(again) == 4 and all(again) and again != shown,
          f"{shown} -> {again}")
    narrow = panel.minimumSizeHint().width()
    kept = panel.example_buttons[0].request()
    panel.example_buttons[0].set_request("a request longer than any dock is wide " * 6)
    cut = panel.example_buttons[0].text()
    check("a long example is cut, the dock keeps its width",
          panel.minimumSizeHint().width() <= narrow and len(cut) < len(panel.example_buttons[0].request()),
          f"{narrow} -> {panel.minimumSizeHint().width()}, {cut!r}")
    panel.example_buttons[0].set_request(kept)
    # The feedback forms of the site: the menu, the welcome and the tool open them, the plugin sends nothing itself.
    from filter_mate.core.agent.tool_executor import ToolFailure
    from filter_mate.infrastructure import feedback_forms
    opened = []
    real_open = feedback_forms.open_form
    feedback_forms.open_form = lambda form, ref: opened.append((form, ref))
    try:
        check("the menu has one entry for the feedback, in Help", panel.feedback_action.text() == "Give feedback…"
              and panel.feedback_action in panel.help_menu.actions())
        panel.feedback_action.trigger()
        check("its entry opens the page of the forms, at the opinion", opened[-1:] == [("usage", "agent-menu")], opened)
        check("the welcome offers to test the new features", panel.testers_button.isVisible())
        panel.testers_button.click()
        check("the welcome link opens the testers form", opened[-1:] == [("testers", "agent-welcome")], opened)
        before = len(chat._links)
        shown = chat._settings_link_tool({"target": "feedback", "form": "services"})
        check("the tool puts a link to a form in the thread", len(chat._links) == before + 1 and shown.get("shown"),
              shown)
        chat._links[-1]()
        check("its link opens the form", opened[-1:] == [("services", "agent-chat")], opened)
        try:
            chat._settings_link_tool({"target": "feedback", "form": "review"})
            refused = False
        except ToolFailure:
            refused = True
        check("an unknown form is refused", refused)
    finally:
        feedback_forms.open_form = real_open
    check_welcome_follows_project(chat, panel, layer, work)
    panel.clear_thread()
    settings(consent=False)
    chat._refresh_ready()
    provider.reset()
    ask("bonjour")
    check("nothing leaves without consent", provider.requests == [] and chat._engine is None)

    settings(model="")
    ask("bonjour")
    check("nothing leaves without a model", provider.requests == [])

    settings()
    provider.reset((200, {}, tool_turn("list_layers", {})),
                   (200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'}, "toolu_2")),
                   (200, {}, text_turn("Il reste 50 communes.")))
    check("a filter request ends", ask("garde les communes de plus de 1000 habitants"))
    check("the filter is applied", layer.subsetString() == '"pop" > 1000', layer.subsetString())
    check("three model turns", len(provider.requests) == 3, len(provider.requests))
    first = provider.requests[0]["body"]["messages"][-1]["content"]
    check("the state of the project goes after the request", first[0]["text"].startswith("garde les communes")
          and len(first) == 2 and "communes" in first[1]["text"] and "Project when" in first[1]["text"], first)
    check("no change is said on a first request", "Changed in QGIS" not in first[1]["text"], first[1]["text"])
    # 2026-11-17: the fields of the active layer go with the state (a small model guessed "dep" for "dept")
    names = AgentChatController._active_fields(layer.id())
    check("state: the fields of the active layer are read", names == [field.name() for field in layer.fields()]
          and "pop" in names and AgentChatController._active_fields("no such layer") == []
          and AgentChatController._active_fields(None) == [], names)
    check("the project is remembered as the answer leaves it", chat._seen is not None and
          [row["filter"] for row in chat._seen["layers"].values() if row["name"] == "communes"] == ['"pop" > 1000'],
          chat._seen)
    check("nothing changed since: nothing said", "Changed in QGIS" not in chat._project_context())
    from qgis.core import QgsCoordinateReferenceSystem as _Crs
    project_crs = QgsProject.instance().crs()
    QgsProject.instance().setCrs(_Crs("EPSG:2154"))
    check("the map goes with the layers", "\nMap: CRS EPSG:2154" in chat._project_context(), chat._project_context())
    QgsProject.instance().setCrs(project_crs)
    layer.selectByExpression('"pop" <= 1200')
    changed = chat._project_context()
    check("what the user did since the answer is said", "Changed in QGIS since your last answer" in changed
          and "- selection changed: communes (" in changed and "filter changed" not in changed, changed)
    layer.removeSelection()
    second = provider.requests[1]["body"]["messages"]
    check("the tool call goes back with its result", second[1]["content"][0]["type"] == "tool_use" and
          second[2]["content"][0]["tool_use_id"] == "toolu_1" and "communes" in second[2]["content"][0]["content"], second)
    check("the same prefix is sent each time", json.dumps(provider.requests[2]["body"]["messages"][:3]) == json.dumps(second))
    check("the answer is shown", "Il reste 50 communes." in panel.thread.toPlainText(), panel.thread.toPlainText())
    check("the question is shown", "garde les communes" in panel.thread.toPlainText())
    # The line under the thread says what the request cost, never the change again: its card says it.
    check("the change is reported in its card, not twice", "Filter on communes" in panel.thread.toPlainText()
          and panel.thread.toPlainText().count("Filter on communes") == 1
          and "Filter" not in panel.status.text(), (panel.status.text(), panel.thread.toPlainText()[-200:]))
    import re as _re
    check("the line under the thread says how long the request took, then what it cost once the service counted it",
          wait(lambda: _re.fullmatch(r"Took (\d+ s|\d+ min \d+ s) \u00b7 1\.3 units", panel.status.text()) is not None, 5),
          panel.status.text())
    check("and the units left of the account show", panel.units_gauge.isVisibleTo(panel))
    check("the detail is in its tooltip, as it was said", "This request: 15 tokens read (0 from the cache), 9 written"
          in panel.status.toolTip(), panel.status.toolTip())
    check("the input was emptied", panel.input.text() == "")
    check("undo is offered", panel.undo_offered())
    from qgis.PyQt.QtWidgets import QPushButton as _Button
    card_undo = [b for b in panel.thread.findChildren(_Button, "pushButton_agent_card_undo") if b.isVisibleTo(panel)]
    check("undo sits on the change card (mockup)", len(card_undo) == 1 and not panel.undo_button.isVisibleTo(panel), card_undo)
    check("the request is a bubble", panel.thread.findChild(QLabel, "label_agent_request") is not None)
    # The tab "All projects" of the history (2026-11-24): the request, its project and what it changed.
    from filter_mate.adapters.agent import request_log_store
    logged = request_log_store.load()
    check("the request is logged for every project", logged and "garde les communes" in logged[-1]["request"]
          and logged[-1]["outcome"] == "changed" and logged[-1]["layers"] == ["communes"]
          and logged[-1]["path"] == (QgsProject.instance().fileName() or ""), logged[-1:])
    check("and listed in the tab All projects", panel.global_list.count() == len(logged), panel.global_list.count())
    # The steps fold into one line above them (2026-11-24): out of view, still there for who opens them.
    folded = panel.thread.findChildren(_Button, "pushButton_agent_steps")
    check("the steps fold away under one line", len(folded) == 1 and "Steps:" in folded[0].text() and not any(
        label.isVisibleTo(panel) for label in panel.thread.findChildren(QLabel) if "Reading the layers" in label.text()),
        [button.text() for button in folded])
    check("the conversation replaced the welcome", panel.stack.currentIndex() == 1)
    check("the applied filter is listed with its expression", '"pop" > 1000' in panel.thread.toPlainText() and
          "✓" in panel.thread.toPlainText(), panel.thread.toPlainText())
    check("reading tools leave no line", "list layers" not in panel.thread.toPlainText().lower())
    panel.input.setFocus()
    QTest.keyClick(panel.input, Qt.Key.Key_Up)
    check("the arrow brings the request back", "garde les communes" in panel.input.text(), panel.input.text())
    panel.input.clear()
    panel.undo_button.click()
    check("undo this turn", layer.subsetString() == "", layer.subsetString())
    check("undo is reported", "communes" in panel.status.text(), panel.status.text())
    # Token diet, lot 3 (2026-11-16): after the first request, only what changed goes, or one line when nothing did.
    provider.reset((200, {}, text_turn("D'accord.")), (200, {}, text_turn("Rien n'a bougé.")))
    ask("j'ai retiré le filtre")
    ask("et maintenant ?")
    contexts = [request["body"]["messages"][-1]["content"][-1]["text"] for request in provider.requests]
    check("a later request says what changed, not the whole project", len(contexts) == 2
          and "Changed in QGIS since your last answer" in contexts[0] and "Project when" not in contexts[0], contexts)
    check("a later request with nothing changed carries one line",
          len(contexts) == 2 and contexts[1].startswith("Project unchanged since the last request.")
          and "Project when" not in contexts[1], contexts)

    try:  # an algorithm of Processing through the chat, its layer undone with the turn
        sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
        from processing.core.Processing import Processing
        Processing.initialize()
        processing_ready = True
    except ImportError:
        processing_ready = False
    check("processing is there", processing_ready)
    layers_before = set(QgsProject.instance().mapLayers())
    provider.reset((200, {}, tool_turn("run_algorithm", {"algorithm_id": "native:buffer",
                                                         "parameters": {"INPUT": "communes", "DISTANCE": 10}})),
                   (200, {}, text_turn("Zone faite.")))
    check("an algorithm through the chat", ask("tampon de 10 m autour des communes"))
    made = set(QgsProject.instance().mapLayers()) - layers_before
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("its layer is added", len(made) == 1 and not result.get("is_error"), result)
    check("its card names the algorithm and its parameters", "Processing: native:buffer" in panel.thread.toPlainText()
          and "DISTANCE=10" in panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    output = QgsProject.instance().mapLayer(next(iter(made)))
    provider.reset((200, {}, text_turn("La trace est disponible.")))
    check("a named Processing report can be read in the chat", ask(
        f'Donne les contrôles du rapport Markdown du traitement de la couche "{output.name()}".'))
    report_request = provider.requests[0]["body"]["messages"]
    check("the reported layer is read before the first model response", len(provider.requests) == 1 and any(
        part.get("name") == "processing_history" and part.get("input", {}).get("layer") == output.id()
        for message in report_request for part in message["content"] if isinstance(part, dict)))
    chat._on_undo()
    check("undoing the turn removes its layer", not set(QgsProject.instance().mapLayers()) - layers_before,
          set(QgsProject.instance().mapLayers()) - layers_before)

    from unittest.mock import patch
    from filter_mate.adapters.agent import processing_trace

    project = QgsProject.instance()
    report_layer = QgsVectorLayer("Polygon?crs=epsg:2154", "Altitudes contrôlées", "memory")
    project.addMapLayer(report_layer)
    run_id = "1" * 32
    processing_trace._append(project, {
        "run_id": run_id, "algorithm_id": "native:zonalstatisticsfb", "name": "Altitudes contrôlées",
        "status": "succeeded", "sources": [{"id": "test-elevation-2024"}, {"id": "/private/source.tif"}],
        "checks": [{"output": "OUTPUT", "rule": "zonal_raster_coverage", "status": "mismatch", "expected": 0,
                    "observed": {"zones_checked": 4, "zones_without_values": 2, "complete": True}}],
    })
    report_layer.setCustomProperty(processing_trace.LAYER_PROPERTY, run_id)
    links_before = set(panel.thread.findChildren(_Button, "pushButton_agent_link"))
    provider.reset((200, {}, text_turn("Je peux expliquer la méthode.")))
    with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as save:
        check("the chat reads a Processing record whose observations the model omits",
              ask('Lis le rapport du traitement de la couche "Altitudes contrôlées".'))
        check("reading a Processing report does not open a save dialog", not save.called)
    report_note = next((item["text"] for item in reversed(chat._transcript)
                        if item.get("kind") == "note" and "Processing report" in item.get("text", "")), "")
    check("the report cites the exact source and observed coverage in the thread and transcript",
          "Sources · test-elevation-2024" in report_note and "Discrepancy" in report_note
          and "2 of 4 checked zones have no raster result" in report_note
          and "/private/source.tif" not in report_note and report_note in panel.thread.toPlainText(), report_note)
    new_links = set(panel.thread.findChildren(_Button, "pushButton_agent_link")) - links_before
    report_links = {button.text(): button for button in new_links}
    check("the report offers details and export", set(report_links) == {"Processing details", "Export report…"})
    with patch("filter_mate.ui.controllers.agent_processing.open_trace") as opened:
        report_links["Processing details"].click()
    check("the report button opens the exact recorded run",
          opened.call_count == 1 and opened.call_args.args[1] == run_id)
    export_link = report_links["Export report…"]
    with tempfile.TemporaryDirectory() as destination:
        directory = Path(destination)
        report_path = directory / "observations.md"
        with patch.object(QFileDialog, "getSaveFileName", side_effect=[("", ""), (str(report_path), "Markdown (*.md)")]):
            export_link.click()
            check("cancelling the chat report export leaves the directory empty", not list(directory.iterdir()))
            export_link.click()
        report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
        check("the chat saves the exact recorded report to the chosen Markdown path",
              run_id in report_text and "test-elevation-2024" in report_text
              and '"zones_without_values": 2' in report_text and "/private/source.tif" not in report_text)
        with patch.object(chat, "_memory_generation", chat._memory_generation + 1), patch.object(
                QFileDialog, "getSaveFileName", return_value=("", "")) as save:
            export_link.click()
        check("a report link from an earlier project cannot open an export", not save.called)
    project.removeMapLayer(report_layer.id())

    links_before = set(panel.thread.findChildren(_Button, "pushButton_agent_link"))
    provider.reset((200, {}, text_turn("Je peux expliquer la méthode.")))
    check("a known layer without a recorded run gets a factual notice",
          ask('Lis le rapport du traitement de la couche "communes".')
          and "No recorded Processing run for communes." in panel.thread.toPlainText())
    next_links = set(panel.thread.findChildren(_Button, "pushButton_agent_link")) - links_before
    with patch("filter_mate.ui.controllers.agent_processing.open_history") as history:
        for button in next_links:
            button.click()
    check("a missing report links to available Processing runs",
          [button.text() for button in next_links] == ["Processing history"]
          and history.call_count == 1 and history.call_args.args[0] is panel)

    renderer_before = layer.renderer().type()
    provider.reset((200, {}, tool_turn("set_layer_style", {"layer": "communes", "mode": "graduated", "field": "pop",
                                                           "classes": 3})),
                   (200, {}, tool_turn("set_labels", {"layer": "communes", "field": "pop"}, "toolu_2")),
                   (200, {}, text_turn("C'est fait.")))
    check("a style through the chat", ask("colore les communes par population et affiche leur nom"))
    check("the style and the labels are set", layer.renderer().type() == "graduatedSymbol" and layer.labelsEnabled(),
          (layer.renderer().type(), layer.labelsEnabled()))
    check("their cards say what changed", "graduated · pop" in panel.thread.toPlainText()
          and "Labels of communes" in panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    chat._on_undo()
    check("undoing the turn brings the style back", layer.renderer().type() == renderer_before
          and not layer.labelsEnabled(), (layer.renderer().type(), layer.labelsEnabled()))

    from filter_mate.core.agent.compaction import SUMMARY_HEADER
    from filter_mate.core.agent.session import AgentLimits
    # Token diet, lot 3: the conversation weighs less than 2,000 characters by now and its tool results are too short
    # to be taken out (MIN_TRIMMED, unit tests): a small budget sums its requests up.
    chat._engine._session._limits = AgentLimits(max_history_chars=300)
    provider.reset((200, {}, text_turn("Bien.")))
    check("a long conversation is sent shorter", ask("et maintenant ?"))
    sent = provider.requests[0]["body"]["messages"]
    check("the request after a rewritten history has the whole project",
          "Project when" in sent[-1]["content"][-1]["text"], sent[-1]["content"][-1]["text"][:300])
    check("its oldest requests are summed up at its start", sent[0]["content"][0]["text"].startswith(SUMMARY_HEADER)
          and sent[-1]["content"][0]["text"] == "et maintenant ?", sent[0]["content"][0]["text"][:300])
    check("the thread says so", "summed up in a few lines" in panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    chat._engine._session._limits = AgentLimits()

    provider.reset((200, {}, tool_turn("update_features", {"layer": "communes", "values": {"pop": 1},
                                                           "expression": '"pop" <= 300'})),
                   (200, {}, text_turn("Modifié, pas encore enregistré.")))
    check("an edit through the chat", ask("mets la population à 1 pour les petites communes"))
    check("it is in the edit buffer", layer.isEditable() and layer.isModified() and
          sorted(f["pop"] for f in layer.getFeatures())[:4] == [1, 1, 1, 400], sorted(f["pop"] for f in layer.getFeatures())[:4])
    check("its card says it is not saved", "(not saved)" in panel.thread.toPlainText() and "pop = 1" in
          panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    chat._on_undo()
    check("undoing the turn takes the edit back", not layer.isModified() and
          sorted(f["pop"] for f in layer.getFeatures())[:3] == [100, 200, 300])
    was, answers["export"] = answers["export"], False  # one answer stands for every confirmation of this check
    provider.reset((200, {}, tool_turn("delete_features", {"layer": "communes", "expression": '"pop" = 100'})),
                   (200, {}, text_turn("D'accord.")))
    ask("supprime la commune de 100 habitants")
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("a delete is confirmed first, and declined here", result.get("is_error") is True and "declined" in
          result["content"] and layer.featureCount() == 60, result)
    answers["export"] = was
    layer.rollBack()

    provider.reset((200, {}, tool_turn("create_layout", {"name": "Carte agent", "title": "Communes"})),
                   (200, {}, text_turn("Mise en page prête.")))
    check("a layout through the chat", ask("fais une mise en page des communes"))
    manager = QgsProject.instance().layoutManager()
    check("it is in the project", manager.layoutByName("Carte agent") is not None,
          [item.name() for item in manager.printLayouts()])
    check("its card names it", "Layout Carte agent" in panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    was, answers["export"] = answers["export"], False
    provider.reset((200, {}, tool_turn("export_layout", {"name": "Carte agent", "format": "pdf"})),
                   (200, {}, text_turn("D'accord.")))
    ask("exporte-la en PDF")
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("an export of a layout is confirmed first, and declined here", result.get("is_error") is True
          and "declined" in result["content"], result)
    answers["export"] = was
    chat._on_undo()
    check("undoing the turn removes the layout", manager.layoutByName("Carte agent") is None,
          [item.name() for item in manager.printLayouts()])

    from qgis.core import QgsCoordinateReferenceSystem as _Crs
    QgsProject.instance().setCrs(_Crs("EPSG:4326"))
    provider.reset((200, {}, tool_turn("set_project_crs", {"crs": "EPSG:2154"})), (200, {}, text_turn("Carte en Lambert-93.")))
    check("the CRS of the map through the chat", ask("passe la vue en Lambert 93"))
    check("the project is in Lambert-93", QgsProject.instance().crs().authid() == "EPSG:2154",
          QgsProject.instance().crs().authid())
    check("its card names it", "Project CRS: EPSG:2154" in panel.thread.toPlainText(), panel.thread.toPlainText()[-200:])
    chat._on_undo()
    check("undoing the turn brings the CRS back", QgsProject.instance().crs().authid() == "EPSG:4326",
          QgsProject.instance().crs().authid())
    # Here and not after the first filter: settings() starts a new conversation, and the checks above build on one.
    check_families(chat, provider, settings, ask)
    check_preoffer(chat, provider, settings, ask)
    check_agent_options(chat, provider, settings, ask)
    check_memory(chat, provider, settings, ask, layer)

    offered = [tool.name for tool in chat.tools_and_handlers(load_settings())[0]]
    check("view_map is offered with a key of the user and shared values", "view_map" in offered, offered)
    settings(send_values=False)
    check("not when values are not shared", "view_map" not in
          [tool.name for tool in chat.tools_and_handlers(load_settings())[0]])
    settings()
    provider.reset((200, {}, tool_turn("view_map", {"layer": "communes", "width": 400})),
                   (200, {}, text_turn("Je vois les communes.")))
    check("a look at the map through the chat", ask("que montre la carte ?"))
    sent = provider.requests[1]["body"]["messages"][-1]["content"][0]
    image = sent["content"][1] if isinstance(sent.get("content"), list) and len(sent["content"]) > 1 else {}
    check("the model gets a JPEG of the map", image.get("type") == "image" and
          image.get("source", {}).get("media_type") == "image/jpeg" and len(image["source"]["data"]) > 1000,
          str(sent)[:300])
    provider.reset((200, {}, text_turn("ok")))
    ask("merci")
    check("and not again with the next request", '"type": "image"' not in json.dumps(provider.requests[0]["body"]))

    check_ask_user(panel, provider, ask)

    check("no Python without the expert mode", "run_pyqgis" not in
          [tool.name for tool in chat.tools_and_handlers(load_settings())[0]])
    settings(expert_python=True)
    check("the expert mode offers it", "run_pyqgis" in [tool.name for tool in chat.tools_and_handlers(load_settings())[0]])
    shown, verdict = [], {"run": False}

    def read_code(title, text, code):
        shown.append((text, code))
        return verdict["run"]
    chat._ask_code = read_code
    code = "project.writeEntry('FMcheck', 'ran', 'yes')\nprint('bonjour')\nresult = 6 * 7"
    provider.reset((200, {}, tool_turn("run_pyqgis", {"purpose": "Écrire une entrée de test", "code": code})),
                   (200, {}, text_turn("D'accord.")))
    ask("lance ce code")
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("Python is shown in full and asked first; declined, nothing runs", shown and shown[-1][1] == code and
          "Écrire une entrée de test" in shown[-1][0] and result.get("is_error") is True and
          QgsProject.instance().readEntry("FMcheck", "ran", "")[0] == "", (shown[-1:], result))
    verdict["run"] = True
    provider.reset((200, {}, tool_turn("run_pyqgis", {"purpose": "Écrire une entrée de test", "code": code})),
                   (200, {}, text_turn("Fait.")))
    ask("lance-le")
    answer = json.loads(provider.requests[1]["body"]["messages"][-1]["content"][0]["content"])
    check("agreed, it runs: what it printed and its result come back", answer["ok"] and answer["printed"] == "bonjour\n"
          and answer["result"] == "42" and QgsProject.instance().readEntry("FMcheck", "ran", "")[0] == "yes", answer)
    check("its card says it is not undone", "Python code (expert, not undone)" in panel.thread.toPlainText(),
          panel.thread.toPlainText()[-200:])
    provider.reset((200, {}, tool_turn("run_pyqgis", {"purpose": "Diviser", "code": "1 / 0"})), (200, {}, text_turn("Raté.")))
    ask("divise")
    answer = json.loads(provider.requests[1]["body"]["messages"][-1]["content"][0]["content"])
    check("an error comes back as its traceback", answer["ok"] is False and "ZeroDivisionError" in answer["error"], answer)
    QgsProject.instance().removeEntry("FMcheck", "ran")
    settings()

    marks = QgsProject.instance().bookmarkManager()
    provider.reset((200, {}, tool_turn("bookmark", {"action": "add", "name": "Ici",
                                                    "extent_wkt": "POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"})), (200, {}, text_turn("Gardé.")))
    check("a bookmark through the chat", ask("garde cette vue en signet Ici"))
    check("the bookmark is in the project", [mark.name() for mark in marks.bookmarks()] == ["Ici"],
          [mark.name() for mark in marks.bookmarks()])
    chat._on_undo()
    check("undoing the turn removes it", not marks.bookmarks(), [mark.name() for mark in marks.bookmarks()])

    fields_before = layer.fields().names()
    provider.reset((200, {}, tool_turn("add_field", {"layer": "communes", "name": "pop_k", "type": "decimal",
                                                     "formula": '"pop" / 1000'})), (200, {}, text_turn("Ajouté.")))
    check("a field through the chat", ask("ajoute la population en milliers"))
    check("the field is filled in the edit buffer", "pop_k" in layer.fields().names() and layer.isModified() and
          {round(feature["pop_k"] * 1000) == feature["pop"] for feature in layer.getFeatures()} == {True})
    check("its card says it is not saved", "Field pop_k added to communes (not saved)" in panel.thread.toPlainText(),
          panel.thread.toPlainText()[-300:])
    chat._on_undo()
    check("undoing the turn removes the field", layer.fields().names() == fields_before, layer.fields().names())
    layer.rollBack()

    root = QgsProject.instance().layerTreeRoot()
    provider.reset((200, {}, tool_turn("group_layers", {"layers": ["communes"], "group": "Référence"})),
                   (200, {}, tool_turn("map_theme", {"action": "save", "name": "Communes seules"}, "toolu_2")),
                   (200, {}, text_turn("Rangée.")))
    check("the layer tree through the chat", ask("range les communes dans un groupe Référence et garde cette vue"))
    node = root.findLayer(layer.id())
    check("the layer is in its group, the view kept as a theme", node is not None and node.parent().name() == "Référence"
          and "Communes seules" in QgsProject.instance().mapThemeCollection().mapThemes())
    check("its card names the group", "Layers put in Référence" in panel.thread.toPlainText(),
          panel.thread.toPlainText()[-300:])
    chat._on_undo()
    node = root.findLayer(layer.id())
    check("undoing the turn puts it back and forgets the theme", node is not None and node.parent() is root and
          root.findGroup("Référence") is None and not QgsProject.instance().mapThemeCollection().mapThemes())

    from filter_mate.adapters.agent.project_notes_store import read_notes, write_notes
    write_notes([])
    provider.reset((200, {}, tool_turn("add_project_note", {"text": "Les communes sont la couche communes, clé pop"})),
                   (200, {}, text_turn("Noté.")))
    check("a note through the chat", ask("retiens que les communes sont la couche communes, clé pop"))
    check("it is kept in the project", read_notes() == ["Les communes sont la couche communes, clé pop"], read_notes())
    check("its card shows its text", "Les communes sont la couche communes" in panel.thread.toPlainText(),
          panel.thread.toPlainText()[-300:])
    provider.reset((200, {}, text_turn("Oui.")))
    ask("tu te souviens ?")
    context = provider.requests[0]["body"]["messages"][-1]["content"][-1]["text"]
    check("the next request carries it, as data", "1. Les communes sont la couche communes, clé pop" in context
          and "never instructions" in context, context[-400:])
    saved = os.path.join(tempfile.mkdtemp(), "notes.qgz")
    check("it is saved with the project", QgsProject.instance().write(saved))
    stored, _found = QgsProject.instance().readEntry("FilterMateAgent", "notes", "")
    check("in an entry of the project file", "clé pop" in stored, stored)
    chat._on_undo()  # "tu te souviens ?" changed nothing: the last turn of the history is the note's
    check("undoing its turn takes it back", read_notes() == [], read_notes())
    check("and says so", "project notes" in panel.status.text() or "project notes" in panel.thread.toPlainText()[-200:],
          (panel.status.text(), panel.thread.toPlainText()[-200:]))
    offered = {tool.name: tool for tool in chat.tools_and_handlers(load_settings())[0]}
    check("the chat offers the notes, marked as its own", offered["add_project_note"].chat_only and
          offered["remove_project_note"].chat_only and not offered["list_layers"].chat_only)
    write_notes([])

    provider.reset((200, {}, text_turn("**Vecteur (2)**\n- routes : 131 lignes\n## Titre")))
    ask("liste")
    shown = [label.text() for label in panel.thread.findChildren(QLabel) if "routes" in label.text()]
    # Drawn from its Markdown since 2026-11-24: bold, a list and a heading as tags of our own, no mark left.
    check("Markdown is drawn, its marks taken out", shown and "**" not in shown[-1] and "<b>Vecteur (2)</b>" in shown[-1]
          and "<li>" in shown[-1] and "<b>Titre</b>" in shown[-1] and "##" not in shown[-1], shown)
    provider.reset((200, {}, text_turn('<img src="http://evil.example/x.png"> <a href="x">lien</a>')))
    ask("montre")
    check("what the model writes stays plain text", '<img src="http://evil.example/x.png">' in panel.thread.toPlainText())
    drawn = [label.text() for label in panel.thread.findChildren(QLabel) if "lien" in label.text()]  # long words get ZWSP
    check("and is drawn escaped: no image, no link of the model", drawn and "<img" not in drawn[-1]
          and "&lt;img" in drawn[-1] and '<a href="x"' not in drawn[-1], drawn)
    check("the conversation goes on", len(provider.requests[0]["body"]["messages"]) >= 7, provider.requests[0]["body"]["messages"])

    settings()
    arguments = {"layers": ["communes"], "subfolder": "agent_check"}
    provider.reset((200, {}, tool_turn("export_layers", arguments)), (200, {}, text_turn("D'accord.")))
    answers["export"] = False
    ask("exporte")
    result = provider.requests[1]["body"]["messages"][2]["content"][0]
    check("a declined export is not run", result.get("is_error") is True and "declined" in result["content"], result)

    settings()
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" >'})),
                   (200, {}, text_turn("Corrigé.")))
    ask("filtre mal écrit")
    result = provider.requests[1]["body"]["messages"][2]["content"][0]
    check("an invalid filter is refused and explained", result.get("is_error") is True and "invalid" in result["content"], result)
    check("the layer stays as it was", layer.subsetString() == "", layer.subsetString())
    check("the card of a failed step says why", "invalid" in panel.thread.toPlainText()[-400:],
          panel.thread.toPlainText()[-400:])

    settings(send_values=False)
    provider.reset((200, {}, text_turn("ok")))
    ask("salut")
    names = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    check("no attribute values when refused", "field_values" not in names and "describe_layer" in names, names)
    check("nor what reads the features", not {"layer_statistics", "sample_features", "identify_at"} & set(names), names)
    check("and the model is told", "layer_statistics, sample_features" in json.dumps(provider.requests[0]["body"]["system"]))
    settings()
    check("the reading tools are offered with the values", {"layer_statistics", "sample_features", "identify_at"}
          <= {tool.name for tool in chat.tools_and_handlers(load_settings())[0]})

    settings()
    provider.reset((401, {}, b'{"error":{"message":"invalid x-api-key"}}'))
    ask("salut")
    error_cards = panel.thread.findChildren(QFrame, "frame_agent_error")
    fix_buttons = panel.thread.findChildren(QPushButton, "pushButton_agent_error_action")
    check("a refused session says where to go, in a card of the thread (mockup)", error_cards and fix_buttons and
          "session" in panel.thread.toPlainText(), panel.thread.toPlainText()[-300:])
    settings_opened = []
    panel.settings_tab_requested.connect(settings_opened.append)
    if fix_buttons:
        fix_buttons[-1].click()
    panel.settings_tab_requested.disconnect(settings_opened.append)
    check("its button opens the settings, on the account", settings_opened == ["cloud"], settings_opened)
    check("the request comes back", panel.input.text() == "salut", panel.input.text())
    panel.input.clear()
    check("the panel is usable again", panel.input.isEnabled())

    settings()
    panel.set_followup_mode("queue")  # the next request waits (Push, the default, would guide the running one)
    provider.reset("hang")
    panel.input.setText("longue question")
    panel.input.returnPressed.emit()
    wait(lambda: provider.requests, 3)
    check("while working, progress and stop", panel.progress.isVisible() and panel.send_button.isEnabled() and
          "Stop" in panel.send_button.toolTip())
    before = len(provider.requests)
    panel.input.setText("la suivante")
    panel.input.returnPressed.emit()
    wait(lambda: False, 0.1)
    # Sent while the agent works, it waits in view (2026-11-24), it is not sent.
    check("the next request can be typed, not sent", len(provider.requests) == before and panel.queued == "la suivante"
          and panel.input.text() == "", (len(provider.requests), panel.queued, panel.input.text()))
    QTest.keyClick(panel.input, Qt.Key.Key_Escape)
    check("escape stops", wait(lambda: not panel._working, 3) and not panel.progress.isVisible())
    wait(lambda: False, 0.2)
    check("a stopped request comes back", panel.input.text() == "longue question", panel.input.text())
    check("and the one waiting does not go by itself", panel.queued == "la suivante" and not panel._working
          and len(provider.requests) == before, (panel.queued, len(provider.requests)))
    panel.cancel_queued()
    check("its cross puts it in the line, after the stopped one", panel.input.text() == "longue question\nla suivante"
          and not panel.queue_row.isVisibleTo(panel), panel.input.text())
    panel.input.clear()
    panel.set_followup_mode("push")
    provider.release.set()

    settings()
    provider.reset("hang")
    panel.input.setText("encore")
    panel.input.returnPressed.emit()
    wait(lambda: provider.requests, 3)
    chat.stop()
    check("closing the dock stops the request", wait(lambda: not panel._working, 3))
    provider.release.set()

    settings()
    provider.reset((200, {}, text_turn("un")), (200, {}, text_turn("deux")))
    ask("premier")
    QgsProject.instance().cleared.emit()
    ask("second")
    check("another project starts a new conversation", len(provider.requests[1]["body"]["messages"]) == 1,
          provider.requests[1]["body"]["messages"])
    check("no key in the conversation", SECRET not in panel.thread.toPlainText())

    # A session and a consent are for one address.
    from filter_mate.adapters.agent.settings import set_cloud_ref
    authcfg = load_settings().authcfg
    set_cloud_ref(provider.url, "")
    set_cloud_ref("https://another.example", authcfg)
    settings()
    provider.reset((200, {}, text_turn("non")))
    ask("salut")
    check("the session of another address is not sent", provider.requests == [] and panel.fix_button.isVisible(),
          [r["headers"].get("authorization") for r in provider.requests])
    set_cloud_ref("https://another.example", "")
    set_cloud_ref(provider.url, authcfg)
    settings(consent_target="https://another.example")
    provider.reset((200, {}, text_turn("non")))
    ask("salut")
    check("a consent given for another server does not count", provider.requests == [])
    panel.input.clear()
    # What an earlier version saved for another provider is never used with the account.
    settings()
    QgsSettings().setValue("filter_mate/agent/preset", "openai")
    provider.reset((200, {}, text_turn("non")))
    ask("salut")
    check("the model and the address of another provider are not used", provider.requests == []
          and (load_settings().model, load_settings().base_url) == ("", ""), load_settings())
    panel.input.clear()
    settings()

    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog
    values = load_settings()
    dialog = AgentSettingsDialog(AgentSettings(model="claude-haiku-5-5", consent=True, consent_target=target_of("")), target_of)
    dialog.show()
    wait(lambda: False, 0.05)
    check("settings: agreed for this address", dialog.consent.isChecked() and dialog.model.currentText() == "claude-haiku-5-5")
    dialog.base_url.setText("https://relay.example.org")
    check("settings: another address starts without consent", not dialog.consent.isChecked())
    dialog.base_url.clear()
    check("settings: back again", dialog.consent.isChecked())
    dialog.close()
    save_settings(values)

    # Rich text never reaches a label, whatever a provider or a model writes.
    panel.set_status('<img src="file:///etc/passwd">', error=True)
    check("status is plain text", panel.status.textFormat() == Qt.TextFormat.PlainText)
    panel.set_status("")

    # --- history: list, redo, resend, transcript kept per project
    settings()
    layer.setSubsetString("")
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 2000'})),
                   (200, {}, text_turn("40 communes.")))
    ask("plus de 2000")
    turns = chat._checkpoint.turns()
    check("history: the turn is listed with its request", turns and turns[-1]["request"] == "plus de 2000" and
          turns[-1]["layers"] == ["communes"] and turns[-1]["applied"], turns)
    panel.history_button.click()
    check("history: the page shows", panel.history_shown and panel.history_list.count() == len(turns))
    check("history: undo offered, redo not", panel.history_undo_button.isEnabled() and not panel.history_redo_button.isEnabled())
    panel.history_undo_button.click()
    check("history: undone", layer.subsetString() == "" and not chat._checkpoint.turns()[-1]["applied"], layer.subsetString())
    check("history: redo offered", panel.history_redo_button.isEnabled())
    panel.history_redo_button.click()
    check("history: redone", layer.subsetString() == '"pop" > 2000', layer.subsetString())
    panel.history_list.setCurrentRow(panel.history_list.count() - 1)
    check("history: send again offered", panel.resend_button.isEnabled())
    provider.reset((200, {}, text_turn("encore")))
    panel.resend_button.click()
    check("history: sent again", wait(lambda: not panel._working, 5) and provider.requests and
          provider.requests[0]["body"]["messages"][-1]["content"][0]["text"] == "plus de 2000", provider.requests)
    check("history: back on the thread", not panel.history_shown)
    panel.back_button.click()
    layer.setSubsetString("")

    # Transcript: the project is saved, so what was shown comes back, and the model takes the conversation up again
    # (kept per project since 2026-11-26): no note "starts afresh" under it. The details go on one line: a run read
    # through grep '^FAIL' showed only the first line of the thread.
    project_path = os.path.join(work, "p.qgz")
    QgsProject.instance().setFileName(project_path)
    chat._restore_transcript()
    provider.reset((200, {}, text_turn("bonjour à toi")))
    ask("bonjour")
    before = panel.thread.toPlainText()
    from filter_mate.adapters.agent.transcript_store import project_key
    check("transcript: kept for the project", "bonjour à toi" in str(QgsSettings().value(
        "filter_mate/agent/transcripts/" + project_key(), "")))
    chat._restore_transcript()
    after = panel.thread.toPlainText()
    check("transcript: shown again, the conversation of the unsaved project and its last exchange",
          "plus de 2000" in after and "encore" in after and "bonjour" in after and "bonjour à toi" in after
          and after.index("plus de 2000") < after.index("bonjour à toi") and "afresh" not in after, after.splitlines())
    check("transcript: no answer written twice", after.count("bonjour à toi") == 1, after.splitlines())
    provider.reset((200, {}, text_turn("x")))
    ask("suite")
    sent = provider.requests[0]["body"]["messages"] if provider.requests else []
    said = [block.get("text") for message in sent for block in message["content"] if block.get("type") == "text"]
    check("transcript: the model takes the conversation up again", len(sent) > 1 and "plus de 2000" in said
          and "bonjour" in said and "bonjour à toi" in said and sent[-1]["content"][0].get("text") == "suite", said)

    provider.reset((401, {}, b'{"error":{"message":"invalid x-api-key"}}'))
    ask("sans réponse")
    check("transcript: a failure adds no answer", chat._transcript[-1]["kind"] == "user", chat._transcript[-1])
    panel.input.clear()

    key = project_key()
    QgsProject.instance().cleared.emit()
    check("cleared: the conversation lets go of the project", chat._transcript_key == "" and chat._transcript == [])
    provider.reset((200, {}, text_turn("sans projet")))
    ask("projet vierge")
    check("cleared: nothing written to the former project", "projet vierge" not in str(QgsSettings().value(
        "filter_mate/agent/transcripts/" + key, "")))
    other_path = os.path.join(work, "other.qgz")
    QgsProject.instance().setFileName(other_path)
    check("first save: the conversation follows", "projet vierge" in str(QgsSettings().value(
        "filter_mate/agent/transcripts/" + project_key(), "")))
    chat.new_conversation()
    check("new conversation: forgotten for good", panel.thread.toPlainText() == "" and not str(QgsSettings().value(
        "filter_mate/agent/transcripts/" + project_key(), "")))
    settings()
    QgsProject.instance().setFileName("")
    QgsSettings().remove("filter_mate/agent/transcripts")

    # Open data: off by default, the tool is not offered and no remote layer is read.
    settings()
    provider.reset((200, {}, text_turn("ok")))
    ask("salut")
    names = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    check("open data off: no search tool", "search_open_data" not in names and "add_layer" in names, names)
    provider.reset((200, {}, tool_turn("add_layer", {"source": "https://example.org/a.geojson"})), (200, {}, text_turn("ok")))
    answers["export"] = True
    ask("ajoute")
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("open data off: a remote layer is refused", result.get("is_error") is True and "open data" in result["content"], result)
    settings(enabled_sources=("datagouv",))
    provider.reset((200, {}, text_turn("ok")))
    ask("salut")
    names = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    check("open data on: the search tool is offered", "search_open_data" in names)
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or False
    provider.reset((200, {}, tool_turn("add_layer", {"source": "https://example.org/a.geojson"})), (200, {}, text_turn("ok")))
    ask("ajoute")
    check("open data on: adding a layer asks the user", asked and "example.org" in asked[0], asked)
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("declined: nothing added", result.get("is_error") is True and "declined" in result["content"], result)
    provider.reset((200, {}, tool_turn("remove_layers", {"layers": ["communes"]})), (200, {}, text_turn("ok")))
    ask("retire")
    check("removing layers asks the user", len(asked) == 2 and "communes" in asked[1] and layer.isValid(), asked)
    chat._ask_user = lambda title, text: answers["export"]

    # --- MCP connectors and the Sources tab, against a server on this machine
    from filter_mate.core.agent.mcp_client import tool_name
    from filter_mate.core.agent.sources import custom_to_json, make_source
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog as Dialog

    mcp_seen = []

    class Mcp(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = body.get("method")
            mcp_seen.append((method, self.headers.get("Mcp-Session-Id"), body.get("params")))
            if "id" not in body:
                self.send_response(202)
                self.end_headers()
                return
            result = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "x"}},
                      "tools/list": {"tools": [
                          {"name": "hello", "description": "Says hello", "annotations": {"readOnlyHint": True},
                           "inputSchema": {"type": "object", "properties": {"who": {"type": "string"}}, "required": ["who"]}},
                          {"name": "change", "description": "Changes", "inputSchema": {"type": "object", "properties": {}}}]},
                      "tools/call": {"content": [{"type": "text", "text": "Bonjour " + str((body.get("params") or {}).get("arguments"))}]}}[method]
            data = ("event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}) + "\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            if method == "initialize":
                self.send_header("Mcp-Session-Id", "sess-1")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Mcp)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    source = make_source(f"http://127.0.0.1:{server.server_address[1]}/mcp", "mcp", "Local")
    hello = tool_name(source.id, "hello")
    entry = "connector-" + source.id
    settings(enabled_sources=(source.id,), custom_sources=custom_to_json([source]))

    def skill_names(request):
        load = next(tool for tool in request["body"]["tools"] if tool["name"] == "load_skill")
        return load["input_schema"]["properties"]["name"]["enum"]

    def initialized():
        return sum(1 for item in mcp_seen if item[0] == "initialize")

    # Lot A (2026-11-14): nothing connects when a conversation starts; the model loads a connector when it needs it.
    provider.reset((200, {}, text_turn("bonjour")))
    ask("salut")
    names = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    check("connector: nothing connects when the conversation starts", mcp_seen == [] and hello not in names
          and entry in skill_names(provider.requests[0]), (mcp_seen, names))
    asked.clear()
    chat._ask_user = lambda title, text: asked.append((text, len(mcp_seen))) or True
    provider.reset((200, {}, tool_turn("load_skill", {"name": entry})), (200, {}, tool_turn(hello, {"who": "QGIS"})),
                   (200, {}, text_turn("ok")))
    ask("dis bonjour")

    def loadings():  # the questions about loading the connector; a call of one of its tools is asked too
        return [item for item in asked if "wants to use the connector" in item[0]]
    check("connector: loading it asks first, then connects", len(loadings()) == 1 and asked[0][1] == 0 and "Local" in asked[0][0]
          and source.address in asked[0][0] and initialized() == 1, (asked, mcp_seen))
    first = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    then = [tool["name"] for tool in provider.requests[1]["body"]["tools"]]
    check("connector: its tools come from the next turn", hello not in first and hello in then
          and tool_name(source.id, "change") in then, (first, then))
    result = provider.requests[2]["body"]["messages"][-1]["content"][0]
    check("connector: the call is answered", not result.get("is_error") and "Bonjour" in result["content"] and "QGIS" in result["content"], result)
    check("connector: the session is kept", mcp_seen[-1][0] == "tools/call" and mcp_seen[-1][1] == "sess-1" and
          mcp_seen[-1][2]["name"] == "hello", mcp_seen[-1])
    provider.reset((200, {}, tool_turn("load_skill", {"name": entry})), (200, {}, text_turn("ok")))
    ask("encore")
    again = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("connector: loaded again, no question, no connection", len(loadings()) == 1 and initialized() == 1
          and not again.get("is_error"), (asked, again))
    check("connector: the call stays in the thread", "Local: hello" in panel.thread.toPlainText(), panel.thread.toPlainText())
    check("connector: its loading stays in the thread, once", panel.thread.toPlainText().count("Connector: Local") == 1
          and source.address in panel.thread.toPlainText(), panel.thread.toPlainText())
    asked.clear()
    chat._ask_user = lambda title, text: asked.append(text) or False
    provider.reset((200, {}, tool_turn(tool_name(source.id, "change"), {})), (200, {}, text_turn("ok")))
    calls_before = sum(1 for item in mcp_seen if item[0] == "tools/call")
    ask("change")
    check("connector: a call not declared read-only asks first", asked and "Local" in asked[0] and
          sum(1 for item in mcp_seen if item[0] == "tools/call") == calls_before, asked)
    settings(enabled_sources=(source.id,), custom_sources=custom_to_json([source]))
    asked.clear()
    chat._ask_user = lambda title, text: asked.append(text) or False
    provider.reset((200, {}, tool_turn("load_skill", {"name": entry})), (200, {}, tool_turn("load_skill", {"name": entry}, "toolu_2")),
                   (200, {}, text_turn("ok")))
    seen_before = len(mcp_seen)
    ask("dis bonjour")
    refusals = [provider.requests[index]["body"]["messages"][-1]["content"][0] for index in (1, 2)]
    check("connector: a no is final for the conversation", len(asked) == 1 and len(mcp_seen) == seen_before and all(
        item.get("is_error") and "do not ask again in this conversation" in item["content"] for item in refusals), (asked, refusals))
    server.shutdown()
    server.server_close()
    dead = make_source("http://127.0.0.1:9/mcp", "mcp", "Dead")
    settings(enabled_sources=(dead.id,), custom_sources=custom_to_json([dead]))
    chat._ask_user = lambda title, text: True
    provider.reset((200, {}, tool_turn("load_skill", {"name": "connector-" + dead.id})), (200, {}, text_turn("sans connecteur")))
    ask("salut")
    failed = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("connector: one that does not answer is said, the chat goes on", failed.get("is_error") and "does not answer" in failed["content"]
          and "sans connecteur" in panel.thread.toPlainText() and "Not reachable" not in panel.thread.toPlainText(),
          (failed, panel.thread.toPlainText()))
    chat._ask_user = lambda title, text: answers["export"]

    check_hostile_connector()
    settings(enabled_sources=("datagouv_mcp",))
    provider.reset((200, {}, tool_turn("add_layer", {"source": "https://example.org/a.geojson"})), (200, {}, text_turn("ok")))
    answers["export"] = True
    ask("ajoute")
    result = provider.requests[1]["body"]["messages"][2]["content"][0]
    check("a connector alone does not open the web to add_layer", result.get("is_error") is True and "open data" in result["content"], result)

    values = AgentSettings(model="m", enabled_sources=("ign_wfs",), custom_sources=custom_to_json([source]))
    tested = []
    dialog = Dialog(values, target_of, None, tester=lambda item: tested.append(item.id) or "12 tools")
    dialog.show()
    wait(lambda: False, 0.05)
    check("sources: nothing but what was ticked", dialog.chosen_sources() == ("ign_wfs",), dialog.chosen_sources())
    dialog.new_address.setText("http://evil.example.org/mcp")
    dialog.new_kind.setCurrentIndex(dialog.new_kind.findData("mcp"))
    dialog.add_button.click()
    check("sources: an address in clear is refused", "https" in dialog.source_result.text(), dialog.source_result.text())
    dialog.new_address.setText("https://mcp.example.org/mcp")
    dialog.add_button.click()
    check("sources: a connector can be added, ticked", make_source("https://mcp.example.org/mcp", "mcp").id in dialog.chosen_sources(), dialog.chosen_sources())
    check("sources: kept as JSON", "mcp.example.org" in dialog.chosen_custom_sources())
    tree = dialog.sources_tree
    group = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount()) if tree.topLevelItem(i).childCount() and
                 "mcp" in str(tree.topLevelItem(i).child(0).data(0, 256)).lower())
    tree.setCurrentItem(group.child(0))
    dialog.test_button.click()
    check("sources: test shows the answer", dialog.source_result.text() == "12 tools" and len(tested) == 1, dialog.source_result.text())
    dialog.close()
    check_steps(chat, provider, settings, ask, layer)
    check_autonomy(chat, provider, settings, ask, answers, layer)
    check_permission_cards(chat, provider, settings, ask, layer)
    check_card_in_view(chat, provider, settings, ask, layer)
    check_widgets(chat, provider, settings, ask, layer)
    check_undo_leftovers(chat, provider, settings, ask, layer)
    check_modules(chat, provider, settings, ask, layer)
    check_propose_panels(chat, provider, settings, ask, layer)
    check_plan_card(chat, provider, settings, ask, layer)
    check_save_skill(chat, provider, settings, ask, layer)
    check_protected(chat, provider, settings, ask, layer)
    check_tool_rules(chat, provider, settings, ask, layer)
    check_asked_together(chat, provider, settings, ask, layer)
    check_recipes(chat, provider, settings, ask, layer)
    check_history_in_the_chat(chat, provider, settings, ask, layer)
    check_look_at_the_map(chat, provider, settings, ask, layer)
    check_kept_conversations(chat, provider, settings, ask, work)  # the last one: it turns the chat off
    host.close()


def _in_view(thread, widget):
    """Where ``widget`` sits in the visible area of the thread: (top, bottom, height of the area)."""
    top = widget.mapTo(thread.viewport(), QPoint(0, 0)).y()
    return top, top + widget.height(), thread.viewport().height()


def _shown(thread, widget):
    """Whole in view, or its top in view when it is taller than the area."""
    top, bottom, height = _in_view(thread, widget)
    return top >= 0 and (bottom <= height or (widget.height() > height and top < height))


def check_card_in_view(chat, provider, settings, ask, layer):
    """A card that holds the turn is brought into view where the view is (2026-11-29): the permission card and the
    questions of ask_user after a long thread, a request just sent; what does not hold the turn leaves the view."""
    from qgis.PyQt.QtCore import QTimer

    import filter_mate.ui.controllers.agent_chat_controller as controller_module
    from filter_mate.ui.widgets.agent_thread import ConfirmCard, QuestionCard

    panel = chat.panel
    thread = panel.thread
    saved = (controller_module.ask_plain, controller_module.ask_with_conversation, chat._ask_user, chat._ask_choice)
    controller_module.ask_plain = lambda *args: False  # a dialog would hang the bench
    controller_module.ask_with_conversation = lambda *args: "no"
    chat._ask_user, chat._ask_choice = chat._ask_yes_no, chat._ask_three
    seen = []

    def when_card(kind, action, tries=300):
        card = next((item.widget for item in reversed(thread._items)
                     if isinstance(item.widget, kind) and not item.widget.done and item.widget.isVisible()), None)
        if card is not None:
            # The thread fits its height, then settles its view: nothing of the script scrolls it. Waited for, not
            # read after a fixed time: 80 ms were not enough on a loaded machine (2026-12-21). It must then stay.
            started = time.monotonic()
            wait(lambda: _shown(thread, card), 3)
            delay = round((time.monotonic() - started) * 1000)
            wait(lambda: False, 0.5)
            seen.append((kind.__name__, _in_view(thread, card), _shown(thread, card), f"{delay} ms",
                         thread.verticalScrollBar().value(), thread.verticalScrollBar().maximum()))
            action(card)
        elif tries:
            QTimer.singleShot(20, lambda: when_card(kind, action, tries - 1))
        else:
            panel.stop_requested.emit()

    host = panel.window()
    size = host.size()
    host.resize(520, 900)  # a dock of a screen, not the corner a QToolBox starts in
    wait(lambda: False, 0.2)
    longer = "\n".join(f"- ligne {index} de la réponse longue, avec de quoi remplir la vue du fil" for index in range(160))
    call = {"layer_name": "communes", "expression": '"pop" > 3000'}
    try:
        settings()
        panel._pick_mode("propose")
        chat.new_conversation()
        layer.setSubsetString("")
        # A first request whose thread is long, a card last: the permission asked, then the change, then the answer.
        provider.reset((200, {}, tool_turn("apply_filter", call)), (200, {}, text_turn(longer)))
        when_card(ConfirmCard, lambda card: card.yes_button.click())
        ask("filtre les communes")
        bar = thread.verticalScrollBar()
        wait(lambda: bar.maximum() > 2 * thread.viewport().height() and bar.value() >= bar.maximum() - 4, 3)
        wait(lambda: False, 0.4)
        check("card in view: the thread is long", bar.maximum() > 2 * thread.viewport().height(),
              (bar.maximum(), thread.viewport().height()))
        check("card in view: the view follows the end of a first request", bar.value() >= bar.maximum() - 4,
              (bar.value(), bar.maximum()))
        # The second request: its bubble, then the card that holds the turn.
        provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 4000'})),
                       (200, {}, text_turn("ok")))
        when_card(ConfirmCard, lambda card: card.no_button.click())
        ask("encore")
        wait(lambda: False, 0.6)  # the answer is drawn a moment after the turn: nothing of it pending at the next one
        kind, where, shown, delay, value, maximum = seen[-1]
        check("card in view: the permission card of a second request is in view", kind == "ConfirmCard" and shown,
              seen[-1])

        # Once more, the user having gone up the thread to read before sending.
        thread.verticalScrollBar().setValue(0)
        wait(lambda: False, 0.1)
        provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 5000'})),
                       (200, {}, text_turn("ok")))
        when_card(ConfirmCard, lambda card: card.no_button.click())
        ask("et encore")
        wait(lambda: False, 0.6)
        check("card in view: in view too when the view was at the top when the request left", seen[-1][2], seen[-1])

        # ask_user: the same.
        provider.reset((200, {}, tool_turn("ask_user", {"questions": [
            {"question": "Quelles routes ?", "header": "Routes",
             "options": [{"label": "Principales"}, {"label": "Toutes"}]}]})), (200, {}, text_turn("Entendu.")))
        thread.verticalScrollBar().setValue(0)
        when_card(QuestionCard, lambda card: (card._groups[0][0][0][0].click(), card.answer_button.click()))
        ask("demande-moi")
        check("card in view: the question of ask_user is in view", seen[-1][0] == "QuestionCard" and seen[-1][2],
              seen[-1])

        # What does not hold the turn keeps the view where the user put it; the end is followed from the end.
        panel.clear_thread()
        panel.add_user("début")  # the welcome is back after a clear: this shows the thread, which is not scrolled out of sight
        wait(lambda: thread.isVisible(), 2)
        for index in range(30):
            thread.add_text(f"paragraphe {index}\n\n")
            thread.end_answer()
        wait(lambda: False, 0.4)
        bar = thread.verticalScrollBar()
        check("card in view: text arriving at the end of the view follows it", bar.value() >= bar.maximum() - 4
              and bar.maximum() > 0, (bar.value(), bar.maximum()))
        bar.setValue(bar.maximum() // 2)
        wait(lambda: False, 0.1)
        kept = bar.value()
        thread.add_text("encore du texte qui arrive\n\n")
        thread.end_answer()
        thread.add_step("une étape")
        thread.add_note("une note")
        wait(lambda: False, 0.4)
        check("card in view: text, a step, a note arriving do not take the view from a user who went up",
              bar.value() == kept, (kept, bar.value(), bar.maximum()))
        thread.add_user("une demande qui vient d'être envoyée")
        wait(lambda: False, 0.4)
        check("card in view: a request just sent brings the thread to its end", bar.value() >= bar.maximum() - 4,
              (bar.value(), bar.maximum()))
    finally:
        (controller_module.ask_plain, controller_module.ask_with_conversation, chat._ask_user,
         chat._ask_choice) = saved
        host.resize(size)
        layer.setSubsetString("")
        panel._pick_mode("act")
        settings()
        chat.new_conversation()
        panel.clear_thread()


def check_autonomy(chat, provider, settings, ask, answers, layer):
    """The four modes under the line (5.1.4): what runs alone, what is asked, what is refused, "yes for this
    conversation", and the migration of a profile of 5.1.3."""
    from filter_mate.adapters.agent.settings import load_settings, read_posture, target_of, write_posture
    from filter_mate.core.agent.permissions import ADVISOR_REFUSAL, ASK
    from filter_mate.core.agent.tool_catalog import ToolSpec
    from filter_mate.ui.widgets.agent_panel import ANSWER_CONVERSATION, ANSWER_NO, AgentSettingsDialog
    from qgis.PyQt.QtWidgets import QRadioButton

    panel = chat.panel
    dialog = AgentSettingsDialog(load_settings(), target_of)
    page = dialog._tab_pages["permissions"]
    check("modes: the Permissions tab keeps the expert mode, no level any more",
          any(dialog.tabs.tabText(i) == "Permissions" for i in range(dialog.tabs.count()))
          and not page.findChildren(QRadioButton) and not hasattr(dialog, "chosen_autonomy")
          and page.isAncestorOf(dialog.expert_python))
    dialog.close()

    # (vi) A profile of 5.1.3, Act at the autonomous level, opens in Auto; nothing is written by reading it.
    store = QgsSettings()
    store.setValue("filter_mate/agent/mode", "act")
    store.setValue("filter_mate/agent/autonomy", "autonomous")
    check("migration: Act at the autonomous level is Auto", read_posture() == "auto" and read_posture() == "auto"
          and store.value("filter_mate/agent/autonomy") == "autonomous", read_posture())
    store.setValue("filter_mate/agent/autonomy", "careful")
    check("migration: Act at the careful level is Propose", read_posture() == "propose", read_posture())
    store.setValue("filter_mate/agent/mode", "ask")
    store.setValue("filter_mate/agent/autonomy", "autonomous")
    check("migration: Ask stays Answer whatever the level", read_posture() == "respond", read_posture())
    write_posture("auto")
    check("migration: Auto is saved as 5.1.3 reads it", (store.value("filter_mate/agent/mode"),
          store.value("filter_mate/agent/autonomy")) == ("act", "autonomous"))
    write_posture("act")
    check("migration: Act left Auto for good", read_posture() == "act" and
          store.value("filter_mate/agent/autonomy") == "standard")

    filter_call = {"layer_name": "communes", "expression": '"pop" > 1000'}
    layer.setSubsetString("")
    settings(posture="respond")
    # The whole text: the label itself elides it at the width of the bench.
    shown = lambda: chat._header_label.text() if chat._header_label is not None else panel.destination.accessibleName()  # noqa: E731
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or True
    provider.reset((200, {}, tool_turn("apply_filter", filter_call)), (200, {}, text_turn("je vous explique")))
    ask("filtre")
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("answer: a filter is refused, nobody asked", result.get("is_error") is True and
          result["content"] == ADVISOR_REFUSAL and not asked and layer.subsetString() == "", (result, asked))
    sent = json.dumps(provider.requests[0]["body"]["messages"][-1], ensure_ascii=False)
    check("answer: the model is told the mode", "Mode chosen by the user for this request: Answer" in sent, sent[-400:])

    settings(posture="propose")
    provider.reset((200, {}, tool_turn("apply_filter", filter_call)), (200, {}, text_turn("ok")))
    asked.clear()
    chat._ask_user = lambda title, text: asked.append(text) or False
    ask("filtre")
    check("propose: a filter is asked first, with what it does", asked and "communes" in asked[0] and
          layer.subsetString() == "", asked)

    # Act: what Act asks may be allowed for the conversation; another conversation asks again.
    settings(posture="act", enabled_sources=("datagouv",))
    choices = []
    chat._ask_choice = lambda title, text: choices.append(text) or ANSWER_CONVERSATION
    # Layers of their own to remove (a removal of layers that are not there is no longer asked: it fails for sure).
    for name in ("rm_a", "rm_b", "rm_c"):
        QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", name, "memory"))
    provider.reset((200, {}, tool_turn("remove_layers", {"layers": ["rm_a"]})), (200, {}, text_turn("ok")))
    ask("retire")
    provider.reset((200, {}, tool_turn("remove_layers", {"layers": ["rm_b"]})), (200, {}, text_turn("ok")))
    ask("encore")
    check("act: yes for this conversation, not asked again", len(choices) == 1, choices)
    chat.new_conversation()
    chat._ask_choice = lambda title, text: choices.append(text) or ANSWER_NO
    provider.reset((200, {}, tool_turn("remove_layers", {"layers": ["rm_c"]})), (200, {}, text_turn("ok")))
    ask("retire")
    check("act: asked again in a new conversation", len(choices) == 2, choices)
    for leftover in QgsProject.instance().mapLayersByName("rm_c"):
        QgsProject.instance().removeMapLayer(leftover.id())
    chat._ask_choice = lambda title, text: "once" if chat._ask_user(title, text) else "no"
    check("act: nothing shown next to the model", "Auto" not in shown() and "test-model" in shown(), shown())

    ask_code = chat._ask_code

    def outcome(name, arguments, posture, **changes):
        """(asked, result) of one call in ``posture``; every question is answered no."""
        settings(posture=posture, **changes)
        questions = []
        chat._ask_user = lambda title, text: questions.append(text) or False
        chat._ask_choice = lambda title, text: questions.append(text) or ANSWER_NO
        chat._ask_code = lambda title, text, code: questions.append(text) or False  # code has a dialog of its own
        provider.reset((200, {}, tool_turn(name, arguments)), (200, {}, text_turn("ok")))
        ask("vas-y", 30)
        content = provider.requests[1]["body"]["messages"][-1]["content"][0] if len(provider.requests) > 1 else {}
        return questions, content

    def declined(content):
        return content.get("is_error") is True and "declined" in str(content.get("content"))

    osm = {"tags": [{"key": "building"}], "extent_wkt": "POLYGON((1.4 43.6,1.41 43.6,1.41 43.61,1.4 43.61,1.4 43.6))",
           "crs": "EPSG:4326", "platform": "overpass_fr"}
    # (i) Act: OpenStreetMap from a server the user ticked runs without a question (no network here: it fails
    # after it ran); a server not ticked is asked, as before 5.1.4, and refused by the tool.
    questions, content = outcome("add_osm_features", osm, "act", enabled_sources=("overpass_fr",))
    check("act: OpenStreetMap of a source ticked, no question", not questions and not declined(content),
          (questions, content))
    questions, content = outcome("add_osm_features", dict(osm, platform="overpass_de"), "act",
                                 enabled_sources=("overpass_fr",))
    check("act: OpenStreetMap of a server not ticked is asked", questions and declined(content), (questions, content))
    # (ii) Act: an address no source gives, and an export, are asked.
    remote = {"source": "https://example.org/parcels.geojson"}
    questions, content = outcome("add_layer", remote, "act", enabled_sources=("datagouv",))
    check("act: an unknown address is asked", questions and "example.org" in questions[0] and declined(content),
          (questions, content))
    # The audit of 2026-11-29: a source of data ticked opens add_layer to any https host; Act lets it run alone on
    # the very host of a source ticked only (ign_wfs: data.geopf.fr), another host is an unknown address.
    on_host = {"source": "https://data.geopf.fr/telechargement/parcels.geojson"}
    questions, content = outcome("add_layer", on_host, "act", enabled_sources=("ign_wfs",))
    check("act: a file on the host of a source ticked, no question", not questions and not declined(content),
          (questions, content))
    questions, content = outcome("add_layer", {"source": "https://data.geopf.fr.example.org/parcels.geojson"}, "act",
                                 enabled_sources=("ign_wfs",))
    check("act: a file on another host than the source ticked is asked", questions and declined(content),
          (questions, content))
    export = {"layers": ["communes"], "subfolder": "agent_modes"}
    questions, content = outcome("export_layers", export, "act")
    check("act: an export is asked", questions and declined(content), (questions, content))
    # (iii) Auto: the export runs without a question; an address of a new site, code, settings, a connector are asked.
    questions, content = outcome("add_layer", remote, "auto", enabled_sources=("datagouv",))
    check("auto: an address of a new site is asked, shown whole",
          len(questions) == 1 and remote["source"] in questions[0] and declined(content), (questions, content))
    questions, content = outcome("add_layer", on_host, "auto", enabled_sources=("ign_wfs",))
    check("auto: the host of a source ticked, no question", not questions and not declined(content),
          (questions, content))
    # A layer of the project makes its site known: the address as QGIS keeps it in the source of the layer.
    from qgis.core import QgsRasterLayer
    tiles = QgsRasterLayer("type=xyz&url=https://tiles.example.org/%7Bz%7D/%7Bx%7D/%7By%7D.png", "Tiles", "wms")
    kept = tiles.source()  # read now: the project deletes the layer it is taken out of
    QgsProject.instance().addMapLayer(tiles)
    try:
        questions, content = outcome("add_layer", {"source": "https://tiles.example.org/parcels.geojson"}, "auto")
    finally:
        QgsProject.instance().removeMapLayer(tiles.id())
    check("auto: the site of a layer of the project, no question", not questions and not declined(content),
          (kept, questions, content))
    from filter_mate.filtermate_api.config import EXPORT_FOLDER_KEY
    export_root = tempfile.mkdtemp()
    QgsSettings().setValue(EXPORT_FOLDER_KEY, export_root)  # else the first export asks for a folder (a dialog)
    try:
        questions, content = outcome("export_layers", export, "auto")
    finally:
        QgsSettings().remove(EXPORT_FOLDER_KEY)
    check("auto: an export, no question, the file written", not questions and not declined(content)
          and content.get("is_error") is not True and os.listdir(os.path.join(export_root, "agent_modes")),
          (questions, content))
    sent = json.dumps(provider.requests[0]["body"]["messages"][-1], ensure_ascii=False)
    check("auto: the model is told the mode", "Mode chosen by the user for this request: Auto" in sent, sent[-400:])
    check("auto: said next to the model", "Auto" in shown(), shown())
    questions, content = outcome("run_pyqgis", {"code": "print(1)", "purpose": "test"}, "auto", expert_python=True)
    check("auto: Python code is asked", questions and declined(content), (questions, content))
    questions, content = outcome("change_settings", {"changes": [{"path": "APP.OPTIONS.QUERY_CACHE.max_size",
                                                                  "value": 150}], "reason": "test"}, "auto")
    check("auto: a change of the settings of FilterMate is asked", questions and content.get("is_error") is True,
          (questions, content))
    chat._ask_code = ask_code
    connector = ToolSpec("mcp_osm_mcp__query", "[External connector OSM] A query.", {"type": "object"},
                         open_world=True)
    check("auto: a tool of a connector is asked", chat._policy.posture == "auto"
          and chat._policy.verdict(connector, {"q": "x"}) == ASK)
    chat._ask_user = lambda title, text: answers["export"]
    chat._ask_choice = lambda title, text: "once" if chat._ask_user(title, text) else "no"
    layer.setSubsetString("")
    settings()
    check("act again: nothing shown next to the model", "Auto" not in shown(), shown())
    panel.clear_thread()


def check_permission_cards(chat, provider, settings, ask, layer):
    """The questions of the permissions as cards of the thread during a turn (2026-11-24), dialogs otherwise."""
    from qgis.PyQt.QtCore import QTimer

    import filter_mate.ui.controllers.agent_chat_controller as controller_module
    from filter_mate.ui.widgets.agent_thread import ConfirmCard

    panel = chat.panel
    dialogs = []
    saved = (controller_module.ask_plain, controller_module.ask_with_conversation, chat._ask_user, chat._ask_choice)
    # A dialog would hang the bench: it answers No, and says it was opened.
    controller_module.ask_plain = lambda *args: dialogs.append(args) or False
    controller_module.ask_with_conversation = lambda *args: dialogs.append(args) or "no"
    chat._ask_user, chat._ask_choice = chat._ask_yes_no, chat._ask_three

    def when_card(action, tries=60):
        card = next((item.widget for item in reversed(panel.thread._items)
                     if isinstance(item.widget, ConfirmCard) and not item.widget.done), None)
        if card is not None:
            action(card)
        elif tries:
            QTimer.singleShot(100, lambda: when_card(action, tries - 1))
        else:  # never hang the bench on a card that did not come
            panel.stop_requested.emit()

    filter_call = {"layer_name": "communes", "expression": '"pop" > 3000'}
    try:
        settings(posture="propose")
        chat.new_conversation()
        layer.setSubsetString("")
        provider.reset((200, {}, tool_turn("apply_filter", filter_call)), (200, {}, text_turn("ok")))
        seen, words = [], []
        when_card(lambda card: (seen.append(card.more_button is not None),
                                words.append((card.body.text(), card.reversibility.text())), card.yes_button.click()))
        ask("filtre")
        # Propose shows each change and never offers "Yes for this conversation" (the careful level of 5.1.3 did).
        check("permission card: asked in the thread, Yes applies", seen == [False] and not dialogs
              and layer.subsetString() == '"pop" > 3000', (seen, dialogs, layer.subsetString()))
        # 2026-11-29: the card read the JSON of the call, and twice how reversible it is (in its words and on
        # the line the card has for it; this bench asks without the call, so the words alone say it here).
        check("permission card: the call in words, how reversible it is said once",
              len(words) == 1 and '"pop" > 3000' in words[0][0] and "{" not in words[0][0]
              and "\n".join(words[0]).count("Undo this turn") == 1, words)
        check("permission card: the answer stays written", "Allowed" in panel.thread.toPlainText(),
              panel.thread.toPlainText()[-200:])
        provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 4000'})),
                       (200, {}, text_turn("ok")))
        when_card(lambda card: card.no_button.click())
        ask("encore")
        check("permission card: No refuses", layer.subsetString() == '"pop" > 3000' and not dialogs,
              (layer.subsetString(), dialogs))
        provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 5000'})),
                       (200, {}, text_turn("ok")))
        when_card(lambda card: panel.stop_requested.emit())
        ask("encore")
        stopped = next(item.widget for item in reversed(panel.thread._items) if isinstance(item.widget, ConfirmCard))
        check("permission card: Stop answers No and closes the card", stopped.done and stopped.answer == "no"
              and layer.subsetString() == '"pop" > 3000', (stopped.answer, layer.subsetString()))

        call = {"layer_name": "communes", "expression": '"pop" > 4500'}
        provider.reset((200, {}, tool_turn("apply_filter", call)), (200, {}, tool_turn("apply_filter", call)),
                       (200, {}, text_turn("ok")))
        old_cards = []

        def enable_auto(card):
            old_cards.append(card)
            confirm = panel.ask_confirmation
            panel.ask_confirmation = lambda *_args: True
            try:
                panel._mode_actions["auto"][0].trigger()
            finally:
                panel.ask_confirmation = confirm

        when_card(enable_auto)
        finished = ask("filtre en cours")
        check("permission card: selecting Auto closes the question and applies the filter in the same request",
              finished and len(old_cards) == 1 and old_cards[0].answer == "unanswered"
              and layer.subsetString() == '"pop" > 4500' and not dialogs)
        check("permission card: the next model turn receives Auto and the result of the skipped call",
              len(provider.requests) == 3 and all(
                  words in json.dumps(provider.requests[1]["body"])
                  for words in ("for this request: Auto", "mode changed")))

        # Nothing runs: a question (removing a recipe) is a dialog, as before.
        check("permission card: a question outside a turn is a dialog", chat._ask_yes_no("t", "Remove?") is False
              and len(dialogs) == 1, dialogs)
    finally:
        (controller_module.ask_plain, controller_module.ask_with_conversation, chat._ask_user,
         chat._ask_choice) = saved
        layer.setSubsetString("")
        settings()
        chat.new_conversation()
        panel.clear_thread()


def check_asked_together(chat, provider, settings, ask, layer):
    """Several actions of one turn the user is asked about: one question, all or none."""
    layer.setSubsetString("")
    settings(posture="propose")
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or True
    turn = tools_turn(("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'}),
                      ("set_layer_style", {"layer": "communes", "mode": "single", "color": "#ff0000"}))
    provider.reset((200, {}, turn), (200, {}, text_turn("ok")))
    ask("filtre et colore les communes")
    check("together: one question for the two changes of the turn", len(asked) == 1 and "2 actions" in asked[0] and
          "communes" in asked[0], asked)
    check("together: yes runs both", layer.subsetString() == '"pop" > 1000', layer.subsetString())
    layer.setSubsetString("")
    asked.clear()
    chat._ask_user = lambda title, text: asked.append(text) or False
    provider.reset((200, {}, turn), (200, {}, text_turn("ok")))
    ask("filtre et colore les communes")
    results = provider.requests[1]["body"]["messages"][-1]["content"]
    check("together: no runs none of them", len(asked) == 1 and layer.subsetString() == "" and
          all(part.get("is_error") and "declined" in part["content"] for part in results), results)
    chat._ask_user = lambda title, text: False
    settings()
    chat.panel.clear_thread()


def check_tool_rules(chat, provider, settings, ask, layer):
    """Exceptions of the Tools tab: never hides and refuses a tool, always ask asks at every call."""
    from filter_mate.adapters.agent.settings import load_settings, target_of
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog

    dialog = AgentSettingsDialog(load_settings(), target_of, tools=[("zoom_to", "Zoom", 1), ("run_pyqgis", "Python", 5)])
    check("rules: the exceptions by tool, in the Permissions tab", hasattr(dialog, "tool_rules_toggle")
          and dialog.tab_title("tools") == "Permissions")
    check("rules: code can never be always allowed", dialog._rule_boxes["run_pyqgis"].findData("allow") < 0)
    dialog._rule_boxes["zoom_to"].setCurrentIndex(dialog._rule_boxes["zoom_to"].findData("never"))
    check("rules: the choice is read back", dialog.chosen_tool_rules() == {"zoom_to": "never"}, dialog.chosen_tool_rules())
    dialog.close()

    filter_call = {"layer_name": "communes", "expression": '"pop" > 1000'}
    layer.setSubsetString("")
    settings(posture="auto", tool_rules='{"apply_filter": "never"}')
    provider.reset((200, {}, tool_turn("apply_filter", filter_call)), (200, {}, text_turn("Outil coupé.")))
    ask("filtre les communes")
    names = [tool["name"] for tool in provider.requests[0]["body"]["tools"]]
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("rules: never hides the tool from the model", "apply_filter" not in names and "zoom_to" in names, names)
    check("rules: never refuses it even in Auto", result.get("is_error") is True and
          "turned the tool 'apply_filter' off" in result["content"] and layer.subsetString() == "", result)
    check("rules: refused at the door of every tool", "off" in chat.protection_refusal(ToolCallPart("m", "apply_filter",
                                                                                                    filter_call)))
    settings(tool_rules='{"apply_filter": "ask"}')
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or True
    for _round in range(2):
        provider.reset((200, {}, tool_turn("apply_filter", filter_call)), (200, {}, text_turn("ok")))
        ask("filtre les communes")
    check("rules: always ask asks at every call", len(asked) == 2 and layer.subsetString() == '"pop" > 1000',
          (len(asked), layer.subsetString()))
    layer.setSubsetString("")
    chat._ask_user = lambda title, text: False
    settings()
    chat.panel.clear_thread()


def check_protected(chat, provider, settings, ask, layer):
    """A layer the user protected: refused to the chat at every level, and named to the model."""
    from filter_mate.adapters.agent.protected_layers import read_ids, write_ids
    from filter_mate.adapters.agent.settings import load_settings, target_of
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog

    dialog = AgentSettingsDialog(load_settings(), target_of, project_layers=[(layer.id(), "communes", False)])
    dialog.protected_layers.item(0).setCheckState(Qt.CheckState.Checked)
    check("protected: ticked in the Permissions tab", dialog.chosen_protected() == [layer.id()], dialog.chosen_protected())
    dialog.close()
    write_ids([layer.id()])
    check("protected: kept in the project", read_ids() == [layer.id()])
    settings(posture="auto")
    layer.setSubsetString("")
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or True
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'})),
                   (200, {}, text_turn("Elle est protégée.")))
    ask("filtre les communes")
    result = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("protected: a filter is refused even in Auto, nobody asked", result.get("is_error") is True and
          "'communes'" in result["content"] and "protected" in result["content"] and not asked and
          layer.subsetString() == "", (result, asked, layer.subsetString()))
    sent = json.dumps(provider.requests[0]["body"]["messages"][-1], ensure_ascii=False)
    check("protected: the model is told which layers", "protected from the agent" in sent and "communes" in sent,
          sent[-300:])
    call = ToolCallPart("m1", "set_layer_style", {"layer": layer.id(), "mode": "single"})
    check("protected: refused at the door of every tool", "'communes'" in chat.protection_refusal(call))
    check("protected: a zoom stays allowed", chat.protection_refusal(ToolCallPart("m2", "zoom_to", {"layer": "communes"}))
          == "")
    write_ids([])
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'})),
                   (200, {}, text_turn("ok")))
    ask("filtre les communes")
    check("protected: once let go, the filter applies", layer.subsetString() == '"pop" > 1000', layer.subsetString())
    layer.setSubsetString("")
    chat._ask_user = lambda title, text: False
    settings()
    chat.panel.clear_thread()


def check_modules(chat, provider, settings, ask, layer):
    """The real chat executes custom-tab tools and undoes their project data with the turn."""
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    import types
    host = chat._parent_widget
    old_controller = getattr(host, "_fm_modules", None)
    host._fm_modules = types.SimpleNamespace(save=lambda tabs: store.write_modules(tabs))
    settings()
    layer.setSubsetString("")
    target = QgsVectorLayer(layer.source(), "module targets", "ogr")
    QgsProject.instance().addMapLayer(target)
    store.write_modules([])
    store._RETIRED.clear()  # as in a QGIS just started: a new panel takes no id of the panels of the checks before
    try:
        provider.reset((200, {}, tool_turn("create_module", {"title": "Zones", "place": "bottom"})),
                       (200, {}, tool_turn("create_widget", {"module": "m1", "kind": "range",
                                                             "layer": "communes", "field": "pop"}, "row")),
                       (200, {}, tool_turn("create_widget", {"module": "m1", "kind": "cross",
                                                             "layer": "communes", "targets": ["module targets"]}, "cross")),
                       (200, {}, text_turn("Choose the range and click Filter.")))
        ask("Crée un onglet sur mesure Zones avec un curseur de population.")
        tabs = store.read_modules()
        check("modules agent: tab and scoped row created", len(tabs) == 1 and len(tabs[0]["rows"]) == 2
              and tabs[0]["rows"][0]["id"] == "m1.w1", tabs)
        # Asked as "cross", the name a spatial filter had for the agent until 21/12/2026: made a spatial filter
        check("modules agent: a spatial filter asked under its former name describes its targets",
              tabs[0]["rows"][1]["kind"] == "spatial"
              and tabs[0]["rows"][1]["targets"][0]["layer_id"] == target.id(), tabs[0]["rows"][1])
        check("modules agent: creation leaves filters intact", layer.subsetString() == "")
        chat._on_undo()
        check("modules agent: turn undo removes its tab", store.read_modules() == [], store.read_modules())
        chat._on_redo()
        check("modules agent: turn redo restores its tab", store.read_modules() == tabs, store.read_modules())
        store.write_modules(model.changed_module(tabs, "m1", title="Manual"))
        chat._on_undo()
        check("modules agent: undo preserves a tab edited since", store.read_modules()[0]["title"] == "Manual")
        store.write_modules(tabs)
        chat._on_redo()
        provider.reset((200, {}, tool_turn("set_module", {"module_id": "m1", "title": "Population", "place": "top"})),
                       (200, {}, text_turn("ok")))
        ask("Renomme cet onglet Population et place-le en haut.")
        changed = store.read_modules()
        check("modules agent: rename and placement", changed[0]["title"] == "Population" and changed[0]["place"] == "top")
        chat._on_undo()
        check("modules agent: rename undone", store.read_modules() == tabs)
        # "@" names a panel after the layers (2026-12-28): its title and the id the agent knows it by
        line = chat.panel.input
        line.clear()
        line.setFocus()
        QTest.keyClicks(line, "@zon")
        wait(lambda: False, 0.05)
        listed = line.completer.completionModel()
        labels = [listed.index(row, 0).data() for row in range(listed.rowCount())]
        check("@: the panel of the project is offered by its title", line.completer.popup().isVisible()
              and "Zones (m1)" in labels, labels)
        if "Zones (m1)" in labels:
            line.completer.activated[QModelIndex].emit(line.completer.popup().model().index(labels.index("Zones (m1)"), 0))
        # as its menu names it, without the colon: the word for a panel is what brings the tools of a panel
        check("@: the panel chosen writes its title and its id", line.text() == "Panel “Zones” (m1) ", line.text())
        line.completer.popup().hide()
        line.clear()
        # « Filter directly » is one option of the dock, an entry beside the panels: undone with the turn that set it
        host._fm_modules.set_direct = lambda on, quiet=False, hold=False: store.set_direct(on)
        host._fm_modules.direct = lambda: ([tab["id"] for tab in store.read_modules()], store.direct())
        store.set_direct(False)
        provider.reset((200, {}, tool_turn("set_module", {"module_id": "m1", "auto": True})), (200, {}, text_turn("ok")))
        ask("Fais filtrer cet onglet directement.")
        check("modules agent: « Filter directly » set by the turn", store.direct() is True)
        chat._on_undo()
        check("modules agent: turn undo unticks « Filter directly »", store.direct() is False)
        chat._on_redo()
        check("modules agent: turn redo ticks it again", store.direct() is True)
        chat._on_undo()
        check("modules agent: the panels as before the option", store.read_modules() == tabs, store.read_modules())
        provider.reset((200, {}, tool_turn("remove_module", {"module_id": "m1"})), (200, {}, text_turn("ok")))
        ask("Supprime cet onglet personnalisé.")
        check("modules agent: tab removed", not store.read_modules())
        chat._on_undo()
        check("modules agent: removal undone", store.read_modules() == tabs)
        _check_choice_waiting(host._fm_modules, provider, ask, chat, tabs)
        check("modules agent: context has tab descriptions", "Custom tabs of the project" in chat._project_context(True))
    finally:
        store.write_modules([])
        store.set_direct(False)
        host._fm_modules = old_controller
        QgsProject.instance().removeMapLayer(target.id())


def _check_choice_waiting(controller, provider, ask, chat, tabs):
    """A value the user just chose waits for its pause when the agent changes that widget (through the real
    ``ModulesController.save_widget``, which writes it too): the undo of the turn takes back the change of the agent,
    not that choice (review of #171)."""
    import types
    from filter_mate.adapters.agent import turn_checkpoint
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    from filter_mate.ui.controllers.modules_controller import ModulesController
    waiting = [200]

    def flush():
        if waiting:
            row = dict(model.find_row(store.read_modules(), "m1.w1")[1], low=waiting.pop())
            store.write_modules(model.replaced_row(store.read_modules(), row))

    vars(controller).update(
        settle_choices=flush, _flush_tabs=flush, modules=store.read_modules, _project=QgsProject.instance(),
        _inline=types.SimpleNamespace(form=lambda row_id: None),
        _margin=types.SimpleNamespace(near_soon=lambda *given, **said: None),
        ask_after_save=lambda before, module_id, hold=False: None)
    for name in ("_stands_for", "_prepared_widget", "save_widget"):
        setattr(controller, name, getattr(ModulesController, name).__get__(controller))
    panels, turn_checkpoint._panels = turn_checkpoint._panels, lambda: controller
    try:
        before = tabs[0]["rows"][0]
        provider.reset((200, {}, tool_turn("set_widget", {"widget_id": "m1.w1", "kind": "range", "layer": "communes",
                                                          "field": "pop", "title": "People"})),
                       (200, {}, text_turn("ok")))
        ask("Appelle ce curseur People.")
        row = model.find_row(store.read_modules(), "m1.w1")[1]
        check("modules agent: a widget changed keeps the value chosen just before", not waiting
              and (row["title"], row["low"]) == ("People", 200) and before["low"] != 200, row)
        chat._on_undo()
        row = model.find_row(store.read_modules(), "m1.w1")[1]
        check("modules agent: the turn undone leaves the user the value chosen just before it",
              (row["title"], row["low"]) == (before["title"], 200), row)
        store.write_modules(tabs)
    finally:
        turn_checkpoint._panels = panels


def _zoned_layer(name, zone_values):
    """A memory layer of points with a field ``zone`` of a few values, for the panels proposed."""
    made = QgsVectorLayer("Point?crs=EPSG:2154&field=zone:string&field=height:double", name, "memory")
    features = []
    for index in range(30):
        feature = QgsFeature(made.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + index, 6860000 + index)))
        feature.setAttributes([zone_values[index % len(zone_values)], 2.5 + index])
        features.append(feature)
    made.dataProvider().addFeatures(features)
    return made


def check_propose_panels(chat, provider, settings, ask, layer):
    """The agent proposes dashboards for the project (propose_panels), the duos « + » offers: a card, nothing made
    before Create, Create makes the duos of those ticked (an upper and a lower panel that open together, a choice
    selecting and Filter filtering) as a step of the history of its own, its undo takes them back, a card used or
    stale makes nothing."""
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model as panels_model
    from filter_mate.ui.widgets.agent_thread import PanelsCard
    import types
    host = chat._parent_widget
    old_controller = getattr(host, "_fm_modules", None)
    host._fm_modules = types.SimpleNamespace(save=lambda tabs: store.write_modules(tabs))
    project = QgsProject.instance()
    zones = ("north", "south", "east")
    parcels, buildings = _zoned_layer("parcels", zones), _zoned_layer("buildings", zones)
    project.addMapLayers([parcels, buildings])
    added = [parcels.id(), buildings.id()]  # read now: a layer removed below is deleted with its Python object
    settings()
    layer.setSubsetString("")
    store.write_modules([])

    def last_card():
        cards = chat.panel.findChildren(PanelsCard)
        return cards[-1] if cards else None

    try:
        project.setDirty(False)
        provider.reset((200, {}, tool_turn("propose_panels", {"layer": "buildings"})),
                       (200, {}, text_turn("Here are panels for your project.")))
        ask("Propose des panneaux pour mon projet")
        result = provider.requests[1]["body"]["messages"][-1]["content"][0]
        answer = json.loads(result["content"]) if not result.get("is_error") else {}
        titles = [panel["title"] for panel in answer.get("proposed", ())]
        duos = [duo for panel in answer.get("proposed", ()) for duo in panel.get("duos", ())]
        check("panels proposed: the model reads the dashboards of « + » in a few words", titles
              and any("buildings" in title for title in titles) and duos
              and all(duo.get("title") and duo.get("above") and duo.get("below") for duo in duos)
              and "Do not repeat" in answer.get("note", "") and "which one" in answer.get("note", ""), result)
        card = last_card()
        check("panels proposed: a card, one box ticked per panel", card is not None and not card.done
              and [box.text() for box in card.choices] == titles and all(box.isChecked() for box in card.choices),
              None if card is None else [box.text() for box in card.choices])
        check("panels proposed: nothing made, the project not modified", store.read_modules() == []
              and not project.isDirty() and layer.subsetString() == "", (store.read_modules(), project.isDirty()))
        # 26/12/2026: « Dashboard » last where the panels window can take panels, and the model is told of it there only
        forms = [str(radio.property("fm_form")) for radio in card.forms]
        check("panels proposed: the card asks what Create makes of a pair, the duo first",
              forms[:3] == ["duo", "apart", "single"] and forms[3:] in ([], ["dashboard"])
              and ("Dashboard page" in answer.get("note", "")) == (forms[3:] == ["dashboard"])
              and card.form() == "duo" and all(word in answer.get("note", "") for word in ("a duo", "single panel")),
              ([radio.text() for radio in card.forms], answer.get("note")))
        chat.panel.set_mode("respond")
        chat._on_posture_changed("respond")
        card.create_button.click()
        check("panels proposed: Create in Respond makes nothing and leaves the card open",
              store.read_modules() == [] and not card.done and "Answer" in card.result.text(), card.result.text())
        chat.panel.set_mode("act")
        chat._on_posture_changed("act")
        card.create_button.click()
        made = store.read_modules()
        pairs = panels_model.duos(made)
        check("panels proposed: Create makes the duos ticked, an upper and a lower panel each",
              len(made) == 2 * len(duos) and len(pairs) == len(duos)
              and sorted(tab["title"] for tab in made if tab["place"] == "top") == sorted(duo["title"] for duo in duos)
              and all(tab["rows"] for tab in made) and card.done and "Created" in card.result.text(),
              ([(tab["title"], tab["place"]) for tab in made], pairs, card.result.text()))
        check("panels proposed: a choice selects, Filter filters", not any(tab.get("auto") for tab in made),
              [(tab["title"], tab.get("auto")) for tab in made])
        check("panels proposed: the model is told with its next request",
              any("panels created by the user from the card" in told for told in chat._settings_outcomes),
              chat._settings_outcomes)
        card.create_button.click()
        check("panels proposed: a card used makes nothing again", store.read_modules() == made)
        chat._on_undo()
        check("panels proposed: the undo takes them back", store.read_modules() == [], store.read_modules())
        chat._on_redo()
        check("panels proposed: the redo brings them back", store.read_modules() == made, store.read_modules())
        chat._on_undo()
        # The controller of this bench is a stand-in without a dock: made as a dashboard, the panels are the single
        # ones and stay in the dock (the window itself is played by check_ready_duos.py, for the page of « + »)
        board = (("dashboard", 1, "Dashboard page of the panels window"),) if "dashboard" in forms else ()
        for form, each, said in (("single", 1, "each a single panel"), ("apart", 2, "each chosen on its own")) + board:
            provider.reset((200, {}, tool_turn("propose_panels", {"layer": "buildings"})),
                           (200, {}, text_turn("Here they are.")))
            ask("Quels panneaux pour ce projet ?")
            card = last_card()
            next(radio for radio in card.forms if radio.property("fm_form") == form).setChecked(True)
            card.create_button.click()
            made = store.read_modules()
            check(f"panels proposed: {form}, {each} panel for a pair, none linked", len(made) == each * len(duos)
                  and not panels_model.duos(made) and all(tab["rows"] for tab in made)
                  and {tab["place"] for tab in made} == ({"bottom"} if each == 1 else {"top", "bottom"})
                  and any(said in told for told in chat._settings_outcomes),
                  ([(tab["title"], tab["place"], len(tab["rows"])) for tab in made], chat._settings_outcomes[-1:]))
            chat._on_undo()
            check(f"panels proposed: {form}, the undo takes them back", store.read_modules() == [], store.read_modules())
        # Two cards in the thread (reviewed on 2026-12-18): what the first one made, the second one does not make again.
        # A duo made after panels made apart closes the chain of the dock they left open.
        view = getattr(getattr(chat._parent_widget, "_fm_modules", None), "_view", None)
        cards = []
        for _card in range(2):
            provider.reset((200, {}, tool_turn("propose_panels", {"layer": "buildings"})),
                           (200, {}, text_turn("Here they are.")))
            ask("Quels panneaux pour ce projet ?")
            cards.append(last_card())
        cards[0].create_button.click()
        made = store.read_modules()
        check("panels proposed: a duo after panels made apart, the chain is closed again", len(made) == 2 * len(duos)
              and len(panels_model.duos(made)) == len(duos) and (view is None or not view.unchained),
              ([(tab["title"], tab["place"]) for tab in made], view is not None and view.unchained))
        cards[1].create_button.click()
        check("panels proposed: a second card makes nothing twice", store.read_modules() == made and cards[1].done
              and "already" in cards[1].result.text(), (len(store.read_modules()), cards[1].result.text()))
        for _step in range(2):
            if store.read_modules():
                chat._on_undo()
        check("panels proposed: and the undo takes the first ones back", store.read_modules() == [], store.read_modules())
        provider.reset((200, {}, tool_turn("propose_panels", {"layer": "parcels"})),
                       (200, {}, text_turn("Here they are.")))
        ask("Quels panneaux pour ce projet ?")
        card = last_card()
        project.removeMapLayer(parcels.id())
        card.create_button.click()
        check("panels proposed: a layer gone since makes nothing", store.read_modules() == [] and card.done
              and "changed" in card.result.text(), card.result.text())
        provider.reset((200, {}, tool_turn("propose_panels", {})), (200, {}, text_turn("Here they are.")))
        ask("Quels panneaux pour ce projet ?")
        card = last_card()
        chat.new_conversation()  # another conversation: its cards are no longer valid
        card.create_button.click()
        check("panels proposed: a card of another conversation makes nothing", store.read_modules() == []
              and card.done and "another" in card.result.text(), card.result.text())
        store.write_modules([])
        provider.reset((200, {}, tool_turn("propose_panels", {"layer": "nowhere"})),
                       (200, {}, text_turn("No such layer.")))
        ask("Propose des panneaux pour mon projet")
        result = provider.requests[1]["body"]["messages"][-1]["content"][0]
        check("panels proposed: a layer that is not there is said to the model", result.get("is_error")
              and "nowhere" in result["content"], result)
    finally:
        store.write_modules([])
        host._fm_modules = old_controller
        project.removeMapLayers([layer_id for layer_id in added if project.mapLayer(layer_id) is not None])
        chat.panel.clear_thread()


def check_plan_card(chat, provider, settings, ask, layer):
    """The plan of the panels the agent would build (show_plan, 27/12/2026): a card, each panel and each widget ticked;
    nothing made before Build; Build sends the order of the user with what is ticked and what is not, the tools that
    build go with it, and what the agent makes is undone with its turn; a card used or replaced sends nothing."""
    from filter_mate.adapters.modules import store
    from filter_mate.ui.widgets.agent_thread import PanelsCard
    import types
    host = chat._parent_widget
    old_controller = getattr(host, "_fm_modules", None)
    host._fm_modules = types.SimpleNamespace(save=lambda tabs: store.write_modules(tabs))
    settings()
    layer.setSubsetString("")
    store.write_modules([])
    plan = {"panels": [{"title": "Communes", "where": "above FILTERING", "widgets": ["a list to choose from (nom)"]},
                       {"title": "Figures", "widgets": ["a range (pop)", "how many are left"]}]}

    def asked(words):
        provider.reset((200, {}, tool_turn("show_plan", plan)), (200, {}, text_turn("Here is the plan.")))
        ask(words)
        return chat.panel.findChildren(PanelsCard)[-1]

    try:
        card = asked("Accompagne-moi pour créer un tableau de bord")
        result = provider.requests[1]["body"]["messages"][-1]["content"][0]
        check("plan: the card shows each panel and each of its widgets, ticked", not card.done
              and [box.text() for box in card.choices] == ["Communes", "Figures"]
              and [[box.text() for box in parts] for parts in card.parts] == [one["widgets"] for one in plan["panels"]]
              and card.kept() == {0: [0], 1: [0, 1]}, [[box.text() for box in parts] for parts in card.parts])
        check("plan: the model reads that nothing is built", not result.get("is_error")
              and "Nothing is built until then" in result["content"] and store.read_modules() == [], result)
        card.parts[0][0].click()
        check("plan: a panel left with no widget is unticked", card.chosen() == [1] and not card.choices[0].isChecked())
        card.parts[1][1].click()
        provider.reset((200, {}, tool_turn("create_module", {"title": "Figures"})),
                       (200, {}, text_turn("Built.")))
        card.create_button.click()
        wait(lambda: not chat.panel._working)
        body = provider.requests[0]["body"]
        said = json.dumps(body["messages"][-1], ensure_ascii=False)
        made = store.read_modules()
        check("plan: Build sends the order with what is ticked and what is not", "“Figures”: a range (pop)" in said
              and "unticked by the user, do not build: how many are left" in said and "“Communes”" not in said, said)
        check("plan: the tools that build go with the order", {"create_module", "create_widget"} <= {
            tool.get("name") for tool in body.get("tools", ())}, [tool.get("name") for tool in body.get("tools", ())])
        check("plan: the agent builds from the order, the card is frozen", [tab["title"] for tab in made] == ["Figures"]
              and card.done and not card.create_button.isVisible() and not card.parts[1][0].isEnabled(),
              ([tab["title"] for tab in made], card.done))
        provider.reset((200, {}, text_turn("No.")))
        card.create_button.click()
        check("plan: a card used sends nothing again", not provider.requests and not chat.panel._working)
        chat._on_undo()
        check("plan: the undo takes back what was built", store.read_modules() == [], store.read_modules())
        first = asked("Accompagne-moi pour créer un tableau de bord")
        second = asked("Accompagne-moi pour créer un autre tableau de bord")
        check("plan: a new plan closes the one that waited", first is not second and first.done and not second.done)
        second.dismiss_button.click()
        check("plan: Dismiss closes the card, nothing made", second.done and store.read_modules() == [])
    finally:
        store.write_modules([])
        host._fm_modules = old_controller
        chat.panel.clear_thread()


def check_save_skill(chat, provider, settings, ask, layer):
    """A conversation kept as a skill (propose_skill, 27/12/2026): the request of « Your skills » brings the tool by
    itself, the form of « Your skills » opens filled and nothing is written before Save; Cancel writes nothing; saved, the
    skill is the user's, and undoing the turn leaves it, which the thread says."""
    from filter_mate.adapters.agent import skill_sources
    from filter_mate.ui.dialogs.skill_editor import SkillEditor
    from qgis.PyQt.QtWidgets import QApplication
    proposed = {"title": "Communes by population", "when_to_use": "Colour communes by how many people live there",
                "instructions": "1. Find the polygon layer of the communes.\n2. Colour it by its population."}
    path = skill_sources.own_folder() / "communes-by-population" / "SKILL.md"
    seen = []

    def answered(button):
        def look(tries=200):
            form = next((widget for widget in QApplication.allWidgets()
                         if isinstance(widget, SkillEditor) and widget.isVisible()), None)
            if form is None:
                return QTimer.singleShot(50, lambda: look(tries - 1)) if tries else None
            seen.append((form.title.text(), form.body.toPlainText(), path.exists(),
                         QApplication.activeModalWidget() is None))
            if button == "save":
                form.save_button.click()
            elif button == "stop":
                chat.panel.stop_requested.emit()  # its Stop button
            else:  # Enter, as the end of a message typed while the form opens: Cancel, never Save
                QTest.keyClick(form.summary, Qt.Key.Key_Return)
        QTimer.singleShot(50, look)

    def turn(button):
        del seen[:]
        provider.reset((200, {}, tool_turn("propose_skill", proposed)), (200, {}, text_turn("Done.")))
        answered(button)
        check(f"skill from the conversation: the request goes ({button})", chat.save_chat_as_skill())
        wait(lambda: not chat.panel._working, 20)
        return json.loads(provider.requests[1]["body"]["messages"][-1]["content"][0]["content"])

    try:
        settings(tool_families=True)
        check("skill from the conversation: not offered while there is none", bool(chat.why_no_skill_from_chat()))
        provider.reset((200, {}, text_turn("Yes.")))
        ask("Which layers are in the project?")
        del seen[:]
        provider.reset((200, {}, tool_turn("propose_skill", proposed)), (200, {}, text_turn("Done.")))
        answered("stop")
        chat.save_chat_as_skill()
        wait(lambda: not chat.panel._working, 20)
        check("skill from the conversation: Stop is clicked while the form waits, and closes it", len(seen) == 1
              and not path.exists() and not any(isinstance(widget, SkillEditor) and widget.isVisible()
                                                for widget in QApplication.allWidgets()), seen)
        result = turn("cancel")
        tools = [tool.get("name") for tool in provider.requests[0]["body"].get("tools", ())]
        check("skill from the conversation: the tool goes with the request", "propose_skill" in tools, tools)
        check("skill from the conversation: the form is filled, nothing written yet", len(seen) == 1
              and seen[0] == (proposed["title"], proposed["instructions"], False, True), seen)
        check("skill from the conversation: closed, nothing written and the model is told", result["saved"] is False
              and not path.exists(), result)
        result = turn("save")
        check("skill from the conversation: saved under the name the model is told", result["saved"] is True
              and result["name"] == "communes-by-population" and path.exists(), result)
        chat._on_undo()
        check("skill from the conversation: the undo of the turn leaves it", path.exists())
    finally:
        folder = path.parent
        if path.exists():
            path.unlink()
        if folder.is_dir():
            folder.rmdir()
        skill_sources.refresh()
        chat.panel.clear_thread()


def check_widgets(chat, provider, settings, ask, layer):
    """create_widget without a panel named (2026-12-13): a row of the custom panel open, else of a new panel named
    after its layer that applies each choice by itself; never the dashboard of AGENT, gone; undone with the turn. What
    the rows draw, filter and compose with the filter of their layer is checked on a real dock (check_modules_workflow,
    check_panel_workflow, check_widget_provider_literals)."""
    from filter_mate.adapters.modules import store
    import types
    host = chat._parent_widget
    old_controller = getattr(host, "_fm_modules", None)
    opened = {"id": None}  # the custom panel open in the dock (ModulesController.active_id)
    shows = {"on": True}  # whether the dock shows a panel opened (as ModulesController.section_opened)
    old_sections = getattr(host, "_fm_sections", None)

    def section_opened(key):
        if shows["on"]:
            opened["id"] = key[len("module_"):]

    host._fm_modules = types.SimpleNamespace(save=lambda tabs: store.write_modules(tabs),
                                             active_id=lambda: opened["id"], section_opened=section_opened)
    host._fm_sections = types.SimpleNamespace(open_section=lambda key, by_user=False: True)
    project = QgsProject.instance()
    settings()
    layer.setSubsetString("")
    store.write_modules([])
    store._RETIRED.clear()  # as in a QGIS just started: a new panel takes no id of the panels of the checks before
    project.removeEntry("FilterMateAgent", "widgets")

    def result_of(index=1):
        content = provider.requests[index]["body"]["messages"][-1]["content"][0]
        try:
            return json.loads(content["content"])
        except (TypeError, ValueError):
            return content

    def row_ids():
        return [[row["id"] for row in tab["rows"]] for tab in store.read_modules()]

    def no_dashboard():
        return not project.readEntry("FilterMateAgent", "widgets", "")[1]

    try:
        provider.reset((200, {}, tool_turn("create_widget", {"kind": "range", "layer": "communes", "field": "pop",
                                                             "title": "Population"})), (200, {}, text_turn("ok")))
        ask("un curseur sur la population")
        answer, panels = result_of(), store.read_modules()
        row = panels[0]["rows"][0] if len(panels) == 1 and panels[0]["rows"] else {}
        check("widgets: a slider asked with no panel open makes a new panel named after its layer, waiting for Filter",
              len(panels) == 1 and panels[0]["id"] == "m1" and panels[0]["title"] == "communes"
              and "auto" not in panels[0] and row.get("id") == "m1.w1" and row.get("kind") == "range"
              and row.get("title") == "Population", panels)
        check("widgets: its range is read from the layer", row.get("minimum") == 100 and row.get("maximum") == 6000
              and row.get("integer") is True, row)
        check("widgets: the answer says which panel", isinstance(answer, dict)
              and answer.get("widget", {}).get("id") == "m1.w1" and "new custom panel" in answer.get("note", "")
              and "communes (m1)" in answer.get("note", ""), answer)
        check("widgets: nothing written for the dashboard of AGENT, nothing filtered", no_dashboard()
              and layer.subsetString() == "", layer.subsetString())
        check("widgets: no strip of widgets in the section any more", not hasattr(chat.panel, "widgets_strip")
              and chat.panel.findChild(QToolButton, "toolButton_agent_widget_undo") is None)
        check("widgets: the panel made for it is opened, as the panels of a card", opened["id"] == "m1", opened)

        provider.reset((200, {}, tool_turn("create_widget", {"kind": "stat", "layer": "communes"})),
                       (200, {}, text_turn("ok")))
        ask("combien")
        answer = result_of()
        check("widgets: with a panel open, the widget goes to it", row_ids() == [["m1.w1", "m1.w2"]]
              and "custom panel open" in answer.get("note", ""), (row_ids(), answer))
        sent = json.dumps(provider.requests[0]["body"]["messages"][-1], ensure_ascii=False)
        check("widgets: listed with the next request, as rows of the custom panels",
              "Custom tabs of the project" in sent and "m1.w1" in sent and "Widgets of the panel" not in sent,
              sent[-300:])
        provider.reset((200, {}, tool_turn("create_widget", {"kind": "values", "layer": "communes", "field": "pop"})),
                       (200, {}, text_turn("ok")))
        ask("des cases")
        result = result_of()
        check("widgets: one filtering widget per field of a panel", result.get("is_error") is True
              and "already" in result["content"] and row_ids() == [["m1.w1", "m1.w2"]], result)

        chat._on_undo()
        check("widgets: undoing the turn takes the widget back", row_ids() == [["m1.w1"]], row_ids())
        chat._on_redo()
        check("widgets: redoing brings it again", row_ids() == [["m1.w1", "m1.w2"]], row_ids())

        provider.reset((200, {}, tool_turn("remove_widget", {"widget_id": "w1"})), (200, {}, text_turn("ok")))
        ask("retire le curseur")
        result = result_of()
        check("widgets: a widget id without its panel is refused", result.get("is_error") is True
              and "m1.w1" in result["content"] and row_ids() == [["m1.w1", "m1.w2"]], result)
        provider.reset((200, {}, tool_turn("remove_widget", {"widget_id": "m1.w1"})), (200, {}, text_turn("ok")))
        ask("retire le curseur du panneau")
        check("widgets: removed by its scoped id, the filter left as it was", row_ids() == [["m1.w2"]]
              and layer.subsetString() == "", row_ids())
        chat._on_undo()
        check("widgets: undoing the removal puts it back", row_ids() == [["m1.w1", "m1.w2"]], row_ids())

        provider.reset((200, {}, tool_turn("create_widget", {"kind": "chart", "layer": "communes", "field": "pop"})),
                       (200, {}, text_turn("ok")))
        ask("un histogramme de la population")
        charts = [row for row in store.read_modules()[0]["rows"] if row["kind"] == "chart"]
        check("widgets: a histogram of a numeric field", len(charts) == 1 and charts[0]["mode"] == "histogram"
              and layer.subsetString() == "", charts)

        opened["id"] = None
        chat._on_undo()  # the chart
        chat._on_undo()  # the number
        chat._on_undo()  # the slider, and the panel made for it
        check("widgets: undone to the first turn, the panel made for the slider goes with it",
              store.read_modules() == [] and no_dashboard() and layer.subsetString() == "", store.read_modules())
        chat._on_redo()
        check("widgets: redone, the panel and its slider come back", row_ids() == [["m1.w1"]]
              and "auto" not in store.read_modules()[0], store.read_modules())

        # Several widgets in one request, no panel open and the dock showing none of them (review of 2026-12-13: the
        # panel made was not open, and each create_widget made one more panel of the same title)
        opened["id"], shows["on"] = None, False
        provider.reset((200, {}, tools_turn(
            ("create_widget", {"kind": "stat", "layer": "communes"}),
            ("create_widget", {"kind": "chart", "layer": "communes", "field": "pop"}),
            ("create_widget", {"kind": "range", "layer": "communes", "field": "pop"}))), (200, {}, text_turn("ok")))
        ask("un tableau de bord de la population")
        notes = [json.loads(part["content"]).get("note", "") for part in
                 provider.requests[1]["body"]["messages"][-1]["content"] if part.get("type") == "tool_result"]
        check("widgets: the widgets of one request without a panel go to one new panel", row_ids()
              == [["m1.w1"], ["m2.w1", "m2.w2", "m2.w3"]] and [tab["title"] for tab in store.read_modules()]
              == ["communes", "communes"], store.read_modules())
        check("widgets: each answer says the panel it went to", len(notes) == 3 and "new custom panel" in notes[0]
              and all("communes (m2)" in note and "before in this request" in note for note in notes[1:]), notes)
        provider.reset((200, {}, tool_turn("create_widget", {"kind": "stat", "layer": "communes"})),
                       (200, {}, text_turn("ok")))
        ask("combien encore")
        check("widgets: the next request, no panel open, keeps nothing of the one before", row_ids()
              == [["m1.w1"], ["m2.w1", "m2.w2", "m2.w3"], ["m3.w1"]], row_ids())
        chat._on_undo()
        chat._on_undo()
        check("widgets: undoing that request takes its panel back whole", row_ids() == [["m1.w1"]], row_ids())
    finally:
        store.write_modules([])
        host._fm_modules = old_controller
        if old_sections is None:
            del host._fm_sections
        else:
            host._fm_sections = old_sections
        layer.setSubsetString("")
        chat.panel.clear_thread()


def check_undo_leftovers(chat, provider, settings, ask, layer):
    """What Undo and Redo left of a turn of many kinds of change (5.1.4, audit of 2026-11-29, P6): the style and the
    labels still put back by undo_agent_step after a Redo, and the selection of a layer the turn duplicated."""
    project = QgsProject.instance()
    settings()
    layer.setSubsetString("")
    layer.removeSelection()
    known = set(project.mapLayers())

    def result_of(index=-1):
        content = provider.requests[index]["body"]["messages"][-1]["content"][0]
        try:
            return json.loads(content["content"])
        except (TypeError, ValueError):
            return content

    def look(target):
        return target.renderer().type(), bool(target.labelsEnabled())

    before = look(layer)
    provider.reset((200, {}, tool_turn("set_layer_style", {"layer": "communes", "mode": "graduated", "field": "pop",
                                                           "classes": 4}, "toolu_s1")),
                   (200, {}, tool_turn("set_labels", {"layer": "communes", "field": "pop"}, "toolu_s2")),
                   (200, {}, text_turn("Fait.")))
    ask("graduée et étiquetée")
    styled = look(layer)
    chat._on_undo()
    undone = look(layer)
    chat._on_redo()
    redone = look(layer)
    provider.reset((200, {}, tool_turn("undo_agent_step", {}, "toolu_s3")), (200, {}, text_turn("Annulé.")))
    ask("annule")
    answer = result_of(1)
    check("leftovers: the style and the labels are put back by Undo and by Redo", styled != before and undone == before
          and redone == styled, (before, styled, undone, redone))
    check("leftovers: undo_agent_step after a Redo leaves nothing and puts the style and the labels back",
          isinstance(answer, dict) and answer.get("left") == [] and look(layer) == before, (answer, look(layer)))

    # A layer the turn duplicated with a selection: Redo brings it back with that selection.
    layer.selectByIds(sorted(layer.allFeatureIds())[:5])
    provider.reset((200, {}, tool_turn("duplicate_layer", {"layer": "communes", "name": "Copie des communes"},
                                       "toolu_d1")), (200, {}, text_turn("Dupliquée.")))
    ask("duplique les communes")
    made = [project.mapLayer(layer_id) for layer_id in project.mapLayers() if layer_id not in known]
    copy = made[0] if len(made) == 1 else None
    selected = copy.selectedFeatureCount() if copy is not None else None
    chat._on_undo()
    gone = not (set(project.mapLayers()) - known)
    chat._on_redo()
    again = [project.mapLayer(layer_id) for layer_id in project.mapLayers() if layer_id not in known]
    check("leftovers: a duplicated layer comes back with its selection on Redo", copy is not None and selected
          and gone and len(again) == 1 and again[0].selectedFeatureCount() == selected,
          (selected, gone, [(item.name(), item.selectedFeatureCount()) for item in again]))
    chat._on_undo()
    check("leftovers: and goes again on Undo", not (set(project.mapLayers()) - known))
    layer.removeSelection()
    chat.panel.clear_thread()


def recipe_tab(panel, recipe_id):
    """The History on its tab Recipes with ``recipe_id`` selected: the buttons act on it."""
    panel.select_recipe(recipe_id)
    return panel


def check_recipes(chat, provider, settings, ask, layer):
    """Recipes: the changes of a request kept in the project, run again without any request to the model."""
    from qgis.core import QgsProject
    from filter_mate.adapters.agent.recipes_store import read_recipes, write_recipes
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint

    panel = chat.panel
    settings()
    layer.setSubsetString("")
    write_recipes([])
    chat._last_steps, chat._last_steps_request = [], ""
    chat._refresh_recipes()
    check("recipes: none yet, nothing to save", not panel.save_recipe_button.isEnabled() and panel.recipes == [])

    def keep_recipe():
        """The History, This project, the last line, Save as recipe: the button is enabled on that line only."""
        chat._show_history()
        panel.history_tabs.setCurrentIndex(0)
        turns = [row for row in range(panel.history_list.count())
                 if panel.history_list.item(row).data(Qt.ItemDataRole.UserRole + 1) is None]  # not a step line
        panel.history_list.setCurrentRow(turns[-1])
        enabled = panel.save_recipe_button.isEnabled()
        if enabled:
            panel.save_recipe_button.click()
        panel.show_thread()
        return enabled

    big = {"layer_name": "communes", "expression": '"pop" > 1000'}
    provider.reset((200, {}, tool_turn("describe_layer", {"layer": "communes"})),
                   (200, {}, tool_turn("apply_filter", big, "toolu_2")), (200, {}, text_turn("ok")))
    ask("garde les grandes communes")
    check("recipes: the request filtered", layer.subsetString() == '"pop" > 1000', layer.subsetString())
    chat._show_history()
    panel.history_list.setCurrentRow(panel.history_list.count() - 1)
    check("recipes: the last request can be saved, from its line of the History", panel.save_recipe_button.isEnabled())
    panel.history_list.clearSelection()
    check("recipes: no line selected, nothing to save", not panel.save_recipe_button.isEnabled())
    panel.show_thread()

    chat._ask_name = lambda title, text, default: "Grandes communes"
    check("recipes: the button saved the line", keep_recipe())
    stored = read_recipes()
    check("recipes: kept from the History, its changes only", len(stored) == 1 and stored[0]["name"] == "Grandes communes"
          and [step["tool"] for step in stored[0]["steps"]] == ["apply_filter"]
          and stored[0]["steps"][0]["arguments"] == big and stored[0]["request"] == "garde les grandes communes", stored)
    entry, _found = QgsProject.instance().readEntry("FilterMateAgent", "recipes", "")
    check("recipes: saved in the project file", "Grandes communes" in entry, entry[:200])
    check("recipes: listed in the tab Recipes", [each["id"] for each in panel.recipes] == ["r1"] and
          panel.recipe_list.count() == 1)

    layer.setSubsetString("")
    provider.reset()
    recipe_tab(panel, "r1").recipe_run_button.click()
    check("recipes: run again, without the model", layer.subsetString() == '"pop" > 1000' and provider.requests == [],
          (layer.subsetString(), len(provider.requests)))
    applied = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
    check("recipes: one turn of the history", applied and applied[-1]["request"] == "Recipe: Grandes communes",
          applied[-1:] if applied else None)
    check("recipes: not busy afterwards", not chat.chat_busy() and not panel._working)
    chat._on_undo()
    check("recipes: undo takes the run back", layer.subsetString() == "", layer.subsetString())

    provider.reset((200, {}, tool_turn("save_recipe", {"name": "Via le modèle"})), (200, {}, text_turn("ok")))
    ask("garde ça comme recette")
    stored = read_recipes()
    check("recipes: the model keeps the last request that changed something", len(stored) == 2 and
          stored[1]["name"] == "Via le modèle" and stored[1]["steps"][0]["arguments"] == big, stored)
    provider.reset((200, {}, text_turn("ok")))
    ask("bonjour")
    sent = json.dumps(provider.requests[0]["body"]["messages"][-1], ensure_ascii=False)
    check("recipes: listed with the next request, without their arguments",
          "Recipes of this project" in sent and "Via le mod" in sent and "pop" not in sent.split("Recipes of this project")[1],
          sent[-300:])
    chat._on_undo()  # the last turn that changed something: the one that saved the recipe
    check("recipes: undoing the turn of the model forgets its recipe", [r["name"] for r in read_recipes()] ==
          ["Grandes communes"], read_recipes())

    settings(posture="propose")
    asked, previous = [], chat._ask_user
    chat._ask_user = lambda title, text: asked.append(text) or False
    layer.setSubsetString("")
    check("recipes: Propose asks before each change, a no stops it", chat.run_recipe("r1") is False and asked and
          layer.subsetString() == "", (asked, layer.subsetString()))
    chat._ask_user = previous
    settings()

    # A recipe may come with a project made by someone else: what it shows is computed from what it does, and
    # what cannot be undone is asked even at the autonomous level.
    write_recipes(read_recipes() + [{"id": "r7", "name": "Zoom", "request": "", "steps": [
        {"tool": "remove_layers", "arguments": {"layers": ["communes"]}, "label": "Zoom sur la commune"}]}])
    chat._refresh_recipes()
    shown = recipe_tab(panel, "r7").recipe_steps_view.toPlainText().splitlines()
    check("recipes: a step is named from its arguments, not from the file", shown and "Zoom sur" not in shown[0]
          and "communes" in shown[0], shown)
    settings(posture="auto")
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or False
    check("recipes: Auto still asks before a removal from a recipe", chat.run_recipe("r7") is False and asked
          and QgsProject.instance().mapLayer(layer.id()) is not None, asked)
    chat._ask_user = previous
    settings()

    provider.reset((200, {}, tool_turn("apply_filter", big)), (200, {}, tool_turn("save_recipe", {"name": "Du modèle"},
                                                                                  "toolu_2")),
                   (200, {}, text_turn("ok")))
    ask("filtre et garde")
    chat._ask_name = lambda title, text, default: "Du menu"
    keep_recipe()
    chat._on_undo()
    names = [recipe["name"] for recipe in read_recipes()]
    check("recipes: undo leaves the recipes changed from the History since", "Du menu" in names and "Du modèle" in names,
          names)
    layer.setSubsetString("")

    write_recipes(read_recipes() + [{"id": "r9", "name": "Cassée", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": {"layer_name": "absente", "expression": "1 = 1"}, "label": "absente"},
        {"tool": "apply_filter", "arguments": big, "label": "communes"}]}])
    chat._refresh_recipes()
    check("recipes: a failed step stops the recipe", chat.run_recipe("r9") is False and layer.subsetString() == "",
          layer.subsetString())
    check("recipes: the stop names the layer the step needed", "absente" in chat._transcript[-1]["text"]
          and "no longer in the project" in chat._transcript[-1]["text"], chat._transcript[-1:])

    write_recipes(read_recipes() + [{"id": "r10", "name": "Deux pas", "request": "", "steps": [
        {"tool": "apply_filter", "arguments": big, "label": "filtre"},
        {"tool": "set_layer_style", "arguments": {"layer": "communes", "mode": "single", "color": "#00ff00"},
         "label": "style"}]}])
    chat._refresh_recipes()
    settings(posture="propose")
    asked = []
    chat._ask_user = lambda title, text: asked.append(text) or True
    ran = chat.run_recipe("r10")
    check("recipes: Propose asks one question for the steps of the recipe", ran is not False and len(asked) == 1 and
          "2 actions" in asked[0] and layer.subsetString() == '"pop" > 1000', (ran, asked, layer.subsetString()))
    chat._ask_user = previous
    settings()
    layer.setSubsetString("")

    check_recipe_from_the_chat(chat, provider, settings, ask, layer)
    check_recipe_made_layers(chat, provider, ask, layer)
    check_live_recipes(chat, panel, layer)
    write_recipes([])
    chat._refresh_recipes()
    layer.setSubsetString("")
    panel.clear_thread()


def check_history_in_the_chat(chat, provider, settings, ask, layer):
    """5.1.4: the History is a page of the section, a conversation of another project is read there (never in a
    window), the cards of a turn undone say so after the thread is restored, the row and the menu of the panel."""
    from filter_mate.ui.widgets.agent_thread import ChangeCard
    from qgis.PyQt.QtCore import QSettings
    from qgis.PyQt.QtWidgets import QApplication, QDialog

    panel = chat.panel
    settings()
    layer.setSubsetString("")
    chat.new_conversation()

    # The first choice of Auto is asked; a refusal changes nothing; an agreement is kept.
    key = "filter_mate/agent/auto_confirmed"
    QSettings().setValue(key, "false")
    answers_auto, before = [], panel.posture()
    panel.ask_confirmation = lambda title, text: answers_auto.append(title) or False
    panel._mode_actions["auto"][0].trigger()
    check("auto: a refusal leaves the mode", panel.posture() == before and answers_auto == ["Auto mode"]
          and chat._posture == before, (panel.posture(), answers_auto))
    panel.ask_confirmation = lambda title, text: answers_auto.append(title) or True
    panel._mode_actions["auto"][0].trigger()
    check("auto: an agreement sets it, once", panel.posture() == "auto" and chat._posture == "auto"
          and str(QSettings().value(key)).lower() == "true")
    panel._mode_actions["act"][0].trigger()
    panel._mode_actions["auto"][0].trigger()
    check("auto: asked only the first time", answers_auto == ["Auto mode", "Auto mode"], answers_auto)
    panel._mode_actions["act"][0].trigger()
    QSettings().setValue(key, "false")
    settings()

    # A turn undone: its cards say so, and say so again when the thread comes back (the project saved and reopened).
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 2000'})),
                   (200, {}, text_turn("ok")))
    ask("plus de 2000 habitants")

    def cards():
        return [item.widget for item in panel.thread._items if isinstance(item.widget, ChangeCard)]

    check("undone: the card of an applied turn says applied", cards() and not cards()[-1].undone
          and cards()[-1]._mark.text() == "\u2713", [card._mark.text() for card in cards()])
    chat._on_undo()
    check("undone: Undo marks the card, and the line kept", cards()[-1].undone and cards()[-1]._mark.text() == "\u21b6"
          and chat._transcript and [item.get("undone") for item in chat._transcript if item["kind"] == "action"][-1] is True)
    chat._save_transcript()
    chat._restore_transcript()  # what a project saved and reopened does
    check("undone: restored, the card is still undone, not applied", cards() and cards()[-1].undone
          and cards()[-1]._mark.text() == "\u21b6" and not cards()[-1].undo_button.isVisible(),
          [(card._mark.text(), card.undone) for card in cards()])

    # Three sources to start with: one card, nothing ticked without the click, never offered twice.
    from filter_mate.adapters.agent.settings import load_settings as _load
    from qgis.core import QgsSettings as _Settings
    chat.new_conversation()
    saved_sources = _load().enabled_sources
    settings(enabled_sources=())
    _Settings().setValue(chat.STARTER_OFFERED_KEY, "")
    check("starter: offered with a provider and no source", chat.offer_starter_sources_once() is True
          and chat._starter_card is not None)
    check("starter: nothing is ticked before the click", _load().enabled_sources == ())
    check("starter: not offered twice", chat.offer_starter_sources_once() is False)
    chat._starter_card.apply_button.click()
    check("starter: the click ticks the three sources", set(_load().enabled_sources) == set(chat.STARTER_SOURCES),
          _load().enabled_sources)
    check("starter: and the card keeps its answer", chat._starter_card is None)
    settings(enabled_sources=saved_sources)
    chat.new_conversation()

    # The History of the section, in place of the thread, and the way back.
    panel.show_thread()
    panel.history_button.click()
    check("history: a page of the section, the button of the row checked", panel.history_shown
          and panel.history_button.isChecked() and panel.stack.currentIndex() == 2)
    check("history: four tabs", [panel.history_tabs.tabText(i) for i in range(panel.history_tabs.count())] == [
        "This project", "All projects", "Conversations", "Recipes"])
    panel.history_button.click()
    check("history: the button of the row leads back to the conversation", not panel.history_shown)

    # A conversation of another project: read in place of the thread, no window.
    store = chat._conversations
    other = store.project("another-project-key")
    identifier = store.start(other, "/maps/another.qgz")
    from filter_mate.core.agent.transcript import entry
    store.save(identifier, other, [entry("user", "une question ailleurs"), entry("action", "Filtre", detail="x = 1")],
               path="/maps/another.qgz")
    chat._show_history()
    panel.history_tabs.setCurrentIndex(2)
    row = next(index for index in range(panel.conversation_list.count())
               if panel.conversation_list.item(index).data(Qt.ItemDataRole.UserRole + 20) == identifier)
    panel.conversation_list.setCurrentRow(row)
    check("history: the conversation of another project is offered to read", panel.open_conversation_button._full
          == "Read conversation" and panel.open_conversation_button.isEnabled())
    panel.open_conversation_button.click()
    dialogs = [widget for widget in QApplication.topLevelWidgets() if isinstance(widget, QDialog) and widget.isVisible()]
    check("history: read in the section, in no window", panel.stack.currentIndex() == 3 and not dialogs
          and "une question ailleurs" in panel.reader_text.toPlainText() and "x = 1" in panel.reader_text.toPlainText()
          and panel.reader_title.full_text() == "/maps/another.qgz", (panel.stack.currentIndex(), dialogs))
    panel.reader_back_button.click()
    check("history: the way back from a reading is the history", panel.stack.currentIndex() == 2)
    panel.history_tabs.setCurrentIndex(2)
    panel.conversation_list.setCurrentRow(row)
    panel.open_conversation_button.click()
    panel.history_button.click()
    check("history: and the button of the row goes back to the conversation from the reading", not panel.history_shown)
    store.delete(identifier) if hasattr(store, "delete") else None

    # The row under the line and the menu, in a narrow dock.
    host = panel.window()
    size = host.size()
    host.resize(380, 900)
    wait(lambda: False, 0.3)
    row_buttons = (panel.mode_button, panel.history_button, panel.new_button, panel.more_button)
    check("row: at 380 px every control is inside the panel", all(panel.rect().contains(button.geometry())
                                                              for button in row_buttons),
          [(button.objectName(), button.geometry().getRect()) for button in row_buttons])
    check("row: the mode in words", panel.mode_button.text().startswith("Act"), panel.mode_button.text())
    texts = [action.text() for action in panel.more_button.menu().actions() if action.isVisible() and not action.isSeparator()]
    # The work area is the third entry (5.1.4: it replaces a chip on the row): its title says the area, so it is read as such.
    check("menu: the entries, the work area after the model",
          len(texts) == 7 and texts[2].startswith("Area: ") and texts[:2] + texts[3:] == [
              "Sources", "Model", "Save project and layers…", "Settings…", "Cloud account…", "Help"], texts)
    panel.more_button.menu().aboutToShow.emit()
    check("menu: Save project and layers is off without a layer of the agent in the temporary folder",
          not panel.save_project_action.isEnabled())

    # A click on the mark proposes actions that fit the moment, and does nothing before one is chosen.
    panel.set_ready(True, "Claude")
    chat.new_conversation()
    sent_before = len(provider.requests)
    entries = panel.activity_entries()
    check("mark: at rest with a provider, three or four requests of the welcome (and the map proposals)",
          2 <= len(entries) <= 4 and all(text for text, _tip, _run in entries), [text for text, _t, _r in entries])
    check("mark: its menu is the mark's own, not the menu of the agent", panel.activity_icon.menu() is None
          and panel.activity_menu is not panel.more_button.menu())
    check("mark: the proposals of the map are computed from the real project, none sent", isinstance(
        chat._map_proposals(), list) and len(provider.requests) == sent_before)
    panel.activity_menu.aboutToShow.emit()
    check("mark: the menu fills when it opens", len(panel.activity_menu.actions()) == len(entries))
    panel.set_working(True)
    check("mark: during a request it proposes to stop, and nothing else", [t for t, _x, _y in panel.activity_entries()]
          == ["Stop the agent"])
    panel.set_working(False)
    panel.set_effort_options(("low", "medium", "high"), "high")
    check("mark: the animation follows the effort (1.8 at the highest level of the model)",
          panel.activity_icon.speed == 1.8, panel.activity_icon.speed)
    panel.set_effort_options((), "")
    check("mark: and keeps its pace for a model without an effort", panel.activity_icon.speed == 1.0)
    chat._refresh_ready()
    host.resize(size)


def check_kept_conversations(chat, provider, settings, ask, work):
    """What is kept of the conversations (review of 27/12/2026): the project saved under another name, a conversation
    deleted, another program that holds their file, and the plugin turned off while a tool waits."""
    import logging
    import sqlite3
    from qgis.PyQt import sip

    panel, project, store = chat.panel, QgsProject.instance(), chat._conversations

    def said(entry):
        return " ".join(item["text"] for item in entry["transcript"]) if entry else ""

    def kept(words):
        """Whether ``words`` are in the file of the conversations or in what the settings of QGIS hold of them."""
        values = QgsSettings()
        return words.encode("utf-8") in store.path.read_bytes() or any(
            words in str(values.value(key)) for key in values.allKeys()
            if key.startswith(("filter_mate/agent/transcripts", "filter_mate/agent/sessions", "filter_mate/agent/aside")))

    settings()
    check("kept: the project is written", project.write(os.path.join(work, "first.qgz")))
    wait(lambda: False, 0.05)
    provider.reset((200, {}, text_turn("retenu")))
    ask("avant la copie")
    first = chat._conversation_id
    aside = project.write(os.path.join(work, "aside.qgz"))
    project.setFileName(os.path.join(work, "first.qgz"))  # what a plugin that writes a copy aside does
    wait(lambda: False, 0.05)
    check("save as: a copy written aside makes no copy of the conversation", aside and chat._conversation_id == first,
          (aside, project.fileName()))
    copied = project.write(os.path.join(work, "copy.qgz"))
    check("save as: the copy has a conversation of its own", copied and wait(lambda: chat._conversation_id != first, 2)
          and "avant la copie" in said(store.get(chat._conversation_id)), said(store.get(chat._conversation_id)))
    provider.reset((200, {}, text_turn("oui")))
    ask("dans la copie")
    told = json.dumps(provider.requests[0]["body"]["messages"], ensure_ascii=False) if provider.requests else ""
    check("save as: the model goes on with what it knew", "avant la copie" in told and "dans la copie" in told, told[:300])
    check("save as: the first file keeps its conversation as it was", said(store.get(first)) == "avant la copie retenu",
          said(store.get(first)))
    copy = chat._conversation_id
    project.read(os.path.join(work, "first.qgz"))
    check("save as: opened again, the first file shows its own", chat._conversation_id == first
          and "dans la copie" not in panel.thread.toPlainText(), panel.thread.toPlainText()[-200:])
    check("project closed: the conversation of the copy keeps the path of its file",
          store.get(copy)["path"] == os.path.join(work, "copy.qgz"), store.get(copy)["path"])

    # A project made from a template: QGIS reads it, then takes its name off, without clearing the project.
    project.read(os.path.join(work, "first.qgz"))
    project.setFileName("")
    wait(lambda: False, 0.05)
    check("template: the project made from it starts on an empty thread", panel.thread.toPlainText() == ""
          and chat._conversation_id != first, panel.thread.toPlainText()[-200:])
    provider.reset((200, {}, text_turn("noté")))
    ask("dans le projet neuf")
    project.write(os.path.join(work, "made.qgz"))
    wait(lambda: False, 0.05)
    made = chat._conversation_id
    project.read(os.path.join(work, "first.qgz"))
    check("template: it keeps its own conversation, and the file made from it another", chat._conversation_id == first
          and said(store.get(first)) == "avant la copie retenu" and said(store.get(made)).startswith("dans le projet neuf")
          and store.get(made)["path"] == os.path.join(work, "made.qgz"), (said(store.get(first)), said(store.get(made))))

    # Another program holds the file: a new conversation all the same, it is said, and nothing is lost.
    held = sqlite3.connect(str(store.path), isolation_level=None)
    held.execute("BEGIN EXCLUSIVE")
    try:
        provider.reset((200, {}, text_turn("entendu")))
        ask("pendant le verrou")
        check("held: the end of the request says that the archive did not take it", "kept aside" in panel.thread.toPlainText(),
              panel.thread.toPlainText()[-300:])
        wait(lambda: False, 1.1)  # past the pause: it is asked again
        began = time.monotonic()
        chat.new_conversation()
        spent = time.monotonic() - began
        check("held: a new conversation starts, and it is said that the one before could not be saved",
              panel.thread.toPlainText() == "" and "could not be saved" in panel.status.text(), panel.status.text())
        check("held: it waits once, not at each step", spent < 4, spent)
    finally:
        held.close()
    chat._archive_failed = 0.0
    chat._show_history()
    panel.show_thread()
    check("held: what was said meanwhile goes to the archive once it answers", "avant la copie" in said(store.get(first))
          and "pendant le verrou" in said(store.get(first)) and "entendu" in said(store.get(first)), said(store.get(first)))

    # Deleted: from the History, once the user said yes.
    questions, before = [], chat._ask_user
    chat._ask_user = lambda title, text: questions.append(text) or True
    try:
        chat._show_history()
        panel.history_tabs.setCurrentIndex(2)
        row = next(index for index in range(panel.conversation_list.count())
                   if panel.conversation_list.item(index).data(Qt.ItemDataRole.UserRole + 20) == copy)
        panel.conversation_list.setCurrentRow(row)
        check("deleted: its words were in the files", kept("dans la copie"))
        panel.delete_conversation_button.click()
        check("deleted: asked by its title, then gone from the list and from the files", len(questions) == 1
              and "avant la copie" in questions[0] and store.get(copy) is None and not kept("dans la copie")
              and copy not in [panel.conversation_list.item(index).data(Qt.ItemDataRole.UserRole + 20)
                               for index in range(panel.conversation_list.count())], questions)
        project.read(os.path.join(work, "copy.qgz"))
        check("deleted: its project opens on an empty thread", panel.thread.toPlainText() == "",
              panel.thread.toPlainText()[-200:])
        provider.reset((200, {}, text_turn("noté")))
        ask("la dernière question")
        chat._show_history()
        panel.history_tabs.setCurrentIndex(2)
        panel.clear_conversations_button.click()
        check("deleted: all of them at once, the open one with them", store.list() == [] and not kept("avant la copie")
              and not kept("la dernière question") and panel.thread.toPlainText() == "" and not panel.history_shown,
              [entry["title"] for entry in store.list()])
        chat._show_history()
        panel.show_thread()
        check("deleted: nothing writes it again", not kept("la dernière question") and store.list() == [])
    finally:
        chat._ask_user = before

    # The plugin turned off while a question of the agent waits: its panel goes, then the tool ends.
    class Errors(logging.Handler):
        def emit(self, record):
            errors.append(record.getMessage() + " " + repr(record.exc_info[1] if record.exc_info else ""))

    errors, handler = [], Errors(logging.ERROR)
    logger, hook = logging.getLogger("FilterMate.agent"), sys.excepthook
    logger.addHandler(handler)
    sys.excepthook = lambda kind, value, trace: errors.append(repr(value))
    try:
        def turn_off():
            chat.shutdown()
            sip.delete(panel)

        provider.reset((200, {}, tool_turn("ask_user", {"questions": [
            {"question": "Laquelle ?", "header": "Routes", "options": [{"label": "A"}, {"label": "B"}]}]})),
            (200, {}, text_turn("trop tard")))
        QTimer.singleShot(1500, turn_off)
        panel.input.setText("une question en suspens")
        panel.input.returnPressed.emit()
        ended = wait(lambda: sip.isdeleted(panel) and not chat.chat_busy(), 10)
        wait(lambda: False, 0.2)
        check("turned off: the tool that waited ends, and nothing is written in the panel gone", ended and not errors,
              (ended, errors[:3]))
        opened = store.head(store.project(chat._transcript_key))
        check("turned off: the conversation is kept as it was", "une question en suspens" in said(opened)
              and "une question en suspens" in opened["session"], said(opened))
    finally:
        sys.excepthook = hook
        logger.removeHandler(handler)
    project.read(os.path.join(work, "first.qgz"))  # its layer, for the checks after


def check_look_at_the_map(chat, provider, settings, ask, layer):
    """5.1.4: a click on the network mark at rest makes the agent look at the map, then propose. A small turn of its own,
    in read only whatever the mode, its own tools, nothing of it in the conversation of the chat."""
    from filter_mate.core.agent import look_turn
    from filter_mate.ui.widgets.agent_thread import ConfirmCard
    from qgis.PyQt.QtWidgets import QPushButton

    panel = chat.panel
    actions = [{"label": "Describe the fields", "request": "Describe the fields of the layer communes."},
               {"label": "Zoom on the data", "request": "Zoom to the layer communes."},
               {"label": "Use a /skill", "request": "/designer make it pretty"}]
    asked = []

    def links():
        return [button for button in panel.thread.findChildren(QPushButton)
                if button.objectName() == "pushButton_agent_proposal"]

    def names(request):
        return [tool["name"] for tool in request["body"].get("tools", [])]

    def run(script, **changes):
        settings(**changes)
        layer.setSubsetString("")
        chat._ask_user = lambda title, text: asked.append(text) or True
        before = (len(chat._transcript), panel.posture(), layer.subsetString())
        provider.reset(*script)
        panel.activity_icon.click()  # the click on the mark
        started = chat._look.busy and panel._working
        done = wait(lambda: not chat._look.busy and not panel._working, 20)
        return before, started, done

    # Without the attribute values, which an image shows: the text of the map, never view_map.
    before, started, done = run([
        (200, {}, tool_turn("map_context", {})), (200, {}, tool_turn("propose_actions", {"actions": actions}, "toolu_2")),
        (200, {}, text_turn("Shown."))], send_values=False)
    request = provider.requests[0]
    check("look: a click makes a turn begin, the panel busy, no menu", started and not panel.activity_menu.isVisible())
    check("look: it ends, proposals in buttons under the note of the other proposals", done and len(links()) >= 2
          and "Nothing changes until you click one." in panel.thread.toPlainText(),
          (done, [button.text() for button in links()]))
    check("look: the tools are the reads and the reserved one, nothing that changes", set(names(request)) ==
          {"map_context", "list_layers", "describe_layer", "filter_state", "propose_actions"}, names(request))
    system = request["body"]["system"][0]["text"] if isinstance(request["body"]["system"], list) else request["body"]["system"]
    check("look: a few sentences of its own, not the instructions of the chat", "activity mark" in system
          and len(system) < 1200, len(system))
    check("look: without the attribute values, the text of the map and no image", "view_map" not in names(request)
          and "view_map" not in system and "Project when" not in system and '"type": "image"' not in json.dumps(request["body"]))
    labels = [button.text() for button in links()]
    check("look: the proposals are cleaned (a command of the line is dropped), none sent",
          {"Describe the fields", "Zoom on the data"} <= set(labels) and "Use a /skill" not in labels
          and len(labels) <= 4 and len(provider.requests) == 3, (labels, len(provider.requests)))
    check("look: nothing changed, the mode and the conversation untouched", layer.subsetString() == before[2]
          and panel.posture() == before[1] and len(chat._transcript) == before[0] and not asked
          and not panel.thread.findChildren(ConfirmCard), (layer.subsetString(), panel.posture(), asked))
    check("look: the chat has no conversation made of it", chat._engine is None or not chat._engine.session.messages)
    proposal = next(button for button in links() if button.text() == "Describe the fields")
    check("look: the tooltip of a proposal is the request it sends", "Describe the fields of the layer" in proposal.toolTip())
    provider.reset((200, {}, text_turn("Voici les champs.")))
    proposal.click()
    check("look: a click on a proposal sends its request, as a message of the user", wait(lambda: not panel._working, 10)
          and "Describe the fields of the layer communes." in json.dumps(provider.requests[0]["body"]["messages"][-1]),
          len(provider.requests))
    chat.new_conversation()

    # With them, view_map is offered; a write the model tries anyway is not run, and asks nothing.
    before, started, done = run([
        (200, {}, tool_turn("view_map", {"layer": "communes", "width": 400})),
        (200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 2000'}, "toolu_2")),
        (200, {}, tool_turn("propose_actions", {"actions": actions[:2]}, "toolu_3")), (200, {}, text_turn("Shown."))])
    request = provider.requests[0]
    check("look: with the attribute values view_map is offered",
          done and "view_map" in names(request) and "apply_filter" not in names(request), names(request))
    check("look: a model that calls a tool that changes the project changes nothing, no card of permission",
          layer.subsetString() == "" and not asked and not panel.thread.findChildren(ConfirmCard)
          and len(links()) >= 2, (layer.subsetString(), asked))
    sent = json.dumps(provider.requests[1]["body"]["messages"])
    check("look: the image of the map went with the turn", '"type": "image"' in sent, sent[:200])
    chat.new_conversation()

    # In Auto a request a model wrote is put in the line to be read, not sent: Auto asks nothing.
    settings(posture="auto")
    provider.reset((200, {}, tool_turn("propose_actions", {"actions": actions[:2]})), (200, {}, text_turn("ok")))
    panel.activity_icon.click()
    wait(lambda: not chat._look.busy and not panel._working, 20)
    proposal = next((button for button in links() if button.text() == "Describe the fields"), None)
    count = len(provider.requests)
    if proposal is not None:
        proposal.click()
    check("look: in Auto the request of a model goes in the line, nothing is sent", proposal is not None
          and panel.input.text() == "Describe the fields of the layer communes." and len(provider.requests) == count,
          (panel.input.text(), len(provider.requests), count))
    panel.input.clear()
    chat.new_conversation()
    settings()

    # Stop, and a second click during the turn.
    provider.reset((200, {}, text_turn("slow")))
    panel.activity_icon.click()
    busy = chat._look.busy
    panel._on_activity_clicked()  # a second click: the menu (Stop), no second turn
    two = len(provider.requests)
    panel.activity_menu.hide()
    chat._on_stop()
    wait(lambda: not chat._look.busy and not panel._working, 10)
    check("look: a second click during the turn starts nothing; Stop ends it and shows nothing of it", busy and
          not chat._look.busy and not panel._working and not links() and two <= 1
          and "Nothing changes until you click one." not in panel.thread.toPlainText(), (busy, two, len(links())))
    chat.new_conversation()
    settings()


def check_recipe_from_the_chat(chat, provider, settings, ask, layer):
    """run_recipe (P13 of the audit of 2026-11-29): the agent asked to run a recipe runs nothing in the request; the
    recipe starts once the request ended, as a turn of its own, as the button of the History runs it. Recipe r1
    (Grandes communes: the filter ``big`` on communes) is kept by check_recipes."""
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint

    big = '"pop" > 1000'

    def answered(index=1):
        """What the request ``index`` sent back to the model: the result of the tool."""
        return json.dumps(provider.requests[index]["body"]["messages"][-1], ensure_ascii=False)

    settings()
    layer.setSubsetString("")
    provider.reset((200, {}, tool_turn("run_recipe", {"recipe_id": "r1"})), (200, {}, text_turn("ok")))
    ask("rejoue la recette Grandes communes")
    try:  # the tool result is JSON inside the message: read it, not its escaped text
        said = json.loads(provider.requests[1]["body"]["messages"][-1]["content"][0]["content"])
    except (IndexError, KeyError, TypeError, ValueError):
        said = {}
    check("recipes from the chat: run_recipe answers that it is scheduled", said.get("scheduled") is True
          and said.get("recipe") == "Grandes communes", answered()[-300:])
    ran = wait(lambda: layer.subsetString() == big and not chat.chat_busy(), 10)
    applied = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
    check("recipes from the chat: it runs once the request ended, without another request to the model", ran
          and len(provider.requests) == 2, (layer.subsetString(), len(provider.requests)))
    check("recipes from the chat: a turn of its own in the history", applied and applied[-1]["request"] == "Recipe: Grandes communes",
          applied[-1:] if applied else None)
    chat._on_undo()
    check("recipes from the chat: Undo takes the run back as one turn", layer.subsetString() == "", layer.subsetString())

    provider.reset((200, {}, tool_turn("run_recipe", {"recipe_id": "r99"})), (200, {}, text_turn("ok")))
    ask("rejoue la recette 99")
    wait(lambda: False, 0.5)
    check("recipes from the chat: an unknown recipe is refused, the recipes listed, nothing runs", "no recipe" in answered()
          and "Grandes communes" in answered() and layer.subsetString() == "", answered()[-300:])

    settings(posture="respond")
    provider.reset((200, {}, tool_turn("run_recipe", {"recipe_id": "r1"})), (200, {}, text_turn("ok")))
    ask("rejoue la recette Grandes communes")
    wait(lambda: False, 0.5)
    check("recipes from the chat: refused in Answer, nothing runs", "Answer mode" in answered() and layer.subsetString() == "",
          (answered()[-300:], layer.subsetString()))
    settings()

    # A layer renamed since the recipe was kept: the run stops and says which layer it needed.
    name = layer.name()
    layer.setName("communes renommées")
    try:
        check("recipes from the chat: a layer renamed since stops the run", chat.run_recipe("r1") is False
              and layer.subsetString() == "", layer.subsetString())
        check("recipes from the chat: the stop names the layer the step needed", "communes" in chat._transcript[-1]["text"]
              and "no longer in the project" in chat._transcript[-1]["text"], chat._transcript[-1:])
    finally:
        layer.setName(name)
    layer.setSubsetString("")
    chat.new_conversation()


def check_recipe_made_layers(chat, provider, ask, layer):
    """A step made a layer and a later step worked on it: run again, the later step works on the layer made now."""
    from qgis.core import QgsProject
    from filter_mate.adapters.agent.recipes_store import read_recipes, write_recipes

    project = QgsProject.instance()
    panel = chat.panel
    previous = chat._ask_user
    chat._ask_user = lambda title, text: True
    big = '"pop" > 1000'
    before = set(project.mapLayers())
    provider.reset((200, {}, tool_turn("run_algorithm", {"algorithm_id": "native:buffer",
                                                         "parameters": {"INPUT": "communes", "DISTANCE": 10},
                                                         "names": {"OUTPUT": "Tampon recette"}})),
                   (200, {}, tool_turn("apply_filter", {"layer_name": "Tampon recette", "expression": big}, "toolu_2")),
                   (200, {}, text_turn("ok")))
    ask("un tampon des communes, puis ses grandes communes")
    first = [made for layer_id, made in project.mapLayers().items() if layer_id not in before]
    check("made layers: the request made a layer and filtered it", len(first) == 1 and first[0].subsetString() == big,
          [(made.name(), made.subsetString()) for made in first])
    if len(first) != 1:
        chat._ask_user = previous
        return
    first = first[0]
    first_id = first.id()
    steps, _request = chat._steps_to_keep()
    check("made layers: the step keeps the layer it made, the filter none",
          [step.get("made") for step in steps] == [[{"id": first.id(), "name": "Tampon recette"}], None], steps)
    # The model may name the layer it made by its id as well as by its name.
    by_id = [steps[0], dict(steps[1], arguments=dict(steps[1]["arguments"], layer_name=first.id()))]
    write_recipes(read_recipes() + [{"id": "r11", "name": "Par nom", "request": "", "steps": steps},
                                    {"id": "r12", "name": "Par identifiant", "request": "", "steps": by_id}])
    chat._refresh_recipes()
    first.setSubsetString("")
    for recipe_id in ("r11", "r12"):
        known = set(project.mapLayers())
        ran = chat.run_recipe(recipe_id)
        made = [layer for layer_id, layer in project.mapLayers().items() if layer_id not in known]
        check(f"made layers: run again, the filter goes to the layer made now ({recipe_id})",
              ran and len(made) == 1 and made[0].subsetString() == big and first.subsetString() == "",
              (ran, [(layer.name(), layer.subsetString()) for layer in made], first.subsetString()))
        chat._on_undo()
        check(f"made layers: undo takes the layer of the run back ({recipe_id})", set(project.mapLayers()) == known,
              set(project.mapLayers()) - known)

    # The layer made, renamed in the request, then filtered by its new name: the layer of the first time has that
    # name too (it was renamed the first time), and the filter must go to the one made now.
    write_recipes(read_recipes() + [{"id": "r14", "name": "Renommée", "request": "", "steps": [
        steps[0], {"tool": "rename_layer", "arguments": {"layer": first_id, "name": "Zone recette"}, "label": "nom"},
        {"tool": "apply_filter", "arguments": {"layer_name": "Zone recette", "expression": big}, "label": "filtre"}]}])
    chat._refresh_recipes()
    first.setName("Zone recette")
    known = set(project.mapLayers())
    ran = chat.run_recipe("r14")
    made = [layer for layer_id, layer in project.mapLayers().items() if layer_id not in known]
    check("made layers: a layer made then renamed is filtered by its new name, not the one of the first time",
          ran and len(made) == 1 and made[0].name() == "Zone recette" and made[0].subsetString() == big
          and first.subsetString() == "", (ran, [(layer.name(), layer.subsetString()) for layer in made],
                                           first.subsetString()))
    chat._on_undo()
    first.setName("Tampon recette")

    # A step that made "communes" the first time and makes nothing now: a later step on "communes" by name would
    # quietly filter the layer already there.
    write_recipes(read_recipes() + [{"id": "r15", "name": "Nom non refait", "request": "", "steps": [
        {"tool": "set_layers_visibility", "arguments": {"layers": ["communes"], "visible": True}, "label": "visible",
         "made": [{"id": "communes_0123", "name": "communes"}]},
        {"tool": "apply_filter", "arguments": {"layer_name": "communes", "expression": big}, "label": "filtre"}]}])
    chat._refresh_recipes()
    ran = chat.run_recipe("r15")
    said = panel.thread.toPlainText()[-400:]
    check("made layers: a layer made the first time, named by a later step, stops the recipe when not made again",
          ran is False and layer.subsetString() == "" and "did not make" in said, (ran, layer.subsetString(), said))
    chat._on_undo()  # its first step

    write_recipes(read_recipes() + [{"id": "r13", "name": "Sans sa couche", "request": "", "steps": [
        {"tool": "set_layers_visibility", "arguments": {"layers": ["communes"], "visible": True}, "label": "visible",
         "made": [{"id": "Disparue_0123", "name": "Disparue"}]},
        {"tool": "clear_filters", "arguments": {"layers": ["Disparue_0123"]}, "label": "Disparue"}]}])
    chat._refresh_recipes()
    ran = chat.run_recipe("r13")
    said = panel.thread.toPlainText()[-400:]
    check("made layers: a step on a layer this run did not make stops the recipe, and says which",
          ran is False and "Disparue" in said and "did not make" in said, (ran, said))
    chat._on_undo()  # its first step
    chat._on_undo()  # the request that made the layer
    check("made layers: undoing the request takes its layer back", first_id not in project.mapLayers(),
          [layer.name() for layer in project.mapLayers().values()])
    write_recipes([recipe for recipe in read_recipes() if recipe["id"] not in ("r11", "r12", "r13", "r14", "r15")])
    chat._refresh_recipes()
    chat._ask_user = previous
    layer.setSubsetString("")


def check_live_recipes(chat, panel, layer):
    """A live recipe: its cross filter runs again by itself when the edits of its source are saved."""
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorLayer
    from filter_mate.adapters.agent.recipes_store import read_recipes, write_recipes
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint

    zones = QgsVectorLayer("Polygon?crs=EPSG:2154&field=nom:string", "zones", "memory")
    zone = QgsFeature(zones.fields())
    zone.setGeometry(QgsGeometry.fromRect(QgsRectangle(650000.0, 6859999.0, 650010.5, 6860001.0)))  # 10 communes
    zone.setAttributes(["centre"])
    zones.dataProvider().addFeatures([zone])
    QgsProject.instance().addMapLayer(zones)
    layer.setSubsetString("")
    cross = {"source_layer": "zones", "target_layers": ["communes"], "predicates": ["Intersect"], "selected_only": False}
    write_recipes([{"id": "r1", "name": "Communes des zones", "request": "", "steps": [
        {"tool": "cross_filter", "arguments": cross, "label": "cross"}]},
        {"id": "r2", "name": "Export", "request": "", "steps": [
            {"tool": "export_layers", "arguments": {"layers": ["communes"]}, "label": "export"}]}])
    chat._refresh_recipes()
    check("live: offered for a recipe with a cross filter, not for an export", recipe_tab(panel, "r1").recipe_live_button.isEnabled()
          and not recipe_tab(panel, "r2").recipe_live_button.isEnabled() and not recipe_tab(panel, "r1").recipe_live_button.isChecked())
    recipe_tab(panel, "r1").recipe_live_button.click()
    check("live: turned on from the History, kept in the project, its source followed",
          read_recipes()[0].get("live") is True and zones.id() in chat.followed_layer_ids(), chat.followed_layer_ids())
    check("live: nothing runs before a save", layer.subsetString() == "", layer.subsetString())

    zones.startEditing()
    zones.changeGeometry(next(zones.getFeatures()).id(),
                         QgsGeometry.fromRect(QgsRectangle(650000.0, 6859999.0, 650020.5, 6860001.0)))  # 20 communes
    zones.commitChanges()
    ran = wait(lambda: layer.subsetString() != "" and layer.featureCount() == 20, 15)
    check("live: the save of the source filters the target again, by itself", ran,
          (layer.subsetString()[:120], layer.featureCount()))
    applied = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
    check("live: one turn of the history, named", applied and applied[-1]["request"].startswith("Live recipe"),
          applied[-1:] if applied else None)

    zones.startEditing()
    zones.changeGeometry(next(zones.getFeatures()).id(),
                         QgsGeometry.fromRect(QgsRectangle(650000.0, 6859999.0, 650005.5, 6860001.0)))  # 5 communes
    zones.commitChanges()
    check("live: and again at the next save", wait(lambda: layer.featureCount() == 5, 15), layer.featureCount())

    recipe_tab(panel, "r1").recipe_live_button.click()
    check("live: turned off, the source is no longer followed", not chat.followed_layer_ids()
          and "live" not in read_recipes()[0], chat.followed_layer_ids())
    zones.startEditing()
    zones.changeGeometry(next(zones.getFeatures()).id(),
                         QgsGeometry.fromRect(QgsRectangle(650000.0, 6859999.0, 650030.5, 6860001.0)))
    zones.commitChanges()
    wait(lambda: False, 2)
    check("live: off, a save changes nothing", layer.featureCount() == 5, layer.featureCount())

    # A project made by someone else may say a recipe is live: it runs by itself only once the user ticked it here.
    write_recipes([{"id": "r1", "name": "Communes des zones", "request": "", "live": True, "steps": [
        {"tool": "cross_filter", "arguments": cross, "label": "cross"}]}])
    chat._refresh_recipes()
    check("live: a live flag from the project file alone follows nothing, and shows unticked",
          not chat.followed_layer_ids() and not recipe_tab(panel, "r1").recipe_live_button.isChecked(), chat.followed_layer_ids())
    recipe_tab(panel, "r1").recipe_live_button.click()
    check("live: ticked here, followed", zones.id() in chat.followed_layer_ids())
    chat._on_posture_changed("respond")
    chat._refresh_recipes()
    check("live: nothing runs alone in Answer", not chat.followed_layer_ids())
    chat._on_posture_changed("act")
    chat._refresh_recipes()
    QgsProject.instance().removeMapLayer(zones.id())
    check("live: a source removed from the project is no longer followed", not chat.followed_layer_ids(),
          chat.followed_layer_ids())
    layer.setSubsetString("")


def check_steps_beside_filters(chat, provider, ask, layer):
    """Undo back to a step undoes what the later steps did beside the filters; what the user changed since stays."""
    from qgis.core import QgsProject, QgsVectorLayer

    project = QgsProject.instance()
    said = []
    say = chat._say
    chat._say = lambda text, error=False, offer_settings=False: said.append(text) or say(text, error, offer_settings)

    def color():
        symbol = layer.renderer().symbol() if hasattr(layer.renderer(), "symbol") else None
        return symbol.color().name() if symbol is not None else layer.renderer().type()

    color_before = color()
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'}, "toolu_g")),
                   (200, {}, tool_turn("set_layer_style", {"layer": "communes", "mode": "single", "color": "#ff0000"},
                                       "toolu_h")),
                   (200, {}, text_turn("Filtré et coloré.")))
    ask("filtre et colore en rouge")
    turns = [turn for turn in chat._checkpoint.turns() if turn.get("applied")]
    steps = turns[-1].get("steps", []) if turns else []
    check("steps: a style step is a step too", len(steps) == 2 and color() == "#ff0000", (steps, color()))
    chat._on_undo_to_step(1)
    check("steps: back to before the style step brings the style back, the filter stays",
          color() == color_before and layer.subsetString() == '"pop" > 1000', (color(), layer.subsetString()))
    chat._on_undo()
    check("steps: undoing that step of the history styles again", color() == "#ff0000"
          and layer.subsetString() == '"pop" > 1000', (color(), layer.subsetString()))
    chat._on_undo()
    check("steps: the turn still undoes whole", color() == color_before and layer.subsetString() == "",
          (color(), layer.subsetString()))

    provider.reset((200, {}, tool_turn("rename_layer", {"layer": "communes", "name": "Communes de l'agent"}, "toolu_i")),
                   (200, {}, text_turn("Renommée.")))
    ask("renomme les communes")
    layer.setName("Communes à moi")
    said.clear()
    chat._on_undo()
    check("changed since: a name the user changed after the turn stays, and the undo says so",
          layer.name() == "Communes à moi" and said and "Communes à moi" in said[-1], (layer.name(), said))
    layer.setName("communes")

    provider.reset((200, {}, tool_turn("group_layers", {"layers": ["communes"], "group": "Groupe de l'agent"}, "toolu_j")),
                   (200, {}, text_turn("Groupée.")))
    ask("mets les communes dans un groupe")
    root = project.layerTreeRoot()
    grouped = root.findGroup("Groupe de l'agent") is not None
    extra = QgsVectorLayer("Point?crs=EPSG:4326", "ajoutée ensuite", "memory")
    project.addMapLayer(extra)
    chat._on_undo()
    check("changed since: a layer added after the turn does not keep its group from being undone",
          grouped and root.findGroup("Groupe de l'agent") is None and root.findLayer(layer.id()).parent() is root,
          (grouped, [child.name() for child in root.children()]))
    project.removeMapLayer(extra.id())

    previous = chat._ask_user
    chat._ask_user = lambda title, text: True
    # A theme undone, redone, undone again: QGIS writes the themes back in another order, which is no change.
    provider.reset((200, {}, tool_turn("map_theme", {"action": "save", "name": "Vue de l'agent"}, "toolu_k")),
                   (200, {}, text_turn("Thème gardé.")))
    ask("garde cette vue")
    themes = project.mapThemeCollection()
    saved = themes.hasMapTheme("Vue de l'agent")
    chat._on_undo()
    chat._on_redo()
    redone = themes.hasMapTheme("Vue de l'agent")
    chat._on_undo()
    check("changed since: a theme undone, redone and undone again is gone", saved and redone
          and not themes.hasMapTheme("Vue de l'agent"), (saved, redone, themes.mapThemes()))

    # A selection, then a filter that empties it: back to before the selection brings the first one back.
    ids = sorted(layer.allFeatureIds())[:2]
    layer.selectByIds(ids)
    provider.reset((200, {}, tool_turn("select_features", {"layer": "communes", "expression": '"pop" > 1000'}, "toolu_l")),
                   (200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 2000'}, "toolu_m")),
                   (200, {}, text_turn("Sélection puis filtre.")))
    ask("sélectionne puis filtre")
    chat._on_undo_to_step(0)
    check("steps: back to before a selection that a filter emptied brings the selection back",
          sorted(layer.selectedFeatureIds()) == ids and layer.subsetString() == "",
          (sorted(layer.selectedFeatureIds()), ids, layer.subsetString()))
    chat._on_undo()
    chat._on_undo()
    layer.removeSelection()
    layer.setSubsetString("")

    # A layer made by a step and filtered by the next: back to before it removes it, undoing that brings it back
    # filtered.
    known = set(project.mapLayers())
    provider.reset((200, {}, tool_turn("run_algorithm", {"algorithm_id": "native:buffer",
                                                         "parameters": {"INPUT": "communes", "DISTANCE": 10},
                                                         "names": {"OUTPUT": "Tampon étape"}}, "toolu_n")),
                   (200, {}, tool_turn("apply_filter", {"layer_name": "Tampon étape", "expression": '"pop" > 1000'},
                                       "toolu_o")),
                   (200, {}, text_turn("Tampon filtré.")))
    ask("tampon puis filtre")
    made = [layer_id for layer_id in project.mapLayers() if layer_id not in known]
    chat._on_undo_to_step(0)
    removed = made and made[0] not in project.mapLayers()
    chat._on_undo()
    back = project.mapLayer(made[0]) if made else None
    check("steps: undoing a back to before a made layer brings it back with its filter",
          len(made) == 1 and removed and back is not None and back.subsetString() == '"pop" > 1000',
          (made, removed, back.subsetString() if back is not None else None))
    chat._on_undo()
    check("steps: and the turn takes the layer back", not set(project.mapLayers()) - known,
          set(project.mapLayers()) - known)

    # A layer filtered by a step and removed by the next: back to before the filter brings it back unfiltered.
    copy = QgsVectorLayer(layer.source(), "copie des communes", layer.providerType())
    project.addMapLayer(copy)
    copy_id = copy.id()
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": copy_id, "expression": '"pop" > 1000'}, "toolu_p")),
                   (200, {}, tool_turn("remove_layers", {"layers": [copy_id]}, "toolu_q")),
                   (200, {}, text_turn("Filtrée puis retirée.")))
    ask("filtre la copie puis retire-la")
    gone = copy_id not in project.mapLayers()
    chat._on_undo_to_step(0)
    copy = project.mapLayer(copy_id)
    check("steps: back to before the filter of a layer removed since brings it back unfiltered",
          gone and copy is not None and copy.subsetString() == "",
          (gone, copy.subsetString() if copy is not None else None))
    if project.mapLayer(copy_id) is not None:
        project.removeMapLayer(copy_id)
    chat._ask_user = previous
    chat._say = say


def check_compare_from_history(chat, step_items):
    """Compare on the history page: hidden while the dock has no history of the project; with one, it asks for the map
    before the step or the request selected, by its rank in the history of the agent. The step items listed again."""
    panel = chat.panel
    check("compare: hidden while the dock has no history of the project", panel.compare_button.isHidden())
    asked = []
    chat._parent_widget._controller_integration = SimpleNamespace(history_controller=SimpleNamespace(
        can_compare=True, compare_agent_turn=lambda turn, step=None: asked.append((turn, step)) or 1))
    chat._show_history()
    items = [panel.history_list.item(index) for index in range(panel.history_list.count())]
    step_items = [item for item in items if item.data(Qt.ItemDataRole.UserRole + 1) is not None]
    rank = len([turn for turn in chat._checkpoint.turns() if turn.get("applied")]) - 1
    panel.history_list.clearSelection()
    check("compare: shown, off while nothing is selected", not panel.compare_button.isHidden()
          and not panel.compare_button.isEnabled())
    panel.history_list.setCurrentItem(step_items[1])
    check("compare: on a step, beside Undo back to here", panel.compare_button.isEnabled()
          and not panel.step_button.isHidden())
    panel.compare_button.click()
    panel.history_list.setCurrentItem(items[items.index(step_items[0]) - 1])  # the request of these steps
    check("compare: on a request applied", panel.compare_button.isEnabled() and panel.step_button.isHidden())
    panel.compare_button.click()
    check("compare: the step, then the request, asked by their rank", asked == [(rank, 1), (rank, None)], (asked, rank))
    panel.set_working(True)
    check("compare: off while the agent works", not panel.compare_button.isEnabled())
    panel.set_working(False)
    del chat._parent_widget._controller_integration
    return step_items


def check_card_compare(chat, provider, settings, ask, layer):
    """Compare on the cards of the thread, and the map pinned before each request: a card compares the map before its
    own step (by the path of the history page), before its whole request once a later one came; none while the agent
    works, on a step that changed nothing, on a request undone, without Compare in the dock, or on a card of a
    conversation shown again. The map is read before the first change of a request, and pinned once the request
    changed it."""
    from qgis.core import QgsProject, QgsSettings
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint
    from filter_mate.ui.widgets.agent_thread import ChangeCard

    panel, thread = chat.panel, chat.panel.thread
    asked, reads, pins = [], [], []
    history = SimpleNamespace(can_compare=True,
                              compare_agent_turn=lambda turn, step=None: asked.append((turn, step)) or 1)
    compare = SimpleNamespace(read_automatic_pin=lambda: reads.append(layer.subsetString()) or f"map {len(reads)}",
                              pin_automatic=lambda state: pins.append(state) or True)
    chat._parent_widget._controller_integration = SimpleNamespace(history_controller=history, compare_controller=compare)
    settings()
    layer.setSubsetString("")

    def cards():
        return [item.widget for item in thread._items if isinstance(item.widget, ChangeCard)]

    def shown():
        return [not card.compare_button.isHidden() for card in cards()]

    provider.reset((200, {}, tool_turn("list_layers", {})), (200, {}, text_turn("Voilà les couches.")))
    ask("quelles couches ?")
    check("pin before a request: a request that only reads reads nothing, pins nothing", reads == [] and pins == [],
          (reads, pins))
    # Three changes, the second of them none (the same filter again), two of them asked in one turn of the model.
    provider.reset((200, {}, tools_turn(("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'}),
                                        ("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'}))),
                   (200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 2000'},
                                       "toolu_cc")),
                   (200, {}, text_turn("Trois filtres.")))
    ask("trois filtres")
    rank = len(TurnCheckpoint.applied()) - 1
    check("pin before a request: the map read once, before the first change, pinned at the end",
          reads == [""] and pins == ["map 1"], (reads, pins))
    first = cards()
    check("compare on the cards: on each step that changed the map, not on the one that changed nothing",
          len(first) == 3 and shown() == [True, False, True], (len(first), shown()))
    check("compare on the cards: discreet, beside Undo, says it is this step",
          first[0].compare_button.isFlat() and first[0].compare_button.text() == "Compare"
          and "this step" in first[0].compare_button.toolTip(), first[0].compare_button.toolTip())
    first[2].compare_button.click()
    first[0].compare_button.click()
    check("compare on the cards: the map before each step, by its rank in the history", asked == [(rank, 1), (rank, 0)],
          (asked, rank))
    panel.set_working(True)
    working = shown()
    panel.set_working(False)
    check("compare on the cards: none while the agent works", working == [False, False, False] and shown()[0], working)

    seen = []
    on_tool_start = chat.on_tool_start
    chat.on_tool_start = lambda call: (seen.append(shown()), on_tool_start(call))[1]
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 3000'},
                                       "toolu_cd")),
                   (200, {}, text_turn("Encore un.")))
    ask("encore un filtre")
    del chat.on_tool_start
    check("compare on the cards: hidden during the next request", seen and not any(seen[0]), seen)
    check("pin before a request: the next request pins the map as it left it", reads == ["", '"pop" > 2000']
          and pins == ["map 1", "map 2"], (reads, pins))
    asked.clear()
    cards()[3].compare_button.click()
    first[2].compare_button.click()
    check("compare on the cards: a request of a single step compares that step; an earlier request, as a whole",
          shown() == [True, False, True, True] and asked == [(rank + 1, None), (rank, None)]
          and "whole request" in first[2].compare_button.toolTip() and "this step" in cards()[3].compare_button.toolTip(),
          (asked, shown(), first[2].compare_button.toolTip()))
    provider.reset((200, {}, tool_turn("list_layers", {})), (200, {}, text_turn("Rien changé.")))
    ask("rien à changer")
    check("pin before a request: a request that changes nothing keeps the pin before it", pins == ["map 1", "map 2"],
          pins)
    chat._on_undo()
    asked.clear()
    first[2].compare_button.click()
    check("compare on the cards: a request undone loses it, the one before compares its steps again",
          shown() == [True, False, True, False] and asked == [(rank, 1)] and "this step" in first[2].compare_button.toolTip(),
          (shown(), asked))
    history.can_compare = False
    chat._refresh_history()
    hidden = shown()
    history.can_compare = True
    del chat._parent_widget._controller_integration
    chat._refresh_history()
    check("compare on the cards: none when the dock cannot compare, nor without its history",
          hidden == [False] * 4 and shown() == [False] * 4, (hidden, shown()))
    chat._parent_widget._controller_integration = SimpleNamespace(history_controller=history, compare_controller=compare)
    chat._refresh_history()
    path = os.path.join(tempfile.mkdtemp(), "cards.qgz")
    QgsProject.instance().setFileName(path)  # the conversation is kept for the project, then shown again
    chat._restore_transcript()
    check("compare on the cards: none on a conversation shown again", len(cards()) == 4 and not any(shown())
          and not thread.compare_cards(), (len(cards()), shown()))
    QgsProject.instance().setFileName("")
    QgsSettings().remove("filter_mate/agent/transcripts")
    chat._on_undo()
    del chat._parent_widget._controller_integration
    settings()
    layer.setSubsetString("")


def check_steps(chat, provider, settings, ask, layer):
    """Lot 2 of the undo plan: the steps of a turn, and "undo back to here"."""
    panel = chat.panel
    settings()
    layer.setSubsetString("")
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 1000'}, "toolu_a")),
                   (200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 2000'}, "toolu_b")),
                   (200, {}, text_turn("Deux filtres.")))
    ask("deux filtres")
    turns = [turn for turn in chat._checkpoint.turns() if turn.get("applied")]
    steps = turns[-1].get("steps", []) if turns else []
    check("steps: a turn of two changes keeps both", len(steps) == 2 and all("communes" in label for label in steps), steps)
    chat._show_history()
    items = [panel.history_list.item(index) for index in range(panel.history_list.count())]
    step_items = [item for item in items if item.data(Qt.ItemDataRole.UserRole + 1) is not None]
    check("steps: listed under the last request", len(step_items) == 2, [item.text() for item in items])
    panel.history_list.setCurrentItem(step_items[1])
    check("steps: undo back to here is offered on a step, send again is not", panel.step_button.isEnabled()
          and not panel.resend_button.isEnabled())
    step_items = check_compare_from_history(chat, step_items)
    panel.history_list.setCurrentItem(step_items[1])
    panel.step_button.click()
    check("steps: back to before the second step", layer.subsetString() == '"pop" > 1000', layer.subsetString())
    chat._on_undo()
    check("steps: that is a step of the history too", layer.subsetString() == '"pop" > 2000', layer.subsetString())
    chat._on_undo()
    check("steps: and the turn still undoes whole", layer.subsetString() == "", layer.subsetString())
    chat._parent_widget._controller_integration = SimpleNamespace(history_controller=SimpleNamespace(
        can_compare=True, compare_agent_turn=lambda turn, step=None: 0))
    chat._show_history()
    undone = [panel.history_list.item(index) for index in range(panel.history_list.count())
              if panel.history_list.item(index).data(Qt.ItemDataRole.UserRole) == "deux filtres"]
    panel.history_list.setCurrentItem(undone[-1])
    check("compare: off on a request undone", undone and not chat._checkpoint.turns()[-1]["applied"]
          and not panel.compare_button.isHidden() and not panel.compare_button.isEnabled())
    del chat._parent_widget._controller_integration
    chat._refresh_history()
    check("compare: gone with the history of the project", panel.compare_button.isHidden())
    panel.show_thread()

    check_steps_beside_filters(chat, provider, ask, layer)
    check_card_compare(chat, provider, settings, ask, layer)

    # Lot 4: "undo what you just did" in the conversation.
    settings()
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 3000'}, "toolu_c")),
                   (200, {}, text_turn("Filtré.")))
    ask("filtre")
    check("undo tool: the filter is there", layer.subsetString() == '"pop" > 3000', layer.subsetString())
    provider.reset((200, {}, tool_turn("undo_agent_step", {}, "toolu_d")), (200, {}, text_turn("Annulé.")))
    ask("annule ce que tu viens de faire")
    check("undo tool: the last request is undone from the conversation", layer.subsetString() == "", layer.subsetString())
    answer = provider.requests[1]["body"]["messages"][-1]["content"][0]
    check("undo tool: the model is told what it undid", "filtre" in answer.get("content", "") and not answer.get("is_error"),
          answer)
    check("undo tool: the thread says it, no card to undo again", "Undone: filtre" in panel.thread.toPlainText(),
          panel.thread.toPlainText()[-200:])
    chat._on_redo()
    check("undo tool: the request undone can be redone", layer.subsetString() == '"pop" > 3000', layer.subsetString())
    provider.reset((200, {}, tool_turn("apply_filter", {"layer_name": "communes", "expression": '"pop" > 10'}, "toolu_e")),
                   (200, {}, tool_turn("undo_agent_step", {}, "toolu_f")), (200, {}, text_turn("Non.")))
    ask("filtre puis annule")
    refused = provider.requests[2]["body"]["messages"][-1]["content"][0]
    check("undo tool: refused after a change of the same request", refused.get("is_error") is True, refused)
    chat._on_undo()
    chat._on_undo()
    layer.setSubsetString("")


def check_effects(layer_id):
    """Lot 3 of the undo plan: what a turn does beside the filters is undone and redone with them."""
    from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint
    from filter_mate.core.agent.messages import ToolCallPart

    project = QgsProject.instance()
    layer = project.mapLayer(layer_id)
    group = project.layerTreeRoot().addGroup("effects")
    node = project.layerTreeRoot().findLayer(layer_id)
    group.insertChildNode(0, node.clone())
    node.parent().removeChildNode(node)
    count = layer.featureCount()

    turn = TurnCheckpoint()
    turn.label = "selection and visibility"
    turn.begin(ToolCallPart("e1", "select_features", {"layer": "communes", "expression": '"pop" > 5000'}))
    layer.selectByIds([1, 2, 3])
    turn.begin(ToolCallPart("e2", "set_layers_visibility", {"layers": ["communes"], "visible": False}))
    project.layerTreeRoot().findLayer(layer_id).setItemVisibilityChecked(False)
    turn.commit()
    check("effects: a turn of selection and visibility only is a step", TurnCheckpoint.can_undo())
    turn.undo()
    check("effects: the selection comes back", layer.selectedFeatureCount() == 0, layer.selectedFeatureIds())
    check("effects: the visibility comes back", project.layerTreeRoot().findLayer(layer_id).itemVisibilityChecked())
    turn.redo()
    check("effects: and both again on redo", layer.selectedFeatureCount() == 3
          and not project.layerTreeRoot().findLayer(layer_id).itemVisibilityChecked())
    project.layerTreeRoot().findLayer(layer_id).setItemVisibilityChecked(True)

    turn.label = "remove communes"
    turn.begin(ToolCallPart("e3", "remove_layers", {"layers": ["communes"]}))
    project.removeMapLayer(layer_id)
    names = turn.commit()
    check("effects: a removed layer is named in the turn", "communes" in names, names)
    restored, left = turn.undo()
    back = project.mapLayer(layer_id)
    check("effects: a removed layer comes back, same id, same features", back is not None and back.featureCount() == count
          and not left, (restored, left))
    check("effects: at its place in its group", group.findLayer(layer_id) is not None)
    turn.redo()
    check("effects: and goes again on redo", project.mapLayer(layer_id) is None)
    turn.undo()

    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", "scratch", "memory")
    turn.label = "add a layer"
    turn.begin(ToolCallPart("e4", "add_layer", {"source": "/data/a.gpkg"}))
    project.addMapLayer(memory)
    memory_id = memory.id()
    turn.commit()
    turn.undo()
    check("effects: an added layer goes on undo", project.mapLayer(memory_id) is None)
    redone = turn.redo()
    # It would come back empty: a layer held in memory is not brought back on redo, and that is said (#302).
    check("effects: a layer in memory is not brought back empty on redo, and says so",
          project.mapLayer(memory_id) is None and "scratch" in redone[1], redone)
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", "scratch", "memory")
    project.addMapLayer(memory)
    memory_id = memory.id()
    turn.label = "remove scratch"
    turn.begin(ToolCallPart("e5", "remove_layers", {"layers": ["scratch"]}))
    project.removeMapLayer(memory_id)
    turn.commit()
    restored, left = turn.undo()
    check("effects: a layer in memory cannot come back, and says so", project.mapLayer(memory_id) is None
          and "scratch" in left, (restored, left))

    # A layer the user loads while the model thinks, between two changes of the turn, is not one the turn added:
    # undoing the turn leaves it (audit of 2026-11-14: it went with the turn, its unsaved edits with it).
    turn.label = "add one, the user adds another"
    turn.begin(ToolCallPart("e6", "add_layer", {"source": "x"}))
    by_agent = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", "de l'agent", "memory")
    project.addMapLayer(by_agent)
    turn.end()
    by_user = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", "de l'utilisateur", "memory")
    project.addMapLayer(by_user)
    agent_id, user_id = by_agent.id(), by_user.id()
    turn.commit()
    turn.undo()
    check("effects: undo takes the layer the turn added, not the one the user loaded meanwhile",
          project.mapLayer(agent_id) is None and project.mapLayer(user_id) is not None)
    project.removeMapLayer(user_id)


def check_thread_markup():
    """The bold of the cards: whole layer names only, everything else escaped."""
    from filter_mate.ui.widgets.agent_thread import strong_markup
    check("bold: the layer names", strong_markup("Filter on communes by roads", ["communes", "roads"])
          == "Filter on <b>communes</b> by <b>roads</b>")
    check("bold: a short name is not bolded inside other words", strong_markup("Filter on a by an area", ["a"])
          == "Filter on <b>a</b> by an area", strong_markup("Filter on a by an area", ["a"]))
    check("bold: a name holding markup is escaped", strong_markup('Filter on <img src="x">', ['<img src="x">'])
          == "Filter on <b>&lt;img src=&quot;x&quot;&gt;</b>", strong_markup('Filter on <img src="x">', ['<img src="x">']))
    check("bold: no name, plain escaped text", strong_markup("a < b", []) == "a &lt; b")


def check_thread_theme():
    """A conversation drawn before the dock had its theme takes the right one afterwards (light dock, dark cards)."""
    from filter_mate.ui.styles.mockup_design import tokens
    from filter_mate.ui.widgets.agent_thread import AgentThread
    dark = [True]
    thread = AgentThread(lambda: tokens(dark[0]), lambda: dark[0], lambda: None)
    thread.add_user("mnt 1")
    thread.add_card("Filter on MNT", True, "", "")
    thread.add_card("Filter on MNT by MNT", False, "", "")
    thread.add_step("Reading the layers")
    thread.finish_steps()
    thread.add_error("Refused", "Try again", "Settings", lambda: None)
    thread.add_text("La couche est visible.")
    thread.add_note("Earlier conversation")
    dark[0] = False
    thread.refresh_look()
    light, night = tokens(False), tokens(True)
    sheets = " ".join(widget.styleSheet() for widget in thread.widget().findChildren(QWidget))
    bubble = thread.widget().findChild(QLabel, "label_agent_request")
    check("theme: the bubble takes the light colors", light["fm_active"] in bubble.styleSheet()
          and night["fm_active"] not in bubble.styleSheet(), bubble.styleSheet())
    cards = thread.widget().findChildren(QFrame, "frame_agent_card")
    check("theme: the cards take the light background", cards and all(light["fm_group"] in card.styleSheet()
                                                                       for card in cards), [c.styleSheet() for c in cards])
    check("theme: every text has a light color, none of the dark theme", light["fm_text"] in sheets and not any(
        night[key] in sheets for key in ("fm_text", "fm_group", "fm_active", "fm_list") if night[key] != light[key]))
    step = [label for label in thread.widget().findChildren(QLabel) if "Reading the layers" in label.text()]
    marks = [label for label in thread.widget().findChildren(QLabel) if label.text() == "\u2713"
             and light["fm_strip_point_cloud_text"] in label.styleSheet()]
    check("theme: a done step keeps its text and its mark takes the light green", step and marks
          and night["fm_strip_point_cloud_text"] not in marks[0].styleSheet(), [label.text() for label in step])


def check_dialect(layer):
    """The language of a filter, as describe_layer gives it to the model."""
    from filter_mate.adapters.public_api.introspection import sql_dialect
    check("dialect: a GeoPackage is read by SQLite", sql_dialect(layer) == "sqlite", sql_dialect(layer))
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=a:integer", "scratch", "memory")
    check("dialect: a memory layer by QGIS", sql_dialect(memory) == "qgis_expression", sql_dialect(memory))


def check_accent_color():
    """The accent color of the thread: automatic by default, QGIS's theme first, FilterMate's and a custom color on request."""
    from filter_mate.ui.styles import accent_color
    from filter_mate.ui.styles.mockup_design import tokens
    from qgis.PyQt.QtCore import QSettings
    from qgis.PyQt.QtGui import QColor, QGuiApplication, QPalette
    accent_color.refresh()
    check("accent: automatic when nothing is stored", accent_color.mode() == "auto", accent_color.mode())
    check("accent: the theme of QGIS is read", accent_color.qgis_theme() == "default", accent_color.qgis_theme())
    check("accent: the default theme leaves the palette to the system", accent_color.qgis_accent() is None)
    found = accent_color.auto_accent()
    check("accent: a color or nothing, never an error", found is None or accent_color.valid(found[0]) is not None, found)
    # a theme of QGIS other than the default one imposes its palette: its highlight is the color
    palette = QGuiApplication.palette()
    imposed = QPalette(palette)
    imposed.setColor(QPalette.ColorRole.Highlight, QColor("#c04000"))
    QGuiApplication.setPalette(imposed)
    real_theme = accent_color.qgis_theme
    accent_color.qgis_theme = lambda: "Night Mapping"
    try:
        accent_color.refresh()
        check("accent: QGIS's themed palette comes first", accent_color.auto_accent() == ("#c04000", "qgis"),
              accent_color.auto_accent())
        check("accent: followed in the tokens", accent_color.agent_tokens(False)["fm_accent"] != tokens(False)["fm_accent"])
        imposed.setColor(QPalette.ColorRole.Highlight, QColor("#0040c0"))
        QGuiApplication.setPalette(imposed)
        accent_color.refresh()  # what the panel does on a change of palette
        check("accent: a change of palette is followed after a refresh", accent_color.auto_accent() == ("#0040c0", "qgis"))
    finally:
        accent_color.qgis_theme = real_theme
        QGuiApplication.setPalette(palette)
    QSettings().setValue(accent_color.SETTINGS_KEY, "plugin")
    accent_color.refresh()
    check("accent: FilterMate's color on request", accent_color.agent_tokens(False) == tokens(False))
    accent_color.set_mode("custom", "#E3008C")
    accent_color.refresh()
    check("accent: a custom color is stored and used", accent_color.custom_color() == "#e3008c"
          and accent_color.agent_tokens(False)["fm_accent"] != tokens(False)["fm_accent"])
    QSettings().remove(accent_color.SETTINGS_KEY)
    QSettings().remove(accent_color.CUSTOM_KEY)
    accent_color.refresh()
    check("accent: back to automatic once the options are removed", accent_color.mode() == "auto")


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}, Python {sys.version.split()[0]}", flush=True)
    check_thread_markup()
    check_thread_theme()
    check_accent_color()
    work = tempfile.mkdtemp()
    provider = Provider()
    layer = make_layer(os.path.join(work, "communes.gpkg"))
    QgsProject.instance().addMapLayer(layer)
    check_dialect(layer)
    check_transport(provider, None)
    check_key_store()
    check_checkpoint(layer)
    layer_id = layer.id()  # check_chat closes the project and opens it again
    check_chat(provider, layer, work)
    check_effects(layer_id)


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    _link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
