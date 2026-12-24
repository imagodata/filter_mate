"""The two halves of the dock chosen separately, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_tabs.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- the chain stands on the handle of the splitter as soon as the dock has a panel of widgets; closed, a tab opens both
  halves;
- open, each half has its row of tabs: a panel above that works on a layer, a panel below that works on another one,
  and each is changed without the other;
- the bar serves both: one Filter, one Undo; the band says what both choose; a choice of one is not taken back by the
  other one;
- EXPLORING stands above a panel of widgets, and a panel of widgets above FILTERING, which then has its own layer;
- AGENT (the whole dock), EXPORTING and back; a half folds and opens; a tab goes from one half to the other;
- closed again on two panels that show, they stay and make a duo from then on, FILTERING under a panel included: the
  chain links what is seen, and is drawn closed over a duo only; what was chosen is kept for the next session.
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QPushButton, QToolButton
import qgis.utils

faulthandler.enable()
# Near the end of the time given only: written while the recipe runs, it brought QGIS 4.4 down (Python 3.13)
faulthandler.dump_traceback_later(280)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the two halves of the dock chosen separately",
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


def pick(field, *names):
    """The rows of these names, in the list the field opens, by clicks; then Escape (as check_native_duo.py)."""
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
    QTest.keyClick(field.list, Qt.Key.Key_Escape)
    settle(200)
    return opened and not field.popup.isVisible()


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
    if os.environ.get("FM_DARK") == "1":
        config["APP"]["DOCKWIDGET"]["COLORS"]["ACTIVE_THEME"]["value"] = "dark"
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
    view, chain, handle = sections.view, sections.view.chain, dock.splitter_main.handle(1)
    driver = modules._driver

    def shown():
        """(open above, open below) in the dock, as the user sees them."""
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def click(key, row=None):
        """The button of ``key`` in the row that lists it, or its entry in the list when it has no room there."""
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
        agent = view.row.chip("agent")
        check(f"AGENT is there after {key}", agent.isVisible() and agent.x() <= 1)

    def pull():
        QTest.mouseClick(chain, Qt.MouseButton.LeftButton)
        settle(500)

    def lines():
        return tuple(line.key() if line.isVisible() else None for line in (view.upper_line, view.lower_line))

    def tabs(row):
        return [key for key in row.shown_sections() if row._is_tab(key)]

    def whole(name):
        """Nothing overlaps, nothing is cut: what stands in each half is in it, one under the other."""
        stacks = []
        for stack, widgets in ((sections.top, (view.row, view.upper_line, view.band, view.slot)),
                               (dock.splitter_main.widget(1), (view.lower_row, view.lower_line, sections._toolbox))):
            boxes = sorted(((widget.mapTo(stack, QPoint(0, 0)).y(), widget.height()) for widget in widgets
                            if widget.isVisible()))
            stacks.append((stack.height(), boxes))
            check(f"{name}: one under the other", all(y + height <= after for (y, height), (after, _next)
                                                      in zip(boxes, boxes[1:]))
                  and (not boxes or boxes[-1][0] + boxes[-1][1] <= stack.height()), stacks)

    def grip():
        """What is drawn on the handle: the width of its hairline, then the width and the height of the bar at its
        middle (the chain stands over that bar, beside the handle in the tree of widgets: it is not in the picture)."""
        picture, ratio = handle.grab().toImage(), dock.devicePixelRatioF()
        ground = picture.pixelColor(2, 1).name()
        rows = [sum(picture.pixelColor(x, y).name() != ground for x in range(picture.width()))
                for y in range(picture.height())]
        drawn = [count for count in rows if count]
        if not drawn:
            return [0, 0, 0]
        return [round(max(drawn) / ratio), round(min(drawn) / ratio), round(len(drawn) / ratio)]

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def whole_in_band(label, band, *fields):
        """Each field lent to ``band`` drawn whole inside its edges: none cut at the foot (seen 22/12/2026, wyre)."""
        settle(300)
        edges = band.contentsRect()
        # As tall as it can be: the style sheet of the dock caps a distance at the height of a list (``max-height``)
        boxes = [(field.objectName(), field.mapTo(band, QPoint(0, 0)).y(), field.height(),
                  min(field.minimumSizeHint().height(), field.maximumHeight())) for field in fields]
        band.grab().save(str(SHOTS / (label.replace(" ", "_") + ".png")))
        return check(label, all(field.isVisible() and height >= least and top >= edges.top()
                                and top + height <= edges.bottom() + 1
                                for field, (_name, top, height, least) in zip(fields, boxes)),
                     (band.height(), edges.top(), edges.bottom(), boxes, band.others.isVisible()))

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(700)

    def control(panel, kind):
        rows = next(module for module in store.read_modules(project) if module["id"] == panel)["rows"]
        return modules.tab(panel).control(next(row["id"] for row in rows if row["kind"] == kind))

    def tick(panel, *names):
        """The list of ``panel``, ``names`` alone ticked."""
        listed = control(panel, "values")
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            wanted = item.data(Qt.ItemDataRole.UserRole) in names  # its text ends with its count
            item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
        listed.flush()
        settle(800)

    # --- nothing to part --------------------------------------------------------------------------------------------
    check("no chain without a panel of widgets", not chain.isVisible() and handle.height() <= 8,
          (chain.isVisible(), handle.height()))
    before = handle.height()

    # --- two duos, the chain closed ---------------------------------------------------------------------------------
    ids = {}
    for name, place, layer, mate in (("Shop types", "bottom", shops, ""), ("Shops", "top", shops, "Shop types"),
                                     ("Tree species", "bottom", trees, ""), ("Trees", "top", trees, "Tree species")):
        kind = dict(kind="values", layer=layer.id(), field="type", title="Types") if place == "bottom" else dict(
            kind="stat", layer=layer.id(), aggregate="count", title="Count")
        ids[name] = modules.create(name, place=place, mate=ids.get(mate, ""), widget=kind)
        modules.save_widget(ids[name], dict(kind="range", layer=layer.id(), field="stars", title="Stars")
                            if place == "top" else dict(kind="chart", layer=layer.id(), field="type", shape="bars",
                                                        title="Bars"))
    shop_types, the_shops, species, the_trees = (model.section_key(ids[name]) for name in
                                                 ("Shop types", "Shops", "Tree species", "Trees"))
    settle(800)
    click(the_shops)
    middle = handle.mapTo(chain.parentWidget(), handle.rect().center())
    check("the chain is on the handle, at its middle", chain.isVisible() and chain.isChecked()
          and handle.height() == 26 and abs(chain.geometry().center().x() - middle.x()) <= 1
          and abs(chain.geometry().center().y() - middle.y()) <= 1,
          (chain.geometry(), handle.geometry()))
    check("closed, a tab opens both halves, and there is one row", shown() == (the_shops, shop_types)
          and not view.lower_row.isVisible(), shown())
    check("the grip is a hairline across the handle, and a short bar at its middle, under the chain",
          handle.width() - 28 <= grip()[0] <= handle.width() and 22 <= grip()[1] <= 26 and 2 <= grip()[2] <= 4,
          (grip(), handle.width()))
    whole("closed")
    shot("01_closed.png")

    # --- open: a panel above on a layer, a panel below on another one -----------------------------------------------
    pull()
    check("the chain opens, what shows stays", view.apart and not chain.isChecked()
          and shown() == (the_shops, shop_types), (view.apart, shown()))
    check("each half has its row", tabs(view.row) == ["exploring", the_shops, the_trees]
          and tabs(view.lower_row) == ["filtering", shop_types, species] and view.lower_row.isVisible(),
          (tabs(view.row), tabs(view.lower_row)))
    check("the list and « + » are in the first one only", view.row._create.isVisible()
          and not view.lower_row._create.isVisible() and not view.lower_row._more.isVisible())
    whole("open")
    shot("02_open.png")
    click(species)
    check("below, another panel: the one above stays", shown() == (the_shops, species), shown())
    check("the tab of each half is checked", view.row.chip(the_shops).isChecked()
          and view.lower_row.chip(species).isChecked() and not view.lower_row.chip(shop_types).isChecked())
    check("the two that show work together, not those of a duo of which one is hidden",
          driver._mates.get(the_shops) == species and shop_types not in driver._mates, driver._mates)
    ranged = control(ids["Shops"], "range")
    ranged.low.setValue(40)
    ranged.flush()
    settle(800)
    tick(ids["Tree species"], "oak")
    check("each chooses on its own layer", shops.selectedFeatureCount() == 9 and trees.selectedFeatureCount() == 24,
          (shops.selectedFeatureCount(), trees.selectedFeatureCount()))
    said = view.band.figures.toolTip()
    check("the band says both, each of how many", len(view.band.criteria()) == 2
          and f"9 of {shops.featureCount()} shops" in said and f"24 of {trees.featureCount()} trees" in said,
          (view.band.criteria(), said))
    check("it writes the first, the other behind « + 1 layer »", view.band.others.isVisible()
          and view.band.others.text() == "+ 1 layer" and " · " not in view.band.figures.text()
          and view.band.figures.text() in said, (view.band.figures.text(), view.band.others.text()))
    QTest.mouseClick(view.band.others, Qt.MouseButton.LeftButton)
    settle(300)
    listed = view.band._layers_menu
    rows_said = [action.defaultWidget().findChild(QLabel).text() for action in listed.actions()] if listed else []
    check("its list says each layer, with its verb", listed is not None and listed.isVisible() and len(rows_said) == 2
          and all("chosen" in line for line in rows_said), rows_said)
    if listed is not None:
        listed.close()
    check("each tab has its number", view.row.chip(the_shops).count() == 1
          and view.lower_row.chip(species).count() == 1)
    margin = modules.tab(ids["Shops"]).actions.buttons
    check("the margin of the panel above is about its own layer", "shops" in margin["pick"].toolTip()
          and [layer.name() for layer in modules._margin.layers(ids["Shops"])] == ["shops"],
          (margin["pick"].toolTip(), [layer.name() for layer in modules._margin.layers(ids["Shops"])]))
    shot("03_two_layers.png")
    tip = dock._action_tips.text_for("pushButton_action_filter")
    check("Filter names both", "Shops" in tip and "Tree species" in tip, tip)
    press("filter")
    check("one Filter for both", shops.featureCount() == 9 and trees.featureCount() == 24,
          (shops.featureCount(), trees.featureCount(), modules.tab(ids["Shops"]).status(),
           modules.tab(ids["Tree species"]).status()))
    settle(800)  # the band says what is kept
    QTest.mouseClick(view.band.others, Qt.MouseButton.LeftButton)
    settle(300)
    listed = view.band._layers_menu
    crosses = {action.text(): action.defaultWidget().findChild(QToolButton)
               for action in listed.actions()} if listed is not None and listed.isVisible() else {}
    check("filtered, its list has a cross on each layer, said kept", len(crosses) == 2
          and all(cross is not None for cross in crosses.values()) and all("kept" in text for text in crosses), crosses)
    cross = next((cross for text, cross in crosses.items() if "trees" in text), None)
    if cross is not None:
        QTest.mouseClick(cross, Qt.MouseButton.LeftButton)
        settle(800)
    check("the cross of a layer in the list unfilters it alone", trees.subsetString() == ""
          and shops.featureCount() == 9 and not (listed is not None and listed.isVisible()),
          (trees.subsetString(), shops.featureCount()))
    press("undo")
    check("one Undo gives it its filter back", trees.featureCount() == 24 and shops.featureCount() == 9,
          (trees.featureCount(), shops.featureCount()))
    press("undo")
    check("one Undo for both", shops.subsetString() == "" and trees.subsetString() == "",
          (shops.subsetString(), trees.subsetString()))
    press("filter")
    click(the_trees)
    check("above, another panel: the one below stays, and they are a duo", shown() == (the_trees, species)
          and driver._mates.get(the_trees) == species, (shown(), driver._mates))
    check("the shops stay filtered, their panel hidden", shops.featureCount() == 9, shops.featureCount())
    qgis.utils.iface.setActiveLayer(trees)
    press("unfilter")
    check("Unfilter acts on the active layer, in the panels that show", trees.subsetString() == "" and shops.subsetString() != "",
          (shops.subsetString(), trees.subsetString()))
    click(the_shops)
    qgis.utils.iface.setActiveLayer(shops)
    press("unfilter")
    check("and on the shops once their panel shows", shops.subsetString() == "", shops.subsetString())

    # --- a half folds -----------------------------------------------------------------------------------------------
    click(the_shops)
    check("a click on the open tab folds its half", shown() == (None, species) and view.lower_row.isVisible(), shown())
    # The handle is off, and the chain still stands on it: its line stays at each side (the bar is under the chain)
    check("one half open, the chain keeps its line", not handle.isEnabled() and chain.isVisible()
          and handle.width() - 28 <= grip()[0] <= handle.width(), (handle.isEnabled(), chain.isVisible(), grip()))
    whole("folded above")
    shot("04_folded_above.png")
    check("the bar still serves both", bar["filter"].isEnabled() and len(view.band.criteria()) == 2,
          (bar["filter"].isEnabled(), view.band.criteria()))
    click(species)
    check("not the last one open", shown() == (None, species), shown())
    click(the_shops)
    click(species)
    check("the lower half folds to its row", shown() == (the_shops, None) and view.lower_row.isVisible(), shown())
    whole("folded below")
    shot("05_folded_below.png")
    click("exporting")
    click("exporting")
    check("EXPORTING opened and closed leaves it folded", shown() == (the_shops, None), shown())
    click(species)
    check("and opens again", shown() == (the_shops, species), shown())

    # --- with EXPLORING or FILTERING --------------------------------------------------------------------------------
    click("exploring")
    check("EXPLORING above a panel of widgets", shown() == ("exploring", species) and lines() == ("exploring", None),
          (shown(), lines()))
    check("its line names it, and leaves its room in the row to the panels", view.row.chip("exploring").isChecked()
          and view.row.chip("exploring").width() == 32 and view.row.chip(the_shops).isVisible(),
          [view.row.chip(key).geometry() for key in tabs(view.row)])
    check("the bar serves the panel", modules.active_id() == ids["Tree species"], modules.active_id())
    click(species)
    click(species)
    click("exploring")
    click("exploring")
    check("the bar serves it still, EXPLORING opened last", shown() == ("exploring", species)
          and modules.active_id() == ids["Tree species"], (shown(), modules.active_id()))
    whole("EXPLORING above a panel")
    strip = dock._fm_native.extras()._strip
    check("the band at the foot of EXPLORING has the looks of the band of the panels: its choice waits, « Clear »",
          not strip.is_joined() and strip.state() == "chosen" and strip.link_role() == "clear"
          and [chip.property("fm_text") for chip in strip._chips][:1] == ["atm"],
          (strip.is_joined(), strip.state(), strip.link_role(), [chip.property("fm_text") for chip in strip._chips]))
    shot("06_exploring_panel.png")
    current = dock.current_layer
    subset = current.subsetString()
    current.setSubsetString('"stars" > 4')  # filtered elsewhere (a panel, the agent): no count tells the band alone
    settle(600)
    check("alone, a filter set elsewhere on the source layer: « Unfilter » for it alone, said by its name",
          strip.link_role() == "unfilter" and strip.link().toolTip().endswith(current.name()),
          (strip.state(), strip.link_role(), strip.link().toolTip()))
    current.setSubsetString(subset)
    settle(600)
    check("taken back elsewhere: « Clear » again", strip.state() == "chosen" and strip.link_role() == "clear",
          (strip.state(), strip.link_role()))
    click(the_shops)
    click("filtering")
    check("a panel of widgets above FILTERING", shown() == (the_shops, "filtering") and lines() == (None, "filtering"),
          (shown(), lines()))
    source = dock.comboBox_filtering_current_layer
    # « utiliser version simplifiée » (18/12/2026): FILTERING as in the duo of the dock, its source chosen above it
    check("FILTERING is the one of the duo of the dock: no row of its source layer, the band of EXPLORING is away",
          not source.isVisible() and not sections._pages["filtering"].isAncestorOf(source)
          and sections._pages["exploring"].isAncestorOf(source) and not view.slot.isVisible(),
          (source.isVisible(), sections._pages["filtering"].isAncestorOf(source), view.slot.isVisible()))
    check("the bar serves FILTERING", modules.active_id() is None, modules.active_id())
    relation, distance = dock.comboBox_filtering_geometric_predicates, dock.mQgsDoubleSpinBox_filtering_buffer_value
    check("the relation and the distance of FILTERING in the band of the panels, as in the band of EXPLORING",
          view.band.is_joined() and view.band.isVisible() and view.band.isAncestorOf(relation)
          and view.band.isAncestorOf(distance) and relation.isVisible() and distance.isVisible()
          and not sections._pages["filtering"].isAncestorOf(relation),
          (view.band.is_joined(), view.band.isVisible(), view.band.isAncestorOf(relation), relation.isVisible()))
    whole("a panel above FILTERING")
    shot("07_panel_filtering.png")
    whole_in_band("band lent fields whole", view.band, relation, distance)
    ranged.low.setValue(20)
    ranged.flush()
    settle(800)
    check("above FILTERING, a choice in the panel selects, and the bar stays with FILTERING",
          modules.active_id() is None and shops.selectedFeatureCount() == 29 and dock.current_layer is shops,
          (modules.active_id(), shops.selectedFeatureCount(), dock.current_layer.name()))
    cards = dock._fm_native.filtering
    check("the trees to filter are picked", pick(cards.field, "trees"), cards.field.names())
    check("the band of the panels says what FILTERING keeps of them, as the band of EXPLORING: « → N matching »",
          until(lambda: view.band.matching.isVisible() and view.band.matching.text().endswith(" matching"), 20)
          and view.band.arrow.isVisible() and "trees" in view.band.matching.toolTip(),
          (view.band.matching.text(), view.band.matching.toolTip()))
    check("and FILTERING what the word leaves in each layer, the source first",
          until(lambda: [name for name, _figure in cards.outcomes.said()][:2] == ["shops", "trees"], 10),
          cards.outcomes.said())
    shot("07_panel_matching.png")
    whole_in_band("band lent fields whole with matching", view.band, relation, distance)
    check("the trees taken off the layers to filter: nothing more to count", pick(cards.field, "trees")
          and until(lambda: not view.band.matching.isVisible(), 20), view.band.matching.text())
    press("filter")
    check("Filter keeps what the panel chose", shops.featureCount() == 29 and trees.subsetString() == "",
          (shops.featureCount(), trees.subsetString()))
    press("unfilter")
    click("exploring")
    check("EXPLORING and FILTERING are together again", shown() == ("exploring", "filtering")
          and lines() == ("exploring", "filtering") and sections._pages["exploring"].isAncestorOf(source)
          and view.slot.isVisible(), (shown(), lines(), view.slot.isVisible()))
    check("the relation and the distance back in the band of EXPLORING", not view.band.is_joined()
          and dock._fm_native.extras()._strip.isAncestorOf(relation) and not view.band.isAncestorOf(distance),
          (view.band.is_joined(), dock._fm_native.extras()._strip.isAncestorOf(relation)))
    whole("EXPLORING above FILTERING")
    shot("08_native.png")

    # --- AGENT, EXPORTING -------------------------------------------------------------------------------------------
    click(the_shops)
    click(species)
    click("agent")
    check("AGENT takes the whole dock (asked on 21/12/2026)", shown() == ("agent", None)
          and not view.lower_row.isVisible() and not chain.isVisible() and view.band.isHidden()
          and view.slot.isHidden(), (shown(), view.lower_row.isVisible(), chain.isVisible()))
    check("its line has its name and no button", view.upper_line.key() == "agent"
          and not [button for button in view.upper_line.findChildren(QPushButton) if button.isVisible()])
    shot("09_agent.png")
    click("agent")
    check("its button gives both halves back", shown() == (the_shops, species), shown())
    click("agent")
    click(the_shops)
    check("and a tab too", shown() == (the_shops, species), shown())
    click("exporting")
    check("EXPORTING takes the dock", shown() == (None, "exporting") and not view.lower_row.isVisible()
          and not chain.isVisible() and handle.height() == before, (shown(), chain.isVisible(), handle.height()))
    check("no tab is cut to three dots", not [chip.text() for chip in view.row._chips.values() if chip.isVisible()
                                              and chip.text() == "…"], view.row.chip(the_shops).text())
    menu = view.row.more_menu()
    names = [action.objectName() for action in menu.actions()]
    check("the list names the panels of the row that is away", {"action_duo_" + species, "action_duo_" + shop_types}
          <= set(names), names)
    menu.deleteLater()
    whole("EXPORTING")
    shot("10_exporting.png")
    click("exporting")
    check("a second click gives both halves back", shown() == (the_shops, species) and chain.isVisible(), shown())
    click("exporting")
    click(the_trees)
    check("a tab too, with the other half as it was", shown() == (the_trees, species), shown())
    click("exporting")
    sections.open_section(shop_types)
    settle(500)
    check("and a panel opened below by other code", shown() == (the_trees, shop_types), shown())

    # --- from one half to the other ---------------------------------------------------------------------------------
    row = view.lower_row
    row.drop(the_trees, row.chip(shop_types).geometry().center().x() - 4, view.row)
    settle(900)
    check("a tab dropped on the other row changes halves, at its place",
          tabs(view.row) == ["exploring", the_shops] and tabs(view.lower_row) == [
              "filtering", the_trees, shop_types, species], (tabs(view.row), tabs(view.lower_row)))
    check("the project keeps it", next(module for module in store.read_modules(project)
                                       if module["id"] == ids["Trees"])["place"] == "bottom")
    shot("11_moved.png")
    row = view.row
    row.drop(the_trees, row.width(), view.lower_row)
    settle(900)
    check("and comes back", tabs(view.row) == ["exploring", the_shops, the_trees], tabs(view.row))
    row = view.lower_row
    row.drop(species, row.chip(shop_types).geometry().center().x() - 4, row)
    settle(600)
    check("along its row, it changes places", tabs(view.lower_row) == ["filtering", species, shop_types],
          tabs(view.lower_row))

    # --- a narrow dock, many panels ---------------------------------------------------------------------------------
    for number in range(10):
        modules.create(f"Panel of widgets {number}", place="top" if number % 2 else "bottom",
                       widget=dict(kind="stat", layer=shops.id(), aggregate="count", title="Count"))
    settle(600)
    click(the_shops)
    click(species)
    qgis.utils.iface.mainWindow().resizeDocks([dock], [300], Qt.Orientation.Horizontal)
    settle(600)
    for name, row in (("above", view.row), ("below", view.lower_row)):
        inside = [chip for chip in row._chips.values() if chip.isVisible()] + [
            button for button in (row._more, row._create) if button.isVisible()]
        check(f"narrow, nothing of the row {name} is cut", all(row.rect().contains(chip.geometry()) for chip in inside)
              and row._more.isVisible(), (row.width(), [chip.geometry() for chip in inside]))
        menu = row.more_menu()
        names = [action.objectName() for action in menu.actions()]
        check(f"the list {name} names its panels", len([item for item in names if "module_" in item]) == len(
            [key for key in tabs(row) if key.startswith("module_")]), names)
        check(f"the chain is in the list {name}" if name == "above" else "and only there",
              ("action_duo_chain" in names) == (name == "above"), names)
        menu.deleteLater()
    shot("12_narrow.png")

    # --- closed again -----------------------------------------------------------------------------------------------
    modules.set_mate(ids["Shops"], ids["Shop types"])
    settle(600)
    click(the_shops)
    if shown()[0] != the_shops:
        click(the_shops)
    click(species)
    if shown()[1] != species:
        click(species)
    check("ready to close", shown() == (the_shops, species), shown())
    check("the settings keep it", str(QSettings().value("FilterMate/panels_apart")).lower() == "true")
    # Asked on 18/12/2026: until then the panel above brought the one the project gave it, or none, and the click on
    # the link sent away the panel it was meant to hold
    def duos_said():
        read = store.read_modules(project)
        return model.duos(read), model.explorers(read)

    check("open on two panels, the chain says what a click links", not chain.isChecked()
          and "Shops" in chain.toolTip() and "Tree species" in chain.toolTip(), chain.toolTip())
    pull()
    check("closed on two panels that show, both stay", shown() == (the_shops, species)
          and chain.isChecked() and not view.lower_row.isVisible(), (shown(), chain.isChecked()))
    check("they are a duo from now on, in the project too", duos_said()[0] == {ids["Shops"]: ids["Tree species"]}
          and driver._mates.get(the_shops) == species, (duos_said(), driver._mates))
    check("one tab for both, one for each panel they left", species not in tabs(view.row)
          and {the_shops, the_trees, shop_types} <= set(tabs(view.row)), tabs(view.row))
    shot("13_closed_again.png")
    click(shop_types)
    check("the panel they left opens alone, the chain not drawn closed beside it", shown() == (None, shop_types)
          and chain.isVisible() and not chain.isChecked() and "Shop types" in chain.toolTip(),
          (shown(), chain.isChecked(), chain.toolTip()))
    shot("13b_alone.png")
    click(the_shops)
    check("their tab opens both, the chain closed", shown() == (the_shops, species) and chain.isChecked(),
          (shown(), chain.isChecked()))
    pull()
    click("filtering")
    check("open again, FILTERING under the panel: the chain names both", view.apart
          and shown() == (the_shops, "filtering") and "Shops" in chain.toolTip() and "FILTERING" in chain.toolTip(),
          (shown(), chain.toolTip()))
    pull()
    check("closed on a panel above FILTERING, it stays in the place of EXPLORING", shown() == (the_shops, "filtering")
          and chain.isChecked() and duos_said() == ({}, [ids["Shops"]]), (shown(), duos_said()))
    shot("13c_above_filtering.png")
    click("exploring")
    check("and EXPLORING opens with FILTERING", shown() == ("exploring", "filtering") and chain.isChecked(), shown())
    click(the_shops)
    check("the panel comes back above FILTERING", shown() == (the_shops, "filtering"), shown())
    # The half above folded by the user: what shows below stays (the panel the half would come back to brought its
    # own, and sent away the only one in view)
    pull()
    click(species)
    click(the_shops)
    check("open, the half above folded over another panel", view.apart and shown() == (None, species), shown())
    pull()
    check("closed under a folded half, the panel below stays, alone", not view.apart and shown() == (None, species)
          and not chain.isChecked() and duos_said() == ({}, [ids["Shops"]]), (shown(), duos_said()))
    # One row of tabs, and two panels in view that make no duo: one opened beside the other, as the agent does
    click(the_trees)
    check("a panel alone above, the chain open", shown() == (the_trees, None) and not chain.isChecked(), shown())
    sections.open_section(shop_types)
    settle(500)
    check("another one opened under it: no duo, and the chain says it can make one",
          shown() == (the_trees, shop_types) and not view.apart and not chain.isChecked()
          and "Trees" in chain.toolTip() and "Shop types" in chain.toolTip(), (shown(), chain.toolTip()))
    pull()
    check("a click links them, with one row of tabs as before", shown() == (the_trees, shop_types) and not view.apart
          and chain.isChecked() and duos_said() == ({ids["Trees"]: ids["Shop types"]}, [ids["Shops"]]),
          (shown(), view.apart, duos_said()))
    whole("linked")
    shot("13d_linked_closed.png")
    click("exploring")

    # --- a panel that opens without another one: the chain keeps its line ------------------------------------------
    # 2026-12-18: the handle is off with one half open and drew nothing, the chain floated alone over the panel
    alone_id = modules.create("Alone", place="bottom", widget=dict(kind="values", layer=shops.id(), field="type",
                                                                   title="Types"))
    alone = model.section_key(alone_id)
    settle(800)
    check("a panel without another one opens alone, the handle off", shown() == (None, alone)
          and not handle.isEnabled(), (shown(), handle.isEnabled()))
    middle = handle.mapTo(chain.parentWidget(), handle.rect().center())
    check("the chain stands on its line there too", chain.isVisible() and handle.height() == 26
          and abs(chain.geometry().center().y() - middle.y()) <= 1
          and handle.width() - 28 <= grip()[0] <= handle.width() and 1 <= grip()[2] <= 4,
          (chain.isVisible(), handle.height(), grip(), handle.width()))
    shot("14_alone.png")
    modules.delete(alone_id)
    until(lambda: idle() and len(store.read_modules(project)) == 4, 30)
    settle(600)
    if shown() != ("exploring", "filtering"):
        click("exploring")
    check("that panel gone, EXPLORING and FILTERING open together, the handle on",
          shown() == ("exploring", "filtering") and handle.isEnabled() and chain.isVisible(),
          (shown(), handle.isEnabled()))
    menu = view.row.more_menu()
    next(action for action in menu.actions() if action.objectName() == "action_duo_chain").trigger()
    menu.deleteLater()
    settle(500)
    check("the list opens it too", view.apart and shown() == ("exploring", "filtering"), shown())
    sections.set_headers("rails")
    settle(500)
    check("with the two rails, no chain and no second row", not chain.isVisible() and not view.lower_row.isVisible()
          and handle.height() == before, (chain.isVisible(), handle.height()))
    sections.set_headers("rail")
    settle(500)
    check("back to the tabs, as it was left", view.apart and chain.isVisible() and view.lower_row.isVisible())
    for module in store.read_modules(project):
        modules.delete(module["id"])
    until(lambda: idle() and not store.read_modules(project), 30)
    settle(900)
    check("the last panel gone, EXPLORING and FILTERING are as ever", shown() == ("exploring", "filtering")
          and not chain.isVisible() and not view.lower_row.isVisible() and lines() == ("exploring", "filtering"),
          (shown(), chain.isVisible(), lines()))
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
