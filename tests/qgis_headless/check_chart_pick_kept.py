"""The bar a chart applied stays through the next Filtrer (19/12/2026), in the complete plugin, run by QGIS with
--code.

Same harness as check_panel_twins.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). A duo
« Arbres » over « Quality »: a range of the stars of the trees and a chart of their types.

What it holds: the range filters from 40; the bar « ash » clicked, Filtrer applies it too; the range moved to 44,
Filtrer keeps the bar shown and its condition in the filter; Filtrer once more keeps both. Before, a pass first wrote
the layer without the conditions of its panel, QGIS emptied the selection, the bar went from the chart, and the next
Filtrer took it out of the filter without a word.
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the bar a chart applied, through the next Filtrer (19/12/2026)",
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
    trees = places("trees", ("oak", "pine", "elm", "ash"))
    project.addMapLayers([trees])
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
        settle(500)

    def held():
        return store.read_modules(project)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    filter_button = dock.pushButton_action_filter

    def press_filter():
        QTest.mouseClick(filter_button, Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules.working(), 30)
        settle(700)

    def bar(module_id, title, value):
        """The bar ``value`` of the chart ``title`` of ``module_id`` clicked."""
        row = next(row for row in modules.tab(module_id).widgets() if row["title"] == title)
        chart = modules.tab(module_id).control(row["id"]).chart
        require(f"the bars of {title}", until(lambda: any(item["value"] == value for item in chart.bars), 10),
                chart.bars)
        index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(1200)

    def low(module_id, layer, value):
        """The lower bound of the range of ``module_id`` on ``layer``."""
        module = next(module for module in held() if module["id"] == module_id)
        row = next(row for row in module["rows"] if row["kind"] == "range" and row["layer_id"] == layer.id())
        ranged = modules.tab(module_id).control(row["id"])
        ranged.low.setValue(value)
        ranged.flush()
        settle(800)

    def told(module_id, when):
        """What the panel shows and holds of its chart, and the filter of the trees."""
        tab = modules.tab(module_id)
        rows = next(module for module in held() if module["id"] == module_id)["rows"]
        from filter_mate.ui.controllers.panel_criteria import PanelCriteria
        crit = [item[1] for item in PanelCriteria(modules).every().get(model.section_key(module_id), ())]
        print(when, "| picks:", tab.picks() if tab is not None else None, "| applied:",
              [row.get("applied_pick") for row in rows if row["kind"] == "chart"], "| criteria:", crit,
              "| trees:", trees.subsetString(), flush=True)
        return crit

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    ids = {}
    for name, place, made in (
            ("Quality", "bottom", dict(kind="stat", layer=trees.id(), aggregate="count", title="Count")),
            ("Arbres", "top", dict(kind="range", layer=trees.id(), field="stars", title="Trees"))):
        mate = {"Arbres": ids.get("Quality", "")}.get(name, "")
        ids[name] = modules.create(name, place=place, mate=mate, widget=made)
        settle(500)
    arbres = ids["Arbres"]
    modules.save_widget(arbres, dict(kind="chart", layer=trees.id(), field="type", shape="bars", title="Kinds"))
    settle(800)
    if view.apart:
        view.set_apart(False)
        settle(400)
    click(model.section_key(arbres))
    print("step range 40", flush=True)
    low(arbres, trees, 40)
    print("step filter 1", flush=True)
    press_filter()
    check("range filtered", trees.featureCount() == 9, trees.subsetString())
    print("step bar ash", flush=True)
    bar(arbres, "Kinds", "ash")
    told(arbres, "bar clicked")
    print("step filter 2", flush=True)
    press_filter()
    told(arbres, "bar filtered")
    check("a bar clicked filters too", trees.featureCount() == 4, trees.subsetString())
    print("step range 44", flush=True)
    low(arbres, trees, 44)
    told(arbres, "range moved")
    shot("a_range_moved.png")
    print("step filter 3", flush=True)
    press_filter()
    band = told(arbres, "filtered again")
    shot("b_filtered_again.png")
    check("the band still says the bar", "ash" in band, band)
    check("the bar stays chosen after Filter", bool(modules.tab(arbres).picks()), modules.tab(arbres).picks())
    check("and its filter stays", "'ash'" in trees.subsetString(), trees.subsetString())
    print("step filter 4", flush=True)
    press_filter()
    told(arbres, "filtered a third time")
    check("the bar still there at the next Filter", "'ash'" in trees.subsetString() and bool(modules.tab(arbres).picks()),
          (trees.subsetString(), modules.tab(arbres).picks()))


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
