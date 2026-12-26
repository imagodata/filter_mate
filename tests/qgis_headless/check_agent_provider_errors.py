# -*- coding: utf-8 -*-
"""The failures of FilterMate Cloud in a real QGIS: the delay of a slow model, what each failure says, the button it
offers.

A fake service (the one of check_agent_chat.py) answers each case: a model slow to say its first word (beyond the
60 s QGIS gives a request by default), a model it does not know, a session refused, a server that refuses the
connection, an unknown host, a 5xx, an answer cut, a silence. The chat is the real one: the checks read the card of the
thread and click its button. Run inside a qgis/qgis image, on a writable copy of the repository (as check_agent_chat.py):

    docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/tmp/copy qgis/qgis:ltr bash -c \\
        'mkdir /tmp/copy; cp -r /src/. /tmp/copy; python3 /tmp/copy/tests/qgis_headless/check_agent_provider_errors.py'

``FM_SLOW_SECONDS`` (default 65) is the delay of the slow model; ``FM_SHOTS=<folder>`` writes a picture of each card
(380 px wide, light theme). Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import check_agent_chat as base  # noqa: E402  (sets the QGIS profile before QGIS starts)
import cloud_fixture  # noqa: E402
from check_agent_chat import Provider, check, text_turn, wait  # noqa: E402

from qgis.core import QgsApplication, QgsNetworkAccessManager, QgsSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QFrame, QLabel, QPushButton, QToolBox  # noqa: E402

SLOW_SECONDS = float(os.environ.get("FM_SLOW_SECONDS", "65"))
SHOTS = os.environ.get("FM_SHOTS", "")


class SlowProvider:
    """Says nothing for ``delay`` seconds, then answers with one text turn."""

    def __init__(self, delay):
        outer = self
        self.delay = delay
        self.answered = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                time.sleep(outer.delay)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    self.wfile.write(text_turn("Enfin."))
                    outer.answered.set()
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def last_error(panel):
    """``(title, detail, [buttons])`` of the last error card of the thread; None without one."""
    cards = panel.thread.findChildren(QFrame, "frame_agent_error")
    if not cards:
        return None
    card = cards[-1]
    # Long words get a zero-width space (the thread breaks them): the text as read is without.
    labels = [label.text().replace("\u200b", "") for label in card.findChildren(QLabel)
              if label.objectName() != "label_agent_error_mark"]
    buttons = [getattr(button, "_full", button.text()) for button in card.findChildren(QPushButton)]
    return (labels[0] if labels else "", labels[1] if len(labels) > 1 else "", buttons), card


def links(panel):
    return [getattr(button, "_full", button.text())
            for button in panel.thread.findChildren(QPushButton, "pushButton_agent_link")]


def shoot(name, panel):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        wait(lambda: False, 0.3)  # the layout settles before the picture
        panel.grab().save(os.path.join(SHOTS, f"{name}.png"))


def main():
    from filter_mate.adapters.agent.settings import AgentSettings, target_of
    from filter_mate.adapters.agent.settings import save_settings
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.adapters.agent import qt_transport
    from filter_mate.ui.controllers import agent_chat_controller as controller_module
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController

    provider = Provider()
    api = FilterMatePublicAPI(None)

    class Plugin:
        def get_public_api(self):
            return api

    host = QToolBox()
    host.addItem(QLabel("filtering"), "FILTERING")
    chat = AgentChatController(lambda page: host.insertItem(0, page, "AGENT"), Plugin(), host,
                               ask_user=lambda title, text: False)
    host.resize(380, 740)
    if SHOTS:  # the light theme, whatever the palette of the display
        from filter_mate.ui.widgets import agent_panel
        agent_panel.plugin_is_dark = lambda widget: False
    host.show()
    panel = chat.panel
    if SHOTS:
        panel._refresh_look()
        panel.thread.refresh_look()
    host.setCurrentWidget(panel)
    wait(lambda: panel.isVisible(), 2)
    opened = []
    chat.open_settings = lambda tab="", source_draft=None: opened.append(tab) or False

    def settings(url=None):
        url = url or provider.url
        cloud_fixture.open_session(url)
        save_settings(AgentSettings(model="test-model", base_url=url, consent=True, consent_target=target_of(url),
                                    tool_families=False))
        chat.panel.set_mode("act")
        chat._on_posture_changed("act")
        chat._refresh_ready()
        chat.new_conversation()

    def ask(text="la question", seconds=15.0):
        panel.input.setText(text)
        panel.input.returnPressed.emit()
        return wait(lambda: not panel._working, seconds)

    def error_after(name, *script, **where):
        settings(**where)
        provider.reset(*script)
        ask()
        found = last_error(panel)
        shoot(name, panel)
        return found

    def timeout_options():
        """Every option of QGIS about a timeout, as the profile holds it (the key differs with the version)."""
        found = QgsSettings()
        return {key: found.value(key) for key in found.allKeys() if "imeout" in key}

    options_before = timeout_options()
    # --- what each failure says, and the button -----------------------------------------------------------------
    found = error_after("error_session", (401, {}, b'{"error":{"code":"invalid_token"}}'))
    title, detail, buttons = found[0]
    check("a session refused: says it", title.startswith("Check your FilterMate session"), title)
    check("a session refused: the settings, not a new try", buttons == ["Open the settings"], buttons)
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    found[1].findChildren(QPushButton)[0].click()
    panel.settings_tab_requested.disconnect(tabs.append)
    check("and its button opens the account", tabs == ["cloud"] and opened == ["cloud"], (tabs, opened))
    check("the request is back in the line", panel.input.text() == "la question", panel.input.text())
    panel.input.clear()

    found = error_after("error_refused", url="http://127.0.0.1:9")
    title, detail, buttons = found[0]
    check("connection refused: names the address", title == "The connection to 127.0.0.1:9 was refused.", title)
    check("connection refused: the settings, where the address is", "address" in detail
          and buttons == ["Open the settings"] and not links(panel), (detail, buttons, links(panel)))
    panel.input.clear()

    found = error_after("error_server", *[(529, {"Retry-After": "0"}, b'{"error":{"message":"overloaded"}}')] * 4)
    title, detail, buttons = found[0]
    check("5xx: not the user's fault", title == "FilterMate Cloud has a problem on its side (error 529)."
          and "Nothing is wrong on your side" in detail, (title, detail))
    check("5xx: Send it again only", buttons == ["Send it again"] and not links(panel), buttons)
    panel.input.clear()

    found = error_after("error_model_unknown", (404, {}, b'{"type":"error","error":{"type":"not_found_error",'
                                                b'"message":"model: test-model"}}'))
    title, detail, buttons = found[0]
    check("a model the service does not know: says it",
          title == "FilterMate Cloud does not know the model test-model.", title)
    check("and sends to the settings", buttons == ["Open the settings"], buttons)
    panel.input.clear()

    found = error_after("error_cut", (200, {}, text_turn("par")[:260]))
    title, detail, buttons = found[0]
    check("an answer cut: says it", title == "The answer was cut before its end.", title)
    check("an answer cut: Send it again", buttons == ["Send it again"], buttons)
    panel.input.clear()

    check("a bare 404: not the model, the service and the plugin do not match", error_after(
        "error_not_found", (404, {}, b'{"error":"page not found"}'))[0][0]
        == "FilterMate Cloud and this version of FilterMate do not match.")
    panel.input.clear()

    # --- silence: the plugin's own timer --------------------------------------------------------------------------
    original = controller_module.QtTransport
    controller_module.QtTransport = lambda parent=None: qt_transport.QtTransport(parent, idle_timeout_ms=400)
    try:
        found = error_after("error_timeout", "hang")
    finally:
        controller_module.QtTransport = original
        provider.release.set()
    title, detail, buttons = found[0]
    check("silence: says it took too long", title == "FilterMate Cloud took too long to answer.", title)
    check("silence: how long", "Nothing came back for 1 min" in detail, detail)
    check("silence: Send it again only", buttons == ["Send it again"] and not links(panel), (buttons, links(panel)))
    check("no word of the options of QGIS", "network timeout" not in (title + detail), title + detail)
    panel.input.clear()

    # --- the same cards in French, from the compiled catalog the plugin ships --------------------------------------------
    from qgis.PyQt.QtCore import QCoreApplication, QTranslator
    translator = QTranslator()
    catalog = os.path.join(os.environ.get("FM_REPO", "/src"), "i18n", "FilterMate_fr.qm")
    check("the French catalog loads", translator.load(catalog), catalog)
    QCoreApplication.installTranslator(translator)
    try:
        found = error_after("error_refused_fr", url="http://127.0.0.1:9")
        title, detail, buttons = found[0]
        check("French: connection refused", "127.0.0.1:9" in title and "refused" not in title
              and buttons == ["Ouvrir les réglages"] and not links(panel), (title, detail, buttons, links(panel)))
        panel.input.clear()
        controller_module.QtTransport = lambda parent=None: qt_transport.QtTransport(parent, idle_timeout_ms=400)
        try:
            found = error_after("error_timeout_fr", "hang")
        finally:
            controller_module.QtTransport = original
            provider.release.set()
        title, detail, buttons = found[0]
        check("French: a silence", "took too long" not in title and "Rien n'est revenu en 1 min" in detail, (title, detail))
        panel.input.clear()
    finally:
        QCoreApplication.removeTranslator(translator)

    # --- a slow model: past the 60 s of QGIS, before the 180 s of the plugin ------------------------------------------
    previous = QgsNetworkAccessManager.timeout()
    slow = SlowProvider(SLOW_SECONDS)
    settings(url=slow.url)
    started = time.monotonic()
    ask("une question lente", seconds=SLOW_SECONDS + 30)
    spent = time.monotonic() - started
    check(f"a model that answers after {SLOW_SECONDS:.0f} s is waited for", slow.answered.is_set() and spent >= SLOW_SECONDS - 1,
          f"{spent:.1f} s")
    check("and its answer is in the thread, no error card", "Enfin." in panel.thread.toPlainText()
          and last_error(panel) is None, panel.thread.toPlainText()[-300:])
    check("the network timeout of QGIS is as the user set it", QgsNetworkAccessManager.timeout() == previous,
          (previous, QgsNetworkAccessManager.timeout()))
    check("nor is any option about a timeout written in the profile, by that request or the ones before",
          timeout_options() == options_before, (options_before, timeout_options()))
    host.close()


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    base._link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        base.RESULTS.append(False)
    failed = base.RESULTS.count(False)
    print(f"{len(base.RESULTS) - failed}/{len(base.RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
