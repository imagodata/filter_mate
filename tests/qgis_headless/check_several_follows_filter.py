"""The list of several features of EXPLORING follows the filter of its layer, in the complete plugin.

Same harness as check_count_distance.py (run by QGIS with --code, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

25/12/2026: after Filter then Unfilter, the list went on offering only what the filter had left. It was read again by
Filter and by Undo alone, each asking for it.

What it holds:

- after Filter then Unfilter from its menu, the list offers every feature again, those ticked still ticked;
- a filter set or taken off by the Query Builder of QGIS (``setSubsetString``), or by a custom panel, is followed too;
- a ticked feature such a filter hides stays ticked, in the colour of the rows the filter hides, and what is chosen is
  announced to nobody as changed; it takes its colour back with its feature;
- the text typed above the list stays, and hides the rows read again as it hid those before; on a list cut at its limit
  it searches the whole layer;
- another field, or an expression, chosen in « Shown by » is what the rows then say;
- while « One » is open the list is not read; it is right as soon as « Several » opens;
- the list of one feature, linked to it, keeps nothing of the filter before either, also after a text was searched;
- a feature the filter hid, selected on the map right after Unfilter, is ticked in the list;
- what « Exclude » hid is ticked again once it is shown again, by Undo, Unfilter or QGIS: it is what Filter uses;
- while it is hidden, the field, the band and the line under the list say so, and only while Filter starts from it;
- once the filter changes, the ticked rows are selected on the map again, those it hides are read with the others.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(60, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
NAMES = {"Bastille": "square", "Concorde": "square", "Invalides": "museum", "Louvre": "museum", "Orsay": "museum",
         "Vosges": "square"}
MANY = 1500  # more than the list holds without a search (feature_picker_limit)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the list of several features and the filter of its layer",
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


def written(name, rows):
    layer = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(30)&field=kind:string(20)", name,
                           "memory")
    features = []
    for number, (label, kind) in enumerate(rows, 1):
        item = QgsFeature(layer.fields())
        item.setAttributes([number, label, kind])
        x, y = 650000 + 40 * (number % 50), 6860000 + 40 * (number // 50)
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        features.append(item)
    layer.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding, options.layerName = "GPKG", "UTF-8", name
    path = str(WORK / (name + ".gpkg"))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    made = QgsVectorLayer(path + "|layername=" + name, name, "ogr")
    assert made.isValid(), made.error().message()
    return made


def steps(dock, places, many):
    modules, sections = dock._fm_modules, dock._fm_sections
    choice, cards = dock._fm_native.choice, dock._fm_native.filtering
    several = dock.checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection
    one = dock.mFeaturePickerWidget_exploring_single_selection
    everything = sorted(NAMES)
    museums = [name for name in everything if NAMES[name] == "museum"]
    said = []

    def spy(*_args):
        said.append(several.getCheckedFeatureIds())

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(300)

    def rows(layer=places):
        listed = several.list_widgets.get(layer.id())
        return [listed.item(row) for row in range(listed.count())] if listed is not None else []

    def offered(layer=places):
        return [item.text() for item in rows(layer) if not item.isHidden()]

    def ticked(layer=places):
        return sorted(item.text() for item in rows(layer) if item.checkState() == Qt.CheckState.Checked)

    def greyed(layer=places):
        return sorted(item.text() for item in rows(layer) if item.data(4) == "False")

    def tick(*wanted):
        listed = several.list_widgets[places.id()]
        for item in rows():
            if (item.text() in wanted) != (item.checkState() == Qt.CheckState.Checked):
                listed.scrollToItem(item)
                QTest.mouseClick(listed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 listed.visualItemRect(item).center())
                settle(200)

    def group(name):
        press(choice.segments(choice.current()).button(name))
        settle(900)

    def open_list():
        """The field of the names chosen opens the list under it."""
        if not several.isVisible():
            press(choice.several)
            settle(300)

    def close_list():
        if several.isVisible():
            QTest.keyClick(choice.several.popup, Qt.Key.Key_Escape)
            settle(300)

    def fits(layer=places):
        """Every row is seen without scrolling."""
        listed = several.list_widgets[layer.id()]
        return listed.visualItemRect(listed.item(listed.count() - 1)).bottom() < listed.viewport().height()

    def search(text):
        """Typed above the list. Erased (the first text typed was, until 26/12/2026), it is typed again."""
        for turn in range(2):
            several.filter_le.setText(text)
            settle(900)
            if several.filter_le.text() == text:
                return
            check("a text typed stays", False, (text, turn))

    def follows(label, expected, layer=places):
        done = until(lambda: offered(layer) == expected, 6)
        return check(label, done, (offered(layer)[:12], len(offered(layer)), layer.subsetString()))

    def singles():
        """What the list of one feature offers, once read."""
        combo = one.findChild(QComboBox)
        until(lambda: not one.property("loading") and combo.count() > 0, 5)
        settle(600)
        return sorted(text for text in (combo.itemText(row) for row in range(combo.count())) if text in NAMES)

    def query(expression):
        """As the Query Builder of QGIS."""
        assert places.setSubsetString(expression), expression
        settle(500)

    dock.comboBox_filtering_current_layer.setLayer(places)
    settle(1500)
    require("the places are the source", dock.current_layer is places, dock.current_layer)
    group("multiple_selection")
    open_list()
    require("the list is shown", several.isVisible(), choice.current())
    follows("at first, every place", everything)

    # --- Filter, then Unfilter from the menu of its button ---
    cards.choose_way("replace")
    tick("Louvre", "Bastille")
    require("two places ticked", ticked() == ["Bastille", "Louvre"], ticked())
    close_list()
    check("Escape closes the list", not several.isVisible())
    press(dock.pushButton_action_filter)
    settle(300)
    until(idle, 60)
    settle(2500)
    require("Filter keeps the two places", places.featureCount() == 2, (places.featureCount(), places.subsetString()))
    open_list()
    follows("after Filter, the list offers what it left", ["Bastille", "Louvre"])
    choice.several.popup.grab().save(str(SHOTS / "01_filtered.png"))
    close_list()
    dock._unfilter_menu._unfilter([places.id()], None, whole=True)
    require("Unfilter", until(lambda: not places.subsetString() and idle(), 30), places.subsetString())
    settle(600)
    open_list()
    follows("after Unfilter, the list offers every place again", everything)
    check("it opens as high as its six rows", fits())
    check("after Unfilter, the two places are still ticked, no row greyed",
          ticked() == ["Bastille", "Louvre"] and not greyed(), (ticked(), greyed()))
    choice.several.popup.grab().save(str(SHOTS / "02_unfiltered.png"))

    # --- the Query Builder of QGIS, the list open ---
    several.updatingCheckedItemList.connect(spy)
    chosen = several.getCheckedFeatureIds()
    query("\"kind\" = 'museum'")
    follows("a filter set in QGIS: the list offers the museums, and the place ticked it hides",
            sorted(museums + ["Bastille"]))
    check("the place it hides is still ticked, greyed", ticked() == ["Bastille", "Louvre"]
          and greyed() == ["Bastille"], (ticked(), greyed()))
    check("what is chosen has not changed, and nobody is told it has",
          several.getCheckedFeatureIds() == chosen and not said, (several.getCheckedFeatureIds(), chosen, said))
    several.updatingCheckedItemList.disconnect(spy)  # the dock takes any listener for its own, and would not come back
    choice.several.popup.grab().save(str(SHOTS / "03_hidden_ticked.png"))
    query("")
    follows("taken off: every place", everything)
    check("the place takes its colour back", ticked() == ["Bastille", "Louvre"] and not greyed(), (ticked(), greyed()))

    # --- a text typed above the list ---
    search("o")
    typed = [name for name in everything if "o" in name.lower()]
    check("a text typed hides the others", offered() == typed, offered())
    query("\"kind\" = 'museum'")
    follows("typed, and a filter set", [name for name in typed if name in museums])
    query("")
    follows("typed, and the filter taken off", typed)
    check("the text is still there", several.filter_le.text() == "o", several.filter_le.text())
    several.filter_le.clear()
    settle(900)
    follows("the text taken off", everything)

    # --- « Shown by » something else ---
    shown_by = dock.mFieldExpressionWidget_exploring_multiple_selection
    capitals = [name.upper() for name in everything]
    for said_by, expected in (("kind", sorted(NAMES.values())), ('upper("name")', capitals), ("name", everything)):
        shown_by.setField(said_by)
        settle(900)
        follows("shown by " + said_by, expected)
        check("shown by " + said_by + ", the two places are still ticked",
              sorted(several.getCheckedFeatureIds()) == sorted(chosen), (several.getCheckedFeatureIds(), chosen))

    # --- a custom panel ---
    close_list()
    # ``look``: two short values would stand side by side, as buttons
    panel = modules.create("Kinds", widget=dict(kind="values", layer=places.id(), field="kind", title="Kinds", look=""))
    settle(600)
    from filter_mate.adapters.modules import store
    held = next(module for module in store.read_modules(QgsProject.instance()) if module["id"] == panel)
    kinds = modules.tab(panel).control(next(row["id"] for row in held["rows"] if row["kind"] == "values"))
    require("the panel lists the two kinds", kinds.values is not None and kinds.values.count() == 2, kinds)
    for index in range(kinds.values.count()):
        item = kinds.values.item(index)
        item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) == "square"
                           else Qt.CheckState.Unchecked)
    kinds.flush()
    settle(500)
    modules.run(panel, "filter")
    settle(500)
    until(idle, 30)
    settle(1500)
    if check("the panel filters", places.featureCount() == 3, (places.featureCount(), places.subsetString())):
        if "exploring" in sections._pages:
            sections.open_section("exploring")
            settle(900)
        open_list()
        squares = [name for name in everything if NAMES[name] == "square"]
        follows("a panel filtered: the list offers the squares", squares)
        close_list()
        dock._unfilter_menu._unfilter([places.id()], None, whole=True)
        until(lambda: not places.subsetString() and idle(), 30)
        settle(600)
        open_list()
        follows("unfiltered: every place", everything)
        close_list()
    modules.delete(panel)
    settle(900)
    query("")

    # --- the list closed, then « Several » away ---
    before = [item.text() for item in rows()]
    query("\"kind\" = 'square'")
    check("closed, the list is not read", [item.text() for item in rows()] == before, offered())
    query("")
    # Nothing ticked: with the two lists linked, « One » offers only what « Several » has ticked
    open_list()
    press(choice.several.popup.buttons[1])  # « None »
    check("nothing is ticked any more", not ticked(), ticked())
    query("\"kind\" = 'museum'")
    search("o")
    check("the museums with an « o »", offered() == ["Louvre", "Orsay"], offered())
    several.filter_le.clear()
    settle(900)
    close_list()
    group("single_selection")
    check("the list of one offers the museums", singles() == museums, singles())
    query("")
    check("the filter taken off, the list of one offers every place", singles() == everything,
          (singles(), one.filterExpression()))
    before = len(rows())
    query("\"kind\" = 'museum'")
    settle(900)
    check("while « One » is open, the list of several is not read", not several.isVisible() and len(rows()) == before,
          (several.isVisible(), before, len(rows())))
    check("the list of one offers the museums again", singles() == museums, singles())
    query("")
    check("then every place", singles() == everything, singles())
    query("\"kind\" = 'museum'")
    group("multiple_selection")
    open_list()
    follows("it is read as « Several » opens", museums)
    query("")
    follows("and every place again", everything)

    # --- selected on the map right after the filter went ---
    key = dock.pushButton_checkable_exploring_selecting
    if not key.isChecked():
        key.click()
    settle(600)
    query("\"kind\" = 'museum'")
    places.setSubsetString("")
    wanted = [feature.id() for feature in places.getFeatures() if feature["name"] in ("Vosges", "Concorde")]
    places.selectByIds(wanted)  # before the list had the time to be read again
    settle(1500)
    check("two places the filter hid, selected on the map, are ticked", ticked() == ["Concorde", "Vosges"],
          (ticked(), offered()))
    places.removeSelection()
    if key.isChecked():
        key.click()
    settle(600)

    # --- ticked, then unticked, one click after the other: « One » offers what is ticked ---
    def one_offers(label, expected):
        """Then « Several » again, with the same places ticked."""
        before = ticked()
        close_list()
        group("single_selection")
        check(label, singles() == expected, (singles(), one.filterExpression()))
        group("multiple_selection")
        open_list()
        check(label + "; back to « Several », the same are ticked", ticked() == before, (ticked(), before))

    press(choice.several.popup.buttons[1])  # « None »: letting go of the map leaves what is ticked
    settle(600)
    check("nothing is ticked nor selected", not ticked() and not places.selectedFeatureCount(), ticked())
    one_offers("nothing ticked: « One » offers every place", everything)
    tick("Bastille", "Louvre", "Orsay")
    one_offers("three ticked by hand: « One » offers these", ["Bastille", "Louvre", "Orsay"])
    tick("Bastille", "Orsay")
    one_offers("one of them unticked: the two that stay", ["Bastille", "Orsay"])
    tick("Bastille", "Vosges")
    query("\"kind\" = 'museum'")
    one_offers("a filter hides the two ticked: « One » offers the museums", museums)
    close_list()
    query("")
    group("single_selection")
    check("the filter taken off: the two ticked", singles() == ["Bastille", "Vosges"], singles())
    query("\"kind\" = 'museum'")
    settle(600)
    check("a filter that hides them while « One » is open: the museums too", singles() == museums, singles())
    query("")
    group("multiple_selection")
    open_list()
    tick("Bastille", "Orsay")
    tick("Bastille")
    tick()
    one_offers("the last ones unticked: every place", everything)
    if not key.isChecked():
        key.click()
    settle(600)
    places.selectByIds(wanted)
    settle(1500)
    check("two places selected on the map are ticked, and stay selected", ticked() == ["Concorde", "Vosges"]
          and sorted(places.selectedFeatureIds()) == sorted(wanted), (ticked(), places.selectedFeatureIds()))
    one_offers("selected on the map: « One » offers these", ["Concorde", "Vosges"])
    tick("Vosges")
    tick()
    settle(600)
    check("unticked, they are no longer selected on the map", not places.selectedFeatureCount(),
          places.selectedFeatureIds())
    one_offers("unticked by hand: every place", everything)

    # --- a feature chosen in « One », then others ticked: what is shown is what is used ---
    close_list()
    group("single_selection")
    orsay = next(feature for feature in places.getFeatures() if feature["name"] == "Orsay")
    singles()
    one.setFeature(orsay.id())
    settle(900)
    check("chosen in « One », it is selected on the map", places.selectedFeatureIds() == [orsay.id()],
          places.selectedFeatureIds())
    group("multiple_selection")
    open_list()
    tick("Concorde", "Vosges")
    close_list()
    group("single_selection")
    offered_now = singles()
    now = one.feature()
    check("« One » shows the feature selected on the map",
          [now.id()] == places.selectedFeatureIds() if now.isValid() else not places.selectedFeatureCount(),
          (now.isValid() and now["name"], places.selectedFeatureIds(), offered_now))
    query("\"kind\" = 'museum'")
    check("a filter hides the two ticked: « One » offers the museums", singles() == museums, singles())
    one.setFeature(orsay.id())
    settle(900)
    query("")
    offered_now = singles()
    check("chosen meanwhile, the filter taken off: it stays the choice, on the map too",
          offered_now == everything and one.feature().id() == orsay.id()
          and places.selectedFeatureIds() == [orsay.id()],
          (offered_now, one.feature().id(), places.selectedFeatureIds()))
    group("multiple_selection")
    open_list()
    check("« Several » opened again: the two are still ticked", ticked() == ["Concorde", "Vosges"], ticked())
    close_list()
    group("single_selection")
    offered_now = singles()
    now = one.feature()
    check("back in « One »: these two, and the one shown is the one on the map",
          offered_now == ["Concorde", "Vosges"] and [now.id()] == places.selectedFeatureIds(),
          (offered_now, now.isValid() and now["name"], places.selectedFeatureIds()))
    group("multiple_selection")
    open_list()
    press(choice.several.popup.buttons[1])  # « None »
    if key.isChecked():
        key.click()
    settle(600)

    # --- Filter, Undo, others ticked, Redo: the rows it hides are no longer ticked ---
    def act(name, shown=True):
        close_list()
        press(getattr(dock, f"pushButton_action_{name}"))
        settle(300)
        until(idle, 60)
        settle(2500)
        if shown:
            open_list()

    tick("Louvre", "Orsay")
    act("filter")
    follows("filtered on two museums", ["Louvre", "Orsay"])
    act("undo_filter")
    follows("undone: every place", everything)
    tick("Bastille", "Concorde")
    one_offers("two others ticked: « One » offers these", ["Bastille", "Concorde"])
    act("redo_filter")
    follows("done again: the two museums", ["Louvre", "Orsay"])
    check("those it hides are no longer ticked", not ticked(), ticked())
    one_offers("done again: « One » offers the two museums", ["Louvre", "Orsay"])
    act("undo_filter")
    follows("undone again: every place", everything)
    if not ticked():
        one_offers("undone again, nothing ticked: « One » offers every place", everything)
    press(choice.several.popup.buttons[1])  # « None »
    query("")

    # --- « Several » opened again: what is ticked there is the choice again, on the map too (26/12/2026) ---
    def selected():
        ids = set(places.selectedFeatureIds())
        return sorted(feature["name"] for feature in places.getFeatures() if feature.id() in ids)

    def used():
        """What Filter would start from."""
        return sorted(feature["name"] for feature in dock.get_current_features()[0])

    def choose(name):
        singles()
        one.setFeature(next(feature.id() for feature in places.getFeatures() if feature["name"] == name))
        settle(900)

    def leave_and_return():
        for layer in (many, places):
            close_list()
            dock.comboBox_filtering_current_layer.setLayer(layer)
            settle(2500)
        open_list()

    if not key.isChecked():
        key.click()
    settle(600)
    tick("Bastille", "Vosges")
    close_list()
    group("single_selection")
    choose("Bastille")
    check("one of the two chosen in « One »: alone on the map", selected() == ["Bastille"] == used(),
          (selected(), used()))
    group("multiple_selection")
    check("« Several » again: the two ticked are on the map, and used", selected() == ["Bastille", "Vosges"] == used(),
          (selected(), used()))
    open_list()
    check("its list open, nothing changed", ticked() == ["Bastille", "Vosges"] == selected(), (ticked(), selected()))
    press(choice.several.popup.buttons[1])  # « None »
    close_list()
    group("single_selection")
    choose("Louvre")
    group("multiple_selection")
    check("nothing ticked in « Several »: the map stays as « One » left it", selected() == ["Louvre"], selected())
    places.removeSelection()
    settle(900)

    # --- the rows ticked that Undo or Redo hides are no longer chosen, wherever the choice is read (26/12/2026) ---
    open_list()
    tick("Louvre", "Orsay")
    act("filter")
    act("undo_filter")
    check("filtered and undone: the two museums are still chosen", ticked() == ["Louvre", "Orsay"] == used(),
          (ticked(), used()))
    tick("Bastille", "Concorde")
    act("redo_filter")
    check("Redo hides the two ticked: nothing is chosen, on the map either",
          not ticked() and not used() and not selected(), (ticked(), used(), selected()))
    act("undo_filter")
    check("undone again: they do not come back", not ticked() and not used() and not selected(),
          (ticked(), used(), selected()))
    leave_and_return()
    check("nor when the layer is left and opened again", not ticked() and not used() and not selected(),
          (ticked(), used(), selected()))
    tick("Bastille", "Concorde")
    act("redo_filter")
    leave_and_return()
    act("undo_filter")
    check("nor when it was left while they were hidden", not ticked() and not used() and not selected(),
          (ticked(), used(), selected()))
    tick("Bastille", "Louvre")
    act("redo_filter")
    check("Redo hides one of the two ticked: the other one is chosen",
          ticked() == ["Louvre"] == used() == selected(), (ticked(), used(), selected()))
    act("undo_filter")
    check("undone again: that one alone", ticked() == ["Louvre"] == used(), (ticked(), used()))
    tick("Bastille", "Concorde")
    act("redo_filter")
    close_list()
    group("single_selection")
    check("Redo hides the two ticked: « One » offers the two museums", singles() == ["Louvre", "Orsay"], singles())
    query("")
    check("the filter taken off in QGIS while « One » is open: every place", singles() == everything, singles())
    choose("Louvre")
    check("one of them chosen there: on the map, and used", selected() == ["Louvre"] == used(), (selected(), used()))
    group("multiple_selection")
    open_list()
    check("« Several » again: nothing is ticked", not ticked(), ticked())
    places.removeSelection()
    settle(900)

    # --- « Exclude » hides what it was made from, which stays the choice: the next Filter starts from it again ---
    cards.choose_way("exclude")
    tick("Bastille", "Concorde")
    act("filter")
    left = [name for name in everything if name not in ("Bastille", "Concorde")]
    follows("excluded: the others", left)
    kept = list(dock._last_multiple_selection_fids or [])
    check("the two are still what was chosen", len(kept) == 2, kept)
    act("undo_filter")
    follows("undone: every place", everything)
    check("after Undo too", list(dock._last_multiple_selection_fids or []) == kept, dock._last_multiple_selection_fids)

    # --- shown again, they are ticked again: they came back unticked, and Filter still started from them (26/12/2026)
    two = ["Bastille", "Concorde"]

    def ticked_again(label):
        """What is shown is what is used, in the field that opens the list and in the band too."""
        def said():
            return dock._fm_native.extras()._strip.caption()
        named = until(lambda: all(name in said() for name in two), 5)
        check(label, ticked() == two == used() and not greyed() and choice.several.text() == ", ".join(two) and named,
              (ticked(), used(), greyed(), choice.several.text(), said()))

    def said_hidden(label):
        """The field and the band say what is still chosen: « Nothing chosen » before 26/12/2026."""
        words = "2 hidden by the filter"

        def band():
            return dock._fm_native.extras()._strip.caption()
        settle(300)
        until(lambda: band() == words, 5)
        check(label, not ticked() and used() == two and choice.several.text() == band() == words,
              (ticked(), used(), choice.several.text(), band()))
        check(label + ", by their names in the tooltip", choice.several.toolTip().splitlines() == [words, *two],
              choice.several.toolTip())

    ticked_again("shown again by Undo, the two are ticked again")
    check("shown again by Undo, the two are ticked again, and selected on the map again", settle(1500) or selected() == two, selected())
    one_offers("« One » offers these two", two)
    act("redo_filter")
    check("excluded again by Redo: not shown, still what the next Filter starts from",
          not ticked() and offered() == left and used() == two, (ticked(), offered(), used()))
    said_hidden("the field and the band say the two are hidden")
    act("undo_filter")
    ticked_again("undone again: ticked again")
    check("undone again: ticked again, and selected on the map again", settle(1500) or selected() == two, selected())
    act("filter")
    follows("filtered again: the others", left)
    said_hidden("filtered again: said too")
    choice.set_on(False)
    check("with EXPLORING in rows, the line under the list says it",
          several.items_le.placeholderText() == "2 hidden by the filter" and several.items_le.text() == "",
          (several.items_le.placeholderText(), several.items_le.text()))
    choice.set_on(True)
    settle(600)
    said_hidden("back in cards")
    leave_and_return()
    said_hidden("that layer left and opened again: still said")
    act("undo_filter")
    ticked_again("undone after another layer")
    leave_and_return()
    ticked_again("and still, that layer left and opened again")
    act("filter", shown=False)
    dock._unfilter_menu._unfilter([places.id()], None, whole=True)
    require("Unfilter", until(lambda: not places.subsetString() and idle(), 30), places.subsetString())
    settle(1500)
    ticked_again("shown again by Unfilter, the list closed")
    check("shown again by Unfilter, the list closed, and selected on the map again", settle(1500) or selected() == two, selected())
    act("filter")
    query("")
    settle(900)
    ticked_again("shown again by the Query Builder of QGIS")
    check("shown again by the Query Builder of QGIS, and selected on the map again", settle(1500) or selected() == two, selected())
    act("filter", shown=False)
    group("single_selection")
    act("undo_filter", shown=False)
    group("multiple_selection")
    open_list()
    ticked_again("undone while « One » is in use, then « Several »: ticked")
    check("on the map too", selected() == two, selected())
    act("filter")
    tick("Louvre")
    act("undo_filter")
    check("another one ticked meanwhile: that one alone", ticked() == ["Louvre"] == used(), (ticked(), used()))
    tick(*two)
    act("filter")
    group("single_selection")
    leave_and_return()
    group("multiple_selection")
    settle(600)
    check("that layer left and opened again in « One »: the field says what Filter starts from",
          (choice.several.text(), used()) == ("2 hidden by the filter", two),
          (choice.several.text(), used()))
    leave_and_return()
    key.click()  # « Select » off: what was selected on the map no longer is, unless the dock took it as its choice
    settle(600)
    check("« Select » turned off: the field says what Filter starts from",
          (choice.several.text(), used()) in (("Nothing chosen", []), ("2 hidden by the filter", two)),
          (choice.several.text(), used()))
    key.click()
    settle(600)
    query("")
    tick(*two)
    act("filter")
    said_hidden("ticked and filtered once more")
    query("")
    tick("Bastille", "Louvre")
    query("\"kind\" = 'museum'")
    settle(900)
    check("one of the two ticked is hidden, greyed: Filter reads both",
          greyed() == ["Bastille"] and used() == ["Bastille", "Louvre"], (greyed(), used()))
    check("only the one shown is selected on the map", selected() == ["Louvre"] and len(places.selectedFeatureIds()) == 1,
          (selected(), places.selectedFeatureIds()))
    query("")
    tick(*two)
    act("filter")
    press(choice.several.popup.buttons[1])  # « None »
    settle(300)
    check("« None »: nothing is hidden any more", choice.several.text() == "Nothing chosen" and not used()
          and until(lambda: dock._fm_native.extras()._strip.caption() == "Nothing chosen", 5),
          (choice.several.text(), used(), dock._fm_native.extras()._strip.caption()))
    act("undo_filter")
    check("« None » meanwhile: nothing is ticked, nor used", not ticked() and not used(), (ticked(), used()))
    cards.choose_way("replace")
    tick("Vosges")
    press(choice.several.popup.buttons[1])  # « None »
    if key.isChecked():
        key.click()
    settle(600)
    query("")

    # --- a layer longer than its list ---
    assert many.setSubsetString("\"id\" <= 20")
    dock.comboBox_filtering_current_layer.setLayer(many)
    settle(2500)
    group("multiple_selection")
    open_list()
    follows("the first rows of a long layer", ["Tree %04d" % number for number in range(1, 21)], many)
    search("14")
    check("typed: one row", offered(many) == ["Tree 0014"], offered(many))
    many.setSubsetString("")
    matching = ["Tree %04d" % number for number in range(1, MANY + 1) if "14" in "%04d" % number]
    follows("the filter taken off, the text typed searches the whole layer", matching, many)
    several.filter_le.clear()
    settle(1200)
    check("the text taken off, the first thousand", len(offered(many)) == 1000, len(offered(many)))
    choice.several.popup.grab().save(str(SHOTS / "04_long.png"))
    several.setCheckedFeatureIds([5], emit_signal=False)
    many.setSubsetString("\"id\" <= 20")
    follows("a filter leaves twenty of them", ["Tree %04d" % number for number in range(1, 21)], many)
    search("14")
    many.setSubsetString("\"id\" > 100")
    follows("a filter that hides the one ticked, a text typed: the layer is searched",
            [name for name in matching if name > "Tree 0100"], many)
    check("the one ticked is still ticked", ticked(many) == ["Tree 0005"] and greyed(many) == ["Tree 0005"],
          (ticked(many), greyed(many)))
    several.filter_le.clear()
    settle(1200)
    check("the text taken off, it is there with the first thousand",
          len(offered(many)) == 1001 and ticked(many) == ["Tree 0005"], (len(offered(many)), ticked(many)))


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
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    places = written("Places", NAMES.items())
    many = written("Trees", [("Tree %04d" % number, "tree") for number in range(1, MANY + 1)])
    project.addMapLayers([places, many])
    qgis.utils.iface.setActiveLayer(places)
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
    steps(dock, places, many)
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
    check("watchdog", False, "The recipe exceeded ten minutes")
    os._exit(2)


QTimer.singleShot(10 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
