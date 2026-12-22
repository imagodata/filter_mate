"""Filter, Unfilter and Undo with the panels window open, in the complete plugin, run by QGIS with --code (audit of
21/12/2026).

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Four
layers of 48 points a kilometre apart, at the same places in each (24 cafe, 12 bar, 8 museum, 4 atm): « within 150 m »
of a point is the point of the same number in the other layers.

What it holds:

- the bar of the dock serves what the dock shows: with the panels in the window, on its page, in columns, the window
  reduced and shown again, it serves no panel of the window and its buttons stay in the dock;
- a duo « around » (a chart above, the layers around by the distance below) filters the layers around by the choice of
  the moment, from the bar of the dock and from the banner of the window alike.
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSettings, Qt, QTimer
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the actions of the dock and of the panels window",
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


def places(name, file):
    """48 points a kilometre apart, at the same places in every layer."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for _index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, number % 2])
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number * 1000, 6860000)))
            features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{file}.gpkg")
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
    layers = {}
    for name, file in (("Aménités", "amenites"), ("Tourisme", "tourisme"), ("Bâtiments", "batiments"),
                       ("Routes", "routes")):
        layers[file] = places(name, file)
        project.addMapLayer(layers[file])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections, panels = dock._fm_modules, dock._fm_sections, dock._fm_panels
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    from filter_mate.ui.layout.action_context import active_module_id
    view, main_window = sections.view, qgis.utils.iface.mainWindow()
    main_window.resize(1580, 960)
    main_window.resizeDocks([dock], [460], Qt.Orientation.Horizontal)
    qgis.utils.iface.setActiveLayer(layers["amenites"])
    settle(900)
    actions = [getattr(dock, f"pushButton_action_{name}") for name in ("filter", "undo_filter", "redo_filter",
                                                                       "unfilter")]

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    def shown():
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def held():
        return store.read_modules(project)

    def rows_of(module_id):
        return next(module for module in held() if module["id"] == module_id)["rows"]

    def left():
        return {layer.name(): layer.featureCount() for layer in layers.values()}

    def over():
        return until(lambda: idle() and not modules._duos.running and not modules.working(), 60)

    def press(name):
        QTest.mouseClick(getattr(dock, f"pushButton_action_{name}"), Qt.MouseButton.LeftButton)
        settle(200)
        over()
        settle(900)

    def served(holder):
        """The panel the bar of the dock serves, and whether its four buttons are in the dock."""
        return active_module_id(dock), [button.window() is not holder and dock.isAncestorOf(button)
                                        for button in actions]

    # --- the bar of the dock serves what the dock shows -----------------------------------------------------------
    # Each column of the window that showed became the panel the bar of the dock serves: Filter, Unfilter and Undo of
    # the dock went to a panel of the window, while the dock showed EXPLORING above FILTERING.
    columns = [modules.create(f"Colonne {n}", place="top", widget=dict(
        kind="stat", layer=layers["routes"].id(), aggregate="count", title="Nombre")) for n in (1, 2)]
    settle(900)
    editor = dock._fm_layout_editor
    if editor.editing:
        editor.finish()
        settle(400)
    sections.open_section("exploring")
    settle(600)
    require("EXPLORING above FILTERING: the bar of the dock serves no panel",
            shown() == ("exploring", "filtering") and active_module_id(dock) is None, (shown(), active_module_id(dock)))
    panels.all_to_window()
    settle(1500)
    holder = panels._panels_window
    require("the two panels are in the window", holder is not None and len(panels.windowed()) == 2, panels.windowed())
    check("the panels in the window, on its page: the bar of the dock serves none of them, its buttons in the dock",
          holder.board.active and served(holder) == (None, [True] * 4) and shown() == ("exploring", "filtering"),
          (holder.board.active, served(holder), shown()))
    holder.layout_buttons["columns"].click()
    settle(1200)
    check("in columns, each column shown: the same", served(holder) == (None, [True] * 4)
          and shown() == ("exploring", "filtering"), (served(holder), shown()))
    shot("01_columns_window.png", holder)
    shot("01_columns_dock.png")
    holder.showMinimized()
    settle(800)
    holder.showNormal()
    settle(1200)
    check("the window reduced and shown again: the same", served(holder) == (None, [True] * 4), served(holder))
    QTest.mouseClick(modules.tab(columns[1]), Qt.MouseButton.LeftButton, pos=QPoint(12, 12))
    settle(600)
    check("a click in a column of the window: the same", served(holder) == (None, [True] * 4), served(holder))
    holder.layout_buttons["grid"].click()
    settle(600)
    panels.attach_all()
    settle(1200)
    sections.open_section(model.section_key(columns[0]))
    settle(600)
    check("back in the dock and open there, a panel has the bar again", active_module_id(dock) == columns[0],
          (active_module_id(dock), shown()))
    for module_id in columns:
        modules.delete(module_id)
        settle(400)
    until(lambda: idle() and not held(), 20)
    sections.open_section("exploring")
    settle(600)

    # --- a duo « around », filtered from the dock then from the banner of the window ---------------------------------
    # The banner ran each panel alone (ModulesController.run): the spatial filter below kept the layers around on the
    # choice of before, and the band said they followed.
    QTest.mouseClick(view.row._create, Qt.MouseButton.LeftButton)  # « + »: its menu, then the proposed panels
    settle(300)
    menu = modules.create_menu._menu
    menu.close()
    next(item for item in menu.actions() if item.objectName() == "action_create_proposed").trigger()
    until(lambda: modules.ready.page is not None and (modules.ready.page.cards or not modules.ready.showing()), 15)
    settle(500)
    page = modules.ready.page
    require("« + » offers what is around the active layer", bool(page.cards))
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    forms = {str(radio.property("fm_form")): radio for radio in page.forms}
    QTest.mouseClick(forms["duo"], Qt.MouseButton.LeftButton, pos=QPoint(8, forms["duo"].height() // 2))
    settle(200)
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    duos = model.duos(held())
    require("a duo is made", len(duos) == 1, [(m["title"], m["place"]) for m in held()])
    upper, lower = next(iter(duos.items()))
    spatial = next((row for row in rows_of(lower) if row["kind"] == "spatial"), None)
    require("its panel below filters the layers around by the distance", spatial is not None,
            [(row["kind"], row.get("title")) for row in rows_of(lower)])
    listing = modules.tab(lower).control(spatial["id"]).targets
    listed = listing.model()
    names = [listed.item(n).text() for n in range(listed.rowCount())]
    listing.showPopup()
    settle(500)
    around = (layers["tourisme"], layers["batiments"])
    for each in around:
        box = listing.view().visualRect(listed.index(names.index(each.name()), 0))
        QTest.mouseClick(listing.view().viewport(), Qt.MouseButton.LeftButton,
                         pos=QPoint(box.left() + 8, box.center().y()))
        settle(200)
    listing.hidePopup()
    settle(900)
    spatial = next(row for row in rows_of(lower) if row["kind"] == "spatial")
    require("two layers around are ticked", sorted(target.get("layer_id") for target in spatial["targets"])
            == sorted(layer.id() for layer in around), spatial["targets"])
    direct = modules.direct()
    if direct[1]:
        modules.set_direct(False)
        settle(600)

    def bar(value):
        row = next(row for row in rows_of(upper) if row["kind"] == "chart")
        chart = modules.tab(upper).control(row["id"]).chart
        until(lambda: any(item["value"] == value for item in chart.bars), 10)
        index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(900)

    def kept():
        return [layer.featureCount() for layer in around]

    sections.open_section(model.section_key(upper))
    settle(600)
    bar("cafe")
    press("filter")
    first = kept()
    bar("bar")
    press("filter")
    check("in the dock, Filter after each choice: the layers around follow, 24 then 12", (first, kept())
          == ([24, 24], [12, 12]), (first, kept(), left()))
    shot("02_dock_bar.png")
    moved = [panels.to_window(model.section_key(name)) for name in (upper, lower)]
    settle(1500)
    holder = panels._panels_window
    holder.setGeometry(QRect(0, 0, 1500, 850))
    settle(1200)
    require("the duo is in the window, on its page", all(moved) and holder.board.active, (moved, panels.windowed()))
    bar("museum")
    holder.action_buttons["filter"].click()
    settle(300)
    over()
    settle(1500)
    check("in the window, Filter of the banner after another choice: the layers around follow, 8", kept() == [8, 8],
          (kept(), left()))
    shot("03_window_museum.png", holder)
    bar("atm")
    holder.action_buttons["filter"].click()
    settle(300)
    over()
    settle(1500)
    check("and again: 4", kept() == [4, 4], (kept(), left()))
    check("the bar of the dock serves no panel meanwhile", active_module_id(dock) is None, active_module_id(dock))
    holder.action_buttons["unfilter"].click()
    settle(300)
    over()
    settle(1500)
    # As the button of the dock (core/modules/ready_duos.py, ``_around``): the active layer; the layers around keep the
    # distance of the last choice until the duo is unfiltered
    check("Unfilter of the banner takes the active layer back, as the button of the dock",
          layers["amenites"].featureCount() == 48, left())
    modules.act(upper, "unfilter")
    settle(300)
    over()
    settle(900)
    check("the duo unfiltered: every layer whole again", set(left().values()) == {48}, left())
    panels.attach_all()
    settle(1500)
    modules.set_direct(direct[1])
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
