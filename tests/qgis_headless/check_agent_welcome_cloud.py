"""The welcome of the agent without a model, as the mockup draws it, in the complete plugin, run by QGIS with --code.

Same harness as check_agent_by_hand.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (decided 18/12/2026: an account of FilterMate Cloud for the agent, its trial a credit of units):

- with no provider set up, the welcome says what the agent does, has « Try it on this project » first with « With a
  FilterMate Cloud account. » under it, the other ways in and the setup as links, then « Without the agent » with
  « Build a duo by hand »; the trial is not promised while the service has not said it offers one;
- every text wraps in a dock of 300 px, nothing is cut (screenshots at 300 px and at a usual width);
- « Try it on this project », against a FilterMate Cloud simulated on 127.0.0.1 (the benches run with --network
  none): the sign-in of the account page (the browser is a stand-in that returns at once), the session in the QGIS
  authentication database; an account without a subscription says so and leads to the plans, nothing is sent and
  where the requests go is not changed; an active one, or one with a trial, has the duos proposed once (the request is
  recorded here, not sent to a model) and FilterMate Cloud is where the requests go from then on; the consent refused
  in the settings (the real way of a request, up to the settings they open), the provider of before is back and the
  welcome says why, the trial of the account beside it; once its request went, the trial is not promised again; a
  project without a vector layer with geometries is said before anyone signs in;
- with a model set up, the welcome keeps to its requests; no exception.
"""
import faulthandler
import http.server
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the welcome of the agent without a model: FilterMate Cloud",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else "")
                     + "\n")
    save_report()
    return bool(condition)


def require(label, condition, detail=""):
    if not check(label, condition, detail):
        raise RuntimeError(label)


def exception(kind, value, tb, *_args, **_kwargs):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))
    save_report()


def until(condition, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return True
        QTest.qWait(50)
    return False


def idle():
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith("FilterMate")]


def settle(wait=150):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def tr(text):
    return QCoreApplication.translate("AgentPanel", text)


def places(name="places"):
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), stars 1 to 48, half of each type old."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(("cafe", "bar", "museum", "atm"), (24, 12, 8, 4)):
        for index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, index % 2])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
            features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


# --- FilterMate Cloud, simulated on 127.0.0.1 ------------------------------------------------------------------------

SERVICE = {"profile": {}, "discovery_extra": {}, "asked": []}


