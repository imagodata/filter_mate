"""The welcome of the agent without a model offers to build a duo by hand, in the complete plugin, run by QGIS with
--code.

Same harness as check_panel_tabs.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (the mockup « Sans l'agent », audit of 2026-12-18; what an account or a trial would give is not
decided, and nothing is said of it):

- with no provider set up, the welcome of AGENT says that the panels are built by hand and has « Build a duo by
  hand » under the setup;
- a click opens the page of « + » of the dock, as its own button does, and asked again it stays (« + » pressed
  twice would close it);
- nothing is sent and no exception is raised; with a model set up the welcome keeps to its requests.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the welcome of the agent without a model: a duo built by hand",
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


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    # The setup was offered at an earlier start: the thread is empty and the welcome is what AGENT shows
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
    layer = places()
    project.addMapLayer(layer)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    view = sections.view
    # QGIS started with --lang fr shows the plugin in French; with --lang en the texts are those of the code
    translated = QCoreApplication.translate("Modules", "Opens with") != "Opens with"
    print("a catalogue of another language is loaded:", translated, flush=True)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    chat = getattr(dock, "_agent_chat", None)
    require("the dock has the agent", chat is not None and chat.panel is not None)
    panel = chat.panel
    view.choose("agent")
    settle(600)
    chat._refresh_ready()
    settle(200)
    require("no provider is set up", not panel._ready)
    check("the welcome offers to build a duo by hand", panel.hand_button.isVisible() and panel.hand_text.isVisible(),
          (panel.hand_button.isVisible(), panel.hand_text.isVisible(), panel.isVisible()))
    print("the welcome says:", panel.hand_text.text(), "/", panel.hand_button.text(), flush=True)
    check("under the setup", panel.setup_button.isVisible()
          and panel.setup_button.geometry().bottom() <= panel.hand_text.geometry().top()
          and panel.hand_text.geometry().bottom() <= panel.hand_button.geometry().top())
    check("in the language of QGIS", (panel.hand_button.text() != "Build a duo by hand") == translated,
          panel.hand_button.text())
    shot("01_welcome_without_a_model.png")
    check("the page of « + » is closed", not modules.ready.showing())
    QTest.mouseClick(panel.hand_button, Qt.MouseButton.LeftButton)
    settle(500)
    check("a click opens the page of « + »", modules.ready.showing() and modules.ready.page.isVisible())
    shot("02_page_of_plus.png")
    panel.panels_requested.emit()
    settle(300)
    check("asked again, it stays", modules.ready.showing())
    view.row._on_clicked("agent")  # the button of AGENT in the row, as a click on it
    settle(400)
    check("AGENT chosen in the row: the page closes, the welcome is back", not modules.ready.showing()
          and panel.hand_button.isVisible(), (modules.ready.showing(), panel.hand_button.isVisible(),
                                              view.row.current(), view._open_keys()))
    panel.set_ready(True, "Test")
    settle(200)
    check("with a model the welcome keeps to its requests", not panel.hand_button.isVisible()
          and not panel.hand_text.isVisible())
    shot("03_welcome_with_a_model.png")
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
