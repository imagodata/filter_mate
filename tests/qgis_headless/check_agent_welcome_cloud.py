"""The welcome of the agent without a model, as the mockup draws it, in the complete plugin, run by QGIS with --code.

Same harness as check_agent_by_hand.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (decided 18/12/2026: an account of FilterMate Cloud for the agent, its trial a credit of units):

- with no account set up, the welcome says what the agent does, has « Try it on this project » first with « With a
  FilterMate Cloud account. » under it, the setup as a link, then « Without the agent » with « Build a duo by
  hand »; the trial is not promised while the service has not said it offers one;
- every text wraps in a dock of 300 px, nothing is cut (screenshots at 300 px and at a usual width);
- « Try it on this project », against a FilterMate Cloud simulated on 127.0.0.1 (the benches run with --network
  none): the sign-in of the account page (the browser is a stand-in that returns at once), the session in the QGIS
  authentication database; an account without a subscription says so and leads to the plans, nothing is sent and
  where the requests go is not changed; an active one, or one with a trial, has the duos proposed once (the request is
  recorded here, not sent to a model); the consent refused in the settings (the real way of a request, up to the
  settings they open), nothing goes and the welcome says why, the trial of the account beside it; once its request
  went, the trial is not promised again; a project without a vector layer with geometries is said before anyone signs
  in;
- before the browser (2026-12-27): with none to open, the address of the page, its « Copy » and its « Cancel »; no
  subscription for sale and no trial, said before an account is created, « No » to going on; then, connected without
  the agreement to send, the line and the welcome say that it is missing and lead to it;
- the sign-in itself (2026-12-26), from the real settings: the page the browser gets says how it ended, in the language
  of QGIS, once it is known; the settings closed while the browser is open, the sign-in goes on, is said under the
  button and kept; the same account keeps its conversation and its reference in the authentication database, another one
  closes the session of before at the service; the master password QGIS asks for behind the browser; « Reconnect »
  before anything failed; « Cancel » under the button, after which nothing is kept; without a network, the page of the
  account speaks of the connection;
- the account signed in has its gauge before any request: the units its page read, then the last ones known, without
  asking anything, as at the opening of QGIS; gone with the account. The model of another plan is greyed in the menu,
  with the name of that plan (2026-12-26);
- under « Automatic », more power for the next request (28/12/2026): in the menu of the models only when the service says it
  takes it, then the levels of the reasoning effort say which model they give, and the model that answered says why;
- with a model set up, the welcome keeps to its requests; no exception.
"""
import base64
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QLocale, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QLineEdit, QMessageBox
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

SERVICE = {"profile": {}, "discovery_extra": {}, "asked": [], "account": "bench", "sid": "one", "over": False, "closed": []}


def token(**claims):
    """A token as the identity service makes them, read for its account, its session and its dates."""
    return "head." + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode() + ".sign"


def tokens(ago=0):
    """What the identity service answers: five minutes, and half an hour to renew them; ``ago`` seconds before now."""
    now = int(time.time()) - ago
    return {"token_type": "Bearer", "expires_in": 300,
            "access_token": token(sub=SERVICE["account"], sid=SERVICE["sid"], exp=now + 300),
            "refresh_token": token(exp=now + 1800, account=SERVICE["account"], sid=SERVICE["sid"])}


