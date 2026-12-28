"""The panels on a long layer, in the complete plugin, run by QGIS with --code: QGIS answers while they read it.

Same harness as check_pick_several.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json and
checks.log, with the times measured (METRIC).

    docker run --rm --init -m 4g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_long_layers_stay_alive.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 480 000 places (FM_LONG) and a GeoJSON of as many opened with a filter: a panel opened,
then a filter set under it, and another one before the first is read; a click in its chart while it is read; a panel
closed, and in the end a project cleared, while a task reads. Between them, « Several » with every one of 30 000 places
ticked (FM_MANY), and Filter from them: of a GeoPackage, then of a Shapefile and of a layer in memory, which refuse so many.
No figure of a filter that is gone is shown, and what is shown in the end is right.

What the panels read holds the event loop of QGIS for less than ``MOST_HELD`` seconds: before 2026-12-28 a panel opened
there held it 0.9 s, two filters 0.7 to 1.2 s. « Several » and its rows: ``MOST_HELD_TICKS``.

Told alone (METRIC), without a bound, for it is not better than before: all of the panel with EXPLORING itself on the long
layer, in « Several » (1 to 3 s, and most of it is Qt, which lays out its rows, at a click in a chart too: EXPLORING
follows it); a GeoJSON filtered as the project opens, which QGIS reads whole for its own count; a project cleared, where
the dock is laid out again.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(120, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()
LONG = int(os.environ.get("FM_LONG", 480_000))
TYPES = ("cafe", "bar", "museum", "atm")
MANY = int(os.environ.get("FM_MANY", 30_000))
MOST_HELD = 0.4  # seconds
MOST_HELD_TICKS = 5.0  # the rows themselves are read and drawn on this thread


def note(line):
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the panels on a long layer", "results": RESULTS,
              "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:800]})
    note(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:800]}" if not condition else ""))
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
        QTest.qWait(20)
    return False


def idle():
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith("FilterMate")]


def settle(wait=150):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


class Held:
    """How long the event loop of QGIS was held at most, between two beats of a timer, and by what. ``most``: None when it
    is told alone, for what holds it is not the reading of a panel."""

    def __init__(self, label, most=MOST_HELD):
        self.label, self.most, self.longest, self.by = label, most, 0.0, ""

    def beat(self):
        now = time.monotonic()
        if now - self.last > self.longest:
            self.longest, self.by = now - self.last, self.seen
        self.last, self.seen = now, ""

    def look(self):
        """In a thread of its own: where the thread of the interface is, once it was held for a tenth of a second."""
        while not self.over.wait(.02):
            if time.monotonic() - self.last > .1:
                frames = traceback.extract_stack(sys._current_frames()[threading.main_thread().ident])
                self.seen = " < ".join(f"{Path(at.filename).stem}:{at.lineno} {at.name}" for at in frames[:-7:-1])

    def __enter__(self):
        self.seen, self.over = "", threading.Event()
        self.began = self.last = time.monotonic()
        self.timer = QTimer()
        self.timer.timeout.connect(self.beat)
        self.timer.start(5)
        threading.Thread(target=self.look, daemon=True).start()
        return self

    def __exit__(self, kind, *_raised):
        self.beat()
        self.timer.stop()
        self.over.set()
        note(f"METRIC {self.label}: held {self.longest:.2f} s at most, {self.last - self.began:.2f} s in all"
             + (f"; by {self.by}" if self.by else ""))
        if kind is None and self.most is not None:
            check(f"{self.label}: QGIS answers meanwhile", self.longest < self.most, f"{self.longest:.2f} s, {self.by}")


def places(name, driver, suffix="", count=LONG):
    """``count`` places, a type each in turn, as many stars as their number modulo 100. No driver: in memory."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=name:string(40)", name, "memory")
    fields, features = memory.fields(), []
    for number in range(1, count + 1):
        item = QgsFeature(fields)
        item.setAttributes([number, TYPES[number % 4], number % 100, f"Place {number}"])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number % 1000, 6860000 + number // 1000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    if driver is None:
        return memory
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(WORK / (name + suffix))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def digits(text):
    return "".join(letter for letter in text.split("/")[0] if letter.isdigit())


