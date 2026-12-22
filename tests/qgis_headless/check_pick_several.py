"""« One · Several » of a list to choose from (lot 5), in the complete plugin, run by QGIS with --code.

Same harness as check_panel_split.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json and
checks.log, the pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_pick_several.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 48 places (a type: 24 cafe, 12 bar, 8 museum, 4 atm), in a panel that filters at
each choice: a list of the types shows « One · Several »; Several keeps the type chosen and filters the same; two types
ticked filter both; the project holds them where a version of before reads nothing chosen, and reads them back; One
keeps the first, and filters by it alone.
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
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "« One · Several » of a list to choose from",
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


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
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
    from filter_mate.adapters.modules import runner, store
    from filter_mate.core.modules import model

    def done():
        return modules._feedback is None and not runner.pass_running() and not modules._auto and idle()

    def stored(module_id):
        return next((tab for tab in store.read_modules(project) if tab["id"] == module_id), None)

    def control(module_id, title):
        tab = modules.tab(module_id)
        row = next(row for row in tab.widgets() if (row["title"] or row["kind"]) == title)
        return tab.control(row["id"])

    def figure(module_id):
        return control(module_id, "Count").value.text().split(" ")[0]

    def wait():
        settle(400)
        until(done, 60)
        settle(1200)
        until(done, 60)

    def tick(listed, value, on=True):
        for index in range(listed.ticks.count()):
            item = listed.ticks.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == value:
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        listed.flush()

    def shot(widget, name, width=420):
        settle(300)
        widget.grab().save(str(SHOTS / name))

    modules.set_direct(True)  # « Filter directly » of the dock: the panels filter at each choice
    pid = modules.create("Places", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    modules.save_widget(pid, dict(kind="pick", layer=layer.id(), field="type", key="type", title="Type"))
    key = model.section_key(pid)
    sections.open_section(key)
    modules.section_opened(key)
    settle(2500)
    listed = control(pid, "Type")
    require("the list of the types is read", until(lambda: listed._read and len(listed.options) == 4, 30),
            listed.options)
    check("a list of before chooses one, « One » pressed", listed.modes.current() == "single_selection"
          and listed.modes.isVisible() and listed.list.isVisible() and not listed.several.isVisible())
    listed.list.setCurrentIndex(1 + [key for key, _name in listed.options].index("bar"))
    listed.list.activated.emit(listed.list.currentIndex())
    wait()
    check("one type chosen filters by it", layer.featureCount() == 12 and figure(pid) == "12",
          (layer.featureCount(), figure(pid), layer.subsetString()))
    filtered = layer.subsetString()
    shot(modules.tab(pid), "01_one.png")

    QTest.mouseClick(listed.modes.button("multiple_selection"), Qt.MouseButton.LeftButton)
    wait()
    listed = control(pid, "Type")
    check("« Several » keeps the type chosen, ticked", listed.widget.get("mode") == "multiple_selection"
          and listed.widget["chosen"] == ["bar"] and listed.several.isVisible() and not listed.list.isVisible(),
          listed.widget)
    check("and filters the same", layer.featureCount() == 12 and layer.subsetString() == filtered,
          (layer.featureCount(), layer.subsetString()))
    tick(listed, "cafe")
    wait()
    check("two types ticked filter both", layer.featureCount() == 36 and figure(pid) == "36",
          (layer.featureCount(), figure(pid), layer.subsetString()))
    check("the field says them", control(pid, "Type").several.names() == ["bar", "cafe"],
          control(pid, "Type").several.names())
    listed = control(pid, "Type")
    listed.several.showPopup()
    settle(400)
    shot(listed.several.popup, "02_several_open.png")
    listed.several.hidePopup()
    shot(modules.tab(pid), "03_several.png")

    row = next(item for item in stored(pid)["rows"] if item["title"] == "Type")
    check("the panel reads its two types back", row.get("mode") == "multiple_selection" and row["chosen"] == ["bar", "cafe"],
          row)
    held = json.loads(project.readEntry(store.SCOPE, store.KEY)[0])
    written = next(item for module in held["modules"] for item in module["rows"] if item["title"] == "Type")
    check("the project holds them where a version of before sees nothing chosen",
          written["chosen"] == [] and written.get("several") == ["bar", "cafe"], written)

    QTest.mouseClick(control(pid, "Type").modes.button("single_selection"), Qt.MouseButton.LeftButton)
    wait()
    listed = control(pid, "Type")
    check("« One » keeps the first type, and filters by it alone", listed.widget["chosen"] == ["bar"]
          and "mode" not in listed.widget and listed.list.currentText() == "bar" and layer.featureCount() == 12,
          (listed.widget, layer.featureCount()))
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
