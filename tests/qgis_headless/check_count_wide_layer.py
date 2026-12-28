"""A distance around features of a layer of a continent, in degrees: what is said, what Filter keeps, what is told of it.

Same harness as check_count_distance.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

27/12/2026: the distance around a feature of a layer wider than 12° was drawn in EPSG:3857: 150 m were 106 m at
Grenoble, 75 m at Oslo, and nothing said so.

What it holds, for towns from Lisbon to Auckland and shops 20 to 260 m around each one, all in EPSG:4326:

- one town, or two of a region: the card says, for a GeoPackage, a Shapefile and a memory layer, what Filter leaves,
  which is what is within 150 m on the ellipsoid;
- two ends of Europe, in one zone all the same (150 m are 146 m at Lisbon), then the two ends of the Earth, in
  EPSG:3857: the numbers said are those Filter leaves, « ≈ », with the reason under the mouse on the band, on the list
  of the layers and on its closed field, before Filter and after;
- the reason goes with the filter it is about: not after Unfilter, back with Undo of that Unfilter and with the project
  opened again, kept by « Refine » with a distance that is right, not after another Filter that is right.
"""
import faulthandler
import json
import math
import os
from pathlib import Path
import random
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsDistanceArea, QgsFeature, QgsFeatureRequest, QgsGeometry,
    QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QWidget
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(60, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
WHOLE = {}  # {layer name: the layer read without its filter}
START = time.monotonic()
DISTANCE = 150.0
CENTRES = {"Lisbon": (-9.1393, 38.7223), "Grenoble": (5.7245, 45.1885), "Lyon": (4.8357, 45.7640),
           "Oslo": (10.7522, 59.9139), "Helsinki": (24.9384, 60.1699), "Auckland": (174.7633, -36.8485)}
TARGETS = ("Shops gpkg", "Shops shp", "Shops memory")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a distance in a layer of a continent", "results": RESULTS,
              "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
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


def memory(name, fields, rows):
    layer = QgsVectorLayer("Point?crs=EPSG:4326&" + "&".join("field=" + f for f in fields), name, "memory")
    features = []
    for (x, y), values in rows:
        item = QgsFeature(layer.fields())
        item.setAttributes(list(values))
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        features.append(item)
    layer.dataProvider().addFeatures(features)
    return layer


def written(layer, name, driver):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    options.layerName = name
    path = str(WORK / (name.replace(" ", "_") + (".gpkg" if driver == "GPKG" else ".shp")))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    made = QgsVectorLayer(path + (f"|layername={name}" if driver == "GPKG" else ""), name, "ogr")
    assert made.isValid(), made.error().message()
    return made


def ellipsoid():
    measure = QgsDistanceArea()
    measure.setSourceCrs(QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance().transformContext())
    measure.setEllipsoid("EPSG:7030")
    return measure


def continent():
    """The towns, and 40 shops 20 to 260 m around each one: none within 5 % of the distance (a buffer is a polygon)."""
    rng, measure = random.Random(7), ellipsoid()
    towns = memory("Towns", ("id:integer", "name:string(30)"),
                   [((x, y), (index + 1, name)) for index, (name, (x, y)) in enumerate(CENTRES.items())])
    shops = []
    for x, y in CENTRES.values():
        reaches = [reach for reach in (rng.uniform(20, 260) for _ in range(80)) if abs(reach - DISTANCE) > 8][:40]
        for reach in reaches:
            point = measure.computeSpheroidProject(QgsPointXY(x, y), reach, rng.uniform(0, 2 * math.pi))
            shops.append(((point.x(), point.y()), (len(shops) + 1, rng.choice(("bakery", "cafe")))))
    shops_memory = memory("Shops memory", ("id:integer", "kind:string(20)"), shops)
    return (written(towns, "Towns", "GPKG"), written(shops_memory, "Shops gpkg", "GPKG"),
            written(shops_memory, "Shops shp", "ESRI Shapefile"), shops_memory)


def within(names, layer):
    """How many features of the whole ``layer`` are within DISTANCE metres, on the ellipsoid, of the towns named."""
    measure, centres = ellipsoid(), [QgsPointXY(*CENTRES[name]) for name in names]
    return sum(1 for feature in WHOLE[layer.name()].getFeatures(QgsFeatureRequest().setNoAttributes())
               if any(measure.measureLine(centre, feature.geometry().asPoint()) <= DISTANCE for centre in centres))


def steps(dock, layers):
    from filter_mate.adapters.qgis.feature_count import Estimate
    native = dock._fm_native
    cards, choice, counts = native.filtering, native.choice, native.counts
    require("the cards and the band", cards is not None and cards.on and cards.joined and choice.on)
    towns, *targets = layers
    several = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    strip = native.extras()._strip

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(250)

    def now():
        return {layer.name(): sum(1 for _f in layer.getFeatures(QgsFeatureRequest().setNoAttributes()))
                for layer in layers}

    def said(way):
        """``{layer: (shown, after)}`` for ``way``, once the numbers are those of what is asked now."""
        settle(500)
        until(lambda: not counts._timer.isActive() and counts._answered == counts._key and idle(), 20)
        settle(300)
        return {name: (before, after) for name, before, after in counts.outcomes().get(way, [])}

    def pick(field, *names):
        QTest.mouseClick(field, Qt.MouseButton.LeftButton)
        settle(250)
        model = field.list.model()
        for name in names:
            row = next(row for row in range(model.rowCount()) if str(model.index(row, 0).data()).startswith(name))
            QTest.mouseClick(field.list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             field.list.visualRect(model.index(row, 0)).center())
            settle(250)
        QTest.keyClick(field.list, Qt.Key.Key_Escape)
        settle(200)

    def tick(*wanted):
        listed = several.list_widgets[towns.id()]
        press(choice.several)
        settle(300)
        for row in range(listed.count()):
            item = listed.item(row)
            if (item.text() in wanted) != (item.checkState() == Qt.CheckState.Checked):
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(item).center())
                settle(300)
        QTest.keyClick(listed, Qt.Key.Key_Escape)
        settle(300)

    def shown_words():
        """What the band and the list of the layers write, and what they say under the mouse."""
        rows = cards.field.list
        model = rows.model()
        checked = rows.checked_rows()
        return {"band": strip.toolTip() + "\n" + "\n".join(child.toolTip() for child in strip.findChildren(QWidget)),
                "total": counts.total(), "rows": [rows.figure(index) for index in checked],
                "reasons": [rows.reason(index) for index in checked], "field": cards.field.toolTip(),
                "listed": model.rowCount()}

    def approximate(label, crs):
        words, wanted, crs = shown_words(), bool(crs), crs or "EPSG:"
        told = [bool(words["total"].startswith("≈")), all(figure.startswith("≈") for figure in words["rows"]),
                crs in words["band"], all(crs in reason for reason in words["reasons"]), crs in words["field"]]
        check(f"{label}: " + ("« ≈ » and why" if wanted else "neither « ≈ » nor a reason"),
              len(words["rows"]) == len(targets) and told == [wanted] * 5, (told, words))

    def filtered(label, names, crs="", short=False, way="replace"):
        """``crs``: the one the reason names, "" when the distance is right. ``short``: features are missing."""
        told, before, exact = said(way), now(), not crs
        check(f"{label}: each layer is said", sorted(told) == sorted(layer.name() for layer in layers), told)
        check(f"{label}: the numbers are " + ("exact" if exact else "« ≈ »"), all(
            isinstance(told.get(layer.name(), (0, 0))[1], Estimate) is not exact for layer in targets), told)
        approximate(f"{label}, before Filter", crs)
        press(dock.pushButton_action_filter)
        settle(300)
        until(idle, 90)
        settle(1500)
        after = now()
        for layer in targets:
            name, truth = layer.name(), within(names, layer)
            check(f"{label}: {name} said {told.get(name)}, Filter left {before[name]} → {after[name]}",
                  told.get(name) == (before[name], after[name]), (told, before, after))
            print(f"{label}: {name}: {after[name]} kept, {truth} within {DISTANCE:.0f} m", flush=True)
            check(f"{label}: {name} keeps " + (f"fewer than what is within {DISTANCE:.0f} m, as it says" if short else
                                               f"what is within {DISTANCE:.0f} m on the ground"),
                  0 < after[name] <= truth and (after[name] < truth) is short, (after[name], truth))
        approximate(f"{label}, after Filter", crs)
        return after

    def unfilter():
        dock._unfilter_menu._unfilter([layer.id() for layer in layers], None, whole=True)
        until(lambda: not any(layer.subsetString() for layer in layers) and idle(), 60)
        settle(1200)

    dock.comboBox_filtering_current_layer.setLayer(towns)
    settle(1500)
    require("the towns are the source", dock.current_layer is towns, dock.current_layer)
    pick(cards.field, *TARGETS)
    key = dock.pushButton_checkable_filtering_buffer_value
    if not key.isChecked():
        key.click()
    dock.mQgsDoubleSpinBox_filtering_buffer_value.setValue(DISTANCE)
    settle(400)
    cards.choose_way("replace")
    press(choice.segments(choice.current()).button("multiple_selection"))
    settle(900)
    tick("Grenoble")
    relation = cards.relation()
    require("a buffer of 150 m, Replace", relation is not None and relation.distance == DISTANCE
            and relation.way == "replace", relation)
    filtered("Grenoble, 45°", ("Grenoble",))
    dock.grab().save(str(SHOTS / "01_exact.png"))
    unfilter()
    tick("Oslo")
    filtered("Oslo, 60°", ("Oslo",))
    unfilter()
    tick("Grenoble", "Lyon")
    filtered("Grenoble and Lyon", ("Grenoble", "Lyon"))
    unfilter()
    tick("Lisbon", "Helsinki")
    filtered("Lisbon and Helsinki", ("Lisbon", "Helsinki"), "EPSG:32632")
    unfilter()
    tick("Helsinki", "Auckland")
    far = filtered("Helsinki and Auckland", ("Helsinki", "Auckland"), "EPSG:3857", short=True)
    dock.grab().save(str(SHOTS / "02_approximate.png"))
    print("said:", shown_words(), flush=True)
    unfilter()
    from filter_mate.adapters.qgis.result_notes import result_note
    check("Unfilter: the counts are exact again", not any(result_note(layer) for layer in targets)
          and not any(isinstance(count, Estimate) for count in native.shown.of(targets).values()))
    press(dock.pushButton_action_undo_filter)
    until(lambda: now() == far and idle(), 60)
    settle(1200)
    check("Undo: the approximate filter is back, and what is said of it", now() == far
          and all("EPSG:3857" in result_note(layer) for layer in targets), (far, now()))
    saved, opened = str(WORK / "saved.qgz"), QgsProject()
    require("the project is saved, and read", QgsProject.instance().write(saved) and opened.read(saved))
    kept = {layer.name(): result_note(layer) for layer in opened.mapLayers().values()}  # a memory layer comes back empty
    check("the project opened again: the reason is there with the filter", all(
        ("EPSG:3857" in why) is (name in ("Shops gpkg", "Shops shp")) for name, why in kept.items()), kept)
    opened.clear()
    tick("Helsinki")
    cards.choose_way("refine")
    settle(600)
    filtered("Helsinki refined", ("Helsinki",), "EPSG:3857", short=True, way="refine")
    cards.choose_way("replace")
    settle(600)
    filtered("Helsinki alone", ("Helsinki",))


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
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    layers = continent()
    for layer in reversed(layers):
        project.addMapLayer(layer)
    for layer in layers:
        WHOLE[layer.name()] = layer.materialize(QgsFeatureRequest())
    qgis.utils.iface.setActiveLayer(layers[0])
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
    check("watchdog", False, "The recipe exceeded five minutes")
    os._exit(2)


QTimer.singleShot(5 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
