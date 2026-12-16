# -*- coding: utf-8 -*-
"""What the band announces before Filter is what Filter does, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

Choices, relations, distances and the four words of « With the filter already set » are drawn at random (the same ones
at each run), over targets of each kind (GeoPackage, Shapefile, memory; points and polygons) that have no filter, a
filter of the user or the one of an earlier Filter. Each time the number announced for a layer, and the features selected
on the map, are compared with those the layer shows before and after Filter. The same polygons are in a GeoPackage, a
Shapefile and an indexed memory layer: without a distance, Filter keeps the same ones in the three (but for « Exclude »
over a spatial filter). No number at all is a right answer, and is
counted apart: too many would make the rest worthless.
"""
import faulthandler
import json
import os
from pathlib import Path
import random
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the numbers announced before Filter",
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


def make(name, geometry, rows, driver="GPKG"):
    memory = QgsVectorLayer(f"{geometry}?crs=EPSG:2154&field=id:integer&field=type:string(20)", name, "memory")
    features = []
    for wkt, values in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes(list(values))
        if wkt is not None:
            item.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    if driver is None:
        memory.dataProvider().createSpatialIndex()  # a copy of it found nothing in a rectangle
        return memory
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(WORK / (name + {"GPKG": ".gpkg", "ESRI Shapefile": ".shp"}[driver]))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path + ("|layername=" + name if driver == "GPKG" else ""), name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def square(x, y, side):
    return f"(({x} {y},{x + side} {y},{x + side} {y + side},{x} {y + side},{x} {y}))"


