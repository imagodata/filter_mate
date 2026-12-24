"""The note on the invalid features Processing skips, in the complete plugin, run by QGIS with --code.

Same harness as check_first_launch.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). The
profile never had FilterMate, Processing is started as QGIS starts it, and its option « Invalid features filtering »
is set to « Skip (ignore) features with invalid geometries » the way its options page sets it. The validation of the
digitizing is on (``qgis/digitizing/validate_geometries``): the question « Geometry validation » stopped the start of
QGIS for it, at each session, until 24/12/2026.

What it holds (audit of the interface, 23/12/2026, lot « the dashboard, how it opens and what heads its panels »):

- QGIS starts without a dialog and without a notice of FilterMate: nothing is asked any more;
- the first opening of the panel shows one notice in the message bar of QGIS, with the name of the option as QGIS
  writes it and a button; no dialog; it is kept as said, and no setting of QGIS is written (neither the validation of
  the digitizing nor the option of Processing);
- its button opens the options of QGIS on the page of Processing and takes the notice away, the garbage collector
  of Python run before (the slot of the button went with the notice it held, and QGIS died at the click); the button
  is looked for by its name alone (PyQt 5.15.6, QGIS 3.28, gives it back as a bare QObject);
- it is never said again; and nothing is said of the two other values of the option, which keep the invalid features
  or stop on them aloud;
- no exception.
"""
import faulthandler
import gc
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsFeatureRequest
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QDialog, QPushButton, QWidget
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS, MODALS, PAGES = [], [], [], []
START = time.monotonic()
DIGITIZING = "qgis/digitizing/validate_geometries"
OPTION_KEY = "Processing/Configuration/FILTER_INVALID_GEOMETRIES"
SEEN_KEY = "FilterMate/invalid_features_note_seen"
BUTTON = "pushButton_filtermate_processing_options"


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the note on the invalid features Processing skips, once",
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


def watch_modals():
    """A modal window that opens is pictured, named, then closed; of the options of QGIS, the page in view is kept."""
    box = QApplication.activeModalWidget()
    if box is None or box.property("fm_bench_seen"):
        return
    box.setProperty("fm_bench_seen", True)
    MODALS.append(f"{type(box).__name__}: {box.windowTitle()}")
    page = box.findChild(QWidget, "processingOptions")
    PAGES.append((type(box).__name__, page is not None and page.isVisible()))
    try:
        box.grab().save(str(SHOTS / f"modal_{len(MODALS):02d}.png"))
    except Exception:  # noqa: BLE001 - its name is kept, that is what the check reads
        pass
    if isinstance(box, QDialog):
        box.reject()
    else:
        box.close()


def notices():
    """What the message bar of QGIS holds under the name of FilterMate."""
    bar = qgis.utils.iface.messageBar()
    items = list(bar.items()) if hasattr(bar, "items") else []
    current = bar.currentItem() if hasattr(bar, "currentItem") else None
    if current is not None and current not in items:
        items.insert(0, current)
    return [item.text() for item in items
            if "FilterMate" in (item.title() or "") or "FilterMate" in (item.text() or "")]


def note_button(bar):
    """The button of the note, by its name alone, then seen as the button it is.

    Under PyQt 5.15.6 (QGIS 3.28) a widget made in Python no longer answers inherits() once its first Python object
    is gone: found again, it comes back as a bare QObject, and findChild(QPushButton, …) passes over the button QGIS
    still draws and still obeys (24/12/2026)."""
    found = bar.findChild(QObject, BUTTON)
    if found is not None and not isinstance(found, QPushButton):
        found = sip.cast(found, QPushButton)
    return found


