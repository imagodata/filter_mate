# -*- coding: utf-8 -*-
"""The plugin of FilterMate Cloud in a real QGIS: its agent holds references, the service puts the texts back.

The zip of FilterMate Cloud (scripts/prepare_plugin_zip.sh --cloud) holds ``{{fm:<key>}}`` in place of the
instructions of the agent, the descriptions of its tools and the instructions of its skills (scripts/served_stubs.py).
This bench makes such a copy of the repository it runs on, exports the texts of this version as the service is given
them (scripts/export_agent_texts.py), loads the plugin from the copy and talks to a local service that composes each
request as FilterMate Cloud does (filtermate_cloud/agent_texts.py, the same rules, copied below): the model of the
service reads the texts, the copy holds none of them. The copy offers FilterMate Cloud alone: no other provider, no key
of the user, no MCP server of the plugin, none of the modules that stay in the repository (served_stubs.OUT_OF_CLOUD).

Run by python3 in a qgis/qgis image, on a copy of the repository (FM_REPO, default /src):

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_cloud_build.py

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = HOME
os.environ["QGIS_AUTH_DB_DIR_PATH"] = HOME

from qgis.core import Qgis, QgsApplication  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel, QToolBox  # noqa: E402

RESULTS = []
REPO = Path(os.environ.get("FM_REPO", "/src"))
TOKEN = re.compile(r"\{\{fm:([A-Za-z0-9_.-]{1,80})\}\}")
# Left out of the copy as prepare_plugin_zip.sh leaves them out of every zip; served_stubs.py removes the rest of what
# stays in the repository (OUT_OF_CLOUD) and checks the copy.
OUT_OF_COPY = {"tests", "scripts", "docs", "website", "standalone", "dist", "build", ".git", ".github"}
OUT_OF_ZIP = {"skills/export"}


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
        {"type": "content_block_start", "index": 0,
         "content_block": {"type": "tool_use", "id": call_id, "name": name, "input": {}}},
        {"type": "content_block_delta", "index": 0,
         "delta": {"type": "input_json_delta", "partial_json": json.dumps(arguments)}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 3}},
        {"type": "message_stop"})


class Refused(Exception):
    pass


def compose(payload, texts, openers):
    """What FilterMate Cloud does with a request of /v1/agent/messages (filtermate_cloud/agent_texts.py, the same
    rules): the texts in place of the references the plugin writes, a ``Refused`` for one it does not hold."""
    def put(text, ours, in_json=False):
        def swap(match):
            if not ours(match.group(1)):
                return match.group(0)
            if match.group(1) not in texts:
                raise Refused(match.group(1))
            found = texts[match.group(1)]
            return json.dumps(found, ensure_ascii=False)[1:-1] if in_json else found
        return TOKEN.sub(swap, text)

    body = dict(payload)
    blocks = payload["system"] if isinstance(payload["system"], list) else [{"type": "text", "text": payload["system"]}]
    opening = TOKEN.match(blocks[0]["text"])
    if opening is None or opening.group(1) not in openers:
        raise Refused("agent_instructions_required")
    body["system"] = [dict(block, text=put(block["text"], lambda key: key.startswith("system."))) for block in blocks]

    def described(text):
        return put(text, lambda key: key.startswith("t.")) if TOKEN.fullmatch(text) else text

    def schema(node, names=False):
        if isinstance(node, dict):
            if names:
                return {key: schema(value) for key, value in node.items()}
            return {key: described(value) if key == "description" and isinstance(value, str)
                    else value if key in ("default", "enum", "const", "examples")
                    else schema(value, key in ("properties", "patternProperties", "$defs", "definitions",
                                               "dependentSchemas"))
                    for key, value in node.items()}
        return [schema(value) for value in node] if isinstance(node, list) else node
    body["tools"] = [dict(tool, description=described(tool["description"]), input_schema=schema(tool["input_schema"]))
                     for tool in payload.get("tools", [])]
    latest = {}

    def answer(block, beside):
        if beside and block.get("type") == "text":
            return dict(block, text=put(block["text"], lambda key: key.startswith("note.")))
        if block.get("type") == "tool_use":
            asked = block.get("input", {}).get("name")
            latest[block["id"]] = asked if block.get("name") == "load_skill" and isinstance(asked, str) else None
            return block
        skill = latest.get(block.get("tool_use_id"))
        if block.get("type") != "tool_result" or skill is None:
            return block
        prefix = f"skill.{skill}."

        def ours(key):
            return key.startswith(prefix) and "." not in key[len(prefix):]
        content = block.get("content")
        if isinstance(content, str):
            return dict(block, content=put(content, ours, in_json=True))
        return dict(block, content=[dict(part, text=put(part["text"], ours, in_json=True)) if "text" in part else part
                                    for part in content])

    def holds_answers(message):
        return message["role"] == "user" and any(block.get("type") == "tool_result" for block in message["content"])
    body["messages"] = [dict(message, content=[answer(block, holds_answers(message)) for block in message["content"]])
                        if isinstance(message.get("content"), list) else message for message in payload["messages"]]
    return body


class Service:
    """FilterMate Cloud on this computer: composes each request of the agent, answers the next scripted turn."""

    def __init__(self, texts, openers):
        self.script, self.requests, self.refused, self.seen = [], [], [], []
        self.usage_read = []  # the session each reading of the usage came with
        service = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def _send(self, status, payload, kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                service.seen.append("POST " + self.path)
                if self.path != "/v1/agent/messages":
                    self._send(404, b'{"error": {"code": "not_found"}}')
                    return
                payload = json.loads(raw)
                try:
                    composed = compose(payload, texts, openers)
                except Refused as exc:
                    service.refused.append(str(exc))
                    self._send(422, json.dumps({"error": {"code": "agent_text_unknown"}}).encode())
                    return
                service.requests.append({"raw": raw.decode("utf-8"), "payload": payload, "composed": composed,
                                         "authorization": self.headers.get("Authorization", ""),
                                         "asked": (self.headers.get("X-Agent-Request"), self.headers.get("X-Agent-Request-Kind")),
                                         "headers": str(self.headers)})
                self._send(200, service.script.pop(0) if service.script else text_turn("…"), "text/event-stream")

            def do_GET(self):
                service.seen.append("GET " + self.path)
                if self.path == "/v1/usage" and service.requests:  # its last call still counted the first time it is read
                    service.usage_read.append(self.headers.get("Authorization", ""))
                    counted = len(service.usage_read) > 1
                    self._send(200, json.dumps({
                        "limit_micro_usd": 15_000_000, "remaining_micro_usd": 4_120_000, "calls": [], "requests": [{
                            "id": service.requests[-1]["asked"][0], "state": "settled" if counted else "pending",
                            "charged_amount": 13_000 if counted else 5000, "reserved_amount": 0 if counted else 25_000,
                            "usage_confirmed": counted}]}).encode())
                    return
                self._send(200, b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def _out_of_copy(root):
    def ignore(folder, names):
        relative = Path(folder).relative_to(root).as_posix()
        left = {name for name in names if name == "__pycache__"}
        if relative == ".":
            left |= OUT_OF_COPY & set(names)
        left |= {name for name in names if f"{relative}/{name}".lstrip("./") in OUT_OF_ZIP}
        return left
    return ignore


def make_copy(work):
    """The copy of FilterMate Cloud: the plugin with its texts named (served_stubs.py, which checks it), and the
    texts the service is given for it."""
    copy = work / "filter_mate"
    shutil.copytree(REPO, copy, ignore=_out_of_copy(REPO), symlinks=True)
    bundle = work / "agent_texts.json"
    exported = subprocess.run([sys.executable, "-B", str(REPO / "scripts" / "export_agent_texts.py"), "--out", str(bundle)],
                              capture_output=True, text=True, check=False)
    check("the texts of this version are exported for the service", exported.returncode == 0, exported.stderr[-2000:])
    named = subprocess.run([sys.executable, "-B", str(REPO / "scripts" / "served_stubs.py"), str(copy),
                            "--served", str(bundle)], capture_output=True, text=True, check=False)
    print(named.stdout, flush=True)
    check("the copy is named, sends what the repository sends and holds no text in words", named.returncode == 0,
          named.stderr[-3000:])
    for folder in copy.rglob("__pycache__"):
        shutil.rmtree(folder, ignore_errors=True)
    return copy, json.loads(bundle.read_text(encoding="utf-8"))


def check_copy(copy, bundle):
    from filter_mate.core.agent import served, skills, system_prompt
    from filter_mate.core.agent.tool_catalog import chat_tools
    check("the copy says it holds references", served.STUBBED and served.sizes(), served.SIZES_PATH)
    check("the instructions of the chat are a reference", TOKEN.fullmatch(system_prompt.SYSTEM_PROMPT),
          system_prompt.SYSTEM_PROMPT[:80])
    builtin = [skill for skill in skills.SKILLS.values() if skill.trust == "builtin"]
    check("each skill of FilterMate is a reference", builtin and all(TOKEN.fullmatch(skill.body.strip())
                                                                    for skill in builtin),
          [skill.name for skill in builtin if not TOKEN.fullmatch(skill.body.strip())][:5])
    tools = [tool for tool in chat_tools() if tool.name != "load_skill"]  # it lists the skills when it is sent
    check("each tool of the chat is described by a reference", all(TOKEN.fullmatch(tool.description) for tool in tools),
          [tool.name for tool in tools if not TOKEN.fullmatch(tool.description)][:5])
    check("the weight of a request counts the texts the service puts back",
          served.length(system_prompt.SYSTEM_PROMPT) == len(bundle["texts"][TOKEN.fullmatch(
              system_prompt.SYSTEM_PROMPT).group(1)]))
    stubs = _served_stubs()
    left = [str(path.relative_to(copy)) for path in stubs.out_of_cloud(copy)]
    check("what stays in the repository is out of the copy (the APIs, the MCP servers, the other providers)",
          not left and (copy / "core" / "agent" / "providers" / "anthropic_messages.py").exists()
          and not (copy / "filtermate_api" / "server").exists() and not (copy / "core" / "agent" / "mcp_server.py").exists(),
          left)
    longest = sorted(bundle["texts"].values(), key=len)[-40:]
    words = [path for path in copy.rglob("*.py") if any(text in path.read_text(encoding="utf-8") for text in longest)]
    check("no Python file of the copy holds one of the longest texts", not words, words[:5])


def _served_stubs():
    """scripts/served_stubs.py of the repository, for its OUT_OF_CLOUD."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("served_stubs", REPO / "scripts" / "served_stubs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_cloud_only():
    """The copy offers FilterMate Cloud alone: the settings, the options of the agent and the providers it can make."""
    from qgis.core import QgsSettings
    from qgis.PyQt.QtWidgets import QWidget
    from filter_mate.adapters.agent import settings as settings_module
    from filter_mate.adapters.agent.settings import (AgentSettings, load_settings, read_providers, save_settings,
                                                     target_of, write_providers)
    from filter_mate.core.agent import served
    from filter_mate.core.agent.agent_options import ProviderEntry, plan_on
    from filter_mate.core.agent.providers import ALL_PRESETS, CLOUD_ONLY_REFUSAL, PRESETS, create_provider
    from filter_mate.core.agent.providers.base import ProviderConfig
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog

    check("the copy works with FilterMate Cloud alone", served.CLOUD_ONLY and list(PRESETS) == ["filtermate_cloud"],
          list(PRESETS))
    refused = {}
    for preset, (kind, address) in ALL_PRESETS.items():
        if preset == "filtermate_cloud":
            continue
        try:
            create_provider(ProviderConfig(kind, "a-model", base_url=address, api_key="key"))
            refused[preset] = "made"
        except ValueError as exc:
            refused[preset] = str(exc)
    check("no other provider can be made in the copy", refused and all(
        said == CLOUD_ONLY_REFUSAL for said in refused.values()), refused)

    # A profile a fuller copy saved: Anthropic with its key, the MCP server on, two providers remembered.
    prefix = "filter_mate/agent/"
    stored = QgsSettings()
    anthropic = target_of("anthropic", "")
    for name, value in (("preset", "anthropic"), ("model", "gpt-like-model"), ("base_url", ""), ("consent", True),
                        ("consent_target", anthropic), ("authcfg", "key1"), ("key_target", anthropic),
                        ("mcp_enabled", True), ("mcp_port", 17900), ("mcp_token", "token1")):
        stored.setValue(prefix + name, value)
    stored.setValue(prefix + "providers", json.dumps([
        {"preset": "anthropic", "model": "claude-sonnet-5-5", "base_url": "", "authcfg": "key1",
         "consent_target": anthropic, "key_target": anthropic},
        {"preset": "filtermate_cloud", "model": "claude-haiku-5-5", "base_url": "", "authcfg": "",
         "consent_target": target_of("filtermate_cloud", ""), "key_target": ""}]))
    values = load_settings()
    check("a profile of another provider reads as FilterMate Cloud, with no model of the other",
          (values.preset, values.model, values.base_url, values.mcp_enabled) == ("filtermate_cloud", "", "", False),
          values)
    check("the providers remembered list FilterMate Cloud alone", [entry.preset for entry in read_providers()]
          == ["filtermate_cloud"], read_providers())
    write_providers((ProviderEntry("filtermate_cloud", "claude-sonnet-5-5", ""),))
    rows = json.loads(str(stored.value(prefix + "providers")))
    check("saving the list keeps the providers of a fuller copy, and their keys",
          [(row["preset"], row["authcfg"]) for row in rows] == [("filtermate_cloud", ""), ("anthropic", "key1")], rows)
    save_settings(AgentSettings(preset="filtermate_cloud", model="claude-haiku-5-5", mcp_enabled=False, mcp_port=17823,
                                mcp_token=""))
    check("saving the settings leaves the MCP server of a fuller copy as it was",
          (stored.value(prefix + "mcp_enabled", type=bool), str(stored.value(prefix + "mcp_port")),
           stored.value(prefix + "mcp_token")) == (True, "17900", "token1"),
          (stored.value(prefix + "mcp_enabled"), stored.value(prefix + "mcp_port"), stored.value(prefix + "mcp_token")))
    check("the default provider is FilterMate Cloud", settings_module.DEFAULT_PRESET == "filtermate_cloud"
          and AgentSettings().preset == "filtermate_cloud")
    try:
        plan_on((), (), (), True, "", (), ProviderEntry("filtermate_cloud", "claude-haiku-5-5", ""))
        started = "planned"
    except ValueError as exc:
        started = str(exc)
    check("the agent cannot start an MCP server in the copy", "no MCP server" in started, started)

    dialog = AgentSettingsDialog(load_settings(), target_of)
    offered = [dialog.preset.itemData(index) for index in range(dialog.preset.count())]
    mcp_widgets = [widget.objectName() for widget in dialog.findChildren(QWidget) if "mcp" in widget.objectName().lower()]
    words = " ".join(widget.text() for widget in dialog.findChildren(QWidget)
                     if hasattr(widget, "text") and isinstance(widget.text(), str))
    check("the settings offer FilterMate Cloud alone", offered == ["filtermate_cloud"], offered)
    check("the settings hold no MCP server of the plugin", dialog.mcp_enabled is None and not mcp_widgets
          and "MCP server" not in words and dialog.chosen_mcp(load_settings()) == (False, 17900, "token1"),
          (mcp_widgets, dialog.chosen_mcp(load_settings())))
    check("the settings ask for no key and test no provider",
          not dialog.key.isVisibleTo(dialog) and not dialog.key_link.isVisibleTo(dialog)
          and not dialog.provider_test_button.isVisibleTo(dialog) and not dialog.key_label.isVisibleTo(dialog))
    dialog.deleteLater()
    QCoreApplication.processEvents()
    for name in ("preset", "model", "base_url", "consent", "consent_target", "authcfg", "key_target", "mcp_enabled",
                 "mcp_port", "mcp_token", "providers"):
        stored.remove(prefix + name)