def plots():
    """Six plots, the sixth in two parts; around and over them, polygons that touch, hold, cut or equal them."""
    rng, kinds = random.Random(11), ("cafe", "bar", "museum")
    x0, y0 = 650000, 6860000
    sources = [("MULTIPOLYGON(" + square(x0 + (n % 3) * 900, y0 - (n // 3) * 900, 900) + ")", (n + 1, kinds[n % 3]))
               for n in range(5)]
    sources.append((f"MULTIPOLYGON({square(x0 + 1800, y0 - 900, 300)},{square(x0 + 2400, y0 - 900, 300)})", (6, "bar")))
    shapes = []
    for n in range(90):
        side = rng.choice((40, 150, 500, 900, 1000))
        snap = rng.random() < 0.5  # on the edges of the plots: it touches, equals or is held
        x = x0 + (rng.randrange(-1, 4) * 900 if snap else rng.uniform(-900, 3500))
        y = y0 + (rng.randrange(-2, 2) * 900 if snap else rng.uniform(-1900, 1700))
        shapes.append(("MULTIPOLYGON(" + square(x, y, side) + ")", (n + 1, rng.choice(kinds))))
    points = [(f"POINT({x0 + rng.uniform(-400, 3100)} {y0 + rng.uniform(-1300, 1300)})", (n + 1, rng.choice(kinds)))
              for n in range(80)]
    return {"Plots": make("Plots", "MultiPolygon", sources), "Points": make("Points", "Point", points),
            "Shapes": make("Shapes", "MultiPolygon", shapes),
            "File": make("File", "MultiPolygon", shapes, "ESRI Shapefile"),
            "Memory": make("Memory", "MultiPolygon", shapes, None)}


WAYS = ("replace", "refine", "add", "exclude")
RELATIONS = (("Intersect",), ("Intersect",), ("Contain",), ("Are within",), ("Touch",), ("Overlap",), ("Cross",),
             ("Equal",), ("Disjoint",), ("BBOX",), ("Touch", "Equal"), ("Disjoint", "Contain"))
CHOICES = ((1,), (5,), (6,), (1, 2), (1, 5, 6), (2, 3, 4))


def draw(rng):
    return {"choice": rng.choice(CHOICES), "way": rng.choice(WAYS), "relation": rng.choice(RELATIONS),
            "distance": rng.choice((0, 0, 120, 300, -100)), "ends": rng.choice((0, 0, 1, 2)),
            "segments": rng.choice((1, 5, 8)), "centroid": rng.random() < 0.2,
            "before": rng.choice(("nothing", "nothing", "attribute", "filter"))}


def steps(dock, layers):
    native = dock._fm_native
    cards, choice, counts = native.filtering, native.choice, native.counts
    source, targets = layers["Plots"], [layers[name] for name in ("Points", "Shapes", "File", "Memory")]
    require("the cards and the band", cards is not None and cards.on and cards.joined and choice.on)
    combo = dock.checkableComboBoxLayer_filtering_layers_to_filter
    predicates = dock.comboBox_filtering_geometric_predicates
    expression = dock.mFieldExpressionWidget_exploring_custom_selection
    QTest.mouseClick(choice.segments("single_selection").button("custom_selection"), Qt.MouseButton.LeftButton)
    settle(600)
    cards.list.check_all(False)
    wanted = {layer.id() for layer in targets}
    for item in combo._items():
        if combo._item_layer_id(item) in wanted:
            item.setCheckState(Qt.CheckState.Checked)
    combo.checkedItemsChangedEvent()
    cards._use_targets()
    settle(400)
    require("the four targets", set(dock.get_layers_to_filter()) == wanted, dock.get_layers_to_filter())

    def ids(layer):
        return {feature["id"] for feature in layer.getFeatures()}

    def bare():
        for layer in [source] + targets:
            layer.setSubsetString("")
            layer.removeSelection()

    def ask(case):
        for button, on in ((dock.pushButton_checkable_filtering_geometric_predicates, True),
                           (dock.pushButton_checkable_filtering_buffer_value, case["distance"] != 0)):
            button.setChecked(on)
        predicates.deselectAllOptions()  # setCheckedItems adds to what is checked
        predicates.setCheckedItems(list(case["relation"]))
        assert set(predicates.checkedItems()) == set(case["relation"]), predicates.checkedItems()
        dock.mQgsDoubleSpinBox_filtering_buffer_value.setValue(case["distance"])
        dock.comboBox_filtering_buffer_type.setCurrentIndex(case["ends"])
        dock.mQgsSpinBox_filtering_buffer_segments.setValue(case["segments"])
        dock.checkBox_filtering_use_centroids_source_layer.setChecked(case["centroid"])
        cards.choose_way(case["way"])
        expression.setExpression('"id" IN (%s)' % ", ".join(str(number) for number in case["choice"]))
        native.choose_here()
        settle(250)
        counts.schedule()
        until(lambda: not counts._timer.isActive() and counts._answered == counts._key and idle(), 15)
        settle(250)

    def filter_now():
        dock.pushButton_action_filter.click()
        settle(250)
        until(idle, 60)
        settle(400)

    rng = random.Random(int(os.environ.get("FM_COUNTS_SEED", "3")))
    asked = told = 0
    silent, wrong, picked, apart = {}, [], [], []
    for turn in range(int(os.environ.get("FM_COUNTS_TURNS", "90"))):
        case = draw(rng)
        bare()
        if case["before"] == "attribute":
            for layer in targets:
                layer.setSubsetString("\"type\" = 'cafe'")
        elif case["before"] == "filter":
            ask(dict(case, choice=(2,), relation=("Intersect",), distance=0, way="replace", centroid=False))
            filter_now()
            source.setSubsetString("")
        ask(case)
        before = {layer.name(): ids(layer) for layer in targets}
        found = {layer.name(): counts._found.get(layer.id()) for layer in targets}
        marked = {layer.name(): {feature["id"] for feature in layer.selectedFeatures()} for layer in targets}
        filter_now()
        kept = {layer.name(): ids(layer) for layer in targets}
        # « Exclude » over a spatial filter starts from the whole layer in a database and from the filter in a file (the
        # rule of 2026-11-12 is for the subsets that hold a spatial predicate; a list of keys holds none): left out.
        ruled = case["way"] == "exclude" and case["before"] == "filter"
        if case["distance"] == 0 and not ruled and not kept["Shapes"] == kept["File"] == kept["Memory"]:
            apart.append((turn, {name: len(numbers) for name, numbers in kept.items()}, case))
        for layer in targets:
            name, after, match = layer.name(), ids(layer), found[layer.name()]
            asked += 1
            if match is None or match.count is None:
                key = (name, "+".join(case["relation"]), case["distance"] < 0, case["centroid"])
                silent[key] = silent.get(key, 0) + 1
                continue
            told += 1
            chosen = len(match.ids)
            right = {"replace": len(after), "refine": len(after), "add": len(after - before[name]) + chosen,
                     "exclude": len(before[name] - after)}[case["way"]]
            if right != match.count:
                wrong.append((turn, name, match.count, right, len(before[name]), len(after), case, layer.subsetString()[:90]))
            on_map = {"replace": before[name] & after, "refine": after, "add": marked[name],
                      "exclude": before[name] - after}[case["way"]]
            if marked[name] != on_map:
                picked.append((turn, name, len(marked[name]), len(on_map), case))
    print("COUNTS", json.dumps({"asked": asked, "told": told, "wrong": len(wrong), "picked": len(picked),
                                "apart": len(apart)}), flush=True)
    for line in wrong[:40]:
        print("WRONG", line, flush=True)
    for line in picked[:20]:
        print("PICKED", line, flush=True)
    for line in apart[:20]:
        print("APART", line, flush=True)
    for key, times in sorted(silent.items(), key=lambda pair: -pair[1])[:30]:
        print("SILENT", key, times, flush=True)
    check("every number announced is the one Filter gives", told and not wrong, wrong[:6])
    check("the same polygons are kept in a GeoPackage, a Shapefile and a memory layer", not apart, apart[:6])
    check("the features selected on the map are those Filter acts on", not picked, picked[:6])
    check("most choices get their number", told >= asked * 0.6, (asked, told))


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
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
    layers = plots()
    for layer in reversed(list(layers.values())):
        project.addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(layers["Plots"])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    steps(dock, layers)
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
    check("watchdog", False, "The recipe exceeded twelve minutes")
    os._exit(2)


QTimer.singleShot(12 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