def main():
    profile = Path(QgsApplication.qgisSettingsDirPath())
    require("disposable QGIS profile", profile.is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    require("the profile never had FilterMate", not (profile / "FilterMate" / "config.json").exists()
            and not [key for key in settings.allKeys() if key.startswith("FilterMate/")],
            [key for key in settings.allKeys() if key.startswith("FilterMate/")])
    watcher = QTimer()
    watcher.timeout.connect(watch_modals)
    watcher.start(300)
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    window = qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    qgis.utils.updateAvailablePlugins()

    # --- Processing as QGIS has it, set to skip the invalid features the way its options page does ------------------
    require("Processing starts", qgis.utils.loadPlugin("processing") and qgis.utils.startPlugin("processing"))
    settle(800)
    from processing.core.ProcessingConfig import ProcessingConfig
    from processing.tools import dataobjects
    option = ProcessingConfig.FILTER_INVALID_GEOMETRIES
    check("Processing stops on an invalid geometry unless told otherwise", ProcessingConfig.getSetting(option) == 2
          and not settings.contains(OPTION_KEY), (ProcessingConfig.getSetting(option), settings.value(OPTION_KEY)))
    ProcessingConfig.setSettingValue(option, 1)
    settings.sync()
    skip = QgsFeatureRequest.InvalidGeometryCheck.GeometrySkipInvalid
    check("set to skip, Processing keeps it where the note reads it, and its contexts skip",
          str(settings.value(OPTION_KEY)) == "1" and dataobjects.createContext().invalidGeometryCheck() == skip,
          (settings.value(OPTION_KEY), dataobjects.createContext().invalidGeometryCheck()))
    settings.setValue(DIGITIZING, 1)  # the validation of the digitizing, by QGIS: the question was asked for it
    settings.sync()

    # --- QGIS starts: nothing asked, nothing said -------------------------------------------------------------------
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    settle(2500)
    check("QGIS starts without a question on the geometry validation", MODALS == [], MODALS)
    check("QGIS starts without a notice of FilterMate: the note waits for the panel", notices() == []
          and not settings.contains(SEEN_KEY), (notices(), settings.value(SEEN_KEY)))

    # --- the first opening of the panel: one notice, no dialog ------------------------------------------------------
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    QTest.qWait(2000)
    # Nothing of this recipe holds the bar nor the notice yet, as in QGIS: what the garbage collector would take of
    # them is taken now. The slot of the button went with them, and QGIS died at the click (24/12/2026)
    gc.collect()
    settle(300)
    bar = qgis.utils.iface.messageBar()
    said = notices()
    label = QCoreApplication.translate("ProcessingConfig", "Invalid features filtering")
    print("the note:", json.dumps(said, ensure_ascii=False), "| the option:", label, flush=True)
    check("the first opening shows no dialog", MODALS == [], MODALS)
    check("it says once that Processing skips the invalid features, by the name of the option in QGIS",
          len(said) == 1 and label in said[0] and "{option}" not in said[0] and "FilterMate" in said[0], said)
    button = note_button(bar)
    check("the notice has a button to the settings", button is not None and button.isVisible() and button.isEnabled()
          and button.text() == QCoreApplication.translate("AgentPanel", "Open the settings"),
          None if button is None else (button.isVisible(), button.text()))
    check("it is kept as said, and no setting of QGIS is written", settings.value(SEEN_KEY, False, type=bool) is True
          and str(settings.value(DIGITIZING)) == "1" and str(settings.value(OPTION_KEY)) == "1"
          and ProcessingConfig.getSetting(option) == 1,
          (settings.value(SEEN_KEY), settings.value(DIGITIZING), settings.value(OPTION_KEY)))
    settle(300)
    window.grab().save(str(SHOTS / "01_note.png"))
    bar.grab().save(str(SHOTS / "02_note_bar.png"))

    # --- its button: the options of QGIS, on the page of Processing -------------------------------------------------
    if button is not None:
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)  # the options are modal: the watcher closes them
        settle(500)
    check("its button opens the options of QGIS on the page of Processing", len(PAGES) == 1 and PAGES[0][1] is True
          and len(MODALS) == 1, (PAGES, MODALS))
    check("and takes the notice away", notices() == [], notices())

    # --- never again; nothing of the two other values ---------------------------------------------------------------
    note = sys.modules["filter_mate.infrastructure.invalid_features_note"]
    check("the option still set to skip, nothing is said a second time",
          note.skips() is True and plugin._note_invalid_features() is False and notices() == [], notices())
    for value, name in ((2, "stop on an invalid geometry"), (0, "do not filter")):
        settings.remove(SEEN_KEY)
        ProcessingConfig.setSettingValue(option, value)
        settings.sync()
        told = plugin._note_invalid_features()
        settle(300)
        check(f"Processing set to « {name} »: nothing to say, nothing kept as said",
              note.skips() is False and told is False and notices() == [] and not settings.contains(SEEN_KEY),
              (note.skips(), told, notices(), settings.value(SEEN_KEY)))
    check("the validation of the digitizing is as QGIS had it, to the end", str(settings.value(DIGITIZING)) == "1",
          settings.value(DIGITIZING))
    check("no dialog but the options the button opened", len(MODALS) == 1, MODALS)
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
