"""The row of tabs of the dock, one tab for each duo of panels, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- the two rails give place to one row: AGENT first and always there, a tab for each duo, EXPORTING, the list, « + »;
- a tab opens both its panels; a line names each half of FilterMate's own duo and folds it; the widgets of a custom
  panel name themselves in their cards, and its line is there while it is folded only;
- no band is drawn behind the buttons beside the widgets; no panel of widgets has a button to turn one on; the upper
  one has the margin of actions of the mockup, its first four buttons where those of EXPLORING stand (Zoom, Choose on
  the map for Select, Flash for Identify, Follow), Zoom and Follow drawn and named as there, More at its foot; More,
  or a right click on a button, chooses the buttons it shows, for the panel and for every panel of its kind of layer;
- AGENT always takes the dock (no button on its line, no band, no Filter), and the panels come back; EXPORTING too;
- the band over the splitter says the criteria of the duo and what they keep; a cross takes one back, « Clear » all;
- the bar has one written button, Filter, or Export while EXPORTING is open;
- with fourteen panels and a narrow dock, the open tab keeps its name and the others are in the list;
- the two rails come back with APP.DOCKWIDGET.SECTION_HEADERS at « rails ».
"""
import faulthandler
import importlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
from types import SimpleNamespace

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QMenu, QPushButton
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
TYPES = ("cafe", "bar", "museum", "atm")
COUNTS = (24, 12, 8, 4)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the row of tabs of the dock",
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


