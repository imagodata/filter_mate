"""From a choice in a widget of a panel to a filter, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Asked on
17/12/2026: « select in a pie chart, then filter from that selection in another panel ».

What it holds:

- a slice clicked selects and filters nothing; its layer becomes the active one;
- EXPLORING, opened next, shows the layer and the features selected, which stay selected;
- Filter keeps them, with nothing else to set; Unfilter gives back the active layer only, a right click the others;
- an « intersects » with a buffer filters another layer from the features selected;
- a table without geometry leads to the places linked to what was chosen;
- a selection larger than what the list of EXPLORING reads at once filters whole;
- a panel opened with FILTERING stands in the place of EXPLORING: the bar serves FILTERING, which filters from what is
  chosen above it; the choice stays after Filter, its label in the band, whose cross takes it back and leaves the
  filter; nothing is left of a choice taken back; the same with the two halves chosen separately.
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
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRelation, QgsVectorFileWriter,
    QgsVectorLayer,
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "from a choice in a widget to a filter",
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


TYPES = ("Café", "Bar", "Restaurant", "Commerce")
STATUS = ("À faire", "Faite")
DICE = random.Random(5)
PLACES = [dict(id=key, type=DICE.choice(TYPES), x=650000 + 50 * (key % 20), y=6860000 + 50 * (key // 20))
          for key in range(1, 301)]
VISITS = [dict(id=key, lieu_id=DICE.randint(1, 300), statut=DICE.choices(STATUS, (1, 9))[0]) for key in range(1, 601)]
TREES = [dict(id=key, x=650000 + DICE.uniform(0, 1000), y=6860000 + DICE.uniform(0, 800)) for key in range(1, 801)]
MANY = [dict(id=key, classe="A" if key % 2 else "B", x=650000 + key % 100, y=6861000 + key // 100)
        for key in range(1, 12001)]


def stored(name, fields, rows):
    """A GeoPackage of ``rows``, points when they have an « x »."""
    kind = "Point?crs=EPSG:2154&" if "x" in rows[0] else "None?"
    memory = QgsVectorLayer(kind + "&".join(f"field={field}" for field in fields), name, "memory")
    features = []
    for row in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes([row[field.split(":")[0]] for field in fields])
        if memory.isSpatial():
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(row["x"], row["y"])))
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
    project, iface = QgsProject.instance(), qgis.utils.iface
    places = stored("Lieux", ("id:integer", "type:string(20)"), PLACES)
    visits = stored("Visites", ("id:integer", "lieu_id:integer", "statut:string(20)"), VISITS)
    trees = stored("Arbres", ("id:integer",), TREES)
    many = stored("Points", ("id:integer", "classe:string(4)"), MANY)
    layers = [trees, places, visits, many]
    project.addMapLayers(layers)
    relation = QgsRelation()
    relation.setId("lieux_visites")
    relation.setName(relation.id())
    relation.setReferencedLayer(places.id())
    relation.setReferencingLayer(visits.id())
    relation.addFieldPair("lieu_id", "id")
    project.relationManager().addRelation(relation)
    iface.setActiveLayer(trees)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    require("the layers are known", until(lambda: len(plugin.app.PROJECT_LAYERS) >= 3 and idle()))
    QTest.qWait(2500)
    modules, sections, unfilter = dock._fm_modules, dock._fm_sections, dock._unfilter_menu
    iface.mainWindow().resize(1580, 960)
    settle(600)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                unfilter="pushButton_action_unfilter").items()}

    def done(wait=900):
        settle(300)
        until(lambda: idle() and not modules._duos.running and not dock._filtering_in_progress, 40)
        settle(wait)

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        done()

    def click(title, value):
        """A bar clicked."""
        row = next(row for row in tab().widgets() if row["title"] == title)
        chart = tab().control(row["id"]).chart
        index = next((index for index, item in enumerate(chart.bars) if item["value"] == value), None)
        require(f"{value} is in {title}", index is not None, chart.bars)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(1200)

    def tab():
        return modules.tab(panel)

    def take_back():
        """Each bar chosen is clicked again."""
        for row in tab().widgets():
            for value in list((tab().picks().get(row["id"]) or {}).get("values", ())):
                click(row["title"], value)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def subsets():
        return {layer.name(): layer.subsetString() for layer in layers if layer.subsetString()}

    def picked(layer):
        return {feature["id"] for feature in layer.selectedFeatures()}

    def open_panel():
        sections.open_section("module_" + panel if not panel.startswith("module_") else panel)
        settle(900)

    def open_filtering():
        started = time.perf_counter()
        sections.open_section("exploring")
        sections.open_section("filtering")
        settle(100)
        spent = time.perf_counter() - started
        settle(2500)  # the pickers of EXPLORING read in the background, and say what they show
        return spent

    panel = modules.create("Choix", place="bottom", widget=dict(kind="chart", layer=places.id(), field="type",
                                                                shape="bars", title="Type"))
    modules.save_widget(panel, dict(kind="chart", layer=visits.id(), field="statut", shape="bars", title="Statut"))
    modules.save_widget(panel, dict(kind="chart", layer=many.id(), field="classe", shape="bars", title="Classe"))
    settle(900)
    open_panel()
    cafes = {row["id"] for row in PLACES if row["type"] == "Café"}

    # --- a click selects, and only selects; its layer is the active one
    iface.setActiveLayer(trees)
    click("Type", "Café")
    check("a click in a chart selects the features", picked(places) == cafes, (len(picked(places)), len(cafes)))
    check("it filters nothing", not subsets(), subsets())
    check("its layer is the active one", iface.activeLayer() is places, iface.activeLayer().name())
    shot("01_chosen.png")

    # --- EXPLORING shows them, and Filter alone keeps them
    spent = open_filtering()
    check("EXPLORING and FILTERING work on it", dock.current_layer is places, dock.current_layer.name())
    check("the features chosen are still selected", picked(places) == cafes, (len(picked(places)), len(cafes)))
    features, _expression = dock.get_current_features()
    check("EXPLORING holds them", dock.current_exploring_groupbox == "multiple_selection"
          and {feature["id"] for feature in features} == cafes,
          (dock.current_exploring_groupbox, len(features), len(cafes)))
    check("it opens quickly", spent < 4, round(spent, 2))
    shot("02_exploring.png")
    press("filter")
    check("Filter alone keeps the features chosen", places.featureCount() == len(cafes)
          and set(subsets()) == {"Lieux"}, (places.featureCount(), len(cafes), subsets()))
    press("unfilter")
    check("Unfilter gives the active layer back", not subsets(), subsets())

    # --- from another choice, an intersection with a buffer filters another layer
    open_panel()
    take_back()
    click("Type", "Bar")
    bars = [row for row in PLACES if row["type"] == "Bar"]
    check("another value chosen", picked(places) == {row["id"] for row in bars}, (len(picked(places)), len(bars)))
    open_filtering()
    features, _expression = dock.get_current_features()
    check("EXPLORING holds the new choice", {feature["id"] for feature in features} == {row["id"] for row in bars},
          (dock.current_exploring_groupbox, len(features), len(bars)))
    dock.pushButton_checkable_filtering_layers_to_filter.setChecked(True)
    targets = dock.comboBox_filtering_layers_to_filter if hasattr(dock, "comboBox_filtering_layers_to_filter") \
        else dock.checkableComboBoxLayer_filtering_layers_to_filter
    for index in range(targets.count()):
        if trees.name() in targets.itemText(index):
            targets.setItemCheckState(index, Qt.CheckState.Checked)
    dock.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
    dock.comboBox_filtering_geometric_predicates.setCheckedItems(["Intersect"])
    if not dock.pushButton_checkable_filtering_buffer_value.isChecked():
        dock.pushButton_checkable_filtering_buffer_value.click()
    dock.mQgsDoubleSpinBox_filtering_buffer_value.setValue(15)
    settle(500)
    shot("03_filtering.png")
    press("filter")
    near = {tree["id"] for tree in TREES
            if any(math.hypot(tree["x"] - row["x"], tree["y"] - row["y"]) <= 14.9 for row in bars)}
    far = {tree["id"] for tree in TREES
           if any(math.hypot(tree["x"] - row["x"], tree["y"] - row["y"]) <= 15.1 for row in bars)}
    left = {feature["id"] for feature in trees.getFeatures()}
    check("the trees at 15 m of the places chosen are left", near <= left <= far or len(left - far) == 0
          and len(near - left) <= 3, (len(left), len(near), len(far),
                                      dock.comboBox_filtering_geometric_predicates.checkedItems(),
                                      dock.mQgsDoubleSpinBox_filtering_buffer_value.value(), subsets()))

    # --- Unfilter: the active layer alone, a right click for the others
    held = set(subsets())
    check("both layers are filtered", held == {"Lieux", "Arbres"}, held)
    menu = unfilter._build_menu(unfilter._rows(), [], parent=dock)
    boxes = [(action.text(), action.isChecked()) for action in menu.actions() if action.isCheckable()]
    check("the bubble has the active layer first, alone ticked", boxes and boxes[0][0].startswith("Lieux")
          and [ticked for _name, ticked in boxes] == [True, False], boxes)
    press("unfilter")
    check("a click unfilters the active layer only", set(subsets()) == {"Arbres"}, subsets())
    layers_listed = [action for action in menu.actions() if action.isCheckable()]
    layers_listed[0].setChecked(False)
    layers_listed[1].setChecked(True)
    [action for action in menu.actions() if not action.isSeparator() and not action.isCheckable()][-1].trigger()
    done()
    check("the bubble unfilters the one ticked", not subsets(), subsets())
    menu.deleteLater()

    # --- a table without geometry leads to the places linked to what was chosen
    open_panel()
    take_back()
    iface.setActiveLayer(trees)
    click("Statut", "À faire")
    wanted = {row["lieu_id"] for row in VISITS if row["statut"] == "À faire"}
    check("the places of the visits are selected", picked(places) == wanted, (len(picked(places)), len(wanted)))
    check("the places are the active layer", iface.activeLayer() is places, iface.activeLayer().name())
    open_filtering()
    features, _expression = dock.get_current_features()
    check("EXPLORING holds the places of the visits", dock.current_layer is places
          and {feature["id"] for feature in features} == wanted,
          (dock.current_layer.name(), len(features), len(wanted)))

    # --- more features than the list of EXPLORING reads at once
    open_panel()
    take_back()
    click("Classe", "A")
    check("half of the points are selected", many.selectedFeatureCount() == 6000, many.selectedFeatureCount())
    spent = open_filtering()
    check("EXPLORING is on the points", dock.current_layer is many and many.selectedFeatureCount() == 6000,
          (dock.current_layer.name(), many.selectedFeatureCount()))
    check("it opens in a few seconds", spent < 8, round(spent, 2))
    dock.pushButton_checkable_filtering_geometric_predicates.setChecked(False)
    settle(300)
    press("filter")
    check("Filter keeps all of them", many.featureCount() == 6000, (many.featureCount(), many.subsetString()[:120]))
    press("unfilter")
    check("and Unfilter gives them back", many.featureCount() == 12000, many.featureCount())

    # --- a layer being edited keeps the tools of QGIS
    open_panel()
    iface.setActiveLayer(trees)
    trees.startEditing()
    click("Type", "Café")
    check("a layer being edited stays the active one", iface.activeLayer() is trees and picked(places) == cafes,
          (iface.activeLayer().name(), len(picked(places)), len(cafes)))
    trees.rollBack()

    # --- a panel above FILTERING, in the place of EXPLORING
    take_back()
    settle(600)
    iface.setActiveLayer(trees)
    above = modules.create("Types", place="top", widget=dict(kind="chart", layer=places.id(), field="type",
                                                             shape="bars", title="Type du lieu"))
    modules.set_mate(above, "filtering")
    settle(1500)
    panel = above
    check("it opens with FILTERING, EXPLORING is not there", sections.is_open("module_" + above)
          and sections.bottom_key() == "filtering" and not sections.is_open("exploring"),
          (sections.bottom_key(), sections.is_open("exploring")))
    tabs = [(tab.key, tab.top, tab.bottom) for tab in sections.view.listed()]
    check("the tabs are told apart", ("exploring", "exploring", "filtering") in tabs
          and ("module_" + above, "module_" + above, "filtering") in tabs, tabs)

    def held():
        return {feature["id"] for feature in dock.get_current_features()[0]}

    def filters_from_above(name):
        click("Type du lieu", "Café")
        settle(1500)
        check(f"{name}: FILTERING works on what is chosen above", dock.current_layer is places and held() == cafes,
              (dock.current_layer.name(), len(held()), len(cafes)))
        check(f"{name}: the bar serves FILTERING", modules.active_id() is None and bar["filter"].isEnabled(),
              (modules.active_id(), bar["filter"].isEnabled()))
        dock.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
        dock.comboBox_filtering_geometric_predicates.setCheckedItems(["Intersect"])
        dock.mQgsDoubleSpinBox_filtering_buffer_value.setValue(15)
        settle(500)
        shot(f"{name}_chosen.png")
        press("filter")
        round_cafes = [row for row in PLACES if row["id"] in cafes]
        at_15 = [sum(any(math.hypot(tree["x"] - row["x"], tree["y"] - row["y"]) <= most for row in round_cafes)
                     for tree in TREES) for most in (14.8, 15.1)]
        check(f"{name}: Filter keeps the trees at 15 m", at_15[0] <= trees.featureCount() <= at_15[1],
              (trees.featureCount(), at_15, subsets().keys()))
        check(f"{name}: and the places chosen", places.featureCount() == len(cafes), places.featureCount())
        said = sections.view.band.figures.toolTip()  # every layer: the band writes the first one
        check(f"{name}: the band says what is left", "kept" in said
              and any(part.startswith("57 ") and part.split(" kept")[0].endswith(" Lieux") for part in said.split(" · ")),
              said)
        band = sections.view.band
        check(f"{name}: the choice stays after Filter, its label too", bool(tab().picks()) and picked(places) == cafes
              and [text for _key, _row, text in band.criteria()] == ["Café"], (tab().picks(), band.criteria()))
        check(f"{name}: in the blue of Filter, its link unfilters", band.state == "kept" and band.filtered,
              (band.state, band.filtered))
        shot(f"{name}_filtered.png")
        chips = [chip for chip in band._chips if not chip.isHidden()]
        QTest.mouseClick(chips[0], Qt.MouseButton.LeftButton)
        settle(1200)
        check(f"{name}: its cross takes the choice back, the filter stays", not tab().picks() and not band.criteria()
              and not places.selectedFeatureCount() and places.featureCount() == len(cafes) and band.filtered,
              (tab().picks(), band.criteria(), places.selectedFeatureCount(), places.featureCount()))
        unfilter._unfilter([layer.id() for layer in layers], whole=True)
        done()
        check(f"{name}: nothing is filtered any more", not subsets(), subsets())
        take_back()
        click("Type du lieu", "Bar")
        settle(1200)
        check(f"{name}: another choice replaces it", held() == {row["id"] for row in bars}, len(held()))
        take_back()
        settle(1200)
        check(f"{name}: nothing is left of a choice taken back", not held() and not places.selectedFeatureCount(),
              (len(held()), places.selectedFeatureCount()))
        shot(f"{name}_empty.png")

    filters_from_above("duo")
    sections.open_section("exploring")
    settle(900)
    check("EXPLORING comes back with its own tab", sections.is_open("exploring")
          and sections.bottom_key() == "filtering" and not sections.is_open("module_" + above))
    modules.set_mate(above)
    sections.open_section("module_" + above)
    settle(600)
    check("alone again, it opens without FILTERING", sections.bottom_key() is None
          and sections.is_open("module_" + above), sections.bottom_key())
    sections.view.set_apart(True)
    sections.open_section("module_" + above)
    sections.open_section("filtering")
    settle(1200)
    filters_from_above("apart")
    sections.view.set_apart(False)
    settle(600)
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
    check("watchdog", False, "The recipe exceeded seven minutes")
    os._exit(2)


QTimer.singleShot(7 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
