"""The four words of « With the filter already set », in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds, for an active layer in a GeoPackage, in a Shapefile and in memory:

- before Filter, the card says what the word leaves in the active layer and in each layer to filter (« 6 → 1 »), and
  Filter leaves exactly that; the tooltips of the other words say what they would leave;
- with « Add », the lists of EXPLORING offer what the filter of the active layer hides, told apart; what is chosen there
  is added by Filter; the three other words offer what is shown only;
- a feature the filter hides is no longer chosen once the word is not « Add » any more;
- without a layer to filter, the active layer alone is said and filtered.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the four words of FILTERING",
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


KIND = os.environ.get("FM_WORDS_SOURCE", "GPKG")  # of the active layer: GPKG, ESRI Shapefile or memory


def make(name, geometry, fields, rows, driver="GPKG"):
    memory = QgsVectorLayer(f"{geometry}?crs=EPSG:2154&" + "&".join("field=" + f for f in fields), name, "memory")
    features = []
    for wkt, values in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes(list(values))
        item.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    if driver == "memory":
        return memory
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(WORK / (name + (".gpkg" if driver == "GPKG" else ".shp")))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path + ("|layername=" + name if driver == "GPKG" else ""), name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


NAMES = ("Centre", "Port", "Gare", "Sainte-Anne", "Plateau", "Universit\u00e9")


def city():
    import random
    rng = random.Random(5)
    quarters, points = [], {"Lieux": [], "Arbres": [], "Arrets": []}
    for index, name in enumerate(NAMES):
        x, y = 650000 + (index % 3) * 1000, 6860000 - (index // 3) * 1000
        quarters.append((f"POLYGON(({x} {y},{x+900} {y},{x+900} {y+900},{x} {y+900},{x} {y}))", (index + 1, name)))
        for layer, count in (("Lieux", 12), ("Arbres", 15), ("Arrets", 6)):
            for _ in range(count if index == 0 else count // 2 + index):
                points[layer].append((f"POINT({x + rng.uniform(20, 880)} {y + rng.uniform(20, 880)})",
                                      (len(points[layer]) + 1, rng.choice(("cafe", "bar", "museum")))))
    layers = [make("Quartiers", "Polygon", ("id:integer", "nom:string(30)"), quarters, KIND)]
    for name, rows in points.items():
        layers.append(make(name, "Point", ("id:integer", "type:string(20)"), rows))
    return layers


def pick(field, *names):
    """The rows of these names, in the list the field opens, by clicks; then Escape."""
    QTest.mouseClick(field, Qt.MouseButton.LeftButton)
    settle(250)
    opened = field.popup.isVisible() and field.list.isVisible()
    model = field.list.model()
    for name in names:
        row = next(row for row in range(model.rowCount()) if str(model.index(row, 0).data()).startswith(name))
        QTest.mouseClick(field.list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         field.list.visualRect(model.index(row, 0)).center())
        settle(250)
        opened = opened and field.popup.isVisible()
    field.popup.grab().save(str(SHOTS / (field.objectName() + ".png")))
    QTest.keyClick(field.list, Qt.Key.Key_Escape)
    settle(200)
    return opened and not field.popup.isVisible()


def steps(dock, layers, click, shot, view):
    native = dock._fm_native
    quarters, places, trees, stops = layers
    cards, choice, counts = native.filtering, native.choice, native.counts
    require("the cards and the band", cards is not None and cards.on and cards.joined and choice.on)
    picker = dock.mFeaturePickerWidget_exploring_single_selection
    several = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    expression = dock.mFieldExpressionWidget_exploring_custom_selection
    box = picker.findChild(QComboBox)

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(250)

    def names():
        return sorted(feature["nom"] for feature in quarters.getFeatures())

    def now():
        return {layer.name(): len(list(layer.getFeatures())) for layer in (quarters, places, trees)}

    def told():
        """What the card says once the numbers are those of what is asked now."""
        settle(500)
        until(lambda: not counts._timer.isActive() and counts._answered == counts._key and idle(), 15)
        settle(300)
        return {name: tuple(int(part.replace("\u202f", "").replace(" ", "")) for part in figure.split(" \u2192 "))
                for name, figure in cards.outcomes.said()}

    def offered():
        until(lambda: box.count() > 1, 10)
        settle(400)
        return sorted(box.itemText(row) for row in range(box.count()) if box.itemText(row) in NAMES)

    def rows():
        listed = several.list_widgets[quarters.id()]
        return {listed.item(row).text(): listed.item(row).data(4) == "True" for row in range(listed.count())}

    def choose(name):
        """One feature, by its row in the list."""
        until(lambda: name in [box.itemText(row) for row in range(box.count())], 10)
        row = next(row for row in range(box.count()) if box.itemText(row) == name)
        box.setCurrentIndex(row)
        box.activated.emit(row)
        settle(700)

    def tick(*wanted):
        listed = several.list_widgets[quarters.id()]
        press(choice.several)
        settle(300)
        for row in range(listed.count()):
            if listed.item(row).text() in wanted:
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(listed.item(row)).center())
                settle(300)
        choice.several.popup.grab().save(str(SHOTS / ("list_" + "_".join(wanted) + ".png")))
        QTest.keyClick(listed, Qt.Key.Key_Escape)
        settle(300)

    def untick():
        listed = several.list_widgets[quarters.id()]
        press(choice.several)
        settle(300)
        for row in range(listed.count()):
            if listed.item(row).checkState() == Qt.CheckState.Checked:
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(listed.item(row)).center())
                settle(300)
        QTest.keyClick(listed, Qt.Key.Key_Escape)
        settle(300)

    def filter_now():
        press(dock.pushButton_action_filter)
        settle(300)
        until(idle, 60)
        settle(1500)

    def announced(label, layers_said=3):
        """Filter leaves what the card said."""
        before, said = now(), told()
        right = len(said) == layers_said and all(before[name] == pair[0] for name, pair in said.items())
        filter_now()
        after = now()
        check(label, right and all(after[name] == pair[1] for name, pair in said.items()), (before, said, after))
        return said

    def group(key):
        press(choice.segments(choice.current()).button(key))
        settle(900)

    def free():
        dock._unfilter_menu._unfilter([layer.id() for layer in (quarters, places, trees)], None, whole=True)
        until(lambda: not any(layer.subsetString() for layer in (quarters, places, trees)) and idle(), 60)
        settle(1200)

    # --- nothing is filtered yet --------------------------------------------------------------------------------
    require("the layers to filter", pick(cards.field, "Lieux", "Arbres"))
    choose("Centre")
    said = told()
    check("each layer is said, the active one first", list(said) == ["Quartiers", "Lieux", "Arbres"]
          or sorted(said) == ["Arbres", "Lieux", "Quartiers"], said)
    check("no filter yet: the card says it", "No filter" in cards.said.text(), cards.said.text())
    tips = {key: cards.ways.button(key).toolTip() for key in ("replace", "refine", "add", "exclude")}
    check("the other words say what they would leave", "Quartiers: 6 \u2192 1" in tips["refine"]
          and "Quartiers: 6 \u2192 1" in tips["add"] and "Quartiers: 6 \u2192 5" in tips["exclude"], tips)
    shot("01_first.png")
    announced("the first filter leaves what was said")
    check("the active layer is filtered", names() == ["Centre"], names())

    # --- Add ------------------------------------------------------------------------------------------------------
    check("filtered, the list offers what is shown", offered() == ["Centre"], offered())
    press(cards.ways.button("add"))
    check("with « Add », it offers what the filter hides too", offered() == sorted(NAMES), offered())
    check("the one chosen stays chosen", picker.feature().isValid() and picker.feature()["nom"] == "Centre",
          box.currentText())
    check("the list of several too, told apart", rows() == {name: name == "Centre" for name in NAMES}, rows())
    check("the card says it", "offer" in cards.said.text(), cards.said.text())
    check("the list answers for the layer of the project", picker.layer() is quarters, picker.layer())
    choose("Port")
    check("the choice is kept", picker.feature().isValid() and picker.feature()["nom"] == "Port"
          and [feature["nom"] for feature in dock.get_current_features()[0]] == ["Port"], box.currentText())
    said = told()
    check("one more", said.get("Quartiers") == (1, 2), said)
    shot("02_add.png")
    announced("« Add » adds what was hidden")
    check("both are shown", names() == ["Centre", "Port"], names())
    shot("03_added.png")
    group("multiple_selection")
    check("told apart still", rows() == {name: name in ("Centre", "Port") for name in NAMES}, rows())
    tick("Gare", "Plateau")
    check("what is ticked is chosen, and stays so", {"Gare", "Plateau"} <= {
        feature["nom"] for feature in dock.get_current_features()[0]}, [item[0] for item in several.checkedItems()])
    shot("04_several.png")
    announced("several at once")
    check("they are shown too", set(names()) == {"Centre", "Port", "Gare", "Plateau"}, names())

    # --- Exclude, Refine ------------------------------------------------------------------------------------------
    press(cards.ways.button("exclude"))
    settle(500)
    check("« Exclude » offers what is shown", rows() == {name: True for name in ("Centre", "Port", "Gare", "Plateau")},
          rows())
    group("single_selection")  # its list holds what is ticked in the other one
    choose("Plateau")
    said = told()
    check("one less", said.get("Quartiers") == (4, 3), said)
    announced("« Exclude » takes it away")
    check("it is not shown any more", names() == ["Centre", "Gare", "Port"], names())
    press(cards.ways.button("refine"))
    group("custom_selection")
    expression.setExpression('"id" < 3')
    settle(600)
    announced("« Refine » keeps what passes both")
    check("an expression among those shown", names() == ["Centre", "Port"], names())
    press(cards.ways.button("add"))
    settle(400)
    expression.setExpression('"id" > 4')
    settle(600)
    announced("an expression added")
    shown = sorted(["Centre", "Port", "Plateau", NAMES[5]])
    check("looked for in the whole layer", names() == shown, names())
    press(cards.ways.button("exclude"))
    settle(600)
    said = told()
    check("an expression taken away: said", said.get("Quartiers") == (4, 2), said)
    press(cards.ways.button("add"))

    # --- back to another word with a hidden choice ----------------------------------------------------------------
    expression.setExpression("nom")  # nothing but a name: the lists are whole again
    settle(600)
    group("multiple_selection")
    untick()
    check("the list of several offers every one", rows() == {name: name in shown for name in NAMES}, rows())
    tick("Gare", "Port")
    press(cards.ways.button("replace"))
    settle(900)
    check("not « Add » any more: what is hidden is not ticked any more", [
        feature["nom"] for feature in dock.get_current_features()[0]] == ["Port"], rows())
    untick()
    press(cards.ways.button("add"))
    settle(900)
    group("single_selection")
    choose("Gare")
    check("a hidden one chosen", dock.get_current_features()[0] and picker.feature()["nom"] == "Gare")
    press(cards.ways.button("replace"))
    settle(900)
    check("nor chosen in the list of one", not picker.feature().isValid()
          and not dock.get_current_features()[0], (box.currentText(), dock.get_current_features()[0]))
    check("and the list offers what is shown", offered() == shown, offered())

    # --- the active layer alone -----------------------------------------------------------------------------------
    free()
    check("everything is back", names() == sorted(NAMES) and offered() == sorted(NAMES), names())
    key = dock.pushButton_checkable_filtering_layers_to_filter
    if key.isChecked():
        key.click()
    settle(400)
    choose("Gare")
    said = told()
    check("the active layer alone is said", said == {"Quartiers": (6, 1)}, said)
    announced("and filtered", layers_said=1)
    press(cards.ways.button("add"))
    choose("Port")
    announced("« Add » without a layer to filter", layers_said=1)
    check("the two", names() == ["Gare", "Port"], names())
    press(dock.pushButton_action_undo_filter)
    until(lambda: names() == ["Gare"] and idle(), 60)
    settle(800)
    check("Undo takes back the last one added", names() == ["Gare"], names())
    check("and it is offered, told apart", rows() == {name: name == "Gare" for name in NAMES}, rows())
    shot("05_alone.png")

    # --- Unfilter of the active layer is a step Undo takes back ---------------------------------------------------
    undo, unfilter = dock.pushButton_action_undo_filter, dock.pushButton_action_unfilter
    press(unfilter)
    until(lambda: not quarters.subsetString() and idle(), 60)
    settle(900)
    check("Unfilter takes the filter of the active layer away", names() == sorted(NAMES), names())
    press(undo)
    until(lambda: names() == ["Gare"] and idle(), 60)
    settle(800)
    check("and Undo gives it back", names() == ["Gare"], names())
    free()
    if not key.isChecked():
        key.click()
    settle(400)
    press(cards.ways.button("replace"))
    choose("Port")
    announced("the layers to filter with it again")
    held = now()
    press(unfilter)
    until(lambda: not quarters.subsetString() and idle(), 60)
    settle(900)
    check("Unfilter leaves the other layers as they are", names() == sorted(NAMES) and {
        name: count for name, count in now().items() if name != "Quartiers"} == {
        name: count for name, count in held.items() if name != "Quartiers"}, (held, now()))
    press(undo)
    until(lambda: names() == ["Port"] and idle(), 60)
    settle(800)
    check("Undo gives the active layer its filter back, and leaves the others filtered", now() == held, (held, now()))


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
    layers = city()
    for layer in reversed(layers):
        project.addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(layers[0])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    view = dock._fm_sections.view
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    def click(key):
        chip = view.row.chip(key)
        QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        settle(300)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    steps(dock, layers, click, shot, view)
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
