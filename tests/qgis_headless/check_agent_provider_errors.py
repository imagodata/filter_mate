# -*- coding: utf-8 -*-
"""The failures of FilterMate Cloud in a real QGIS: the delay of a slow model, what each failure says, the button it
offers.

A fake service (the one of check_agent_chat.py) answers each case: a model slow to say its first word (beyond the
60 s QGIS gives a request by default), a model it does not know, a session refused, then one the identity service renews,
a server that refuses the connection, an unknown host, a 5xx, an answer cut, a silence, a first send that had arrived, a
minute with too many steps, a request too large, too many images of the map. The chat is the real one: the checks read the
card of the thread and click its button. Run inside a qgis/qgis image, on a writable copy of the repository (as check_agent_chat.py):

    docker run --rm --network none -v "$PWD:/src:ro" -e FM_REPO=/tmp/copy qgis/qgis:ltr bash -c \\
        'mkdir /tmp/copy; cp -r /src/. /tmp/copy; python3 /tmp/copy/tests/qgis_headless/check_agent_provider_errors.py'

``FM_SLOW_SECONDS`` (default 65) is the delay of the slow model; ``FM_SHOTS=<folder>`` writes a picture of each card
(380 px wide, light theme). Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import check_agent_chat as base  # noqa: E402  (sets the QGIS profile before QGIS starts)
import cloud_fixture  # noqa: E402
from check_agent_chat import Provider, check, text_turn, tool_turn, wait  # noqa: E402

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


def refusal(status, code, **headers):
    """What the service answers when it refuses (filtermate_cloud/app.py)."""
    return status, {name.replace("_", "-"): value for name, value in headers.items()}, \
        ('{"error":{"code":"%s"}}' % code).encode()


def noise_raster(path, side=1600):
    """An image that no JPEG makes short, as an aerial photo at full scale."""
    from osgeo import gdal
    made = gdal.GetDriverByName("GTiff").Create(path, side, side, 3, gdal.GDT_Byte)
    made.SetProjection("EPSG:2154")  # without a map window, view_map takes the CRS of the layer
    made.SetGeoTransform((650000, 1, 0, 6860000, 0, -1))
    for band in (1, 2, 3):
        made.GetRasterBand(band).WriteRaster(0, 0, side, side, os.urandom(side * side))
    made = None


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
    found = error_after("error_session", (401, {}, b'{"detail":"Session expired or invalid"}'))
    title, detail, buttons = found[0]
    check("a session refused: says it", title == "Your Cloud session expired. Sign in again.", title)
    check("a session refused: the settings, not a new try", buttons == ["Open the settings"], buttons)
    tabs = []
    panel.settings_tab_requested.connect(tabs.append)
    found[1].findChildren(QPushButton)[0].click()
    panel.settings_tab_requested.disconnect(tabs.append)
    check("and its button opens the account", tabs == ["cloud"] and opened == ["cloud"], (tabs, opened))
    check("the request is back in the line", panel.input.text() == "la question", panel.input.text())
    check("asked once to renew it, the identity service said no", provider.renewals == 1, provider.renewals)
    panel.input.clear()

    settings()
    over, provider.identity = provider.identity, (200, json.dumps({
        "token_type": "Bearer", "expires_in": 300, "access_token": "bench-renewed", "refresh_token": "bench-next"}).encode())
    provider.reset((401, {}, b'{"detail":"Session expired or invalid"}'), (200, {}, text_turn("Je reprends.")))
    ask()
    sent = [(request["headers"].get("authorization"), request["headers"].get("x-request-id")) for request in provider.requests]
    check("a session refused though its dates are good: renewed once, and the same request goes on",
          "Je reprends." in panel.thread.toPlainText() and last_error(panel) is None and provider.renewals == 2
          and [token for token, _ in sent] == ["Bearer " + cloud_fixture.TOKEN, "Bearer bench-renewed"]
          and sent[0][1] == sent[1][1], (sent, provider.renewals, last_error(panel)))
    provider.identity = over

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
    check("an answer cut: says it, and that it stays counted",
          title == "The answer was cut before its end. What was already received stays counted.", title)
    check("an answer cut: Send it again", buttons == ["Send it again"], buttons)
    panel.input.clear()

    check("a bare 404: not the model, the service and the plugin do not match", error_after(
        "error_not_found", (404, {}, b'{"error":"page not found"}'))[0][0]
        == "FilterMate Cloud and this version of FilterMate do not match.")
    panel.input.clear()

    # --- the first send had arrived: the new try is refused, the answer is lost ------------------------------------
    def lost_answer():
        """The connection closed without a word, then the refusal of the same request, however often it comes back (Qt
        sends it again by itself as well)."""
        provider.reset("hang", *[refusal(409, "request_already_submitted")] * 5)
        provider.release.set()

    def identifiers():
        return [request["headers"].get("x-request-id") for request in provider.requests]

    settings()
    lost_answer()
    check("a lost answer: the request ends", ask())
    (title, detail, buttons), card = last_error(panel)
    shoot("error_lost_answer", panel)
    check("a lost answer: received and counted, no code", "had received your request, and counted it" in title
          and "request_already" not in title + detail, (title, detail))
    check("the same request was sent again, never another", len(provider.requests) >= 2 and len(set(identifiers())) == 1,
          identifiers())
    check("the request is back in the line, with « Send it again »", panel.input.text() == "la question"
          and buttons == ["Send it again"] and "a new request" in detail, (panel.input.text(), buttons, detail))
    before = identifiers()[0]
    provider.reset((200, {}, text_turn("Voilà.")))
    card.findChildren(QPushButton)[0].click()
    check("sent again by the user, it is another request for the service", wait(lambda: not panel._working, 15)
          and identifiers()[0] != before and "Voilà." in panel.thread.toPlainText(), identifiers())
    panel.input.clear()

    # --- too many steps in the minute: the wait asked, shown, and Stop ---------------------------------------------
    settings()
    provider.reset(refusal(429, "rate_limit", Retry_After="3"), (200, {}, text_turn("Je reprends.")))
    lines, started = [], time.monotonic()
    panel.input.setText("la question")
    panel.input.returnPressed.emit()

    def followed():
        if not lines or lines[-1] != panel.status.text():
            lines.append(panel.status.text())
            if "goes on in 2 s" in lines[-1]:
                shoot("wait_rate_limit", panel)
        return not panel._working
    check("a full minute: the agent goes on by itself", wait(followed, 20) and "Je reprends." in panel.thread.toPlainText())
    spent = time.monotonic() - started
    waits = [line for line in lines if "the agent goes on in" in line]
    check("a full minute: not before the wait the service asks, under the same identifier", spent >= 3
          and len(identifiers()) == 2 and len(set(identifiers())) == 1, (spent, identifiers()))
    check("a full minute: the line counts the seconds", waits == [
        f"Many steps in one minute: the agent goes on in {left} s…" for left in (3, 2, 1)], lines)
    provider.reset(refusal(429, "rate_limit", Retry_After="30"), (200, {}, text_turn("jamais")))
    panel.input.setText("une autre")
    panel.input.returnPressed.emit()
    wait(lambda: "goes on in 29 s" in panel.status.text(), 10)
    panel.stop_requested.emit()
    wait(lambda: False, 1.5)
    check("a full minute: Stop ends the wait and its count", not panel._working and panel.status.text() == "Stopped."
          and len(provider.requests) == 1 and panel.input.text() == "une autre",
          (panel._working, panel.status.text(), len(provider.requests)))
    panel.input.clear()

    # --- another answer of the account holds its last units -----------------------------------------------------------
    lines.clear()
    provider.reset(*[refusal(429, "account_busy", Retry_After="1")] * 3)
    panel.input.setText("la question")
    panel.input.returnPressed.emit()
    wait(followed, 20)
    shoot("error_account_busy", panel)
    title, detail, buttons = last_error(panel)[0]
    said = "Another request of this account is still running"
    check("the units held by another answer: the wait says it", f"{said}: trying again in 1 s…" in lines
          and not any("busy" in line or "Many steps" in line for line in lines), lines)
    check("and the card too, after two new tries", title == said + "." and "Wait for its end" in detail
          and buttons == ["Send it again"] and len(provider.requests) == 3, (title, detail, buttons, len(provider.requests)))
    panel.input.clear()

    # --- what sending again does not change ------------------------------------------------------------------------
    found = error_after("error_out_of_service", refusal(503, "inference_not_configured"))
    title, detail, buttons = found[0]
    check("the agent is out of service: said, without a button", "out of service" in title and buttons == [], found[0])
    check("and the request is back in the line", panel.input.text() == "la question", panel.input.text())
    panel.input.clear()
    found = error_after("error_too_large", refusal(413, "agent_request_too_large"))
    title, detail, buttons = found[0]
    check("a request too large: what to take out, and the request in the line", "too large" in title
          and "fewer images" in detail and buttons == ["Send it again"] and panel.input.text() == "la question", found[0])
    panel.input.clear()

    # --- an answer cut by its length ---------------------------------------------------------------------------------
    settings()
    provider.reset((200, {}, text_turn("Il était une").replace(b'"end_turn"', b'"max_tokens"')),
                   (200, {}, text_turn(" fois.")))
    ask()
    shoot("answer_too_long", panel)
    shown = panel.thread.toPlainText().replace("\u200b", "")
    check("an answer too long: said, with what is counted, and « Continue »", "it was too long. What was already "
          "received stays counted." in shown and links(panel) == ["Continue"], (shown[-300:], links(panel)))
    panel.thread.findChildren(QPushButton, "pushButton_agent_link")[-1].click()
    check("Continue goes on from what was written", wait(lambda: not panel._working, 15) and any(
        message["role"] == "assistant" and "Il était une" in str(message["content"])
        for message in provider.requests[-1]["body"]["messages"]), provider.requests[-1]["body"]["messages"])

    # --- the longest answer, as the service announces it --------------------------------------------------------------
    from filter_mate.adapters.agent import cloud_usage_reader
    from filter_mate.adapters.agent.settings import load_settings, output_limit
    check("nothing announced: the plugin asks what it always did", output_limit(load_settings()) is None
          and provider.requests[-1]["body"]["max_tokens"] == 16000, provider.requests[-1]["body"]["max_tokens"])
    provider.document = {"max_output_tokens": {"test-model": 8192}}
    cloud_usage_reader._documents.clear()  # as when QGIS starts
    settings()
    provider.reset((200, {}, text_turn("ok")), (200, {}, text_turn("ok")))
    ask()
    check("the public document of the service is read after an answer",
          wait(lambda: output_limit(load_settings()) == 8192, 15), output_limit(load_settings()))
    chat.new_conversation()
    ask()
    check("the next conversation asks what the service gives", provider.requests[-1]["body"]["max_tokens"] == 8192,
          provider.requests[-1]["body"]["max_tokens"])

    counted, cloud_fixture.usage = cloud_fixture.usage, lambda request_id: counted(request_id).replace(b"870000", b"40000")
    provider.reset((200, {}, text_turn("ok")), (200, {}, text_turn("Il était une").replace(b'"end_turn"', b'"max_tokens"')))
    ask()
    wait(lambda: panel.units_gauge.left is not None and panel.units_gauge.left.left == 4, 15)
    ask()
    shoot("answer_cut_by_units", panel)
    shown = panel.thread.toPlainText().replace("\u200b", "")
    check("an answer shorter than announced: the units left cut it, not its length", "few units are left" in shown
          and "it was too long" not in shown and links(panel) == ["Continue"], (shown[-300:], links(panel)))

    # --- more images of the map than the service takes ----------------------------------------------------------------
    from qgis.core import QgsProject, QgsRasterLayer
    from filter_mate.core.agent.providers.filtermate_cloud import MAX_IMAGE_CHARS, MAX_REQUEST_BYTES
    path = os.path.join(tempfile.mkdtemp(), "noise.tif")
    noise_raster(path)
    noise = QgsRasterLayer(path, "noise")
    QgsProject.instance().addMapLayer(noise)
    settings()
    provider.reset(*[(200, {}, tool_turn("view_map", {"layer": "noise", "width": 1568 - rank}, f"toolu_{rank}"))
                     for rank in range(8)], (200, {}, text_turn("Tout est vu.")))
    check("eight large images: the agent gets to its end",
          ask(seconds=120) and "Tout est vu." in panel.thread.toPlainText(),
          [str(request["body"]["messages"][-1])[:300] for request in provider.requests])
    shoot("images_left_out", panel)
    sizes = [request["size"] for request in provider.requests]
    images = [[part["source"]["data"] for message in request["body"]["messages"] for block in message["content"]
               if block["type"] == "tool_result" and isinstance(block["content"], list)
               for part in block["content"] if part["type"] == "image"] for request in provider.requests]
    check("none of them is larger than the service takes", len(sizes) == 9 and max(sizes) <= MAX_REQUEST_BYTES, sizes)
    check("each image is of the size the service gets", all(100_000 < len(data) <= MAX_IMAGE_CHARS
                                                            for data in images[-1]), [len(data) for data in images[-1]])
    kept = [len(sent) for sent in images]
    newest = [sent[-1] for sent in images[1:]]  # the image each step brought
    check("the oldest ones leave first, the last ones stay", kept[:3] == [0, 1, 2] and 2 <= kept[-1] < 8 and all(
        sent == newest[:rank][-len(sent):] for rank, sent in enumerate(images) if rank), kept)
    shown = panel.thread.toPlainText().replace("\u200b", "")
    check("and the thread says it, once", shown.count("The oldest images of the map were left out") == 1, shown[-400:])
    # --- units left that do not cover the request ----------------------------------------------------------------------
    def left_out(request):
        return "taken out to save room: call describe_layer again" in str(request["body"]["messages"])

    settings()  # a conversation of its own, with a long result read in an earlier request
    provider.reset((200, {}, tool_turn("describe_layer", {"layer": "noise"}, "toolu_seen")),
                   (200, {}, text_turn("Vu.")))
    ask(seconds=60)
    short = (402, {}, b'{"error":{"code":"quota_exhausted","left_micro_usd":42000,"needed_micro_usd":188000}}')
    provider.reset(short)  # not error_after: saving the settings again would start another conversation
    ask()
    shoot("error_units_left", panel)
    title, detail, buttons = last_error(panel)[0]
    whole = not left_out(provider.requests[-1])
    check("units left, fewer than needed: both numbers, and the request sent again", "needed: 18.8, left: 4.2" in title
          and "now lighter" in detail and "Send it again" in buttons and "used up" not in title, (title, detail, buttons))
    panel.input.clear()
    provider.reset((200, {}, text_turn("ok")))
    ask()
    check("the next request leaves the long results behind", whole and left_out(provider.requests[-1]),
          str(provider.requests[-1]["body"]["messages"])[:600])
    panel.input.clear()
    chat.new_conversation()
    QgsProject.instance().removeMapLayer(noise.id())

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
        settings()
        lost_answer()
        ask()
        shoot("error_lost_answer_fr", panel)
        title, detail, buttons = last_error(panel)[0]
        check("French: a lost answer", "comptée" in title and "nouvelle demande" in detail
              and buttons == ["Renvoyer"], (title, detail, buttons))
        panel.input.clear()
        settings()
        provider.reset((200, {}, text_turn("Il était une").replace(b'"end_turn"', b'"max_tokens"')))
        ask()
        shoot("answer_cut_by_units_fr", panel)
        shown = panel.thread.toPlainText().replace("\u200b", "")
        check("French: an answer the units left cut short", "peu d’unités" in shown and links(panel) == ["Continuer"],
              (shown[-300:], links(panel)))
        title, detail, buttons = error_after("error_too_large_fr", refusal(413, "request_body_too_large"))[0]
        check("French: a request too large", "trop grosse" in title and "images de la carte" in detail, (title, detail))
        panel.input.clear()
    finally:
        QCoreApplication.removeTranslator(translator)

    # --- a slow model: past the 60 s of QGIS, before the timer of the plugin ------------------------------------------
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
