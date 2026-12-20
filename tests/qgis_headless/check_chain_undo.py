"""The chain of the splitter and the entry of the list of the row, answered by Simon on 18/12/2026, in the complete
plugin, run by QGIS with --code.

Same harness as check_panels_apart.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Two duos,
« Shops » over « Shop types » and « Trees » over « Tree species ».

What it holds:

- the entry of the list is « Choose the upper and the lower panels separately », checked with the two rows; it parts
  the halves and puts them together again, and links nothing, even with two panels of two duos in view;
- the chain closed on two panels of two duos links them, and the upper panel says « Duo undone: … » for each duo it
  undid, with « Undo »; Undo gives back the two duos; the line goes;
- Undo once the duos changed again says so and changes nothing; the line goes by itself.

Every text is compared through QCoreApplication.translate: the bench passes in French and in English.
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the chain and the entry of the list (18/12/2026)",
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


def places(name, kinds):
    """A GeoPackage of 48 points: a type (the names of ``kinds``, 24, 12, 8 and 4 of each), stars 1 to 48."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer", name,
                            "memory")
    features, number = [], 0
    for kind, count in zip(kinds, (24, 12, 8, 4)):
        for _index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number])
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
    shops, trees = places("shops", ("cafe", "bar", "museum", "atm")), places("trees", ("oak", "pine", "elm", "ash"))
    project.addMapLayers([shops, trees])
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
    from filter_mate.ui.widgets.panel_footer import FOOTER_NAME
    from filter_mate.ui.widgets.undo_line import ACTIONS_NAME, shown_line
    from qgis.PyQt.QtWidgets import QWidget
    view, chain = sections.view, sections.view.chain

    def tr(context, text):
        return QCoreApplication.translate(context, text)

    def shown():
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def click(key, row=None):
        row = row or (view.lower_row if view.lower_row.isVisible() and view.lower_row.chip(key) is not None
                      else view.row)
        chip = row.chip(key)
        if chip is not None and not chip.isHidden():
            QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        else:
            menu = row.more_menu()
            next(action for action in menu.actions() if action.objectName() == "action_duo_" + key).trigger()
            menu.deleteLater()
        settle(400)

    def entry():
        """(the list of the row, its entry for the two halves)"""
        menu = view.row.more_menu()
        return menu, next((action for action in menu.actions() if action.objectName() == "action_duo_chain"), None)

    def duos():
        return model.duos(store.read_modules(project))

    def in_sight(line, tab):
        """The whole line shows: in the area its panel scrolls in, over the foot of the panel, never under it."""
        seen = line.visibleRegion().boundingRect()
        footer, actions = (tab.findChild(QWidget, name, Qt.FindChildOption.FindDirectChildrenOnly)
                           for name in (FOOTER_NAME, ACTIONS_NAME))
        clear = footer is None or not footer.isVisible() or line.geometry().bottom() < footer.y()
        free = actions is None or not actions.isVisible() or not line.geometry().intersects(actions.geometry())
        return seen.height() >= line.height() - 1 and seen.width() >= line.width() - 1 and clear and free

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    ids = {}
    for name, place, layer, mate in (("Shop types", "bottom", shops, ""), ("Shops", "top", shops, "Shop types"),
                                     ("Tree species", "bottom", trees, ""), ("Trees", "top", trees, "Tree species")):
        kind = dict(kind="values", layer=layer.id(), field="type", title="Types") if place == "bottom" else dict(
            kind="stat", layer=layer.id(), aggregate="count", title="Count")
        ids[name] = modules.create(name, place=place, mate=ids.get(mate, ""), widget=kind)
    shop_types, the_shops, species, the_trees = (model.section_key(ids[name]) for name in
                                                 ("Shop types", "Shops", "Tree species", "Trees"))
    two = {ids["Shops"]: ids["Shop types"], ids["Trees"]: ids["Tree species"]}
    settle(800)
    if view.apart:
        view.set_apart(False)
        settle(400)
    click(the_shops)
    require("two duos, one row", duos() == two and shown() == (the_shops, shop_types) and not view.apart,
            (duos(), shown(), view.apart))

    # --- the entry of the list --------------------------------------------------------------------------------------
    menu, action = entry()
    check("the list has « Choose the upper and the lower panels separately », unchecked with one row",
          action is not None and action.text() == tr("DockChrome", "Choose the upper and the lower panels separately")
          and not action.isChecked(), action.text() if action is not None else None)
    action.trigger()
    menu.deleteLater()
    settle(500)
    check("checked, each half has its row, the same panels in view", view.apart and view.lower_row.isVisible()
          and shown() == (the_shops, shop_types), (view.apart, shown()))
    click(species, view.lower_row)
    check("two panels of two duos in view", shown() == (the_shops, species), shown())
    shot("01_two_duos_apart.png")
    menu, action = entry()
    check("the entry is checked with the two rows", action is not None and action.isChecked())
    action.trigger()
    menu.deleteLater()
    settle(600)
    check("unchecked, one row again", not view.apart and not view.lower_row.isVisible(), view.apart)
    check("and nothing is linked: the two duos are as they were", duos() == two, duos())
    shot("02_one_row_nothing_linked.png")

    # --- the chain undoes two duos: « Duo undone », Undo --------------------------------------------------------------
    menu, action = entry()
    action.trigger()
    menu.deleteLater()
    settle(500)
    if shown()[0] != the_shops:  # a click on the tab already open would fold its half
        click(the_shops, view.row)
    if shown()[1] != species:
        click(species, view.lower_row)
    require("Shops above, Tree species below, apart", view.apart and shown() == (the_shops, species),
            (view.apart, shown()))
    QTest.mouseClick(chain, Qt.MouseButton.LeftButton)
    settle(700)
    check("the chain links the two panels in view", duos() == {ids["Shops"]: ids["Tree species"]}, duos())
    tab = modules.tab(ids["Shops"])
    line = shown_line(tab)
    said = " ".join(tr("Modules", "Duo undone: “{upper}” and “{lower}”.").format(upper=upper, lower=lower)
                    for upper, lower in (("Shops", "Shop types"), ("Trees", "Tree species")))
    check("the panel above says the two duos undone", line is not None and line.isVisible() and line.text() == said,
          line.text() if line is not None else None)
    check("with « Undo »", line is not None and line.button.isVisible()
          and line.button.text() == tr("UndoLine", "Undo"))
    check("at the foot of what shows of the panel, right of its margin of actions, in sight", line is not None
          and in_sight(line, tab) and line.geometry().right() >= tab.width() - 10,
          (line.geometry() if line else None, tab.size()))
    shot("03_duo_undone.png")
    QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
    settle(700)
    check("Undo gives back the two duos", duos() == two, duos())
    check("and the line goes", shown_line(tab) is None)
    check("the panels in view stay", shown() == (the_shops, species), shown())
    check("and each half has its row again, as before the chain", view.apart and view.lower_row.isVisible(),
          (view.apart, view.lower_row.isVisible()))
    shot("04_undone.png")

    # --- Undo once the duos changed again ---------------------------------------------------------------------------
    QTest.mouseClick(chain, Qt.MouseButton.LeftButton)
    settle(700)
    line = shown_line(modules.tab(ids["Shops"]))
    require("linked again, the line again", line is not None and duos() == {ids["Shops"]: ids["Tree species"]})
    modules.set_mate(ids["Shops"], "")  # another change, made from the panel that shows: its line stays
    settle(600)
    require("the duos changed, the line still there", duos() != {ids["Shops"]: ids["Tree species"]} and line.offers(),
            duos())
    changed = duos()
    QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
    settle(500)
    check("Undo after another change says so", line.text() == tr("Modules", "Nothing to undo: the duos changed since.")
          and not line.button.isVisible(), line.text())
    check("and changes nothing", duos() == changed, duos())
    shot("05_nothing_to_undo.png")
    check("the line goes by itself", until(lambda: shown_line(modules.tab(ids["Shops"])) is None, 12))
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
