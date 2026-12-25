"""A distance around features in degrees: what FILTERING says before Filter is what Filter leaves, in the complete plugin.

Same harness as check_filter_words.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

18/12/2026, La Valette (EPSG:4326, 36° N): with a buffer of 150 m, the card said « Aménités 105 → 73 » and Filter left
105. The numbers drew the buffer in EPSG:3857 (150 m there are 121 m at 36° N, 99 m at 49° N), the GeoPackage filter in
the UTM zone of the source. The OGR filter (Shapefile, memory) drew it in EPSG:3857 too. And the class counts of the
Layers panel kept the counts before the filter.

What it holds, around Paris (49° N), the source layer and its targets in EPSG:4326:

- the card says, for a GeoPackage, a Shapefile and a memory layer to filter, what Filter leaves;
- each of them keeps the features within 150 m of the choice, measured in metres (UTM 31N), not 99 m;
- filtered again by the same choice, the card says « N → N »;
- with « Show Feature Count », the classes of the Layers panel are counted again after Filter;
- « Several » with nothing ticked: Filter stops (« No valid selection »), so no number is said and the band says
  « Nothing chosen », not « All of Places » (it said 120 → 63 for each layer, the whole layer, until 18/12/2026).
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
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRendererCategory, QgsSymbol,
    QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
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
UTM = "EPSG:32631"
CENTRES = {"Louvre": (2.3376, 48.8606), "Bastille": (2.3690, 48.8532), "Invalides": (2.3125, 48.8566)}
TARGETS = ("Shops gpkg", "Shops shp", "Shops memory")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a distance in degrees, said and filtered", "results": RESULTS,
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


def city():
    """Three places, and shops 20 to 260 m around each one: half of those between 99 and 150 m."""
    rng = random.Random(7)
    to_metric = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateReferenceSystem(UTM),
                                       QgsProject.instance())
    places = memory("Places", ("id:integer", "name:string(30)"),
                    [((x, y), (index + 1, name)) for index, (name, (x, y)) in enumerate(CENTRES.items())])
    shops = []
    for x, y in CENTRES.values():
        centre = to_metric.transform(QgsPointXY(x, y))
        for _ in range(40):
            reach, angle = rng.uniform(20, 260), rng.uniform(0, 2 * math.pi)
            point = to_metric.transform(QgsPointXY(centre.x() + reach * math.cos(angle),
                                                   centre.y() + reach * math.sin(angle)),
                                        Qgis.TransformDirection.Reverse)
            shops.append(((point.x(), point.y()), (len(shops) + 1, rng.choice(("bakery", "cafe")))))
    shops_memory = memory("Shops memory", ("id:integer", "kind:string(20)"), shops)
    return (written(places, "Places", "GPKG"), written(shops_memory, "Shops gpkg", "GPKG"),
            written(shops_memory, "Shops shp", "ESRI Shapefile"), shops_memory)


def within(source_names, layer):
    """The ids of the features of ``layer`` within DISTANCE metres of the places named, measured in UTM 31N, read in
    the whole layer: what Filter with « Replace » leaves."""
    context = QgsProject.instance().transformContext()
    metric = QgsCoordinateReferenceSystem(UTM)
    shapes = []
    for name in source_names:
        point = QgsGeometry.fromPointXY(QgsPointXY(*CENTRES[name]))
        point.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), metric, context))
        shapes.append(point)
    zone = QgsGeometry.unaryUnion(shapes).buffer(DISTANCE, 5)
    whole = WHOLE[layer.name()]
    to_metric = QgsCoordinateTransform(whole.crs(), metric, context)
    found = set()
    for feature in whole.getFeatures(QgsFeatureRequest().setNoAttributes()):
        geometry = QgsGeometry(feature.geometry())
        geometry.transform(to_metric)
        if geometry.intersects(zone):
            found.add(feature.id())
    return found


def classes(layer):
    """``({class: what the Layers panel says}, {class: the features of the layer in it})``."""
    model = qgis.utils.iface.layerTreeView().layerTreeModel()
    node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
    said = {}
    for item in model.layerLegendNodes(node):
        name, _, rest = str(item.data(Qt.ItemDataRole.DisplayRole)).rpartition(" [")
        digits = "".join(character for character in rest if character.isdigit())
        said[name] = int(digits) if digits else None
    real = {}
    for feature in layer.getFeatures():
        real[feature["kind"]] = real.get(feature["kind"], 0) + 1
    return said, {name: real.get(name, 0) for name in ("bakery", "cafe")}


def steps(dock, layers):
    native = dock._fm_native
    cards, choice, counts = native.filtering, native.choice, native.counts
    require("the cards and the band", cards is not None and cards.on and cards.joined and choice.on)
    places, *targets = layers
    several = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(250)

    def now():
        return {layer.name(): sum(1 for _f in layer.getFeatures(QgsFeatureRequest().setNoAttributes()))
                for layer in layers}

    def said():
        """``{layer: (shown, after)}`` for « Replace », once the numbers are those of what is asked now."""
        settle(500)
        until(lambda: not counts._timer.isActive() and counts._answered == counts._key and idle(), 20)
        settle(300)
        return {name: (before, after) for name, before, after in counts.outcomes().get("replace", [])}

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
        listed = several.list_widgets[places.id()]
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

    def filtered(label, names):
        told, before = said(), now()
        check(f"{label}: each layer is said", sorted(told) == sorted(layer.name() for layer in layers), told)
        press(dock.pushButton_action_filter)
        settle(300)
        until(idle, 90)
        settle(1500)
        after = now()
        for layer in targets:
            name = layer.name()
            check(f"{label}: {name} said {told.get(name)}, Filter left {before[name]} → {after[name]}",
                  told.get(name) == (before[name], after[name]), (told, before, after))
            check(f"{label}: {name} keeps what is within {DISTANCE:.0f} m, in metres",
                  after[name] == len(within(names, layer)) and after[name] > 0, (after[name], len(within(names, layer))))
        return after

    dock.comboBox_filtering_current_layer.setLayer(places)
    settle(1500)
    require("the places are the source", dock.current_layer is places, dock.current_layer)
    pick(cards.field, *TARGETS)
    key = dock.pushButton_checkable_filtering_buffer_value
    if not key.isChecked():
        key.click()
    dock.mQgsDoubleSpinBox_filtering_buffer_value.setValue(DISTANCE)
    settle(400)
    cards.choose_way("replace")
    press(choice.segments(choice.current()).button("multiple_selection"))
    settle(900)
    tick("Louvre", "Bastille")
    relation = cards.relation()
    require("a buffer of 150 m, Replace", relation is not None and relation.distance == DISTANCE
            and relation.way == "replace", relation)
    filtered("two places", ("Louvre", "Bastille"))
    dock.grab().save(str(SHOTS / "01_filtered.png"))
    told = said()
    check("filtered again by the same choice: nothing changes", all(before == after for before, after in told.values())
          and len(told) == len(layers), told)
    until(lambda: classes(targets[0])[0] == classes(targets[0])[1], 10)
    shown, real = classes(targets[0])
    check("the Layers panel counts the classes of the layer filtered again", shown == real, (shown, real))
    dock._unfilter_menu._unfilter([layer.id() for layer in layers], None, whole=True)
    until(lambda: not any(layer.subsetString() for layer in layers) and idle(), 60)
    settle(1200)
    check("everything is shown again", now()["Places"] == len(CENTRES), now())
    # Several, nothing ticked: Filter stops (« No valid selection »), so the numbers and the band say no whole layer
    tick()
    strip = native.extras()._strip
    until(lambda: not counts._timer.isActive() and counts._key is None and idle(), 20)
    settle(300)
    check("nothing ticked: no number is said", not counts.outcomes() and not counts.total(),
          (counts.outcomes(), counts.total()))
    check("nothing ticked: the band says nothing is chosen", strip.caption() == "Nothing chosen",
          (strip.caption(), strip.value()))
    before = now()
    press(dock.pushButton_action_filter)
    until(idle, 60)
    settle(1200)
    check("nothing ticked: Filter changes nothing", now() == before, (before, now()))
    tick("Invalides")
    filtered("another place", ("Invalides",))
    until(lambda: classes(targets[1])[0] == classes(targets[1])[1], 10)
    shown, real = classes(targets[1])
    check("and again after another Filter", shown == real, (shown, real))
    dock.grab().save(str(SHOTS / "02_another.png"))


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
    layers = city()
    for layer in reversed(layers):
        project.addMapLayer(layer)
    for layer in layers:
        WHOLE[layer.name()] = layer.materialize(QgsFeatureRequest())
    for layer in layers[1:]:
        symbols = [QgsRendererCategory(kind, QgsSymbol.defaultSymbol(layer.geometryType()), kind)
                   for kind in ("bakery", "cafe")]
        layer.setRenderer(QgsCategorizedSymbolRenderer("kind", symbols))
    for node in project.layerTreeRoot().findLayers():
        node.setCustomProperty("showFeatureCount", True)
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
    shown, real = classes(layers[1])
    require("the Layers panel counts the classes at first", shown == real, (shown, real))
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