class Cloud(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        SERVICE["asked"].append(self.path)
        if self.path == "/v1/me":
            self.answer(SERVICE["profile"], 401 if SERVICE["over"] else 200)
            return
        issuer = ORIGIN[0] + "/auth/realms/filtermate"
        self.answer(dict({"api_url": ORIGIN[0], "issuer": issuer, "client_id": "filtermate-plugin",
                          "authorization_endpoint": issuer + "/protocol/openid-connect/auth",
                          "token_endpoint": issuer + "/protocol/openid-connect/token"}, **SERVICE["discovery_extra"]))

    def do_POST(self):
        SERVICE["asked"].append(self.path)
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path.endswith("/logout"):
            SERVICE["closed"].append(form["refresh_token"][0])
        self.answer(tokens())

    def answer(self, value, status=200):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


ORIGIN = [""]
PAGES = []  # what the browser showed at each return; None when QGIS did not answer


def come_back(url, **answer):
    """The identity service sends the browser back to the local callback."""
    params = parse_qs(urlsplit(url.toString()).query)
    callback = params["redirect_uri"][0] + "/?" + urlencode(dict(answer or {"code": "bench-code"},
                                                                 state=params["state"][0]))

    def ask():
        try:
            with urlopen(callback, timeout=5) as response:
                PAGES.append(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - said by the check that waits for the page
            PAGES.append(None)
    threading.Thread(target=ask, daemon=True).start()


def browser(url):
    """The browser of the user, who signs in at once."""
    come_back(url)
    return True


def check_before_the_browser(panel, account, shot):
    """No browser to open: the address of the page. Then an account that would not open the agent: said before it is
    created, « No » to going on."""
    from filter_mate.adapters.agent.settings import cloud_ref
    pages, asked = [], []
    account.login.browser = lambda url: bool(pages.append(url.toString()))
    QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
    check("no browser to open: the address of the page is shown, and waited for", until(
        lambda: panel.cloud_address.isVisible(), 10) and account.login.active and account.login.server.isListening()
        and panel.cloud_address.line.text() == pages[-1] and panel.plans_button.text() == tr("Cancel")
        and tr("The browser could not be opened.") in panel.account_words.text()
        and tr("If QGIS runs in a container or on another computer, the sign-in cannot end in your browser.")
        in panel.account_words.text().replace("\u200b", ""), (panel.account_words.text(), pages))
    shot("02b_no_browser_to_open.png")
    QTest.mouseClick(panel.cloud_address.copy_button, Qt.MouseButton.LeftButton)
    check("« Copy » gives it whole", QApplication.clipboard().text() == pages[-1], QApplication.clipboard().text())
    QTest.mouseClick(panel.plans_button, Qt.MouseButton.LeftButton)
    settle(200)
    check("« Cancel » takes it away", not panel.cloud_address.isVisible() and not account.login.active)

    def no(tries=100):
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            asked.append((box.windowTitle(), box.text(), box.standardButton(box.defaultButton())))
            shot("02c_no_agent_with_a_new_account.png", box)
            box.button(QMessageBox.StandardButton.No).click()
        elif tries:
            QTimer.singleShot(100, lambda: no(tries - 1))
    SERVICE["discovery_extra"], count = {"sales_open": False, "trial_units": 0}, len(pages)
    QTimer.singleShot(100, no)
    QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
    check("no subscription for sale and no trial: said before the browser opens", until(
        lambda: asked and not account.login.active, 12) and len(pages) == count and not cloud_ref(ORIGIN[0])
        and tr("FilterMate Cloud takes no new subscription for now.") in asked[0][1], (asked, pages[count:]))
    check("to who may have an account already: said first, and « Yes » by default", asked and asked[0][0] == tr(
        "Connect FilterMate") and asked[0][1].startswith(tr("If you already have an account, sign in as usual."))
        and asked[0][2] == QMessageBox.StandardButton.Yes, asked)
    SERVICE["discovery_extra"] = {}


def check_units(chat, panel, shot):
    """The gauge of an account on trial that has asked nothing yet, and the models of its plan in the menu."""
    from dataclasses import replace
    from filter_mate.adapters.agent import settings
    gauge, shown = panel.units_gauge, tr("{} left of {}").format(QLocale().toString(24.3, "f", 1), "25")
    check("signed in: the units of the account, before any request", gauge.isVisible() and gauge.label.text() == shown,
          (gauge.isVisible(), gauge.label.text()))
    panel.set_units(None)  # as at the opening of QGIS
    asked = len(SERVICE["asked"])
    chat._refresh_ready()
    settle(200)
    check("at the opening: the last units known, with the day they were read, nothing asked", gauge.isVisible()
          and gauge.label.text() == shown and tr("Last reading: {}").split("{}")[0] in gauge.accessibleDescription()
          and len(SERVICE["asked"]) == asked, (gauge.label.text(), gauge.accessibleDescription(), SERVICE["asked"][asked:]))
    shot("04b_units_before_any_request.png")
    before = settings.load_settings()
    settings.save_settings(replace(before, consent=True, consent_target=before.target))
    chat._fill_options()
    entries = [(action.text(), action.isEnabled(), action.isChecked()) for action in panel.models_menu.actions()[:2]]
    check("the model of the other plan is greyed, with the name of the plan", entries == [
        ("claude-haiku-5-5", True, True), (tr("{} · {} plan").format("claude-sonnet-5-6", "Pro"), False, False)], entries)
    panel.models_menu.popup(panel.mapToGlobal(panel.rect().topLeft()))
    shot("04c_models_of_the_plan.png", panel.models_menu)
    panel.models_menu.hide()
    settings.save_settings(before)
    ref = settings.cloud_ref(ORIGIN[0])
    settings.set_cloud_ref(ORIGIN[0], "")
    chat._refresh_ready()
    check("signed out: no gauge", not gauge.isVisible())
    settings.set_cloud_ref(ORIGIN[0], ref)
    chat._refresh_ready()
    check("signed in again: its units are back", gauge.isVisible() and gauge.label.text() == shown, gauge.label.text())


def check_more_power(chat, panel, shot):
    """« Automatic » on the plan of two models: the menu before the service takes more power for one request, then after."""
    from dataclasses import replace
    from filter_mate.adapters.agent import settings
    from filter_mate.core.agent.messages import Served
    from filter_mate.ui.controllers.agent_chat_controller import model_why_text
    power, effort = tr("More power for the next request"), tr("Reasoning effort")
    before, ref = settings.load_settings(), settings.cloud_ref(ORIGIN[0])
    kept = settings._announced(ORIGIN[0])["account"]
    of_two = dict(kept, models=["claude-haiku-5-5", "claude-sonnet-5-6"], model_by_request=True)
    settings.save_settings(replace(before, consent=True, consent_target=before.target, model_auto=True))

    def read(account):
        """The account read again, then the menu opened: its entries, and what the levels say in both menus."""
        settings.remember_service(ORIGIN[0], account, ref)
        chat._refresh_ready()
        chat._fill_options()
        entries = {action.text(): action for action in panel.models_menu.actions()}
        menus = (panel.effort_button.menu(), entries[effort].menu())
        return entries, [[action.toolTip() for action in menu.actions()] for menu in menus], [
            menu.toolTipsVisible() for menu in menus]

    entries, said, visible = read(of_two)
    check("a service of before: « Automatic », without more power, the levels as they were", list(entries)[:3] == [
        tr("Automatic"), "claude-haiku-5-5", "claude-sonnet-5-6"] and power not in entries and visible == [False, False],
        (list(entries), visible))
    entries, said, visible = read(dict(of_two, power_more=True))
    check("more power is under « Automatic », not ticked", list(entries)[:3] == [
        tr("Automatic"), power, "claude-haiku-5-5"] and entries[power].isCheckable() and not entries[power].isChecked(),
        list(entries))
    chosen, smaller = tr("FilterMate Cloud chooses the model for each request."), tr("The smaller model answers.")
    larger = tr("The larger model answers, as long as your units cover it.")
    check("the levels say which model answers, in the menu of the button and in the other", visible == [True, True]
          and said[0] == said[1] and said[0][:4] == [chosen, smaller, chosen, larger], said)
    entries[power].trigger()
    chat._fill_options()
    entries = {action.text(): action for action in panel.models_menu.actions()}
    check("ticked, it is still when the menu opens again", entries[power].isChecked() and chat._more_power)
    panel.models_menu.popup(panel.mapToGlobal(panel.rect().topLeft()))
    shot("04d_more_power.png", panel.models_menu)
    panel.models_menu.hide()
    entries[power].trigger()
    check("and unticked with a click", not chat._more_power)
    chat.on_served(Served("claude-sonnet-5-6", why="skill"))
    label = chat._header_label if chat._header_label is not None else panel.destination
    check("the model that answered says why", "sonnet-5-6" in label.text() and model_why_text("skill") in label.toolTip(),
          (label.text(), label.toolTip()))
    chat._drop_engine()
    settings.remember_service(ORIGIN[0], kept, ref)
    settings.save_settings(before)
    chat._refresh_ready()


def check_sign_in(chat, panel, account, settings, shot):
    """The sign-in from the real settings (``settings(tab)`` opens them) and back, and what its page says."""
    from filter_mate.adapters.agent.settings import cloud_ref, read_key, store_key
    origin, opened, before = ORIGIN[0], [], []
    signed_in, not_signed_in = tr("You are signed in to FilterMate Cloud"), tr("You are not signed in to FilterMate Cloud")
    finish = tr("Finish signing in in your browser, then return to QGIS.")
    real_change = account._before_change
    account._before_change = lambda where: before.append(where) or real_change(where)
    account.login.browser = lambda url: opened.append(url) or True  # a user who takes the time

    def said():
        return panel.account_words.text().replace("\u200b", "") if panel.account_words.isVisible() else ""

    def in_settings(step):
        """The real settings on their Cloud account page, ``step`` done in them, then closed without a word."""
        done = []

        def act():
            if account.busy:  # this very moment is inside its reading, which ends only after it
                QTimer.singleShot(100, act)
                return
            dialog = QApplication.activeModalWidget()
            try:
                step(dialog)
                done.append(True)
            except Exception:
                exception(*sys.exc_info())
            finally:
                dialog.reject()
        QTimer.singleShot(400, act)
        settings("cloud")
        settle()
        return bool(done)

    def connect(dialog):
        QTest.mouseClick(account.connect_button, Qt.MouseButton.LeftButton)
        until(lambda: len(opened) > count, 10)
        shown.append((dialog.cloud_account is account and account.isVisible(), account.note.text(),
                      account.cancel_button.isVisible(), account.connect_button.text()))
        shot(name, dialog)

    # The session is over, by its own dates: the button says so before anything is asked
    ref, shown = cloud_ref(origin), []
    kept = json.loads(read_key(ref))
    past = tokens(ago=7200)
    store_key(json.dumps(dict(kept, access_token=past["access_token"], refresh_token=past["refresh_token"],
                              expires_at=time.time() - 6900)), ref)
    asked = len(SERVICE["asked"])

    def look(dialog):
        until(lambda: account.connect_button.text() == tr("Reconnect"), 3)
        shown.append((account.connect_button.text(), account.note.text(), account.usage_button.isEnabled()))
        shot("06_reconnect_before_any_failure.png", dialog)
    check("the settings open on the page of the account", in_settings(look) and len(shown) == 1, shown)
    check("a session over: « Reconnect » and why, before anything was asked", shown and shown[0] == (
        tr("Reconnect"), tr("Your Cloud session expired. Sign in again."), False)
        and len(SERVICE["asked"]) == asked, (shown, SERVICE["asked"][asked:]))

    # Reconnected to the same account, the settings closed while the browser is open
    shown, count, name = [], len(opened), "07_settings_while_the_browser_is_open.png"
    check("the sign-in starts in the settings", in_settings(connect) and shown == [(True, finish, True, tr("Reconnect"))],
          shown)
    check("the settings closed, the sign-in goes on, said under the button with its « Cancel »", account.login.active
          and account.login.server.isListening() and said() == finish and panel.plans_button.isVisible()
          and panel.plans_button.text() == tr("Cancel"), (account.login.active, said(), panel.plans_button.text()))
    shot("08_settings_closed_sign_in_goes_on.png")
    pages = len(PAGES)
    come_back(opened[-1])
    check("it ends: the browser says so in the language of QGIS", until(lambda: len(PAGES) > pages, 10)
          and PAGES[-1] and signed_in in PAGES[-1] and tr("You can close this page and return to QGIS.") in PAGES[-1],
          PAGES[-1:])
    until(lambda: account.read, 10)
    settle(200)
    if PAGES[-1]:
        (WORK / "shots" / "page_signed_in.html").write_text(PAGES[-1], encoding="utf-8")
    check("and the welcome says the account", "bench@example.test" in said(), said())
    check("the same account: its reference and its conversation stay, nothing is closed at the service",
          cloud_ref(origin) == ref and before == [] and SERVICE["closed"] == []
          and json.loads(read_key(ref))["expires_at"] > time.time(), (cloud_ref(origin) == ref, before, SERVICE["closed"]))
    shot("09_signed_in_after_the_settings.png")

    # Another account: a conversation of its own, the session of before closed at the service
    former = json.loads(read_key(ref))["refresh_token"]
    SERVICE.update(account="someone else", sid="two")
    shown, count, name = [], len(opened), "10_change_account.png"
    in_settings(connect)
    check("signed in: the button changes the account", shown and shown[0][3] == tr("Change account"), shown)
    pages = len(PAGES)
    come_back(opened[-1])
    until(lambda: len(PAGES) > pages and account.read, 10)
    check("another account: another reference, the conversation of before put away", cloud_ref(origin) not in ("", ref)
          and before == [origin] and not read_key(ref), (cloud_ref(origin) == ref, before))
    check("and its session closed at the service", until(lambda: SERVICE["closed"], 10)
          and SERVICE["closed"] == [former], SERVICE["closed"])

    # QGIS asks its master password behind the browser: the page sends back to it, and announces nothing
    shown, count, name = [], len(opened), "10b_change_account_before_the_password.png"
    in_settings(connect)
    manager, pages, ref, asked_by = QgsApplication.authManager(), len(PAGES), cloud_ref(origin), []
    manager.clearMasterPassword()

    def give_the_password(tries=60):
        dialog = QApplication.activeModalWidget()
        field = dialog.findChild(QLineEdit, "leMasterPass") if dialog is not None else None
        if field is not None and (len(PAGES) > pages or tries == 0):
            asked_by.append((type(dialog).__name__, account.read))
            shot("11_the_master_password.png", dialog)
            field.setText("bench-profile-only")
            dialog.accept()
        elif tries:
            QTimer.singleShot(200, lambda: give_the_password(tries - 1))
    QTimer.singleShot(200, give_the_password)
    come_back(opened[-1])
    check("QGIS asks its master password: the browser sends back to QGIS, without a success",
          until(lambda: asked_by, 20) and len(PAGES) > pages and PAGES[-1]
          and tr("Return to QGIS to finish signing in") in PAGES[-1] and signed_in not in PAGES[-1], (asked_by, PAGES[-1:]))
    check("the password given, the session is kept", until(lambda: account.read, 15) and cloud_ref(origin) == ref
          and manager.masterPasswordIsSet(), (account.note.text(), cloud_ref(origin) == ref))

    # The service says no: a page that says it, never an empty one
    shown, count, name = [], len(opened), "11b_change_account_again.png"
    in_settings(connect)
    pages, words = len(PAGES), tr("The sign-in was not completed in the browser. Connect again.")
    come_back(opened[-1], error="server_error")
    check("an error of the identity service: said in the browser", until(lambda: len(PAGES) > pages, 10)
          and PAGES[-1] and not_signed_in in PAGES[-1] and words in PAGES[-1], PAGES[-1:])
    if PAGES[-1]:
        (WORK / "shots" / "page_not_signed_in.html").write_text(PAGES[-1], encoding="utf-8")
    settle(200)
    check("and in QGIS, which waits no more", said() == words and not account.login.active, said())
    shot("12_the_service_said_no.png")

    # « Try it on this project » finds the session over, then « Cancel » under it
    SERVICE["over"], now = True, cloud_ref(origin)
    count = len(opened)
    QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
    check("the session refused by the service: signed in again from the welcome", until(lambda: len(opened) > count, 10)
          and said() == finish and panel.plans_button.text() == tr("Cancel"), (said(), panel.plans_button.text()))
    shot("13_waiting_with_cancel.png")
    QTest.mouseClick(panel.plans_button, Qt.MouseButton.LeftButton)
    settle(200)
    check("« Cancel »: nothing waits, nothing is said", not account.login.active and not said()
          and panel.plans_button.isVisible() and panel.plans_button.text() == tr("Open the settings"),
          (said(), panel.plans_button.text()))  # the agreement to send is still missing
    pages, exchanged = len(PAGES), SERVICE["asked"].count(
        "/auth/realms/filtermate/protocol/openid-connect/token")
    come_back(opened[-1])
    check("a browser that comes back later finds nobody, and nothing is kept", until(lambda: len(PAGES) > pages, 10)
          and PAGES[-1] is None and cloud_ref(origin) == now
          and SERVICE["asked"].count("/auth/realms/filtermate/protocol/openid-connect/token") == exchanged, PAGES[-1:])
    SERVICE["over"] = False
    account._before_change = real_change

    def offline(dialog):
        until(lambda: not account.busy and bool(account.status), 10)
        SERVER[0].shutdown()
        SERVER[0].server_close()
        QTest.mouseClick(account.refresh_button, Qt.MouseButton.LeftButton)
        until(lambda: not account.busy, 20)
        shown.append(account.note.text())
        shot("14_without_a_network.png", dialog)
    shown = []
    in_settings(offline)
    check("without a network, the page speaks of the connection", shown == [tr(
        "FilterMate Cloud could not be reached. Check your connection, then try again.")], shown)


SERVER = []


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    require("the authentication database of the profile opens",
            QgsApplication.authManager().setMasterPassword("bench-profile-only", True))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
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
    translated = QCoreApplication.translate("Modules", "Duo with") != "Duo with"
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
    require("no account is set up", not panel._ready)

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
    check("the setup is a link under it, and no other way to connect is offered", panel.setup_button.isVisible()
          and bool(panel.setup_button.toolTip()) and not hasattr(panel, "configure_button")
          and panel.try_button.geometry().bottom() < panel.setup_button.mapTo(
              panel.try_button.parentWidget(), panel.setup_button.rect().topLeft()).y())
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
        buttons = [panel.try_button, panel.setup_button, panel.hand_button]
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
    from filter_mate.adapters.agent.settings import AgentSettings, cloud_ref, load_settings, save_settings
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cloud)
    SERVER.append(server)
    ORIGIN[0] = "http://127.0.0.1:" + str(server.server_port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sent, opened, dialogs = [], [], []
    save_settings(AgentSettings(model="claude-haiku-5-5", base_url=ORIGIN[0]))  # as a Cloud of one's own would be
    real_send = chat._on_send
    record_send = lambda text, *args, **kwargs: sent.append(text) or True  # noqa: E731 - what the model would be asked
    chat._on_send = record_send
    chat.open_settings = lambda tab="", **kwargs: opened.append(tab) or False
    real_dialog = chat._settings_dialog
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
        check_before_the_browser(panel, account, shot)
        account.login.browser = browser
        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": True, "plans": [
                                  {"code": "essential", "name": "Essential", "monthly_eur_cents_ex_tax": 900}]}
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        check("the click starts the sign-in of the account page",
              panel.account_words.isVisible() and bool(panel.account_words.text()), panel.account_words.text())
        check("signed in: the session is in the authentication database",
              until(lambda: bool(cloud_ref(ORIGIN[0])) and not account.login.active, 20),
              (SERVICE["asked"], PAGES[-1:], ERRORS[-1:] if ERRORS else ""))
        until(lambda: panel.plans_button.isVisible(), 10)
        values = load_settings()
        check("nothing sent: the settings are not changed", (values.model, values.base_url, values.consent)
              == (before.model, before.base_url, False) and not panel._ready, (values.target, values.model))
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
        check("sales closed: said with what the account opens, and the duo by hand is the way out", tr(
            "New subscriptions are currently closed.") in panel.account_words.text() and tr(
            "Your account already opens the recipes and the Processing algorithms of FilterMate.")
            in panel.account_words.text().replace("\u200b", "") and panel.hand_button.isVisible() and sent == []
            and panel.plans_button.isVisible() and panel.plans_button.text() == tr("Open the settings"),
            (panel.account_words.text(), panel.plans_button.text(), sent))
        agree = QCoreApplication.translate(
            "AgentChat", "Agree to send your data to FilterMate Cloud to use the agent.")
        check("connected without the agreement: the line and the welcome say it, and lead to it",
              not panel.input.isEnabled() and panel.input.placeholderText() == agree and panel.cloud_note.text() == agree
              and panel.plans_button.isVisible() and panel.plans_button.text() == tr("Open the settings"),
              (panel.input.placeholderText(), panel.cloud_note.text(), panel.plans_button.text()))
        QTest.mouseClick(panel.plans_button, Qt.MouseButton.LeftButton)
        settle(200)
        check("on the tab of what is missing", opened[-1:] == ["connect"], opened)
        shot("03b_sales_closed_without_the_agreement.png")

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": True, "trial_units": 24.3, "trial_limit_micro_usd": 250_000,
                              "trial_remaining_micro_usd": 243_000, "models": ["claude-haiku-5-5"], "plans": [
                                  {"code": "essential", "name": "Essentiel", "monthly_eur_cents_ex_tax": 900,
                                   "models": ["claude-haiku-5-5"]},
                                  {"code": "pro", "name": "Pro", "monthly_eur_cents_ex_tax": 2900,
                                   "models": ["claude-haiku-5-5", "claude-sonnet-5-6"]}]}
        chat._on_send = real_send  # the real way of a request: the settings ask for the consent, refused here
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        chat._on_send = record_send
        values = load_settings()
        check("the consent refused: the settings were asked once, nothing sent", dialogs == [""] and sent == []
              and not chat.chat_busy(), (dialogs, sent))
        check("and the settings are as before", (values.model, values.base_url, values.consent)
              == (before.model, before.base_url, False) and not panel._ready, (values.target, values.model))
        refused = QCoreApplication.translate(
            "AgentChat", "Agree to send your data to FilterMate Cloud to use the agent.")
        check("the welcome says why", panel.account_words.isVisible()
              and panel.account_words.text().replace("\u200b", "") == refused, panel.account_words.text())
        check("and the trial of the account, unused", panel.offer_label.isVisible()
              and panel.offer_label.text() == tr("One analysis and one duo free."), panel.offer_label.isVisible())
        shot("04_consent_refused_trial_said.png")
        check_units(chat, panel, shot)
        check_more_power(chat, panel, shot)

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "active", "plan": "essential",
                              "remaining_units": 12}
        asked = len(SERVICE["asked"])
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        request = tr("Read this project and propose the dashboards that fit it")
        check("an active account: the duos are asked once", sent == [request], sent)
        check("after reading the account once", SERVICE["asked"][asked:] == ["/v1/me"], SERVICE["asked"][asked:])
        values = load_settings()
        check("sent: FilterMate Cloud is where the requests go", values.target == ORIGIN[0] and bool(values.model),
              (values.target, values.model))

        SERVICE["profile"] = {"email": "bench@example.test", "subscription_status": "none",
                              "checkout_available": True, "trial_units": 25}
        QTest.mouseClick(panel.try_button, Qt.MouseButton.LeftButton)
        settle(300)
        check("a trial in the profile: the duos asked, the trial not promised again", not panel.offer_label.isVisible()
              and sent == [request, request], (panel.offer_label.isVisible(), sent))
        shot("05_trial_used.png")
        check_sign_in(chat, panel, account, real_dialog, shot)
    finally:
        server.shutdown()
        server.server_close()

    panel.set_ready(True, "Test")
    settle(200)
    check("with a model the welcome keeps to its requests", not panel.try_button.isVisible()
          and not panel.cloud_note.isVisible() and not panel.offer_label.isVisible()
          and not panel.setup_button.isVisible() and not panel.hand_button.isVisible()
          and panel.welcome_title.text() == tr("What should the agent do?"))
    shot("15_welcome_with_a_model.png")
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