def places(name="places"):
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), stars 1 to 48, half of each type old."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)&field=stars:integer"
                            "&field=old:integer", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, kind, number, index % 2])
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
    layer = places()
    project.addMapLayer(layer)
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

    def shown():
        """(open above, open below) in the dock, as the user sees them."""
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def click(key):
        """The button of ``key`` in the row, or its entry in the list when it has no room there."""
        chip = view.row.chip(key)
        if chip is not None and not chip.isHidden():
            QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        else:
            menu = view.row.more_menu()
            next(action for action in menu.actions() if action.objectName() == "action_duo_" + key).trigger()
            menu.deleteLater()
        settle(300)
        agent_there(f"after {key}")

    def agent_there(where):
        """The button of AGENT is the first of the row, whatever is open."""
        chip = view.row.chip("agent")
        check(f"AGENT is there {where}", chip is not None and chip.isVisible() and chip.x() <= 1
              and view.row.rect().contains(chip.geometry()), chip and chip.geometry())

    def lines():
        """What the two lines say: ``(key, open)`` above and below, None for a line not shown."""
        return tuple((line.key(), line.is_open()) if line.isVisible() else None
                     for line in (view.upper_line, view.lower_line))

    def band_free(name):
        """Nothing is drawn behind a column of buttons: the colour around them is the one of the panel."""
        keys = getattr(dock, name)
        picture, ratio = dock.grab().toImage(), dock.devicePixelRatioF()
        place = keys.mapTo(dock, QPoint(0, 0))
        shown = [button.geometry() for button in keys.findChildren(QPushButton) if button.isVisible()]
        free = [QPoint(x, y) for y in range(0, keys.height(), 3) for x in (1, keys.width() // 2, keys.width() - 2)
                if not any(box.adjusted(-1, -1, 1, 1).contains(QPoint(x, y)) for box in shown)]
        around = {picture.pixelColor(QPoint(round((place.x() + at.x()) * ratio), round((place.y() + at.y()) * ratio))
                                     ).name() for at in free}
        beside = picture.pixelColor(QPoint(round((place.x() - 3) * ratio), round((place.y() + 20) * ratio))).name()
        check(f"no band behind the buttons: {name}", keys.width() == 32 and bool(free) and around == {beside},
              (keys.width(), len(free), sorted(around), beside))
        off = {button.objectName(): picture.pixelColor(QPoint(
            round((place.x() + button.x() + 3) * ratio), round((place.y() + button.geometry().center().y()) * ratio))
        ).name() for button in keys.findChildren(QPushButton) if button.isVisible() and not button.isChecked()}
        check(f"nor a box behind those that are off: {name}", set(off.values()) <= {beside}, (off, beside))

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", export="pushButton_action_export",
                undo="pushButton_action_undo_filter", redo="pushButton_action_redo_filter",
                compare="pushButton_action_compare", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(700)

    def chosen():
        return sorted(feature["id"] for feature in layer.selectedFeatures())

    def tick(*names):
        """The list of the panel below, ``names`` alone ticked."""
        listed = modules.tab(below).control(next(row["id"] for row in store.read_modules(project)[0]["rows"]
                                                 if row["kind"] == "values"))
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            wanted = item.data(Qt.ItemDataRole.UserRole) in names  # its text ends with its count
            item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
        listed.flush()
        settle(800)

    # --- the duo of FilterMate --------------------------------------------------------------------------------------
    agent_there("at the start")
    check("the row is there, the rails are not", view.on and view.row.isVisible() and not sections.top_rail.isVisible()
          and not sections.bottom_rail.isVisible(), (view.on, view.row.isVisible()))
    shot("00_start.png")
    click("exploring")
    check("the first tab opens EXPLORING and FILTERING", shown() == ("exploring", "filtering"), shown())
    check("each half has its line", lines() == (("exploring", True), ("filtering", True)), lines())
    check("no band of criteria: EXPLORING has its strip", view.band.isHidden() and not view.said(), view.said())
    area = sections._pages["filtering"].parentWidget().parentWidget()
    check("FILTERING is whole, without a scroll bar", not area.verticalScrollBar().isVisible()
          and not area.horizontalScrollBar().isVisible(), (sections._splitter.sizes(), area.size()))
    band_free("widget_exploring_keys")
    tops = sorted((button.geometry() for button in dock.widget_exploring_keys.findChildren(QPushButton)
                   if button.isVisible()), key=lambda box: box.y())
    check("the tools of EXPLORING are one under the other from the top, 2 px apart",
          len(tops) > 3 and tops[0].y() <= 1 and {low.y() - high.bottom() - 1 for high, low in zip(tops, tops[1:])} == {2}
          and {(box.width(), box.height()) for box in tops} == {(32, 32)}, tops)
    # The rail of EXPLORING, top to bottom, as the margin of a panel is held to it further down (21/12/2026)
    from filter_mate.core.domain import exploring_tools as rail_tools
    from filter_mate.ui.controllers import exploring_tool_choice as rail_choice
    rail_names = {name: key for key, name in rail_choice.BUTTONS[rail_tools.VECTOR].items()}

    def drawing(button):
        """What a button draws, at one size whatever its place."""
        return button.icon().pixmap(18, 18).toImage()

    rail = [(rail_names.get(button.objectName(), button.objectName()), drawing(button), button.toolTip())
            for button in sorted((found for found in dock.widget_exploring_keys.findChildren(QPushButton)
                                  if found.isVisible()), key=lambda found: found.y())]
    check("the rail of EXPLORING starts with Zoom, Select, Identify, Follow and ends with More",
          [name for name, _drawn, _said in rail[:4]] == ["zoom", "sync", "identify", "follow"]
          and rail[-1][0] == "more", [name for name, _drawn, _said in rail])
    band_free("widget_filtering_keys")
    check("Filter is written at the left of the bar", bar["filter"].text() != "" and bar["filter"].x() < 20
          and bar["export"].width() == 0 and bar["undo"].x() > bar["filter"].geometry().right() + 8
          and bar["unfilter"].geometry().right() >= dock.frame_actions.width() - 16,
          (bar["filter"].text(), bar["filter"].geometry(), bar["export"].geometry(), bar["undo"].geometry()))
    shot("01_native.png")

    # --- a duo ------------------------------------------------------------------------------------------------------
    below = modules.create("Quality", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    modules.save_widget(below, dict(kind="chart", layer=layer.id(), field="type", shape="bars", title="Bars"))
    b = model.section_key(below)
    settle(600)
    check("a panel alone below takes the dock, without a line", shown() == (None, b) and lines() == (None, None),
          (shown(), lines()))
    shot("02_alone.png")
    above = modules.create("Places", place="top", mate=below, widget=dict(
        kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    modules.save_widget(above, dict(kind="range", layer=layer.id(), field="stars", title="Stars"))
    a = model.section_key(above)
    settle(800)
    check("a duo is one tab, under the name of its upper panel", view.row.chip(a).text() == "Places"
          and view.row.chip(b) is None, (view.row.chip(a).text(), view.row.sections()))
    click("exploring")
    click(a)
    check("a click on it opens both", shown() == (a, b) and lines() == (None, None), (shown(), lines()))
    check("no button turns a widget on", modules.tab(above).keys.isHidden() and modules.tab(below).keys.isHidden())
    check("the upper panel has the margin of actions, the lower one the whole width",
          modules.tab(above).actions.isVisible() and modules.tab(below).actions.isHidden()
          and modules.tab(below).values.width() > modules.tab(above).values.width() + 30,
          (modules.tab(above).values.geometry(), modules.tab(below).values.geometry()))
    check("at rest, no band: nothing chosen, nothing filtered", view.band.isHidden(), view.band.isVisible())
    shot("03_duo.png")
    tick("cafe", "bar")
    check("a choice is a criterion", [text for _key, _row, text in view.band.criteria()] == ["cafe, bar"]
          or len(view.band.criteria()) == 1, view.band.criteria())
    whole = layer.featureCount()
    check("the first choice brings the band", view.band.isVisible(), view.band.isVisible())
    check("the band counts what it selects, and of how many",
          view.band.figures.text() == f"36 of {whole} {layer.name()} chosen", (whole, view.band.figures.text()))
    check("its link clears the choices", view.band._clear.text() == "Clear" and not view.band.filtered,
          view.band._clear.text())
    check("in the selection colour of the project, with the sign of the selection", view.band.state == "chosen"
          and "border-left" in view.band.styleSheet() and view.band.sign.isVisible(),
          (view.band.state, QgsProject.instance().selectionColor().name(), view.band.styleSheet()))
    check("the tab has the number", view.row.chip(a).count() == 1, view.row.chip(a).count())
    shot("04_chosen.png")
    press("filter")
    check("filtered, the band says what is kept, and of how many",
          layer.featureCount() == 36 and view.band.figures.text() == f"36 of {whole} {layer.name()} kept",
          (layer.featureCount(), whole, view.band.figures.text()))
    ranged = modules.tab(above).control(next(row["id"] for row in store.read_modules(project)[1]["rows"]
                                             if row["kind"] == "range"))
    ranged.low.setValue(13)
    ranged.flush()
    settle(800)
    check("the criteria of both panels are in one band", len(view.band.criteria()) == 2, view.band.criteria())
    shot("05_two_criteria.png")
    chips = [chip for chip in view.band._chips if not chip.isHidden()]
    check("each has its cross", len(chips) == 2, len(chips))
    QTest.mouseClick(chips[0], Qt.MouseButton.LeftButton)
    settle(800)
    check("a cross takes its criterion back", len(view.band.criteria()) == 1, view.band.criteria())
    press("filter")
    check("filtered, the link of the band unfilters", until(lambda: view.band.filtered, 5)
          and view.band._clear.text() == "Unfilter", (view.band._clear.text(), view.band.figures.text()))
    check("in the blue of Filter, with the funnel", view.band.state == "kept" and not view.band.styleSheet()
          and view.band.sign.isVisible(), view.band.state)
    shot("05b_filtered_link.png")
    QTest.mouseClick(view.band._clear, Qt.MouseButton.LeftButton)
    settle(1200)
    until(lambda: idle() and not modules._duos.running, 30)
    check("« Unfilter » of the band takes the filter and leaves the choices",
          len(view.band.criteria()) == 1 and layer.subsetString() == "" and until(lambda: not view.band.filtered, 5)
          and view.band._clear.text() == "Clear", (view.band.criteria(), layer.subsetString(), view.band._clear.text()))
    press("undo")
    check("in one step of Undo", len(view.band.criteria()) == 1 and layer.subsetString() != "",
          (view.band.criteria(), layer.subsetString()))
    press("redo")
    check("done again, the link clears", layer.subsetString() == "" and until(lambda: not view.band.filtered, 5)
          and view.band._clear.text() == "Clear", (layer.subsetString(), view.band._clear.text()))
    QTest.mouseClick(view.band._clear, Qt.MouseButton.LeftButton)
    settle(1200)
    until(lambda: idle() and not modules._duos.running, 30)
    check("« Clear » then takes back the choices", not view.band.criteria() and layer.subsetString() == "",
          (view.band.criteria(), layer.subsetString()))
    press("undo")
    check("in one step of Undo too", len(view.band.criteria()) == 1 and layer.subsetString() == "",
          (view.band.criteria(), layer.subsetString()))
    press("filter")
    press("unfilter")
    check("Unfilter leaves the choices, selected on the map again", layer.subsetString() == "" and len(chosen()) == 36
          and "36" in view.band.figures.text(), (layer.subsetString(), chosen(), view.band.figures.text()))

    # --- the halves -------------------------------------------------------------------------------------------------
    view.fold_above()  # the entry of the menu of the tab
    settle(400)
    check("the upper half folds, its line is there", shown() == (None, b) and lines() == ((a, False), None),
          (shown(), lines()))
    shot("06_folded.png")
    QTest.mouseClick(view.upper_line.fold_button, Qt.MouseButton.LeftButton)
    settle(400)
    check("its arrow opens it again", shown() == (a, b) and lines() == (None, None), (shown(), lines()))
    view.fold_below()
    settle(400)
    check("the lower half folds too", shown() == (a, None) and lines() == (None, (b, False)), (shown(), lines()))
    check("the bar still serves the duo", bar["filter"].isEnabled(), modules.active_id())
    shot("07_folded_below.png")
    click(a)
    check("a click on the open tab opens both again", shown() == (a, b), shown())

    # --- the tab itself: its menu, and out of the dock ---------------------------------------------------------------
    menus = []

    def read_menu():
        menu = QApplication.activePopupWidget()
        if menu is not None:
            menus.append({action.objectName(): action.text() for action in menu.actions() if action.objectName()})
            folds = [action for action in menu.actions() if action.objectName() == "action_tab_fold"]
            menus.append([action.text() for action in folds])
            folds[0].trigger()
            menu.close()
    QTimer.singleShot(400, read_menu)
    chip = view.row.chip(a)
    chip.customContextMenuRequested.emit(QPoint(8, 8)) if chip.contextMenuPolicy() == \
        Qt.ContextMenuPolicy.CustomContextMenu else view.row.menu_requested.emit(a, chip.mapToGlobal(QPoint(8, 8)))
    settle(900)
    check("the menu of a tab has both its panels", bool(menus) and {"action_tab_panel_" + a, "action_tab_panel_" + b}
          <= set(menus[0]), menus)
    check("and folds its halves, by their names", len(menus) > 1 and menus[1] == ["Fold Places", "Fold Quality"]
          and shown() == (None, b), (menus, shown()))
    click(a)
    window, apart = qgis.utils.iface.mainWindow(), sections.on_tab_out is not None

    def sizes():
        """The size of the letters of each card: its figures, its layer."""
        return [(view_[1].font().pointSizeF(), view_[3].layer_tag.font().pointSizeF())
                for module_id in (above, below) for view_ in modules.tab(module_id)._views.values()]
    letters = sizes()
    view._on_dropped_out(a, window.mapToGlobal(QPoint(60, window.height() - 80)))
    settle(900)
    check("a tab dropped out of the dock takes both its panels", apart and {a, b} <= set(sections.detached),
          sorted(sections.detached))
    check("nothing of it is left in the row", a not in view.row.shown_sections() and b not in view.row.shown_sections(),
          view.row.shown_sections())
    shot("07b_tab_out.png")
    for key in (b, a):
        dock._fm_panels.attach(key)
    settle(900)
    click(a)
    check("brought back, they are a duo again", shown() == (a, b) and not {a, b} & set(sections.detached),
          (shown(), sorted(sections.detached)))
    check("written as before", sizes() == letters, (letters, sizes()))

    # --- the margin of the upper panel -----------------------------------------------------------------------------
    margin, canvas = modules.tab(above).actions.buttons, qgis.utils.iface.mapCanvas()
    if view.band.criteria():
        QTest.mouseClick(view.band._clear, Qt.MouseButton.LeftButton)
        settle(1200)

    def extent():
        box = canvas.extent()
        return [round(value, 6) for value in (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())]

    def draw(left, top, right, bottom):
        """A rectangle on the map, in shares of its width and of its height."""
        surface = canvas.viewport()
        start = QPoint(int(left * surface.width()), int(top * surface.height()))
        end = QPoint(int(right * surface.width()), int(bottom * surface.height()))
        left_button, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        steps = [(QEvent.Type.MouseButtonPress, start, left_button, left_button)]
        steps += [(QEvent.Type.MouseMove, start + (end - start) * step / 5, none, left_button) for step in range(1, 6)]
        steps += [(QEvent.Type.MouseButtonRelease, end, left_button, none)]
        for kind, place, button, buttons in steps:  # QTest moves without a button held: no rectangle is drawn
            QCoreApplication.sendEvent(surface, QMouseEvent(
                kind, QPointF(place), QPointF(surface.mapToGlobal(place)), button, buttons,
                Qt.KeyboardModifier.NoModifier))
            QTest.qWait(20)
        settle(900)

    check("nothing chosen: nothing to write to a layer", not margin["layer"].isEnabled(), margin["layer"].toolTip())
    QTest.mouseClick(margin["zoom"], Qt.MouseButton.LeftButton)
    settle(900)
    whole = extent()
    QTest.mouseClick(margin["pick"], Qt.MouseButton.LeftButton)
    settle(500)
    check("Choose takes the selection tool of QGIS, on the layer of the panels",
          qgis.utils.iface.actionSelect().isChecked() and margin["pick"].isChecked()
          and qgis.utils.iface.activeLayer().id() == layer.id(), margin["pick"].toolTip())
    draw(0.01, 0.01, 0.5, 0.99)
    picked = len(chosen())
    check("what is selected on the map is a criterion", 0 < picked < 48 and len(view.band.criteria()) == 1
          and str(picked) in view.band.criteria()[0][2] and str(picked) in view.band.figures.text(),
          (picked, view.band.criteria(), view.band.figures.text()))
    shot("07b_on_the_map.png")
    before = extent()
    QTest.mouseClick(margin["follow"], Qt.MouseButton.LeftButton)
    settle(900)
    check("Follow moves the map to it", margin["follow"].isChecked() and extent() != before, (before, extent()))
    press("filter")
    check("Filter keeps it", layer.featureCount() == picked, (layer.featureCount(), picked, layer.subsetString()[:200],
                                                              modules.tab(above).status(), bar["filter"].isEnabled()))
    check("the layer can be written", margin["layer"].isEnabled(), margin["layer"].toolTip())
    count = len(project.mapLayers())
    QTest.mouseClick(margin["layer"], Qt.MouseButton.LeftButton)
    settle(1500)
    written = [item for item in project.mapLayers().values() if item.id() != layer.id()
               and item.name().startswith(layer.name())]
    check("in a layer of its own", len(project.mapLayers()) == count + 1 and len(written) == 1
          and written[0].featureCount() == picked, [(item.name(), item.featureCount()) for item in written])
    project.removeMapLayers([item.id() for item in written])
    settle(600)
    press("undo")
    check("Undo leaves the choice, selected again", layer.subsetString() == "" and len(chosen()) == picked,
          (layer.subsetString()[:80], len(chosen())))
    chips = [chip for chip in view.band._chips if not chip.isHidden()]
    QTest.mouseClick(chips[0], Qt.MouseButton.LeftButton)
    settle(900)
    check("its cross takes it back", not view.band.criteria() and not chosen(), (view.band.criteria(), len(chosen())))
    QTest.mouseClick(margin["follow"], Qt.MouseButton.LeftButton)
    qgis.utils.iface.actionPan().trigger()
    settle(500)
    check("another tool of QGIS lifts the button", not margin["pick"].isChecked() and not margin["follow"].isChecked())
    layer.selectByIds([layer.allFeatureIds()[0]])
    settle(600)
    check("a selection made without the margin is no criterion", not view.band.criteria(), view.band.criteria())
    layer.removeSelection()
    settle(400)

    # --- flash, and the buttons of the margin the user shows (18/12/2026) ------------------------------------------
    def said(text):
        return QCoreApplication.translate("DockChrome", text)

    actions = modules.tab(above).actions
    from filter_mate.core.modules import margin_tools
    stood = sorted((name for name, button in margin.items() if button.isVisible()), key=lambda name: margin[name].y())
    check("the first four buttons of the margin stand where those of EXPLORING do: Zoom, Choose, Flash, Follow",
          stood[:4] == ["zoom", "pick", "flash", "follow"] == list(actions.tools()[:4])
          and [margin_tools.AS_EXPLORING[name] for name in stood[:4]] == [name for name, _drawn, _said in rail[:4]],
          (stood, [name for name, _drawn, _said in rail]))
    check("the buttons of the panels alone come after them, and More is at the foot as on the rail",
          stood[4:] == ["zone", "layer", "more"] and rail[-1][0] == "more", stood)
    drawn = {name: picture for name, picture, _said in rail}
    check("Zoom and Follow are drawn as in EXPLORING, Flash as its Identify",
          all(not drawing(margin[name]).isNull() and drawing(margin[name]) == drawn[margin_tools.AS_EXPLORING[name]]
              for name in ("zoom", "follow", "flash")),
          [name for name in ("zoom", "follow", "flash")
           if drawing(margin[name]) != drawn[margin_tools.AS_EXPLORING[name]]])
    # More of the rail is drawn by its own controller, in the colour of its text: three dots too, not the same pixels
    check("Choose on the map keeps its own drawing, it is not Select; More has one",
          drawing(margin["pick"]) != drawn["sync"] and not drawing(margin["more"]).isNull()
          and drawing(margin["more"]) not in (drawing(margin[name]) for name in stood if name != "more"))
    until(lambda: not margin["flash"].isEnabled(), 10)  # the margin says it at its next turn, as below
    check("nothing chosen: nothing to flash", not margin["flash"].isEnabled()
          and margin["flash"].toolTip() == said("Nothing is chosen to flash"), margin["flash"].toolTip())
    flashed, flash = [], canvas.flashGeometries
    canvas.flashGeometries = lambda shapes, crs, *rest: flashed.append((len(shapes), crs.authid())) or flash(
        shapes, crs, *rest)
    layer.selectByIds(layer.allFeatureIds()[:3])
    until(lambda: margin["flash"].isEnabled(), 10)
    check("three chosen: Flash says so", margin["flash"].isEnabled()
          and margin["flash"].toolTip() == said("Flash what is chosen"), margin["flash"].toolTip())
    told = {name: text for name, _drawn, text in rail}
    check("Zoom and Follow say the words of EXPLORING",
          bool(told["zoom"]) and margin["zoom"].toolTip() == told["zoom"]
          and bool(told["follow"]) and margin["follow"].toolTip() == told["follow"],
          (margin["zoom"].toolTip(), told["zoom"], margin["follow"].toolTip(), told["follow"]))
    QTest.mouseClick(margin["flash"], Qt.MouseButton.LeftButton)
    settle(300)
    shot("07c_flash.png")
    check("Flash makes the three features flash on the map", flashed == [(3, "EPSG:2154")], flashed)
    del canvas.flashGeometries

    def margin_menu(name="zoom", clicked=False):
        if clicked:
            QTest.mouseClick(margin[name], Qt.MouseButton.LeftButton)
        else:
            margin[name].customContextMenuRequested.emit(QPoint(6, 6))
        settle(300)
        menu = QApplication.activePopupWidget() or next(
            (found for found in dock.findChildren(QMenu, "menu_module_actions") if found.isVisible()), None)
        return menu, menu.findChild(QMenu, "menu_module_actions_panel") if menu is not None else None, \
            menu.findChild(QMenu, "menu_module_actions_features") if menu is not None else None

    def entry(menu, name):
        return next(action for action in menu.actions() if action.objectName() == "action_margin_" + name)

    menu, mine, kind = margin_menu("more", clicked=True)
    check("More opens the choice of the buttons, as a right click on one does",
          menu is not None and mine is not None and kind is not None
          and margin["more"].toolTip() == said("Buttons of this panel")
          and [action.objectName() for action in mine.actions() if action.objectName()]
          == ["action_margin_" + name for name in actions.tools()],
          (menu, margin["more"].toolTip(), mine and [action.objectName() for action in mine.actions()]))
    if menu is not None:
        menu.grab().save(str(SHOTS / "07d_more_menu.png"))
        menu.close()
    settle(300)
    menu, mine, kind = margin_menu()
    require("a right click on a button opens the choice of the buttons", menu is not None and mine is not None
            and kind is not None, menu)
    words = QCoreApplication.translate
    check("in the menu too, Zoom and Follow are named as in EXPLORING",
          entry(mine, "zoom").text() == entry(kind, "zoom").text() == told["zoom"]
          and entry(mine, "follow").text() == entry(kind, "follow").text() == told["follow"]
          and entry(mine, "pick").text() == words("DockChrome", "Choose on the map"),
          [action.text() for action in mine.actions()])
    check("the menu names this panel and its kind of layer",
          mine.title() == said("Buttons of this panel")
          and kind.title() == said("Buttons of every panel of vector layers")
          and [action.objectName() for action in mine.actions() if action.isChecked()]
          == ["action_margin_" + name for name in actions.tools()], [action.text() for action in mine.actions()])
    menu.grab().save(str(SHOTS / "07d_margin_menu.png"))
    entry(mine, "follow").trigger()
    menu.close()
    settle(600)
    held = next(item for item in store.read_modules(project) if item["id"] == above)
    check("Follow hidden for this panel: kept in the project, gone from the margin",
          "follow" not in actions.tools() and held.get("margin") == {"follow": False},
          (actions.tools(), held.get("margin")))
    shot("07e_margin_without_follow.png")
    menu, mine, kind = margin_menu()
    entry(kind, "layer").trigger()
    menu.close()
    settle(600)
    path = "features_margin_hidden"

    def in_config():
        """What the configuration in use and config.json on disk hold for the vector layers' margin."""
        held = dock.CONFIG_DATA["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"][path]["value"]
        disk = json.loads(profile_config.read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"][path]["value"]
        return held, disk

    check("Write to a layer hidden for every panel of vector layers: kept in the configuration of FilterMate",
          "layer" not in actions.tools() and in_config() == ("layer", "layer"), (actions.tools(), in_config()))
    check("and not in the settings of QGIS", not QSettings().value("filter_mate/panels/margin/features", "", type=str))
    menu, mine, kind = margin_menu()
    entry(kind, "layer").trigger()
    back = next(action for action in mine.actions() if action.text() == said("As for every panel of its layers"))
    back.trigger()
    menu.close()
    settle(600)
    held = next(item for item in store.read_modules(project) if item["id"] == above)
    check("shown again: every button is back and no choice is left",
          actions.tools()[:4] == ("zoom", "pick", "flash", "follow") and "layer" in actions.tools() and "margin" not in held and in_config() == ("", ""),
          (actions.tools(), held.get("margin"), in_config()))
    # the Configuration tab (here: what the tree does for the agent) reaches the margins open
    dock._config_model_manager.apply_settings({"APP.DOCKWIDGET.MARGIN_TOOLS." + path: "follow, pick"})
    settle(600)
    check("a change in the configuration reaches the margin open at once", "follow" not in actions.tools()
          and "pick" not in actions.tools() and "zoom" in actions.tools() and in_config() == ("follow, pick",) * 2,
          (actions.tools(), in_config()))
    menu, mine, kind = margin_menu()
    check("the menu of the kind ticks what the configuration shows",
          not entry(kind, "follow").isChecked() and entry(kind, "zoom").isChecked())
    menu.close()
    dock._config_model_manager.apply_settings({"APP.DOCKWIDGET.MARGIN_TOOLS." + path: ""})
    settle(600)
    check("emptied in the configuration: every button is back",
          actions.tools()[:4] == ("zoom", "pick", "flash", "follow"), actions.tools())
    # a choice kept by the version that used the settings of QGIS is moved once, when the configuration loads: here by
    # what the Configuration tab does when it opens (load_migrated_config, then the margins are said again)
    def reopen_configuration():
        dock._config_model_manager.manage_configuration_model()
        settle(600)

    def on_disk():
        return json.loads(profile_config.read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"]

    old = json.loads(profile_config.read_text(encoding="utf-8"))
    del old["APP"]["DOCKWIDGET"]["MARGIN_TOOLS_MOVED"]  # a configuration written before the marker
    profile_config.write_text(json.dumps(old), encoding="utf-8")
    QSettings().setValue("filter_mate/panels/margin/features", json.dumps({"zone": False}))
    reopen_configuration()
    check("a choice of the settings of QGIS is moved to config.json when the configuration loads",
          "zone" not in actions.tools() and in_config() == ("zone", "zone")
          and on_disk()["MARGIN_TOOLS_MOVED"]["value"] is True, (actions.tools(), in_config()))
    check("and removed from the settings of QGIS once it is written",
          not QSettings().value("filter_mate/panels/margin/features", "", type=str))
    # the configuration has the marker now: a key of the settings of QGIS is removed without being read
    QSettings().setValue("filter_mate/panels/margin/features", json.dumps({"layer": False}))
    reopen_configuration()
    check("a configuration that has the marker ignores the settings of QGIS and removes them",
          "layer" in actions.tools() and in_config() == ("zone", "zone")
          and not QSettings().value("filter_mate/panels/margin/features", "", type=str),
          (actions.tools(), in_config()))
    dock._config_model_manager.apply_settings({"APP.DOCKWIDGET.MARGIN_TOOLS." + path: ""})
    settle(600)
    layer.removeSelection()
    settle(400)
    tick("cafe", "bar")

    # --- AGENT ------------------------------------------------------------------------------------------------------
    # Asked on 21/12/2026: AGENT always has the whole dock; its line has its name only; no band; no Filter nor Unfilter.
    click("agent")
    check("AGENT takes the whole dock", shown() == ("agent", None) and lines() == (("agent", True), None),
          (shown(), lines()))
    check("its line has its name and no button", view.upper_line.title.text() == "AGENT"
          and not [button for button in view.upper_line.findChildren(QPushButton) if button.isVisible()],
          [button.objectName() for button in view.upper_line.findChildren(QPushButton) if button.isVisible()])
    check("no band of criteria", view.band.isHidden() and view.slot.isHidden() and not view.lower_row.isVisible(),
          (view.band.isHidden(), view.slot.isHidden(), view.lower_row.isVisible()))
    check("the bar keeps Undo, Redo and Compare, and nothing else", all(bar[name].isVisible() for name in
                                                                         ("undo", "redo", "compare"))
          and not bar["filter"].isVisible() and not bar["unfilter"].isVisible() and bar["export"].width() == 0,
          {name: button.isVisible() for name, button in bar.items()})
    check("the tab to come back to has its name", view.row.chip(a).isVisible() and view.row.chip(a).text() == "Places",
          view.row.chip(a).text())
    shot("08_agent_whole.png")
    click("agent")
    check("its button gives the duo back", shown() == (a, b) and bar["filter"].isVisible()
          and bar["unfilter"].isVisible() and view.band.isVisible(), (shown(), bar["filter"].isVisible()))
    click("agent")
    sections.open_section(b)  # opened by other code: it waits
    settle(500)
    check("a panel opened by other code under AGENT waits", shown() == ("agent", None), shown())
    sections.open_section(a)  # the upper stack too
    settle(500)
    check("so does one of the upper stack", shown() == ("agent", None), shown())
    click("agent")
    check("and the dock comes back to it with its duo", shown() == (a, b), shown())
    click("agent")
    click(a)
    check("a tab gives the panels back", shown() == (a, b), shown())
    click("exploring")
    click("agent")
    check("over the duo of FilterMate, AGENT takes the dock too", shown() == ("agent", None), shown())
    shot("09_agent_native.png")
    click("agent")
    check("and gives EXPLORING and FILTERING back", shown() == ("exploring", "filtering"), shown())
    # A widget the agent makes without a panel named, while AGENT has the dock (asked on 21/12/2026: its new panel
    # stands above FILTERING): AGENT keeps the dock while it answers, the panel waits and is what the dock comes back to
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    click("agent")
    nobody = SimpleNamespace(name_of=lambda _id: None)
    answer = ModuleTools(dock, nobody, {}).run("create_widget", {"kind": "values", "layer": layer.name(), "field": "type"})
    settle(500)
    made = answer["module"]
    check("a widget the agent makes without a panel leaves the dock to AGENT", shown() == ("agent", None), shown())
    check("its new panel stands above FILTERING", (made["place"], made.get("duo")) == ("top", "filtering"), made)
    again = ModuleTools(dock, nobody, {}).run("create_widget", {"kind": "chart", "layer": layer.name(), "field": "type"})
    settle(500)
    check("a widget of another request goes to the panel that waits, AGENT still there",
          again["module"]["id"] == made["id"] and shown() == ("agent", None), (again.get("note"), shown()))
    click("agent")
    check("leaving AGENT shows the panel made, FILTERING below",
          shown() == (model.section_key(made["id"]), "filtering"), shown())
    ModuleTools(dock, nobody, {}).run("remove_module", {"module_id": made["id"]})
    settle(500)
    click("exploring")
    check("the panel removed, EXPLORING and FILTERING are back", shown() == ("exploring", "filtering"), shown())

    # --- EXPORTING and CONFIGURATION --------------------------------------------------------------------------------
    click("exporting")
    check("EXPORTING takes the dock", shown() == (None, "exporting") and lines() == (None, ("exporting", True)),
          (shown(), lines()))
    band_free("widget_exporting_keys")
    check("and the bar says Export", bar["export"].width() > 60 and bar["filter"].width() == 0
          and bar["export"].text() != "", (bar["export"].geometry(), bar["filter"].geometry()))
    shot("12_exporting.png")
    click("exporting")
    check("a second click gives the duo back", shown() == ("exploring", "filtering"), shown())
    click("agent")
    click("exporting")
    check("from AGENT on the whole dock too", shown() == (None, "exporting"), shown())
    click("configuration")
    check("CONFIGURATION opens from the list and shows in the row", shown() == (None, "configuration")
          and view.row.chip("configuration").isVisible(), shown())
    shot("13_configuration.png")
    click(a)
    check("a tab gives the panels back", shown() == (a, b), shown())

    # --- many panels, a narrow dock ---------------------------------------------------------------------------------
    for number in range(12):
        modules.create(f"Panel of widgets {number}", place="top" if number % 2 else "bottom",
                       widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    settle(800)
    width = dock.width()
    last = model.section_key(store.read_modules(project)[-1]["id"])
    check("the open tab has its name, with fourteen panels", view.row.chip(last).isVisible()
          and view.row.chip(last).text() != "", view.row.chip(last).text())
    menu = view.row.more_menu()
    listed = [action.objectName() for action in menu.actions() if action.objectName()]
    # One more entry when the button of the panels window gave its place to the tabs (``action_duo_window``)
    extra = 3 + ("action_duo_window" in listed)
    check("every panel is in the list, with CONFIGURATION, the chain, the panels window when its button gave its place"
          " and the history of the project",
          len(listed) == len(view.listed()) + extra and listed[-1] == "action_duo_history", listed)
    menu.deleteLater()
    shot("14_many.png")

    # The names move along the row (18/12/2026): « ‹ » and « › », there while some names have no room and the two of
    # them cost the open name nothing
    back, forth = view.row._steps
    tabs = [key for key in view.row.sections() if view.row._is_tab(key) and not view.row._is_native(key)]
    whole = store.read_modules(project)[-1]["title"]

    def names():
        return [key for key in tabs if view.row.chip(key).isVisible()]

    check("in the dock as it is, the open name is not cut for two arrows", back.isVisible() == forth.isVisible()
          and (not back.isVisible() or view.row.chip(last).text() == whole) and last in names(),
          (dock.width(), back.isVisible(), view.row.chip(last).text(), names()))
    window = qgis.utils.iface.mainWindow()
    window.resizeDocks([dock], [560], Qt.Orientation.Horizontal)
    settle(600)
    first = names()
    check("fourteen panels in a wider dock: the open tab whole, « ‹ » and « › » go to the others", back.isVisible()
          and forth.isVisible() and last in first and first == tabs[tabs.index(first[0]):tabs.index(first[-1]) + 1]
          and view.row.chip(last).text() == whole and back.isEnabled() == (first[0] != tabs[0])
          and forth.isEnabled() == (first[-1] != tabs[-1]) and (back.isEnabled() or forth.isEnabled()),
          (dock.width(), back.isVisible(), back.isEnabled(), forth.isVisible(), forth.isEnabled(), first,
           tabs.index(last), len(tabs)))
    if not back.isEnabled():
        view.row.scroll(1)  # the open tab is among the first ones: one name further, « ‹ » has where to go
        settle(200)
        first = names()
    open_before = shown()
    QTest.mouseClick(back, Qt.MouseButton.LeftButton)
    settle(200)
    moved = names()
    check("« ‹ » shows the name before, without a hole", moved and tabs.index(moved[0]) == tabs.index(first[0]) - 1
          and moved == tabs[tabs.index(moved[0]):tabs.index(moved[-1]) + 1], (first, moved))
    inside = [chip for chip in view.row._chips.values() if chip.isVisible()] + [back, forth, view.row._more,
                                                                              view.row._create]
    boxes = sorted((chip.geometry() for chip in inside), key=lambda box: box.x())
    check("the arrows stand between the tabs and EXPORTING, nothing over anything",
          all(left.right() < right.x() for left, right in zip(boxes, boxes[1:]))
          and view.row.rect().contains(boxes[-1]) and max(
              view.row.chip(key).geometry().right() for key in names()) < back.geometry().x()
          < forth.geometry().x() < view.row.chip("exporting").geometry().x(), [box.getRect() for box in boxes])
    check("the duo of FilterMate keeps its button beside the names moved", any(
        view.row.chip(key).isVisible() for key in view.row.sections() if view.row._is_native(key)), names())
    check("the panels open did not change for it", shown() == open_before, (open_before, shown()))
    shot("14b_names_moved.png")
    while view.row.scroll(-1):
        pass
    settle(200)
    check("at the first name, « ‹ » has nothing more", names()[0] == tabs[0] and not back.isEnabled()
          and forth.isEnabled(), (names(), back.isEnabled(), forth.isEnabled()))
    shot("14c_first_names.png")
    while view.row.scroll(1):
        pass
    settle(200)
    check("at the last one, « › » has nothing more", names()[-1] == tabs[-1] and not forth.isEnabled()
          and back.isEnabled(), (names(), back.isEnabled(), forth.isEnabled()))
    view.row.scroll(-1)
    while view.row.chip(last).isVisible() and view.row.scroll(-1):
        pass  # away from the open tab, whichever side it is on
    while view.row.chip(last).isVisible() and view.row.scroll(1):
        pass
    settle(200)
    check("the names can leave the open tab out of the row", not view.row.chip(last).isVisible(), names())
    click(last)  # in the list: its tab has no room where the names are
    check("the open tab chosen in the list is back in the row", last in names()
          and view.row.chip(last).isChecked(), names())

    # « › » stayed lit and moved nothing at some widths of the dock (five of seventeen with sixteen panels, audit of
    # 21/12/2026): the row tries itself without the button of the panels window, and each try started from where the
    # other one had left the names
    stuck, stepped = [], 0
    for wide in range(465, 706, 15):
        window.resizeDocks([dock], [wide], Qt.Orientation.Horizontal)
        settle(250)
        if not forth.isVisible():
            continue
        stepped += 1
        for step, button, end in ((1, forth, -1), (-1, back, 0)):
            turns = 0
            while view.row.scroll(step) and turns < 3 * len(tabs):
                turns += 1
            settle(50)
            if not names() or names()[end] != tabs[end] or button.isEnabled():
                stuck.append((dock.width(), step, names()))
    check("at every width with arrows, « › » reaches the last tab and « ‹ » the first", stepped > 5 and not stuck,
          (stepped, stuck))

    window = qgis.utils.iface.mainWindow()
    window.resizeDocks([dock], [300], Qt.Orientation.Horizontal)
    settle(600)
    inside = [chip for chip in view.row._chips.values() if chip.isVisible()] + [view.row._more, view.row._create]
    inside += [button for button in view.row._steps if button.isVisible()]
    check("narrow, nothing of the row is cut", all(view.row.rect().contains(chip.geometry()) for chip in inside),
          (dock.width(), view.row.width(), [chip.geometry() for chip in inside]))
    check("the dock takes no more width", dock.width() <= max(width, 420), (width, dock.width()))
    shot("15_narrow.png")
    click(a)
    tick("cafe")
    shot("16_narrow_duo.png")
    click("exploring")
    shot("17_narrow_native.png")

    # --- the two rails ----------------------------------------------------------------------------------------------
    sections.set_headers("rails")
    settle(600)
    check("the two rails come back when asked", sections.top_rail.isVisible() and sections.bottom_rail.isVisible()
          and not view.row.isVisible() and not view.upper_line.isVisible() and not view.band.isVisible())
    check("with the buttons of the bar as they were", bar["filter"].text() == "" and bar["export"].width() > 0
          and bar["filter"].width() == bar["undo"].width(), [button.geometry() for button in bar.values()])
    shot("18_rails.png")
    apply_now = importlib.import_module("filter_mate.adapters.agent.plugin_settings").apply_values
    high, wide = dock.height(), dock.width()
    apply_now({"APP.DOCKWIDGET.SECTION_HEADERS": "stacked"})  # by the setting: another one applied keeps it
    settle(900)
    splitter = dock.splitter_main

    def titles():
        """``(top, height, name)`` of every header shown, down the two stacks."""
        shown_now = [*sections._headers.values(), *sections._bottom_headers()]
        return sorted((header.mapTo(splitter, QPoint(0, 0)).y(), header.height(), header.text())
                      for header in shown_now if not header.isHidden())

    def apart():
        rows = titles()
        return len(rows) >= 17 and all(one[0] + one[1] <= other[0] and one[1] >= 34
                                       for one, other in zip(rows, rows[1:]))

    from filter_mate.ui.layout.stacked_headers import in_place
    area = in_place(splitter)
    check("headers stacked, fourteen panels: no title is over another", apart(), titles())
    # A dock at its least width makes room for the scroll bar when the setting changes, not when the page scrolls
    check("the two stacks scroll as one page, the dock keeps its size", area is not splitter
          and area.verticalScrollBar().maximum() > 0 and dock.height() == high
          and 0 <= dock.width() - wide <= area.verticalScrollBar().sizeHint().width(),
          (area is splitter, (dock.height(), dock.width()), (high, wide), area.verticalScrollBar().sizeHint().width()))
    shot("19_stacked.png")
    button = max((header for header in sections._bottom_headers() if not header.isHidden()),
                 key=lambda header: header.mapTo(splitter, QPoint(0, 0)).y())  # the last title of the dock
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    settle(200)
    button.click()
    settle(600)
    opened = sections.bottom_key()
    check("the title clicked opens its panel, both in view", opened is not None and sections._pages[opened].isVisible()
          and 0 <= button.mapTo(area.viewport(), QPoint(0, 0)).y() < area.viewport().height() - 34 and apart(),
          (opened, button.mapTo(area.viewport(), QPoint(0, 0)).y(), titles()))
    page = sections._pages[opened]
    settle(1200)  # its values are read
    check("the panel opened has the height of what it shows, up to half of the dock", page.parentWidget().height()
          >= min(page.natural_height(), max(260, area.viewport().height() // 2)) - 1,
          (page.parentWidget().height(), page.natural_height(), area.viewport().height()))
    shot("19b_stacked_opened.png")
    apply_now({"APP.DOCKWIDGET.ACTION_BAR_POSITION": "left"})
    settle(900)
    check("the bar on a side goes beside the page that scrolls", in_place(splitter) is area and area.isVisible()
          and dock.frame_actions.isVisible() and dock.frame_actions.parentWidget() is area.parentWidget() and apart(),
          (in_place(splitter) is area, area.isVisible(), dock.frame_actions.isVisible()))
    shot("19c_stacked_left.png")
    apply_now({"APP.DOCKWIDGET.ACTION_BAR_POSITION": "bottom", "APP.DOCKWIDGET.SECTION_HEADERS": "rail"})
    settle(1200)
    check("the stacks stand in the dock again", in_place(splitter) is splitter and splitter.isVisible())
    check("and the row again", view.row.isVisible() and not sections.top_rail.isVisible()
          and bar["filter"].text() != "")
    shot("20_back.png")

    # --- the bar on a side ------------------------------------------------------------------------------------------
    apply = importlib.import_module("filter_mate.adapters.agent.plugin_settings").apply_values
    for place in ("left", "bottom"):
        apply({"APP.DOCKWIDGET.ACTION_BAR_POSITION": place})
        settle(900)
        frame = dock.frame_actions
        picture, ratio = dock.grab().toImage(), dock.devicePixelRatioF()
        corner = frame.mapTo(dock, QPoint(2, frame.height() - 3))
        drawn = picture.pixelColor(QPoint(round(corner.x() * ratio), round(corner.y() * ratio))).name()
        ground = dock.mapFromGlobal(view.row.mapToGlobal(QPoint(1, view.row.height() - 1)))
        ground = picture.pixelColor(QPoint(round(ground.x() * ratio), round(ground.y() * ratio))).name()
        check(f"the bar at the {place}: " + ("no band behind its buttons" if place == "left" else "its own again"),
              (frame.width() < frame.height()) == (place == "left") and (drawn == ground) == (place == "left"),
              (frame.geometry(), drawn, ground))
        shot(f"21_bar_{place}.png")

    # --- the handle -------------------------------------------------------------------------------------------------
    # A screen under 1920x1080 has the compact profile, whose stacks folded to nothing: the handle dragged to the top
    # of the dock took the row of tabs away with the upper stack, until it was found again up there (21/12/2026)
    click("exploring")
    settle(400)
    splitter = dock.splitter_main
    grip = splitter.handle(1)

    def drag(by):
        """The handle dragged ``by`` pixels down, as a mouse does (``setSizes`` is not a move of the handle)."""
        origin = grip.mapToGlobal(grip.rect().center())
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        moves = [(QEvent.Type.MouseMove, by * step // 4, none, left) for step in range(1, 5)]
        for kind, shift, button, buttons in ([(QEvent.Type.MouseButtonPress, 0, left, left)] + moves
                                             + [(QEvent.Type.MouseButtonRelease, by, left, none)]):
            at = origin + QPoint(0, shift)
            QApplication.sendEvent(grip, QMouseEvent(kind, QPointF(grip.mapFromGlobal(at)), QPointF(at), button,
                                                     buttons, Qt.KeyboardModifier.NoModifier))
            QApplication.processEvents()
        settle(200)
    profile = importlib.import_module("filter_mate.ui.config").UIConfig.get_profile().name
    both, lower = sum(splitter.sizes()), splitter.widget(1)
    drag(-both)
    up = splitter.sizes()
    check("the handle dragged above the dock leaves the row of tabs", shown() == ("exploring", "filtering")
          and up[0] >= view.row.height() and view.row.isVisible() and not view.row.visibleRegion().isEmpty(),
          (profile, shown(), up, view.row.height(), view.row.isVisible()))
    shot("22_handle_up.png")
    drag(2 * both)
    down, least = splitter.sizes(), lower.minimumHeight() or lower.minimumSizeHint().height()
    check("dragged under it, it leaves the lower stack what it holds at least", least > 0 and down[1] >= least
          and lower.isVisible() and not lower.visibleRegion().isEmpty(), (profile, down, least))
    shot("23_handle_down.png")
    sections.room.fit()  # where the two sections ask for it again
    settle(300)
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
