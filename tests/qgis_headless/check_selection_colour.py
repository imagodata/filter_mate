"""The selection colour of a project whose file names none, in the plugin started by QGIS with --code (21/12/2026).

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). QGIS LTR
reads such a file with an opaque white, and a file saved after that holds this white (adapters/qgis/selection_colour.py).
"""
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.PyQt.QtCore import QSettings, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
import qgis.utils

sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
YELLOW, WHITE, ORANGE = (255, 255, 0, 255), (255, 255, 255, 255), (237, 97, 62, 75)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the selection colour of a project",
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


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project, canvas = QgsProject.instance(), qgis.utils.iface.mapCanvas()

    def written(name, colour):
        project.clear()
        project.setSelectionColor(QColor(*colour))
        path = str(WORK / name)
        project.write(path)
        return path

    def shown():
        return tuple(project.selectionColor().getRgb()), tuple(canvas.selectionColor().getRgb())

    def read(path):  # as a plugin that keeps its projects in a database does: no iface.projectRead
        project.read(path)
        QTest.qWait(400)
        return shown()

    white, orange, bare = written("white.qgs", WHITE), written("orange.qgs", ORANGE), str(WORK / "bare.qgs")
    text = Path(orange).read_text(encoding="utf-8")
    # QGIS 4.5 writes it twice: <SelectionColorRedPart> and <properties name="SelectionColorRedPart">
    text, gone = re.subn(r'<(SelectionColor\w+Part|properties name="SelectionColor\w+Part")[^>]*>[^<]*</\w+>', "", text)
    require("the file of a project that names no selection colour", gone >= 4, gone)
    Path(bare).write_text(text, encoding="utf-8")
    without = read(white)
    check("QGIS alone keeps the white of the file", without[0] == WHITE, without)

    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    QTest.qWait(400)
    check("the project open as the plugin starts takes yellow", shown() == (YELLOW, YELLOW), shown())
    project.clear()
    now = read(bare)
    check("a project that names none is yellow, on the map too", now == (YELLOW, YELLOW), now)
    now = read(white)
    check("a project saved with the white takes yellow", now == (YELLOW, YELLOW), now)
    check("and has no change to save", not project.isDirty())
    now = read(orange)
    check("a project with its colour keeps it", now[0] == ORANGE, now)
    read(white)
    saved = str(WORK / "saved.qgs")
    project.setSelectionColor(QColor(*WHITE))  # chosen by hand, in the properties of the project
    project.write(saved)
    project.clear()
    now = read(saved)
    check("a white chosen after that stays", now[0] == WHITE, now)
    settings.setValue("qgis/default_selection_color_red", 0)
    settings.setValue("qgis/default_selection_color_green", 200)
    settings.setValue("qgis/default_selection_color_blue", 255)
    now = read(white)
    check("the default colour of the options of QGIS is the one used", now[0] == (0, 200, 255, 255), now)
    qgis.utils.unloadPlugin("filter_mate")
    now = read(white)
    check("unloaded, the plugin changes nothing any more", now[0] == WHITE, now)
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
    check("watchdog", False, "The recipe exceeded six minutes")
    os._exit(2)


QTimer.singleShot(6 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