def check_imports(copy):
    """Every module of the copy is imported in QGIS: none needs one that stays in the repository."""
    import importlib
    removed = [Path(pattern).with_suffix("").as_posix().replace("/", ".") for pattern in _served_stubs().OUT_OF_CLOUD]
    names = sorted("filter_mate." + ".".join(path.relative_to(copy).with_suffix("").parts).replace(".__init__", "")
                   for path in copy.rglob("*.py"))
    missing, other = {}, 0
    for name in names:
        try:
            importlib.import_module(name.replace(".__init__", ""))
        except ModuleNotFoundError as exc:
            if (exc.name or "").startswith("filter_mate") or any(part in str(exc) for part in removed):
                missing[name] = str(exc)
            else:
                other += 1  # a library a feature needs, absent from the image (as in the repository)
        except Exception as exc:  # noqa: BLE001 - said when it names what was removed
            if any(part in str(exc) for part in removed):
                missing[name] = str(exc)
            else:
                other += 1
    print(f"  {len(names)} modules, {other} not imported for a library of the image", flush=True)
    check("no module of the copy needs one that stays in the repository", not missing, list(missing.items())[:5])


def check_chat(service, bundle):
    from unittest.mock import patch
    from filter_mate.adapters.agent import cloud_account, cloud_usage_reader
    from filter_mate.adapters.agent.settings import AgentSettings, save_settings, set_cloud_ref, target_of
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.core.agent.providers import PRESETS
    from filter_mate.core.agent.providers.base import ProviderConfig
    from filter_mate.ui.controllers import agent_chat_controller as controller_module
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController

    class Plugin:
        def get_public_api(self):
            return api

    api = FilterMatePublicAPI(None)
    host = QToolBox()
    host.addItem(QLabel("filtering"), "FILTERING")
    target = target_of("filtermate_cloud", service.url)
    save_settings(AgentSettings(preset="filtermate_cloud", model="claude-sonnet-5-5", base_url=service.url,
                                consent=True, consent_target=target))
    set_cloud_ref(target, "cloudref1")  # what signing in leaves: the reference of the session in the key store

    def config(values, key):  # a session of the account, signed in (check_cloud_account signs in for real)
        return ProviderConfig(PRESETS[values.preset][0], values.model, base_url=service.url, api_key="access-token",
                              max_tokens=4096)
    session = json.dumps({
        "origin": service.url, "issuer": service.url + "/auth/realms/r", "client_id": "filtermate-qgis",
        "token_endpoint": service.url + "/auth/realms/r/protocol/openid-connect/token", "access_token": "access-token",
        "refresh_token": "refresh-token", "expires_at": time.time() + 280})
    with patch.object(controller_module, "read_key", lambda authcfg: "session"), \
            patch.object(cloud_usage_reader, "read_key", lambda authcfg: session), \
            patch.object(controller_module, "provider_config", config), \
            patch.object(cloud_account, "refreshed_secret", lambda values, key: key), \
            patch.object(cloud_account, "access_token_source", lambda values: (lambda: "access-token")):
        chat = AgentChatController(lambda page: host.insertItem(0, page, "AGENT"), Plugin(), host,
                                   ask_user=lambda title, text: False)
        chat.open_settings = lambda: False
        chat._settings_dialog = lambda: False
        host.show()
        panel = chat.panel
        host.setCurrentWidget(panel)
        chat._refresh_ready()
        chat.new_conversation()
        service.script = [tool_turn("load_skill", {"name": "cartography"}), text_turn("Fait : communes colorées.")]
        panel.input.setText("Colore les communes par population")
        panel.input.returnPressed.emit()
        done = wait(lambda: "Fait : communes colorées." in panel.thread.toPlainText(), 20)
        from filter_mate.adapters.agent.settings import load_settings
        check("a request through FilterMate Cloud gets its answer", done,
              (panel.thread.toPlainText()[-400:], panel.input.isEnabled(), panel.input.text(), load_settings().ready,
               service.seen))
        check("the service held every text the copy named", not service.refused, service.refused)
        requests = service.requests
        check("two requests: the turn, then the skill it loaded", len(requests) == 2, len(requests))
        if not requests:
            host.close()
            return
        first = requests[0]
        check("the session of the account is sent", first["authorization"] == "Bearer access-token",
              first["authorization"])
        asked = {request["asked"] for request in requests}
        check("the calls of the request share an identifier and a kind", len(asked) == 1 and re.fullmatch(
            r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", str(first["asked"][0])) and first["asked"][1] == "question", asked)
        check("no header holds the words of the request", not any(
            "communes" in request["headers"].lower() for request in requests), first["headers"])
        counted = wait(lambda: "1.3 units" in panel.status.text(), 8)
        check("the line under the answer says what the whole request cost, once it is counted", counted
              and "tokens" not in panel.status.text() and "tokens" in panel.status.accessibleDescription(),
              (panel.status.text(), panel.status.accessibleDescription(), service.seen))
        check("the usage was read twice, with the session of the account", service.usage_read == [
            "Bearer access-token"] * 2, service.usage_read)
        check("the units left are beside it", panel.units_gauge.isVisibleTo(panel)
              and panel.units_gauge.accessibleName().startswith("412 "), panel.units_gauge.accessibleName())
        opener = TOKEN.match(first["payload"]["system"][0]["text"])
        check("the instructions open with those of the chat, named",
              opener is not None and opener.group(1).startswith("system.chat.") and opener.group(1) in bundle["openers"],
              first["payload"]["system"][0]["text"][:120])
        check("the service puts the instructions of the chat back",
              first["composed"]["system"][0]["text"].startswith(bundle["texts"][opener.group(1)]) if opener else False)
        # load_skill lists the skills, their names and the lines of their headers, when it is sent: not a text.
        sent = [tool for tool in first["payload"]["tools"] if tool["name"] != "load_skill"]
        check("each tool leaves described by a reference", sent and all(TOKEN.fullmatch(tool["description"])
                                                                        for tool in sent),
              [tool["name"] for tool in sent if not TOKEN.fullmatch(tool["description"])][:5])
        check("the service puts each description back", all(
            tool["description"] in bundle["texts"].values() for tool in first["composed"]["tools"]
            if tool["name"] != "load_skill"))
        long_texts = [text for text in bundle["texts"].values() if len(text) >= 120]
        check("no long text of the agent leaves in words", not any(
            json.dumps(text, ensure_ascii=False)[1:-1] in request["raw"] for request in requests for text in long_texts))
        if len(requests) > 1:
            skill_key = next((key for key in bundle["texts"] if key.startswith("skill.cartography.")
                              and f"{{{{fm:{key}}}}}" in requests[1]["raw"]), None)
            check("the answer of load_skill names the skill", skill_key is not None)
            answers = [block for message in requests[1]["composed"]["messages"] if isinstance(message["content"], list)
                       for block in message["content"] if block.get("type") == "tool_result"]
            check("the service puts the instructions of the skill back", skill_key is not None and any(
                json.dumps(bundle["texts"][skill_key], ensure_ascii=False)[1:-1] in str(block.get("content"))
                for block in answers), str(answers)[:300])
        check_note(chat, service, bundle)
        check("the chat has no MCP server of the plugin", not chat._mcp.listening and not chat._mcp.error
              and type(chat._mcp).__name__ == "_NoMcpServer", type(chat._mcp).__name__)
        # Another provider, saved by a fuller copy: FilterMate Cloud here, not set up, and nothing is sent.
        from qgis.core import QgsSettings
        for name, value in (("preset", "anthropic"), ("model", "claude-sonnet-5-5"), ("base_url", service.url),
                            ("consent_target", target_of("anthropic", service.url)), ("authcfg", "key1"),
                            ("key_target", target_of("anthropic", service.url))):
            QgsSettings().setValue("filter_mate/agent/" + name, value)
        chat._refresh_ready()
        chat.new_conversation()
        before = len(service.requests)
        panel.input.setText("Bonjour")
        panel.input.returnPressed.emit()
        wait(lambda: False, 1)
        check("another provider saved by a fuller copy is not used", not load_settings().ready
              and load_settings().preset == "filtermate_cloud" and len(service.requests) == before,
              (load_settings(), service.seen[-3:]))
        check("the units of the account are gone with it", not panel.units_gauge.isVisibleTo(panel))
        check("the welcome offers no other way to connect", not panel.configure_button.isVisibleTo(panel))
    host.close()


def check_note(chat, service, bundle):
    """What the plugin says beside the answer of a tool (core/agent/notes.py): named, then put back by the service."""
    from qgis.core import QgsProject, QgsVectorLayer
    QgsProject.instance().addMapLayer(QgsVectorLayer("Polygon?crs=EPSG:4326&field=pop:int", "Zones", "memory"))
    before = len(service.requests)
    chat.new_conversation()
    service.script = [tool_turn("processing_history", {"layer": "Zones"}, "toolu_2"), text_turn("Aucun traitement noté.")]
    chat.panel.input.setText("Quel traitement a produit la couche Zones ?")
    chat.panel.input.returnPressed.emit()
    done = wait(lambda: "Aucun traitement noté." in chat.panel.thread.toPlainText(), 20)
    sent = service.requests[before:]
    check("a request that reads a trace gets its answer", done and sent and not service.refused,
          (service.refused, chat.panel.thread.toPlainText()[-300:]))
    if not sent:
        return

    def beside(body):
        return [block["text"] for message in body["messages"] if isinstance(message["content"], list)
                and any(block.get("type") == "tool_result" for block in message["content"])
                for block in message["content"] if block.get("type") == "text"]
    named, told = beside(sent[-1]["payload"]), beside(sent[-1]["composed"])
    notes = [key for text in named for key in TOKEN.findall(text)]
    check("the notes beside the answer of a tool leave as references", len(notes) == 3
          and all(key.startswith("note.") for key in notes), named)
    check("the service puts the notes back", told and not TOKEN.search(told[0]) and all(
        bundle["texts"][key] in told[0] for key in notes) and "There is no recorded Processing run" in told[0], told)


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}, Python {sys.version.split()[0]}", flush=True)
    work = Path(tempfile.mkdtemp())
    copy, bundle = make_copy(work)
    if not all(RESULTS):
        return
    sys.path.insert(0, str(work))
    sys.dont_write_bytecode = True
    check_copy(copy, bundle)
    service = Service(bundle["texts"], set(bundle["openers"]))
    check_chat(service, bundle)
    check_cloud_only()
    check_imports(copy)


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    app.exitQgis()
    sys.exit(1 if failed or not RESULTS else 0)
