"""EXPLORING and FILTERING as one duo, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- one card says how to choose in the source layer: one feature, several, an expression;
- the layers to filter, the features checked one by one and the layers to export are each one field: it opens a list
  with boxes, stays open while they are checked, and says what is checked once closed;
- a first layer checked turns its key on and sets the relation that is shown;
- what the band and the list announce is what Filter keeps, with a relation, a distance and each of the four words;
- Filter and Undo act with FILTERING folded, as long as the band is in view;
- edited, a panel keeps its cards: the words of EXPLORING are moved, the relation and the distance are rows again for
  FILTERING; the fields go back to their rows for the two rails, the stacked headers and a panel taken out;
- the band of EXPORTING says what Export would write.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "EXPLORING and FILTERING as one duo",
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


def make(name, geometry, fields, rows):
    memory = QgsVectorLayer(f"{geometry}?crs=EPSG:2154&" + "&".join("field=" + f for f in fields), name, "memory")
    features = []
    for wkt, values in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes(list(values))
        item.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path + "|layername=" + name, name, "ogr")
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
    layers = [make("Quartiers", "Polygon", ("id:integer", "nom:string(30)"), quarters)]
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
    native, sections, editor = dock._fm_native, dock._fm_sections, dock._fm_layout_editor
    quarters, places, trees, stops = layers
    cards, choice, counts = native.filtering, native.choice, native.counts
    require("the cards and the band", cards is not None and cards.on and cards.joined and choice.on)
    page = sections._pages["filtering"]
    check("the cards hold no width of the rows they replaced", sections._splitter.minimumWidth() == 0
          and page.width() <= sections._splitter.contentsRect().width(),
          (dock.width(), dock.minimumWidth(), dock.widget().minimumSizeHint().width(), sections._splitter.minimumWidth()))
    strip, opened = native.extras()._strip, dock.width()

    def shown():
        return places.featureCount(), trees.featureCount()

    def found():
        return {layer_id: len(match.ids) for layer_id, match in counts._found.items()}

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(250)

    # --- what is chosen, and the layers to filter ---------------------------------------------------------------
    dock.mFeaturePickerWidget_exploring_single_selection.setFeature(1)
    check("the band names the feature", until(lambda: strip.caption() == "Centre", 10), strip.caption())
    check("as a label with its cross", [chip.property("fm_text") for chip in strip.chips()] == ["Centre"]
          and strip.chips()[0].text().endswith("×"), [chip.text() for chip in strip.chips()])
    shot("01_start.png")
    combo = dock.checkableComboBoxLayer_filtering_layers_to_filter
    check("one field for the layers to filter", cards.field.isVisible() and not combo.isVisible()
          and cards.field.names() == [])
    check("nobody chose yet: nothing is selected on the map", quarters.selectedFeatureCount() == 0)
    check("it opens, stays open and closes", pick(cards.field, "Lieux", "Arbres"))
    check("what they are filtered by is on the map", quarters.selectedFeatureIds() == [1], quarters.selectedFeatureIds())
    check("it says what is checked", cards.field.names() == ["Arbres", "Lieux"], cards.field.names())
    check("the list of the form holds it", len(combo.checkedItems()) == 2, combo.checkedItems())
    check("its key is on, and the relation shown is set",
          dock.pushButton_checkable_filtering_layers_to_filter.isChecked()
          and dock.pushButton_checkable_filtering_geometric_predicates.isChecked()
          and dock.comboBox_filtering_geometric_predicates.checkedItems() == ["Intersect"],
          dock.comboBox_filtering_geometric_predicates.checkedItems())
    check("each layer says what it would keep", until(lambda: found() == {places.id(): 12, trees.id(): 15}, 20),
          found())
    settle(400)
    check("the band says the sum", strip.value().startswith("27 "), strip.value())
    # The looks of the band of the panels (chosen by the user on 18/12/2026)
    check("a choice waits for Filter: the selection colour of the project, its sign, « Clear »",
          strip.state() == "chosen" and "frame_selection_strip" in strip.styleSheet()
          and strip.link_role() == "clear" and strip.link().isVisible(), (strip.state(), strip.link_role()))
    check("the tooltip of the field too", "12" in cards.field.toolTip() and "15" in cards.field.toolTip(),
          cards.field.toolTip())
    shot("02_checked.png")

    # --- the four words, the distance ---------------------------------------------------------------------------
    for way, index in (("refine", 0), ("add", 2), ("exclude", 1)):
        press(cards.ways.button(way))
        check("word: " + way, cards.way() == way and [field.currentIndex() for field in (
            dock.comboBox_filtering_source_layer_combine_operator,
            dock.comboBox_filtering_other_layers_combine_operator)] == [index, index])
    press(cards.ways.button("replace"))
    check("word: replace", cards.way() == "replace"
          and not dock.pushButton_checkable_filtering_current_layer_combine_operator.isChecked())
    spin = dock.mQgsDoubleSpinBox_filtering_buffer_value
    spin.setFocus()
    spin.lineEdit().selectAll()
    QTest.keyClicks(spin.lineEdit(), "150")
    QTest.keyClick(spin.lineEdit(), Qt.Key.Key_Return)
    settle(600)
    check("a distance typed turns its key on", dock.pushButton_checkable_filtering_buffer_value.isChecked()
          and spin.value() == 150, spin.value())
    until(lambda: len(counts._found) == 2, 15)
    settle(600)
    announced = found()
    cards.options.setCollapsed(False)
    settle(400)
    operators = (dock.comboBox_filtering_source_layer_combine_operator,
                 dock.comboBox_filtering_other_layers_combine_operator)
    check("no AND, OR nor NOT in the options: the four words say it",
          not any(field.isVisible() or cards.options.isAncestorOf(field) for field in operators))
    check("the list of the layers to filter stays", cards.field.isVisible() and cards.field.names() == ["Arbres", "Lieux"],
          cards.field.names())
    # Asked on 18/12/2026: the icon beside the source layer said what a line of the options says in words
    centroid = dock.checkBox_filtering_use_centroids_source_layer
    check("the centroid of the source is a line of the options, no icon beside the source layer",
          centroid.isHidden() and cards.source_centroid.isVisible()
          and cards.source_centroid.isChecked() == centroid.isChecked(),
          (centroid.isHidden(), cards.source_centroid.isVisible()))
    press(cards.source_centroid)
    turned_on = centroid.isChecked() and cards.source_centroid.isChecked()
    press(cards.source_centroid)
    check("and that line still turns it on and off", turned_on and not centroid.isChecked()
          and not cards.source_centroid.isChecked(), (turned_on, centroid.isChecked()))
    until(lambda: len(counts._found) == 2, 15)
    settle(600)
    shot("03_options.png")
    press(cards.ways.button("add"))
    operators[0].setCurrentIndex(0)  # two sides set apart before, when the form showed them
    settle(300)
    check("two sides set apart: no word is said, and nothing is changed", cards.ways.current() == ""
          and [field.currentIndex() for field in operators] == [0, 2] and "two ways" in cards.said.text(),
          (cards.ways.current(), cards.said.text()))
    press(cards.ways.button("refine"))
    check("a word sets them alike", cards.way() == "refine" and [field.currentIndex() for field in operators] == [0, 0])
    press(cards.ways.button("replace"))
    until(lambda: len(counts._found) == 2, 15)
    settle(600)
    cards.options.setCollapsed(True)
    press(dock.pushButton_action_filter)
    until(lambda: places.subsetString() and trees.subsetString() and idle(), 60)
    settle(1200)
    check("Filter keeps what was announced", announced == {places.id(): places.featureCount(),
                                                           trees.id(): trees.featureCount()}, (announced, shown()))
    check("filtered by the choice: blue with the funnel, « kept », « Unfilter »",
          until(lambda: strip.state() == "kept" and strip.value().endswith(" kept"), 10)
          and strip.styleSheet() == "" and strip.link_role() == "unfilter",
          (strip.state(), strip.value(), strip.link_role()))
    shot("04_filtered.png")
    offered = dock._unfilter_menu.choice()
    check("Unfilter acts on the active layer", offered[0].name == "ACTIVE" and offered[1] == [quarters.name()], offered)
    press(dock.pushButton_action_unfilter)
    until(lambda: not quarters.subsetString() and idle(), 60)
    settle(800)
    check("it alone is free", not quarters.subsetString() and places.subsetString() and trees.subsetString(), shown())
    check("the source free, the choice waits again, the layers still filtered are said",
          until(lambda: strip.state() == "chosen", 10) and strip.link_role() == "unfilter",
          (strip.state(), strip.link_role()))
    offered = dock._unfilter_menu.choice()
    check("the active layer is not filtered: Unfilter asks which of the others", offered[0].name == "MENU"
          and set(offered[1]) == {places.name(), trees.name()}, offered)
    dock._unfilter_menu._unfilter([trees.id()], None, whole=True)  # one ticked in the bubble
    until(lambda: not trees.subsetString() and idle(), 60)
    settle(800)
    check("the one ticked is free, the other is not", not trees.subsetString() and places.subsetString() != "",
          (places.subsetString(), trees.subsetString()))
    dock._unfilter_menu._unfilter([places.id(), trees.id()], None, whole=True)
    until(lambda: not places.subsetString() and not trees.subsetString() and idle(), 60)
    settle(800)
    check("and everything is back", shown() == (57, 65), shown())
    check("nothing filtered, the choice still waits: « Clear »", until(lambda: strip.link_role() == "clear", 10)
          and strip.state() == "chosen", (strip.state(), strip.link_role()))
    press(strip.link())
    check("« Clear » takes the feature back: nothing chosen, the band at rest",
          until(lambda: strip.state() == "rest", 10) and strip.caption() == "Nothing chosen"
          and strip.link().isHidden(), (strip.state(), strip.caption(), strip.link_role()))
    shot("04b_rest.png")
    dock.mFeaturePickerWidget_exploring_single_selection.setFeature(1)
    check("chosen again", until(lambda: strip.caption() == "Centre" and found() == announced, 20), found())
    settle(600)

    # --- with FILTERING folded, under AGENT ---------------------------------------------------------------------
    view.fold_below()
    settle(500)
    check("folded, the band stays and Filter acts", strip.isVisible() and dock.pushButton_action_filter.isEnabled()
          and sections.acting_key() == "filtering")
    press(dock.pushButton_action_filter)
    until(lambda: places.subsetString() and trees.subsetString() and idle(), 60)
    settle(1000)
    check("it filters", announced == {places.id(): places.featureCount(), trees.id(): trees.featureCount()}, shown())
    press(dock.pushButton_action_undo_filter)
    until(lambda: not places.subsetString() and idle(), 60)
    settle(800)
    check("Undo acts too", shown() == (57, 65), shown())
    press(dock.pushButton_action_filter)
    until(lambda: places.subsetString() and trees.subsetString() and idle(), 60)
    settle(1000)
    check("filtered again, the band says « Unfilter »", until(lambda: strip.link_role() == "unfilter", 10),
          strip.link_role())
    press(strip.link())
    until(lambda: not places.subsetString() and not trees.subsetString() and idle(), 60)
    settle(800)
    check("its link frees the source and the layers to filter at once", shown() == (57, 65)
          and not quarters.subsetString(), (shown(), quarters.subsetString()))
    check("and the choice stays, waiting", until(lambda: strip.state() == "chosen", 10)
          and strip.link_role() == "clear" and strip.caption() == "Centre", (strip.state(), strip.link_role()))
    view.fold_below()
    settle(500)

    # --- several features, an expression ------------------------------------------------------------------------
    press(choice.segments("single_selection").button("multiple_selection"))
    settle(900)
    picker = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    field = choice.several
    check("the features are one field too", field is not None and field.isVisible() and not picker.isVisible())
    press(field)
    settle(400)
    listed = picker.list_widgets[quarters.id()]
    check("it opens their list", field.popup.isVisible() and listed.isVisible() and listed.count() == 6, listed.count())
    for row in range(6):
        if listed.item(row).text() in ("Centre", "Port"):
            QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             listed.visualItemRect(listed.item(row)).center())
            settle(400)
    field.popup.grab().save(str(SHOTS / "05_features.png"))
    check("it stays open", field.popup.isVisible())
    QTest.keyClick(listed, Qt.Key.Key_Escape)
    settle(900)
    check("it says the features", not field.popup.isVisible() and field.names() == ["Centre", "Port"], field.names())
    check("so does the band", strip.caption() == "Centre, Port", strip.caption())
    check("each feature a label, their number said by them", [chip.property("fm_text") for chip in strip._chips]
          == ["Centre", "Port"] and "feature" not in strip.value(),
          ([chip.text() for chip in strip.chips()], strip.value()))
    # Narrow (the dock of QGIS 4.4 here): the names in words when a label cannot hold a name begun with « +1 »
    check("a short name stays whole beside the count of the others, or the names are said in words",
          (bool(strip.chips()) and strip.chips()[0].text().startswith("Centre"))
          or (not strip.chips() and strip._caption.isVisible()), ([chip.text() for chip in strip.chips()],
                                                                    strip._caption.text(), strip._value.text()))
    check("what the choice keeps is read whole beside them", strip._value.text() == strip.value(),
          (strip._value.text(), strip.value()))
    # The line of what is chosen asks for the width it is given: the dock must not grow with it
    check("whatever is chosen, the sections leave the dock its narrowest width", sections._splitter.minimumWidth() == 0
          and dock.width() == opened, (opened, dock.width(), sections._splitter.minimumWidth()))
    shot("06_several.png")
    holder = dock.parentWidget() if hasattr(dock.parentWidget(), "isFloating") else dock
    narrow = holder.width()
    qgis.utils.iface.mainWindow().resizeDocks([holder], [narrow + 140], Qt.Orientation.Horizontal)
    settle(600)
    check("wider, each feature a label", [chip.property("fm_text") for chip in strip.chips()][:1] == ["Centre"]
          and not strip._caption.isVisible(), ([chip.text() for chip in strip.chips()], holder.width()))
    shot("06b_several_wide.png")
    first = strip.chips()[0] if strip.chips() else None
    if first is not None:
        press(first)
        settle(900)
    check("the cross of a label takes that feature back, the other stays", field.names() == ["Port"]
          and until(lambda: strip.caption() == "Port", 10), (field.names(), strip.caption()))
    qgis.utils.iface.mainWindow().resizeDocks([holder], [narrow], Qt.Orientation.Horizontal)
    settle(600)
    press(choice.segments("multiple_selection").button("custom_selection"))
    settle(600)
    dock.mFieldExpressionWidget_exploring_custom_selection.setExpression('"id" in (1, 2)')
    settle(2500)
    check("one card at a time", [dock.mGroupBox_exploring_single_selection.isVisible(),
                                 dock.mGroupBox_exploring_multiple_selection.isVisible(),
                                 dock.mGroupBox_exploring_custom_selection.isVisible()] == [False, False, True])
    until(lambda: len(counts._found) == 2, 15)
    settle(600)
    announced = found()
    check("the band says the expression and its sum", strip.caption() == '"id" in (1, 2)'
          and (" · " + str(sum(announced.values())) + " ") in strip.value() and shown() != tuple(
              announced.get(layer.id()) for layer in (places, trees)), (strip.caption(), strip.value(), announced))
    check("and its features are on the map", sorted(quarters.selectedFeatureIds()) == [1, 2],
          quarters.selectedFeatureIds())
    shot("07_expression.png")
    press(dock.pushButton_action_filter)
    until(lambda: places.subsetString() and trees.subsetString() and idle(), 60)
    settle(1000)
    check("Filter keeps that", announced == {places.id(): places.featureCount(), trees.id(): trees.featureCount()},
          (announced, shown()))
    press(dock.pushButton_action_undo_filter)
    until(lambda: not places.subsetString() and idle(), 60)
    settle(800)
    press(choice.segments("custom_selection").button("single_selection"))
    settle(600)

    # --- whose choice is on the map: the last place the user chose in --------------------------------------------
    modules, panels = dock._fm_modules, dock._fm_panels
    _picker, (previous, following) = choice._arrows()
    check("« Select » is on", dock.pushButton_checkable_exploring_selecting.isChecked())
    press(following)
    settle(1200)
    check("a feature chosen here is selected on the map", quarters.selectedFeatureCount() == 1,
          quarters.selectedFeatureCount())
    from filter_mate.core.modules import model
    panel = modules.create("Count", widget=dict(kind="stat", layer=quarters.id(), title="Count", aggregate="count"))
    modules.save_widget(panel, dict(kind="values", layer=quarters.id(), title="Names", field="nom"))
    panels.to_window(model.section_key(panel))
    click("exploring")
    settle(1200)
    require("EXPLORING in the dock, the panel in the window", dock.mGroupBox_exploring_single_selection.isVisible()
            and modules.tab(panel).control(next(row["id"] for row in modules.tab(panel).widgets()
                                                if row["title"] == "Names")).isVisible())
    names = modules.tab(panel).control(next(row["id"] for row in modules.tab(panel).widgets()
                                            if row["title"] == "Names"))
    for row in range(names.values.count()):
        if names.values.item(row).data(Qt.ItemDataRole.UserRole) != "Port":
            names.values.item(row).setCheckState(Qt.CheckState.Unchecked)
    names.flush()
    settle(900)
    chosen = quarters.selectedFeatureIds()
    modules.run(panel, "filter")
    until(lambda: quarters.subsetString() and modules._feedback is None and idle(), 60)
    settle(1500)
    check("a panel used: EXPLORING read again selects nothing", len(chosen) == 1 and quarters.featureCount() == 1
          and quarters.selectedFeatureCount() == 0, (chosen, quarters.subsetString(), quarters.selectedFeatureIds()))
    modules.run(panel, "unfilter")
    until(lambda: not quarters.subsetString() and modules._feedback is None and idle(), 60)
    settle(1500)
    check("nor after Unfilter", quarters.selectedFeatureIds() in ([], chosen), quarters.selectedFeatureIds())
    press(following if following.isEnabled() else previous)
    settle(1200)
    check("used again, EXPLORING has the map", quarters.selectedFeatureCount() == 1
          and quarters.selectedFeatureIds() != chosen, (quarters.selectedFeatureIds(), chosen))
    modules.delete(panel)
    settle(900)

    # --- EXPORTING ----------------------------------------------------------------------------------------------
    click("exporting")
    settle(400)
    check("no layer to export yet", view.export_band.isVisible() and native.exported.names() == [],
          view.export_band.label.full_text())
    export = dock.pushButton_action_export
    check("Export is not in colour with nothing to export, and can still be clicked",
          export.property("fm_main") == "idle" and export.isEnabled() and bool(export.text()),
          export.property("fm_main"))
    exporting = native.exporting
    check("EXPORTING in cards", exporting.on and exporting.layers.isVisible()
          and all(card.isVisible() for card in exporting.cards)
          and not any(editor.rows[name].holder.isVisible() or editor.rows[name].button.isVisible()
                      for name in exporting.lent()), (exporting.on, exporting.lent()))
    over = [(line.objectName(), line.geometry(), line.label.text()) for line in exporting.lines.values()
            if not line.parentWidget().rect().contains(line.geometry())]
    check("each setting inside its card", not over, over)
    shot("08_export_empty.png")
    check("the same field", pick(native.exported, "Lieux", "Arbres"))
    settle(300)
    check("its key is on, and the band says what is written",
          dock.pushButton_checkable_exporting_layers.isChecked()
          and all(word in view.export_band.label.full_text() for word in ("57", "65", "Lieux", "Arbres")),
          view.export_band.label.full_text())
    check("Export acts", export.isEnabled() and export.property("fm_main") == "on", export.property("fm_main"))
    line, key = exporting.lines["exporting.format"], dock.pushButton_checkable_exporting_datatype
    was = key.isChecked()
    line.box.click()
    settle(200)
    check("a box is the key of its setting", key.isChecked() != was and line.box.isChecked() == key.isChecked()
          and dock.comboBox_exporting_datatype.isEnabled() == key.isChecked(), (was, key.isChecked()))
    shot("08_export.png")
    if key.isChecked() != was:
        line.box.click()
    until(lambda: not editor._busy(), 30)
    editor.begin_panel("exporting")
    settle(600)
    check("EXPORTING edited: its rows, to be moved", not exporting.on and not exporting.layers.isVisible()
          and all(editor.rows["exporting." + name].holder.isVisible() for name in
                  ("layers", "projection", "styles", "format", "folder", "zip")) and native.exported.isVisible())
    shot("08_export_edited.png")
    editor.finish()
    settle(600)
    check("edited no longer: its cards", exporting.on and exporting.layers.isVisible()
          and exporting.layers.isAncestorOf(native.exported) and native.exported.isVisible())
    click("exploring")
    settle(500)

    # --- the fields go back to their rows -----------------------------------------------------------------------
    def at_home():
        """Every field in the row of the form it came from."""
        home = dock.horizontalLayout_exploring_multiple_feature_picker
        return (not cards.joined and not cards.on and not choice.on and combo.parentWidget() is not None
                and home.indexOf(dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection) == 0
                and combo.isVisibleTo(dock) and not cards.field.isVisible())

    until(lambda: not editor._busy(), 30)
    editor.begin_panel("filtering")
    settle(600)
    relation, distance = dock.comboBox_filtering_geometric_predicates, dock.mQgsDoubleSpinBox_filtering_buffer_value
    grip = cards.targets.heading
    check("FILTERING edited: its cards, and the relation and the distance on their rows", cards.on and not cards.joined
          and choice.on and cards.field.isVisible() and relation.isVisible() and distance.isVisible()
          and editor.rows["filtering.predicates"].holder.isAncestorOf(relation)
          and editor.rows["filtering.buffer"].holder.isAncestorOf(distance), (cards.joined, cards.on, choice.on))
    check("FILTERING edited: what a card holds waits", not cards.field.isEnabled() and not cards.ways.isEnabled()
          and not cards.options.isEnabled())
    check("FILTERING edited: the grip on the band of the card", grip is not None and grip.isVisible()
          and grip.isEnabled() and 0 <= grip.y() - cards.targets.y() <= 8 and grip.height() == 24
          and grip.geometry().right() <= cards.targets.geometry().right(), grip is not None and grip.geometry())
    grips = {name: (getattr(cards, name).heading.rect(), getattr(cards, name).heading.layout().itemAt(1).widget().geometry())
             for name in ("targets", "combine")}
    check("FILTERING edited: the grip of each card is drawn whole, moved or not", all(
          (held.width(), held.height()) == (24, 24) and place.contains(held) for place, held in grips.values()), grips)
    shot("09_edited.png")
    require("a card moves", editor.move_row("filtering.combine", "filtering", 1))
    settle(400)
    check("moved: the card and its grip", cards.combine.isVisible()
          and cards.combine.mapTo(dock, cards.combine.rect().topLeft()).y()
          < cards.targets.mapTo(dock, cards.targets.rect().topLeft()).y() and cards.combine.heading.isVisible())
    editor.undo()
    editor.finish()
    settle(600)
    check("done: the fields live again", cards.field.isEnabled() and cards.ways.isEnabled() and cards.options.isEnabled()
          and not cards.targets.heading.isVisible())

    require("EXPLORING is edited", editor.begin_panel("exploring"))
    settle(600)
    line = choice.segments(choice.current())
    check("EXPLORING edited: one card, as it will be seen", choice.on and cards.on and cards.joined
          and not native.extras()._card.isVisible() and line.isVisible()
          and sum(choice.group(key).isVisible() for key in line.keys()) == 1, (choice.on, cards.on, cards.joined))
    check("EXPLORING edited: its words are the handles, the rest waits", line.button("multiple_selection").isEnabled()
          and not dock.mFeaturePickerWidget_exploring_single_selection.isEnabled(), line.keys())
    button = editor.exploring_button
    check("EXPLORING edited: the button of its tools is whole", button.isVisible()
          and button.width() >= button.minimumSizeHint().width() and not button.icon().isNull(),
          (button.width(), button.minimumSizeHint().width(), button.text()))
    check("EXPLORING edited: one line of buttons, its whole name in the tooltip", editor.toolbar.height() <= 56
          and editor.mode_label.toolTip() == "EDIT LAYOUT · EXPLORING", (editor.toolbar.height(), editor.mode_label.text()))
    shot("09_edited_exploring.png")
    first = line.button(line.keys()[0])
    before = line.keys()
    first.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(first, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
    settle(400)
    check("Alt+Right moves the word one place", line.keys() == [before[1], before[0], before[2]]
          and all(choice.segments(key).keys() == line.keys() for key in before)
          and first.x() > line.button(before[1]).x(), line.keys())
    check("the word keeps the keyboard", dock.focusWidget() is first, dock.focusWidget())
    drag = editor._exploring_drag
    last = line.button(line.keys()[-1])
    names = native.words("vector")
    drag._moving = "groups", "vector", names[first]
    drag._point = last.mapTo(drag.page, last.rect().center()) - QPoint(4, 0)
    place = drag._indicate()
    check("dragged over the last word, before it", place[0] == names[last] and drag._line.isVisible()
          and drag._line.height() == last.height() and drag._line.width() == 3, place)
    drag._point += QPoint(12, 0)
    check("dragged past it, after it", drag._indicate()[0] is None)
    drag._moving = None
    drag._clear_indicator()
    was = choice.current()
    QTest.mouseClick(last, Qt.MouseButton.LeftButton)
    settle(250)
    check("a click on a word chooses nothing while it is edited", choice.current() == was)
    editor.undo()
    settle(300)
    check("undone: the words of before", line.keys() == before, line.keys())
    editor.redo()
    editor.finish()
    settle(600)
    check("done: the order is kept", line.keys() == [before[1], before[0], before[2]]
          and dock.mFeaturePickerWidget_exploring_single_selection.isEnabled(), line.keys())
    require("edited again", editor.begin_panel("exploring"))
    editor.set_exploring_groups("vector", [names[line.button(key)] for key in before])
    editor.finish()
    settle(400)
    require("the whole dock is edited", editor.begin())
    settle(600)
    check("the whole dock edited: the cards, and the rows of the band", choice.on and cards.on and not cards.joined
          and relation.isVisibleTo(dock), (cards.joined, cards.on, choice.on))
    editor.finish()
    settle(600)
    check("done: the cards", cards.on and cards.joined and choice.on and cards.field.names() == ["Arbres", "Lieux"],
          cards.field.names())
    for mode in ("rails", "stacked"):
        sections.set_headers(mode)
        settle(600)
        check(mode + ": the form of 5.1.1", at_home(), (cards.joined, cards.on, choice.on))
        check(mode + ": with the icon of the centroid of the source", not centroid.isHidden())
        page = sections._pages["filtering"]
        check(mode + ": no row of FILTERING is cut on the right", centroid.isVisible() and page.isVisible()
              and centroid.visibleRegion().boundingRect().width() == centroid.width(),
              (dock.width(), page.width(), centroid.visibleRegion().boundingRect().width(), centroid.width()))
        shot(f"10_{mode}.png")
    sections.set_headers("rail")
    settle(600)
    check("tabs: the cards again", cards.on and cards.joined and cards.field.isVisible()
          and choice.several.holds(picker))
    check("and no icon of the centroid beside the source layer", centroid.isHidden())
    check("and nothing holds the width of the dock any more", sections._splitter.minimumWidth() == 0,
          sections._splitter.minimumWidth())
    require("FILTERING taken out", dock._fm_panels.detach("filtering"))
    settle(900)
    check("alone, it has its relation back", not cards.joined and cards.on
          and not strip.isAncestorOf(dock.comboBox_filtering_geometric_predicates))
    source = dock.comboBox_filtering_current_layer
    check("alone, its source layer on its first row, without the icon of the centroid", source.isVisible()
          and not dock.frame_exploring.isAncestorOf(source) and centroid.isHidden(),
          (source.isVisible(), centroid.isHidden()))
    source.window().grab().save(str(SHOTS / "10_filtering_alone.png"))
    host = native.extras()._strip_host
    check("the band alone at the foot of EXPLORING has the looks of the band of the panels, without the layers to "
          "filter", not strip.is_joined() and host.isVisible() and strip.state() in ("chosen", "kept")
          and "matching" not in strip.value() and "kept" not in strip.value(),
          (strip.is_joined(), host.isVisible(), strip.state(), strip.value()))
    shot("10b_exploring_alone.png")
    dock._fm_panels.attach("filtering")
    settle(900)
    check("back in the dock, the band too", cards.joined
          and strip.isAncestorOf(dock.comboBox_filtering_geometric_predicates))

    # --- other layers -------------------------------------------------------------------------------------------
    qgis.utils.iface.setActiveLayer(places)
    settle(1200)
    check("another source is no target of itself", "Lieux" not in " ".join(
        str(cards.list.model().index(row, 0).data()) for row in range(cards.list.model().rowCount())))
    qgis.utils.iface.setActiveLayer(quarters)
    settle(1200)
    check("the first one finds its layers again", cards.field.names() == ["Arbres", "Lieux"], cards.field.names())
    # the ends and the segments of the buffer, chosen after a change of layer, are those of the layer when it comes back
    if not dock.pushButton_checkable_filtering_buffer_value.isChecked():
        dock.pushButton_checkable_filtering_buffer_value.click()
    ends, segments = dock.comboBox_filtering_buffer_type, dock.mQgsSpinBox_filtering_buffer_segments
    spin.setValue(90)
    ends.setCurrentIndex(2)
    segments.setValue(9)
    settle(900)
    kept = dock.PROJECT_LAYERS[quarters.id()]["filtering"]
    check("the buffer is written for its layer", (kept["buffer_type"], kept["buffer_segments"], kept["buffer_value"])
          == (ends.currentData(), 9, 90) and kept["buffer_type"] == "Square", kept)  # the key, not its word
    qgis.utils.iface.setActiveLayer(places)
    settle(1200)
    check("another layer has its own", (ends.currentIndex(), segments.value(), spin.value()) == (0, 8, 0),
          (ends.currentIndex(), segments.value()))
    qgis.utils.iface.setActiveLayer(quarters)
    settle(1200)
    check("and it comes back", (ends.currentIndex(), segments.value(), spin.value()) == (2, 9, 90),
          (ends.currentIndex(), segments.value(), spin.value()))
    # a distance by expression too: the cards listen to its button, as the dock does (2026-12-25)
    by_expression = dock.mPropertyOverrideButton_filtering_buffer_value_property

    def by_its_menu(word):
        """Given by a program, an expression is not said (setToProperty): only by the menu and the dialog of QGIS."""
        menu = by_expression.menu()
        menu.aboutToShow.emit()
        next(action for action in menu.actions() if action.text() == word).trigger()
        settle(900)

    QgsApplication.clipboard().setText('"id" * 10')
    by_its_menu("Paste")
    kept = dock.PROJECT_LAYERS[quarters.id()]["filtering"]
    check("a distance by expression is written for its layer", (kept["buffer_value_property"],
          kept["buffer_value_expression"]) == (True, '"id" * 10') and not spin.isEnabled(), kept)
    qgis.utils.iface.setActiveLayer(places)
    settle(1200)
    check("another layer has none", not by_expression.isActive() and not dock.PROJECT_LAYERS[places.id()]["filtering"]
          ["buffer_value_property"], by_expression.toProperty().asExpression())
    qgis.utils.iface.setActiveLayer(quarters)
    settle(1200)
    check("and the expression comes back", by_expression.isActive()
          and by_expression.toProperty().asExpression() == '"id" * 10', by_expression.toProperty().asExpression())
    by_its_menu("Clear")
    kept = dock.PROJECT_LAYERS[quarters.id()]["filtering"]
    check("taken off, the distance typed is that of the layer again", (kept["buffer_value_property"],
          kept["buffer_value_expression"], spin.value(), spin.isEnabled()) == (False, "", 90, True), kept)
    # a distance typed: one write by digit, which must not be felt
    start = time.monotonic()
    for value in range(100, 120):
        spin.setValue(value)
    spent = (time.monotonic() - start) / 20
    check("a distance is written at once", spent < 0.05, f"{spent * 1000:.1f} ms")
    print(f"a distance written in {spent * 1000:.1f} ms", flush=True)
    # a raster has no settings of its own in the project: the distance applies to it all the same, without a warning
    raster = QgsRasterLayer(plain_raster(), "Relief")
    QgsProject.instance().addMapLayer(raster)
    qgis.utils.iface.setActiveLayer(raster)
    settle(1500)
    said = len(qgis.utils.iface.messageBar().items())
    spin.setValue(75)
    settle(300)
    warned = [item.text() for item in qgis.utils.iface.messageBar().items()[said:]]
    check("a distance from a raster warns of nothing", not warned and dock.current_layer is raster, (warned, dock.current_layer))
    shot("12_raster.png")
    qgis.utils.iface.setActiveLayer(quarters)
    settle(1200)
    check("the layer before keeps its distance", spin.value() == 119, spin.value())
    QgsProject.instance().removeMapLayer(raster.id())
    QgsProject.instance().removeMapLayer(trees.id())
    settle(1500)
    check("a layer taken away leaves the field", cards.field.names() == ["Lieux"], cards.field.names())
    shot("11_end.png")

    # --- a project that arranged the rows of EXPORTING, and one that did not (review of 24/12/2026) ------------------
    project, keys = QgsProject.instance(), ("layers", "projection", "styles", "format", "folder", "zip")
    ordinary, arranged = str(WORK / "ordinary.qgz"), str(WORK / "arranged.qgz")
    until(lambda: not editor._busy(), 30)
    require("the ordinary project is saved", project.write(ordinary), project.error())
    require("EXPORTING is edited", editor.begin_panel("exporting"))
    require("a row moves", editor.move_row("exporting.zip", "exporting", 0))
    editor.finish()
    settle(600)
    require("the arranged project is saved", project.write(arranged), project.error())
    for name, path, in_cards in (("ordinary", ordinary, True), ("arranged", arranged, False), ("ordinary", ordinary, True)):
        require(f"the {name} project opens", project.read(path), project.error())
        until(lambda: dock.current_layer is not None and idle() and not editor._busy(), 60)
        settle(1500)
        if not editor.hosts["exporting"].page.isVisible():
            click("exporting")
        settle(400)
        seen = {key: editor.rows["exporting." + key].holder.isVisible() for key in keys}
        fields = [editor.rows["exporting." + key].control.isVisible() for key in keys[1:]]
        check(f"EXPORTING of the {name} project has all its settings, {'in cards' if in_cards else 'in its rows'}",
              native.exporting.on is in_cards and all(fields) and native.exported.isVisible()
              and all(card.isVisible() for card in native.exporting.cards) is in_cards
              and all(on is not in_cards for key, on in seen.items() if key != "layers"),
              (native.exporting.on, seen, fields))
        shot(f"13_export_{'cards' if in_cards else 'rows'}.png")


def plain_raster():
    """A GeoTIFF of 40 x 40 cells over the city."""
    import numpy
    from osgeo import gdal, osr
    path = str(WORK / "relief.tif")
    dataset = gdal.GetDriverByName("GTiff").Create(path, 40, 40, 1, gdal.GDT_Float32)
    extent = QgsProject.instance().mapLayersByName("Quartiers")[0].extent()
    dataset.SetGeoTransform((extent.xMinimum(), extent.width() / 40, 0, extent.yMaximum(), 0, -extent.height() / 40))
    reference = osr.SpatialReference()
    reference.ImportFromEPSG(2154)
    dataset.SetProjection(reference.ExportToWkt())
    dataset.GetRasterBand(1).WriteArray(numpy.add.outer(numpy.arange(40.0), numpy.arange(40.0)))
    dataset = None
    return path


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
