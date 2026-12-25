"""The wheel over the fields of FilterMate, turned by the X server, in the complete plugin, run by QGIS with --code.

A disposable --profiles-path; FM_LAYOUT_GUI_WORK and FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy):

    docker run --rm --init -m 4g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_wheel_guard.py; cat /tmp/work/checks.log"

Qt gives the focus to a field with a wheel policy only for a notch that comes from the system, and hands only those on
to the parent. One sent with QTest or sendEvent passes the checks of a guard that lets every real one through.

What it holds: a notch over a field of the dock, or over a number of a custom panel, never clicked, changes nothing
and scrolls the panel; once clicked, the field takes it; scrolled away and back under the pointer, it does not.
"""
import ctypes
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QScrollArea, QWidget
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the wheel over the fields of FilterMate",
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
    for kind, count in zip(TYPES, COUNTS):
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


_X = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X.XOpenDisplay.restype = ctypes.c_void_p
_X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
_XTEST.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
_XTEST.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
_DISPLAY = _X.XOpenDisplay(None)


def point(widget, place=None):
    at = widget.mapToGlobal(place or widget.rect().center())
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, at.x(), at.y(), 0)
    _X.XSync(_DISPLAY, 0)
    QTest.qWait(40)


def press(button):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, button, 1, 0)
    _XTEST.XTestFakeButtonEvent(_DISPLAY, button, 0, 0)
    _X.XSync(_DISPLAY, 0)
    QTest.qWait(80)


def wheel(widget, down=True, place=None):
    """A notch of the wheel of the mouse, the pointer over ``widget``."""
    point(widget, place)
    press(5 if down else 4)


def click(widget, place=None):
    point(widget, place)
    press(1)


def no_focus():
    widget = QApplication.focusWidget()
    if widget is not None:
        widget.clearFocus()
    settle(60)


def area_of(widget):
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    return parent


def start():
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    stored = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    stored.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    stored.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    layer = places()
    QgsProject.instance().addMapLayer(layer)
    QgsProject.instance().write(str(WORK / "project.qgz"))
    qgis.utils.updateAvailablePlugins()
    require("FilterMate loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("the dock is ready", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                       and plugin.app.dockwidget.widgets_initialized and idle()))
    qgis.utils.iface.mainWindow().resize(1500, 950)
    QTest.qWait(2500)
    return layer, plugin.app.dockwidget


def main():
    layer, dock = start()
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import runner
    from filter_mate.core.modules import model

    def rest(wait=700):
        settle(wait)
        until(lambda: modules._feedback is None and not runner.pass_running() and idle(), 30)
        settle(400)

    def away():
        """The pointer out of the dock, no field in use."""
        _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, 500, 400, 0)
        _X.XSync(_DISPLAY, 0)
        no_focus()

    # --- the fields of the dock -------------------------------------------------------------------
    sections.open_section("filtering")
    settle(800)
    dock.window().activateWindow()
    tried, changed = 0, []
    for box in dock.findChildren(QWidget):
        if (not isinstance(box, (QComboBox, QAbstractSpinBox)) or not box.property("fm_wheel_guarded")
                or not box.isVisible() or not box.isEnabled() or box.visibleRegion().isEmpty()):
            continue

        def said(box=box):
            return box.currentIndex() if isinstance(box, QComboBox) else box.value()
        away()
        before = said()
        wheel(box)
        after = said()
        away()
        wheel(box, down=False)
        tried += 1
        if not before == after == said():
            changed.append((box.objectName() or type(box).__name__, before, after, said()))
    check("the fields of the dock keep their value under the wheel", tried > 1 and not changed,
          f"{tried} tried, changed: {changed}")

    # --- a custom panel -------------------------------------------------------------------------------
    panel = None
    for widget in (dict(kind="values", field="type", title="Types"), dict(kind="range", field="stars", title="Stars"),
                   dict(kind="chart", field="type", title="Bars"), dict(kind="values", field="id", title="Ids"),
                   dict(kind="chart", field="old", title="Bars old"),
                   dict(kind="chart", field="type", shape="pie", title="Pie"),
                   dict(kind="chart", field="stars", mode="histogram", title="Histogram"),
                   dict(kind="stat", aggregate="count", title="Count"), dict(kind="values", field="old", title="Old")):
        widget = dict(widget, layer=layer.id())
        if panel is None:
            panel = modules.create("Big", widget=widget)
        else:
            modules.save_widget(panel, widget)
        settle(150)
    rest(1500)
    sections.open_section(model.section_key(panel))
    rest(1200)
    tab = modules.tab(panel)
    ids = {row["title"]: row["id"] for row in tab.widgets()}
    bar = area_of(tab).verticalScrollBar()
    box = tab.control(ids["Stars"]).high
    require("the panel scrolls", bar.maximum() > 180, bar.maximum())

    def to_box():
        away()
        bar.setValue(0)
        settle(300)

    to_box()
    value = box.value()
    wheel(box)
    check("a notch over a number never clicked scrolls the panel and leaves the number",
          box.value() == value and bar.value() > 0 and not box.hasFocus(), f"{value} -> {box.value()}, {bar.value()}")
    to_box()
    click(box, QPoint(12, box.height() // 2))
    wheel(box)
    check("once clicked, the number takes the wheel", box.value() == value - 1 and bar.value() == 0,
          f"{value} -> {box.value()}, {bar.value()}")
    box.setValue(value)
    to_box()
    click(box, QPoint(12, box.height() // 2))
    used = box.hasFocus()
    for down in (True, True, False):  # away over the keys of the rows, and back under the pointer
        wheel(tab.keys, down, QPoint(2, -tab.y() + 100))
    place = bar.value()
    wheel(box)
    check("clicked, then scrolled away, a number that comes back under the pointer leaves the wheel to the panel",
          used and box.value() == value and bar.value() > place, f"{value} -> {box.value()}, {place} -> {bar.value()}")
    rest()
    check("and nothing was filtered", layer.subsetString() == "", layer.subsetString())
    check("no Python error", not ERRORS, ERRORS[:1])


def run():
    code = 0
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        code = 1
    check("the run went to its end", code == 0, ERRORS[-1:] if code else "")
    os._exit(1 if any(not item["passed"] for item in RESULTS) else 0)


QTimer.singleShot(8 * 60 * 1000, lambda: os._exit(2))
QTimer.singleShot(0, run)
