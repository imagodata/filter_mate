"""The row of tabs of the dock, one tab for each duo of panels, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- the two rails give place to one row: AGENT first and always there, a tab for each duo, EXPORTING, the list, « + »;
- a tab opens both its panels; a line names each half and folds it;
- AGENT stands above the panel of the duo or takes the dock, and the panels come back; EXPORTING takes the dock;
- the band over the splitter says the criteria of the duo and what they keep; a cross takes one back, « Clear » all;
- the bar has one written button, Filter, or Export while EXPORTING is open;
- with fourteen panels and a narrow dock, the open tab keeps its name and the others are in the list;
- the two rails come back with APP.DOCKWIDGET.SECTION_HEADERS at « rails ».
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the row of tabs of the dock",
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
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    view = sections.view

    def shown():
        """(open above, open below) in the dock, as the user sees them."""
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def click(key):
        """The button of ``key`` in the row, or its entry in the list when it has no room there."""
        chip = view.row.chip(key)
        if chip is not None and not chip.isHidden():
            QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        else:
            menu = view.row.more_menu()
            next(action for action in menu.actions() if action.objectName() == "action_duo_" + key).trigger()
            menu.deleteLater()
        settle(300)
        agent_there(f"after {key}")

    def agent_there(where):
        """The button of AGENT is the first of the row, whatever is open."""
        chip = view.row.chip("agent")
        check(f"AGENT is there {where}", chip is not None and chip.isVisible() and chip.x() <= 1
              and view.row.rect().contains(chip.geometry()), chip and chip.geometry())

    def lines():
        """What the two lines say: ``(key, open)`` above and below, None for a line not shown."""
        return tuple((line.key(), line.is_open()) if line.isVisible() else None
                     for line in (view.upper_line, view.lower_line))

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", export="pushButton_action_export",
                undo="pushButton_action_undo_filter", redo="pushButton_action_redo_filter",
                compare="pushButton_action_compare", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(700)

    def chosen():
        return sorted(feature["id"] for feature in layer.selectedFeatures())

    def tick(*names):
        """The list of the panel below, ``names`` alone ticked."""
        listed = modules.tab(below).control(next(row["id"] for row in store.read_modules(project)[0]["rows"]
                                                 if row["kind"] == "values"))
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            item.setCheckState(Qt.CheckState.Checked if item.text() in names else Qt.CheckState.Unchecked)
        listed.flush()
        settle(800)

    # --- the duo of FilterMate --------------------------------------------------------------------------------------
    agent_there("at the start")
    check("the row is there, the rails are not", view.on and view.row.isVisible() and not sections.top_rail.isVisible()
          and not sections.bottom_rail.isVisible(), (view.on, view.row.isVisible()))
    shot("00_start.png")
    click("exploring")
    check("the first tab opens EXPLORING and FILTERING", shown() == ("exploring", "filtering"), shown())
    check("each half has its line", lines() == (("exploring", True), ("filtering", True)), lines())
    check("no band of criteria: EXPLORING has its strip", view.band.isHidden())
    area = sections._pages["filtering"].parentWidget().parentWidget()
    check("FILTERING is whole, without a scroll bar", not area.verticalScrollBar().isVisible()
          and not area.horizontalScrollBar().isVisible(), (sections._splitter.sizes(), area.size()))
    check("Filter is written at the left of the bar", bar["filter"].text() != "" and bar["filter"].x() < 20
          and bar["export"].width() == 0 and bar["undo"].x() > bar["filter"].geometry().right() + 20,
          (bar["filter"].text(), bar["filter"].geometry(), bar["export"].geometry(), bar["undo"].geometry()))
    shot("01_native.png")

    # --- a duo ------------------------------------------------------------------------------------------------------
    below = modules.create("Quality", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    modules.save_widget(below, dict(kind="chart", layer=layer.id(), field="type", shape="bars", title="Bars"))
    b = model.section_key(below)
    settle(600)
    check("a panel alone below takes the dock", shown() == (None, b) and lines() == (None, (b, True)),
          (shown(), lines()))
    shot("02_alone.png")
    above = modules.create("Places", place="top", mate=below, widget=dict(
        kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    modules.save_widget(above, dict(kind="range", layer=layer.id(), field="stars", title="Stars"))
    a = model.section_key(above)
    settle(800)
    check("a duo is one tab, under the name of its upper panel", view.row.chip(a).text() == "Places"
          and view.row.chip(b) is None, (view.row.chip(a).text(), view.row.sections()))
    click("exploring")
    click(a)
    check("a click on it opens both", shown() == (a, b) and lines() == ((a, True), (b, True)), (shown(), lines()))
    check("the band says that nothing is chosen", view.band.isVisible() and not view.band.criteria(),
          (view.band.isVisible(), view.band.criteria()))
    shot("03_duo.png")
    tick("cafe", "bar")
    check("a choice is a criterion", [text for _key, _row, text in view.band.criteria()] == ["cafe, bar"]
          or len(view.band.criteria()) == 1, view.band.criteria())
    check("the band counts what it selects", "36" in view.band.figures.text(), view.band.figures.text())
    check("the tab has the number", view.row.chip(a).count() == 1, view.row.chip(a).count())
    shot("04_chosen.png")
    press("filter")
    check("filtered, the band says what is shown", layer.featureCount() == 36 and "36" in view.band.figures.text()
          and view.band.figures.text().startswith("Shown"), (layer.featureCount(), view.band.figures.text()))
    ranged = modules.tab(above).control(next(row["id"] for row in store.read_modules(project)[1]["rows"]
                                             if row["kind"] == "range"))
    ranged.low.setValue(13)
    ranged.flush()
    settle(800)
    check("the criteria of both panels are in one band", len(view.band.criteria()) == 2, view.band.criteria())
    shot("05_two_criteria.png")
    chips = [chip for chip in view.band._chips if not chip.isHidden()]
    check("each has its cross", len(chips) == 2, len(chips))
    QTest.mouseClick(chips[0], Qt.MouseButton.LeftButton)
    settle(800)
    check("a cross takes its criterion back", len(view.band.criteria()) == 1, view.band.criteria())
    press("filter")
    QTest.mouseClick(view.band._clear, Qt.MouseButton.LeftButton)
    settle(1200)
    check("« Clear » takes back the choices and the filter", not view.band.criteria() and layer.subsetString() == "",
          (view.band.criteria(), layer.subsetString()))
    press("undo")
    check("in one step of Undo", len(view.band.criteria()) == 1 and layer.subsetString() != "",
          (view.band.criteria(), layer.subsetString()))
    press("unfilter")
    check("Unfilter leaves the choices, selected on the map again", layer.subsetString() == "" and len(chosen()) == 36
          and "36" in view.band.figures.text(), (layer.subsetString(), chosen(), view.band.figures.text()))

    # --- the halves -------------------------------------------------------------------------------------------------
    QTest.mouseClick(view.upper_line.fold_button, Qt.MouseButton.LeftButton)
    settle(400)
    check("the arrow folds the upper half, its line stays", shown() == (None, b) and lines() == ((a, False), (b, True)),
          (shown(), lines()))
    shot("06_folded.png")
    QTest.mouseClick(view.upper_line.fold_button, Qt.MouseButton.LeftButton)
    settle(400)
    check("and opens it again", shown() == (a, b), shown())
    QTest.mouseClick(view.lower_line.fold_button, Qt.MouseButton.LeftButton)
    settle(400)
    check("the lower half folds too", shown() == (a, None) and lines() == ((a, True), (b, False)), (shown(), lines()))
    check("the bar still serves the duo", bar["filter"].isEnabled(), modules.active_id())
    shot("07_folded_below.png")
    click(a)
    check("a click on the open tab opens both again", shown() == (a, b), shown())

    # --- AGENT ------------------------------------------------------------------------------------------------------
    click("agent")
    check("AGENT opens above the panel", shown() == ("agent", b) and lines() == (("agent", True), (b, True)),
          (shown(), lines()))
    shot("08_agent_above.png")
    check("the bar still filters by the criteria in view", bar["filter"].isEnabled() and modules.active_id() == below,
          (bar["filter"].isEnabled(), modules.active_id()))
    press("filter")
    check("Filter under AGENT", layer.subsetString() != "" and shown() == ("agent", b), (layer.subsetString(), shown()))
    press("undo")
    check("and Undo takes it back", layer.subsetString() == "", layer.subsetString())
    QTest.mouseClick(view.upper_line.whole, Qt.MouseButton.LeftButton)
    settle(500)
    check("or on the whole dock", shown() == ("agent", None) and lines() == (("agent", True), None),
          (shown(), lines()))
    check("with its criteria in view, and Filter", view.band.isVisible() and bar["filter"].isEnabled(),
          (view.band.isVisible(), bar["filter"].isEnabled()))
    check("the tab to come back to has its name", view.row.chip(a).isVisible() and view.row.chip(a).text() == "Places",
          view.row.chip(a).text())
    shot("09_agent_whole.png")
    QTest.mouseClick(view.upper_line.above, Qt.MouseButton.LeftButton)
    settle(500)
    check("and above the panel again", shown() == ("agent", b), shown())
    QTest.mouseClick(view.upper_line.close_button, Qt.MouseButton.LeftButton)
    settle(500)
    check("its cross gives the duo back", shown() == (a, b), shown())
    click("agent")
    click("agent")
    check("so does its button", shown() == (a, b), shown())
    click("exploring")
    click("agent")
    check("over the duo of FilterMate, AGENT takes the dock", shown() == ("agent", None), shown())
    shot("10_agent_native.png")
    QTest.mouseClick(view.upper_line.above, Qt.MouseButton.LeftButton)
    settle(500)
    check("or stands above FILTERING", shown() == ("agent", "filtering"), shown())
    shot("11_agent_filtering.png")

    # --- EXPORTING and CONFIGURATION --------------------------------------------------------------------------------
    click("exporting")
    check("EXPORTING takes the dock", shown() == (None, "exporting") and lines() == (None, ("exporting", True)),
          (shown(), lines()))
    check("and the bar says Export", bar["export"].width() > 60 and bar["filter"].width() == 0
          and bar["export"].text() != "", (bar["export"].geometry(), bar["filter"].geometry()))
    shot("12_exporting.png")
    click("exporting")
    check("a second click gives the duo back", shown() == ("exploring", "filtering"), shown())
    click("agent")
    click("exporting")
    check("from AGENT on the whole dock too", shown() == (None, "exporting"), shown())
    click("configuration")
    check("CONFIGURATION opens from the list and shows in the row", shown() == (None, "configuration")
          and view.row.chip("configuration").isVisible(), shown())
    shot("13_configuration.png")
    click(a)
    check("a tab gives the panels back", shown() == (a, b), shown())

    # --- many panels, a narrow dock ---------------------------------------------------------------------------------
    for number in range(12):
        modules.create(f"Panel of widgets {number}", place="top" if number % 2 else "bottom",
                       widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    settle(800)
    width = dock.width()
    last = model.section_key(store.read_modules(project)[-1]["id"])
    check("the open tab has its name, with fourteen panels", view.row.chip(last).isVisible()
          and view.row.chip(last).text() != "", view.row.chip(last).text())
    menu = view.row.more_menu()
    listed = [action.objectName() for action in menu.actions() if action.objectName()]
    check("every panel is in the list", len(listed) == len(view.listed()) + 1, listed)
    menu.deleteLater()
    shot("14_many.png")
    window = qgis.utils.iface.mainWindow()
    window.resizeDocks([dock], [300], Qt.Orientation.Horizontal)
    settle(600)
    inside = [chip for chip in view.row._chips.values() if chip.isVisible()] + [view.row._more, view.row._create]
    check("narrow, nothing of the row is cut", all(view.row.rect().contains(chip.geometry()) for chip in inside),
          (dock.width(), view.row.width(), [chip.geometry() for chip in inside]))
    check("the dock takes no more width", dock.width() <= max(width, 420), (width, dock.width()))
    shot("15_narrow.png")
    click(a)
    tick("cafe")
    shot("16_narrow_duo.png")
    click("exploring")
    shot("17_narrow_native.png")

    # --- the two rails ----------------------------------------------------------------------------------------------
    sections.set_headers("rails")
    settle(600)
    check("the two rails come back when asked", sections.top_rail.isVisible() and sections.bottom_rail.isVisible()
          and not view.row.isVisible() and not view.upper_line.isVisible() and not view.band.isVisible())
    check("with the buttons of the bar as they were", bar["filter"].text() == "" and bar["export"].width() > 0
          and bar["filter"].width() == bar["undo"].width(), [button.geometry() for button in bar.values()])
    shot("18_rails.png")
    sections.set_headers("stacked")
    settle(600)
    shot("19_stacked.png")
    sections.set_headers("rail")
    settle(600)
    check("and the row again", view.row.isVisible() and not sections.top_rail.isVisible()
          and bar["filter"].text() != "")
    shot("20_back.png")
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