def steps(dock, layer, explored):
    """The panels on ``layer``, while EXPLORING is on ``explored``: another layer, or that one, in « Several »."""
    beside = explored is not layer
    where, most = ("", MOST_HELD) if beside else (" that EXPLORING lists", None)
    from filter_mate.core.modules import model
    modules, sections = dock._fm_modules, dock._fm_sections
    seen = []  # every number the count said

    def control(module_id, title):
        tab = modules.tab(module_id)
        return tab.control(next(row["id"] for row in tab.widgets() if row["title"] == title))

    def figure(module_id):
        found = digits(control(module_id, "Count").value.text())
        if not seen or seen[-1] != found:
            seen.append(found)
        return found

    def bars(module_id):
        return {bar.get("value"): bar.get("count") for bar in control(module_id, "Types").chart.bars or ()}

    def panel(title, about):
        made = modules.create(title, widget=dict(kind="stat", layer=about.id(), aggregate="count", title="Count"))
        modules.save_widget(made, dict(kind="chart", layer=about.id(), field="type", mode="categories", title="Types"))
        return made

    def show(module_id):
        key = model.section_key(module_id)
        sections.open_section(key)
        modules.section_opened(key)

    def says(module_id):
        modules.refresh_status()  # as twice a second: a layer read sooner says nothing
        return modules.tab(module_id)._status.text()

    def queried(text):
        assert layer.setSubsetString(text), text

    canvas = qgis.utils.iface.mapCanvas()
    canvas.freeze(True)  # the map drawn again is none of the panels
    dock.comboBox_filtering_current_layer.setLayer(explored)
    settle(1500)
    if not beside:
        choice = dock._fm_native.choice
        if "exploring" in sections._pages:
            sections.open_section("exploring")
            settle(900)
        QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
        settle(2500)
    with Held(f"a panel opened on a long layer{where}", most):
        pid = panel("Places", layer)
        show(pid)
        right = until(lambda: figure(pid) == str(LONG) and sum(bars(pid).values()) == LONG)
    check(f"it shows every place{where}", right, (figure(pid), bars(pid)))

    said = []
    with Held(f"a filter set under it{where}", most):
        queried("\"type\" = 'cafe'")
        right = until(lambda: said.append(says(pid)) or figure(pid) == str(LONG // 4) and bars(pid).get("bar", 0) == 0)
    check(f"it shows what the filter leaves{where}", right, (figure(pid), bars(pid)))
    check("it says that it reads", "Loading values…" in said, set(said))
    check("and no longer does", until(lambda: "Loading" not in says(pid), 5), says(pid))

    with Held(f"a filter set while the one before is read{where}", most):
        queried("")
        until(lambda: figure(pid) is None, .3)
        queried("\"stars\" < 50")
        until(lambda: figure(pid) is None, .3)
        seen.clear()
        figure(pid)  # shown until the last one is read
        queried("\"type\" <> 'cafe'")
        right = until(lambda: figure(pid) == str(LONG * 3 // 4))
    settle(1500)
    check("the last one is what it shows", right and figure(pid) == str(LONG * 3 // 4), figure(pid))
    check("and no figure of one that is gone", seen[1:] == [str(LONG * 3 // 4)], seen)

    # A click in the chart while the layer is read: its places are selected once it is
    chart = control(pid, "Types").chart

    def click(kind):
        at = [bar.get("value") for bar in chart.bars].index(kind)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         chart.bar_rects()[at].center().toPoint())
    with Held(f"a click in the chart while the layer is read{where}", most):
        queried("")
        until(lambda: False, .4)
        click("museum")
        right = until(lambda: layer.selectedFeatureCount() == LONG // 4)
    check("the places it chooses are selected", right and all(
        layer.getFeature(key)["type"] == "museum" for key in layer.selectedFeatureIds()[:50]),
        (layer.selectedFeatureCount(), figure(pid)))
    click("museum")
    check("clicked again, every place is counted", until(lambda: figure(pid) == str(LONG)
                                                        and not layer.selectedFeatureCount()), figure(pid))

    # A panel removed while a task reads
    with Held(f"a panel removed while it is read{where}", most):
        other = panel("Others", layer)
        show(other)
        queried("\"stars\" < 10")
        until(lambda: False, .4)
        modules.delete(other)
        show(pid)
        right = until(lambda: figure(pid) == str(LONG // 10))
    check("the other one shows what the filter leaves", right, figure(pid))

    queried("")
    settle(1500)
    return modules, pid, show


def filtered_file(modules):
    """A GeoJSON filtered as the project opens: counted without its filter for the band, not on this thread."""
    from filter_mate.ui.controllers.panel_criteria import PanelCriteria
    project, read_on, copied = QgsProject.instance(), [], PanelCriteria._copied
    PanelCriteria._copied = staticmethod(lambda file: (read_on.append(threading.current_thread()), copied(file))[1])
    served = places("served", "GeoJSON", ".geojson")
    assert served.setSubsetString("\"type\" = 'bar'")
    project.addMapLayer(served)
    settle(1500)
    criteria, counted = PanelCriteria(modules), []
    with Held("a GeoJSON filtered when the project opens, counted without its filter", None):  # QGIS counts it with it
        right = until(lambda: counted.append(criteria.counted([served])[0][2:4]) or counted[-1][1] != "", 60)
    check("the total of the file is said", right and [digits(text) for text in counted[-1]]
          == [str(LONG // 4), str(LONG)], counted[-1])
    check("the file is read without its filter in a task", read_on and threading.main_thread() not in read_on, read_on)
    opened = len(read_on)
    assert served.setSubsetString("\"stars\" < 10")
    told = criteria.counted([served])[0][2:4]
    check("and once, whatever filters its layer", [digits(text) for text in told] == [str(LONG // 10), str(LONG)]
          and len(read_on) == opened, (told, opened, len(read_on)))
    project.removeMapLayer(served)
    settle(1500)


def cleared(layer, pid, show):
    with Held("a project cleared while a layer is read", None):  # the dock is laid out again
        show(pid)
        assert layer.setSubsetString("\"stars\" < 20")
        until(lambda: False, .4)
        QgsProject.instance().clear()
        settle(1500)
    check("no task reads a layer that is gone", not [
        task for task in QgsApplication.taskManager().tasks()
        if task.description() == "Loading values…" and task.isActive()])


def several(dock, layer, kept):
    """Every place of ``layer``, of ``MANY``, ticked in « Several », then one of them no longer; Filter, which leaves
    those (``kept``) or refuses so many; many of them selected on the map."""
    choice, name = dock._fm_native.choice, layer.name()
    listed = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    if "exploring" in dock._fm_sections._pages:
        dock._fm_sections.open_section("exploring")
        settle(900)
    dock.comboBox_filtering_current_layer.setLayer(layer)
    settle(1500)
    require(f"{name} is the source", dock.current_layer is layer, dock.current_layer)
    QTest.mouseClick(choice.segments(choice.current()).button("multiple_selection"), Qt.MouseButton.LeftButton)
    settle(1200)
    layer.removeSelection()
    settle(600)
    with Held(f"{name}: every place ticked", MOST_HELD_TICKS):
        listed.select_all("Select All")
        settle(1500)
    check(f"{name}: all of them are chosen", len(listed.getCheckedFeatureIds()) == layer.featureCount() == MANY,
          (len(listed.getCheckedFeatureIds()), layer.featureCount()))
    check(f"{name}: and selected on the map", layer.selectedFeatureCount() == MANY, layer.selectedFeatureCount())
    first = listed.getCheckedFeatureIds()[0]
    with Held(f"{name}: one of them no longer", MOST_HELD_TICKS):
        check(f"{name}: its row is there", listed.uncheck_feature(first))
        settle(1500)
    check(f"{name}: the others are selected on the map", layer.selectedFeatureCount() == MANY - 1
          and first not in {feature["id"] for feature in layer.selectedFeatures()},
          (first, layer.selectedFeatureCount()))
    dock._fm_native.filtering.choose_way("replace")
    with Held(f"{name}: Filter from them", MOST_HELD_TICKS):
        QTest.mouseClick(dock.pushButton_action_filter, Qt.MouseButton.LeftButton)
        settle(500)
        until(idle, 200)
        settle(1500)
    said = " / ".join(item.text() for item in qgis.utils.iface.messageBar().items())
    note(f"METRIC {name}: Filter left {layer.featureCount()} places, by {len(layer.subsetString())} characters"
         f" ({layer.subsetString()[:80]}); said: {said}")
    if kept:
        check(f"{name}: Filter leaves the places ticked", layer.featureCount() == MANY - 1
              and first not in {feature["id"] for feature in layer.getFeatures()}, layer.featureCount())
        check(f"{name}: which stay ticked", len(listed.getCheckedFeatureIds()) == MANY - 1,
              len(listed.getCheckedFeatureIds()))
    else:
        check(f"{name}: Filter says that they are too many", "more than the 5,000" in said
              and not layer.subsetString(), said)
    qgis.utils.iface.messageBar().clearWidgets()
    layer.setSubsetString("")
    settle(1500)
    with Held(f"{name}: no place ticked", MOST_HELD_TICKS):
        listed.deselect_all("De-select All")
        settle(1500)
    check(f"{name}: nothing is selected on the map", not layer.selectedFeatureCount(), layer.selectedFeatureCount())
    some = [feature.id() for feature in layer.getFeatures() if feature["id"] % 3]
    with Held(f"{name}: two thirds of them selected on the map", MOST_HELD_TICKS):
        layer.selectByIds(some)
        settle(2500)
    check(f"{name}: they are ticked in the list", len(listed.getCheckedFeatureIds()) == len(some),
          (len(listed.getCheckedFeatureIds()), len(some)))
    layer.removeSelection()
    settle(900)


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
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
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    layer = places("places", "GPKG", ".gpkg")
    ticked = [places("ticked_gpkg", "GPKG", ".gpkg", MANY), places("ticked_shp", "ESRI Shapefile", ".shp", MANY),
              places("ticked_memory", None, count=MANY)]
    project.addMapLayers([layer, *ticked])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    settle(2500)
    dock = plugin.app.dockwidget
    modules, pid, _show = steps(dock, layer, ticked[0])
    filtered_file(modules)
    modules.delete(pid)
    for one in ticked:
        several(dock, one, kept=one is ticked[0])
    modules, pid, show = steps(dock, layer, layer)
    cleared(layer, pid, show)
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
    check("watchdog", False, "The recipe exceeded fourteen minutes")
    os._exit(2)


QTimer.singleShot(14 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