class Cloud(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        SERVICE["asked"].append(self.path)
        if self.path == "/v1/me":
            self.answer(SERVICE["profile"])
            return
        issuer = ORIGIN[0] + "/auth/realms/filtermate"
        self.answer(dict({"api_url": ORIGIN[0], "issuer": issuer, "client_id": "filtermate-plugin",
                          "authorization_endpoint": issuer + "/protocol/openid-connect/auth",
                          "token_endpoint": issuer + "/protocol/openid-connect/token"}, **SERVICE["discovery_extra"]))

    def do_POST(self):
        SERVICE["asked"].append(self.path)
        self.rfile.read(int(self.headers["Content-Length"]))
        self.answer({"access_token": "bench-access", "refresh_token": "bench-refresh", "expires_in": 300,
                     "token_type": "Bearer"})

    def answer(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


ORIGIN = [""]


def browser(url):
    """The browser of the user, who signs in at once: the identity service sends it back to the local callback."""
    params = parse_qs(urlsplit(url.toString()).query)
    callback = params["redirect_uri"][0] + "/?" + urlencode({"code": "bench-code", "state": params["state"][0]})

    def come_back():
        try:
            with urlopen(callback, timeout=5) as response:
                response.read()
        except Exception:  # noqa: BLE001 - said by the check that waits for the session
            ERRORS.append("the local callback did not answer")
    threading.Thread(target=come_back, daemon=True).start()
    return True


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    require("the authentication database of the profile opens",
            QgsApplication.authManager().setMasterPassword("bench-profile-only", True))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    import configparser
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read(str(SOURCE / "filter_mate/metadata.txt"), encoding="utf-8")
    settings.setValue("FilterMate/agent/setup_offered_version", metadata.get("general", "version", fallback=""))
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    project.addMapLayer(places())
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    view = dock._fm_sections.view
    window = qgis.utils.iface.mainWindow()
    translated = QCoreApplication.translate("Modules", "Opens with") != "Opens with"
    print("a catalogue of another language is loaded:", translated, flush=True)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    window.resize(1580, 960)
    settle(600)
    chat = getattr(dock, "_agent_chat", None)
    require("the dock has the agent", chat is not None and chat.panel is not None)
    panel = chat.panel
    view.choose("agent")
    settle(600)
    chat._refresh_ready()
    settle(200)
    require("no provider is set up", not panel._ready)

    # --- the welcome of the mockup ----------------------------------------------------------------------------------
    check("the title and the text of the mockup", panel.welcome_title.text() == tr(
        "The agent reads your project and builds your dashboards") and panel.welcome_text.text() == tr(
        "It finds the links between your layers, picks the right widgets and combines buildings, imagery and LiDAR. "
        "It also runs processing, looks for plugins and data, and prepares print layouts."),
        (panel.welcome_title.text(), panel.welcome_text.text()))
    check("« Try it on this project » and its note", panel.try_button.isVisible() and panel.cloud_note.isVisible()
          and panel.try_button.text() == tr("Try it on this project")
          and panel.cloud_note.text() == tr("With a FilterMate Cloud account."),
          (panel.try_button.text(), panel.cloud_note.text()))
    check("no trial promised: the service has said nothing", not panel.offer_label.isVisible())
    check("the other ways in and the setup are links under it", panel.configure_button.isVisible()
          and panel.setup_button.isVisible() and panel.configure_button.text() == tr("Other ways to connect…")
          and bool(panel.configure_button.toolTip()) and bool(panel.setup_button.toolTip())
          and panel.try_button.geometry().bottom() < panel.configure_button.mapTo(
              panel.try_button.parentWidget(), panel.configure_button.rect().topLeft()).y())
    check("« Without the agent » and the duo by hand", panel.hand_title.isVisible() and panel.hand_text.isVisible()
          and panel.hand_button.isVisible() and panel.hand_title.text() == tr("Without the agent")
          and panel.hand_text.text() == tr("Filter, explore, export and build your panels by hand: free, no account.")
          and panel.hand_button.text() == tr("Build a duo by hand"))
    check("the note of the providers is gone", not hasattr(panel, "welcome_note"))
    check("in the language of QGIS", (panel.hand_button.text() != "Build a duo by hand") == translated,
          panel.hand_button.text())
    print("the welcome says:", panel.welcome_title.text(), "/", panel.try_button.text(), "/", panel.cloud_note.text(),
          flush=True)
    window.resizeDocks([dock], [420], Qt.Orientation.Horizontal)  # a usual width: the bench window opens it narrowest
    settle(600)
    print("the usual dock is", dock.width(), "px wide", flush=True)
    shot("01_welcome_usual_width.png")
    scroll = panel.stack.widget(0)
    for width, name in ((300, "02_welcome_narrow_300.png"),):
        window.resizeDocks([dock], [width], Qt.Orientation.Horizontal)  # QGIS keeps the dock to its own minimum
        settle(600)
        room = scroll.viewport().width()
        buttons = [panel.try_button, panel.configure_button, panel.setup_button, panel.hand_button]
        labels = [panel.welcome_title, panel.welcome_text, panel.cloud_note, panel.hand_title, panel.hand_text]
        check(f"a dock of {dock.width()} px: nothing wider than the welcome",
              scroll.horizontalScrollBar().maximum() == 0, (room, scroll.horizontalScrollBar().maximum()))
        check("every text wraps", all(label.wordWrap() and label.width() <= room for label in labels),
              [(label.objectName(), label.width(), room) for label in labels])
        check("no button is cut", all(button.width() >= button.sizeHint().width() for button in buttons),
              [(button.objectName(), button.width(), button.sizeHint().width()) for button in buttons])
        shot(name)
    window.resizeDocks([dock], [420], Qt.Orientation.Horizontal)
    settle(600)

    # --- « Try it on this project » against a simulated FilterMate Cloud ------------------------------------------------
    from filter_mate.adapters.agent.settings import cloud_ref, load_settings
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cloud)
    ORIGIN[0] = "http://127.0.0.1:" + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sent, opened, dialogs = [], [], []
    chat.cloud_origin = lambda: ORIGIN[0]  # the address of the simulated service, as a Cloud of one's own would be
    real_send = chat._on_send
    record_send = lambda text, *args, **kwargs: sent.append(text) or True  # noqa: E731 - what the model would be asked
    chat._on_send = record_send
    chat.open_settings = lambda tab="", **kwargs: opened.append(tab) or False
    chat._settings_dialog = lambda tab="", source_draft=None: dialogs.append(tab) or False  # its consent refused
    before = load_settings()
    try:
        account = chat.welcome_cloud().account()
        account.login.browser = browser
        # A project without a vector layer with geometries: said before anyone signs in
        kept = [layer.id() for layer in project.mapLayers().values()]
        table = QgsVectorLayer("None?field=id:integer", "a table", "memory")
        project.addMapLayer(table)
        project.removeMapLayers(kept)
        settle(300)
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(200)
        check("no vector layer with geometries: said, nobody asked to sign in", panel.account_words.text() ==
              QCoreApplication.translate("AgentWidgets", "Add a vector layer to the project to create a widget.")
              and not account.login.active and not SERVICE["asked"], (panel.account_words.text(), SERVICE["asked"]))
        project.removeMapLayers([table.id()])
        project.addMapLayer(places("places_again"))
        settle(300)
        check("nobody is signed in, nothing asked of the service yet", not cloud_ref(ORIGIN[0])
              and not SERVICE["asked"], SERVICE["asked"])
        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": True, "plans": [
                                  {"code": "essential", "name": "Essential", "monthly_eur_cents_ex_tax": 900}]}
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        check("the click starts the sign-in of the account page",
              panel.account_words.isVisible() and bool(panel.account_words.text()), panel.account_words.text())
        check("signed in: the session is in the authentication database",
              until(lambda: bool(cloud_ref(ORIGIN[0])) and not account.login.active, 20),
              (SERVICE["asked"], ERRORS[-1:] if ERRORS else ""))
        until(lambda: panel.plans_button.isVisible(), 10)
        values = load_settings()
        check("nothing sent: where the requests go is not changed", (values.preset, values.model, values.base_url)
              == (before.preset, before.model, before.base_url) and not panel._ready,
              (values.preset, values.target, values.model))
        check("no subscription: the words of the account page", tr(
            "Connected. Choose an offer to activate the hosted agent.") in panel.account_words.text()
            and "bench@example.test" in panel.account_words.text(), panel.account_words.text())
        check("and the way to the plans", panel.plans_button.isVisible()
              and panel.plans_button.text() == tr("See the plans"), panel.plans_button.text())
        check("nothing is sent to the agent", sent == [], sent)
        check("still no trial promised", not panel.offer_label.isVisible())
        shot("03_signed_in_no_subscription.png")
        QTest.mouseClick(panel.plans_button, Qt.MouseButton.LeftButton)
        settle(200)
        check("the plans open on the Cloud account page", opened == ["cloud"], opened)

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": False}
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        check("sales closed: said, and the duo by hand is the way out", tr(
            "New subscriptions are currently closed.") in panel.account_words.text()
            and not panel.plans_button.isVisible() and panel.hand_button.isVisible() and sent == [],
            (panel.account_words.text(), sent))

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": True, "trial_units": 25}
        chat._on_send = real_send  # the real way of a request: the settings ask for the consent, refused here
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        chat._on_send = record_send
        values = load_settings()
        check("the consent refused: the settings were asked once, nothing sent", dialogs == [""] and sent == []
              and not chat.chat_busy(), (dialogs, sent))
        check("and the provider of before is back", (values.preset, values.model, values.base_url)
              == (before.preset, before.model, before.base_url) and not panel._ready,
              (values.preset, values.target, values.model))
        refused = QCoreApplication.translate("AgentChat",
                                             "Choose a model and agree to send your data to use the agent.")
        check("the welcome says why", panel.account_words.isVisible()
              and panel.account_words.text().replace("\u200b", "") == refused, panel.account_words.text())
        check("and the trial of the account, unused", panel.offer_label.isVisible()
              and panel.offer_label.text() == tr("One analysis and one duo free."), panel.offer_label.isVisible())
        shot("04_consent_refused_trial_said.png")

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "active", "plan": "essential",
                              "remaining_units": 12}
        asked = len(SERVICE["asked"])
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        request = tr("Read this project and propose the dashboards that fit it")
        check("an active account: the duos are asked once", sent == [request], sent)
        check("after reading the account once", SERVICE["asked"][asked:] == ["/v1/me"], SERVICE["asked"][asked:])
        values = load_settings()
        check("sent: FilterMate Cloud is where the requests go", values.preset == "filtermate_cloud"
              and values.target == ORIGIN[0] and bool(values.model), (values.preset, values.target, values.model))

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": True, "trial_units": 25}
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        check("a trial in the profile: the duos asked, the trial not promised again", not panel.offer_label.isVisible()
              and sent == [request, request], (panel.offer_label.isVisible(), sent))
        shot("05_trial_used.png")
    finally:
        server.shutdown()
        server.server_close()

    panel.set_ready(True, "Test")
    settle(200)
    check("with a model the welcome keeps to its requests", not panel.try_button.isVisible()
          and not panel.cloud_note.isVisible() and not panel.offer_label.isVisible()
          and not panel.configure_button.isVisible() and not panel.hand_button.isVisible()
          and panel.welcome_title.text() == tr("What should the agent do?"))
    shot("06_welcome_with_a_model.png")
    panel.set_ready(False)
    settle(200)
    check("no exception", not ERRORS, ERRORS[:2])


def run():
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        check("recipe completed", False, ERRORS[-1])
    save_report()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if RESULTS and all(item["passed"] for item in RESULTS) and not ERRORS else 1)


def watchdog():
    check("watchdog", False, "The recipe exceeded five minutes")
    os._exit(2)


QTimer.singleShot(5 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
