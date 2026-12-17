"""Two custom panels that open together, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- EXPLORING and FILTERING open together, whichever is clicked;
- a custom panel alone folds EXPLORING (below) or FILTERING (above), and its stack takes the room;
- the two panels of a duo open together, whichever is clicked, also with one in its own panel of QGIS;
- the duo is chosen from the menu of a chip, saved with the project, and gone with one of its two panels;
- EXPORTING stays below either of them; the panel above folds on a click, and comes back with the next one;
- a choice made in either panel selects on the map and filters nothing; Filter applies the choices of both, Undo and
  Redo take the two steps of one click back together;
- while a layout is edited, the panels stay as the user opens them;
- with twenty-two panels, the dock is no wider: the last ones are in the menu at the end of the rail.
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
from qgis.PyQt.QtWidgets import QPushButton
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "two custom panels that open together",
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
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    # The two rails: the chips this recipe clicks. The row of tabs has its own (check_panel_tabs.py).
    config["APP"]["DOCKWIDGET"]["SECTION_HEADERS"]["value"] = "rails"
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
    modules, sections, editor, panels = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor, dock._fm_panels
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model

    def shown():
        """(open above, open below) in the dock, as the user sees them."""
        above = [key for key in sections.top_rail.sections() if sections._open_in_stack(key)]
        return (above[0] if above else None), sections.bottom_key()

    def click(key):
        rail = sections.top_rail if key in sections.top_rail.sections() else sections.bottom_rail
        QTest.mouseClick(rail.chip(key), Qt.MouseButton.LeftButton)
        settle(250)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def mates(key):
        """The entries of « Opens with » in the menu of the chip."""
        menu = panels.build_menu(key, dock)
        holder = next(action for action in menu.actions() if action.objectName() == "action_section_mates").menu()
        return menu, {action.objectName()[len("action_panel_mate_"):]: action for action in holder.actions()
                      if action.objectName()}

    def choose(key, name):
        menu, found = mates(key)
        found[name].trigger()
        settle(400)
        menu.deleteLater()

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    click("exporting")
    click("filtering")
    check("FILTERING opens with EXPLORING above", shown() == ("exploring", "filtering"), shown())

    # --- a panel alone ----------------------------------------------------------------------------------------------
    below = modules.create("Quality", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    modules.save_widget(below, dict(kind="chart", layer=layer.id(), field="type", shape="bars", title="Bars"))
    b = model.section_key(below)
    settle(600)
    check("a panel alone below does without EXPLORING", shown() == (None, b), shown())
    height = sections._splitter.sizes()
    check("and takes its room", height[0] <= sections.top_rail.height() + 12 and height[1] > 400, height)
    shot("01_alone_below.png")
    click("exploring")
    check("EXPLORING opens with FILTERING, in place of the panel", shown() == ("exploring", "filtering"), shown())
    above = modules.create("Places", place="top", widget=dict(kind="stat", layer=layer.id(), aggregate="count",
                                                              title="Count"))
    a = model.section_key(above)
    settle(600)
    check("a panel alone above does without FILTERING", shown() == (a, None), shown())
    check("and takes its room", sections._splitter.sizes()[0] > 400, sections._splitter.sizes())
    click(b)
    check("two panels may be open together without being a duo", shown() == (a, b), shown())

    # --- a duo ------------------------------------------------------------------------------------------------------
    click("filtering")
    menu, found = mates(b)
    check("its menu offers the panels above and a new one", list(found) == ["none", above, "new"]
          and found["none"].isChecked(), list(found))
    menu.deleteLater()
    choose(b, above)
    check("chosen, the duo shows at once", shown() == (a, b), shown())
    check("each chip names the other panel", "Places" in sections.bottom_rail.chip(b).toolTip()
          and "Quality" in sections.top_rail.chip(a).toolTip(),
          (sections.bottom_rail.chip(b).toolTip(), sections.top_rail.chip(a).toolTip()))
    sizes = sections._splitter.sizes()
    check("both have room, the handle between them", min(sizes) > 100, sizes)
    shot("02_duo.png")
    for key in (a, b):
        click("filtering")
        check("FILTERING and EXPLORING come back together", shown() == ("exploring", "filtering"), shown())
        click(key)
        check(f"a click on {key} opens both panels", shown() == (a, b), shown())
        check("the buttons act in the panel clicked", modules.active_id() == key[len("module_"):], modules.active_id())
    click("exporting")
    check("EXPORTING opens below, the panel above stays", shown() == (a, "exporting"), shown())
    click(b)
    check("the panel comes back below", shown() == (a, b), shown())
    click(a)
    check("a click on the open panel above folds it", shown() == (None, b), shown())
    click(b)
    check("a click on the one left brings it back", shown() == (a, b), shown())
    click(b)
    check("a click on the open panel below folds it", shown() == (a, None), shown())
    click(a)
    check("and the one left brings it back too", shown() == (a, b), shown())
    click("exporting")
    click("filtering")

    # --- the buttons of the dock ------------------------------------------------------------------------------------
    click(a)
    listed = modules.tab(below).control(next(row["id"] for row in store.read_modules(project)[0]["rows"]
                                             if row["kind"] == "values"))
    stars = modules.save_widget(above, dict(kind="range", layer=layer.id(), field="stars", title="Stars"))
    settle(800)
    ranged = modules.tab(above).control(next(row["id"] for row in store.read_modules(project)[1]["rows"]
                                             if row["kind"] == "range"))

    def tick(*names):
        """The list of the panel below, ``names`` alone ticked."""
        listed = modules.tab(below).control(next(row["id"] for row in store.read_modules(project)[0]["rows"]
                                                 if row["kind"] == "values"))
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            wanted = item.data(Qt.ItemDataRole.UserRole) in names  # its text ends with its count
            item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
        listed.flush()
        settle(500)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                redo="pushButton_action_redo_filter", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(500)

    def chosen():
        return sorted(feature["id"] for feature in layer.selectedFeatures())
    check("nothing waits: no selection, no filter", layer.subsetString() == "" and not chosen(), chosen())
    tick("cafe", "bar")
    check("a choice made in one panel selects on the map", chosen() == list(range(1, 37)), chosen())
    check("and filters nothing", layer.subsetString() == "", layer.subsetString())
    ranged.low.setValue(13)
    ranged.flush()
    settle(500)
    check("with a choice of the other panel, the map shows both", chosen() == list(range(13, 37)), chosen())
    shot("02_duo_chosen.png")
    check("Filter waits for them", bar["filter"].isEnabled() and not bar["undo"].isEnabled(),
          {name: button.isEnabled() for name, button in bar.items()})
    press("filter")
    both = layer.subsetString()
    check("Filter keeps the choices of both panels", layer.featureCount() == 24, (both, layer.featureCount()))
    check("and leaves no selection", not chosen(), chosen())
    press("undo")
    check("one Undo takes back what one click made in both", layer.subsetString() == "", layer.subsetString())
    press("redo")
    check("one Redo gives it back", layer.featureCount() == 24, (layer.subsetString(), layer.featureCount()))
    tick("cafe")
    check("a choice made over a filter selects among what is shown", chosen() == list(range(13, 25))
          and layer.featureCount() == 24, (chosen(), layer.featureCount()))
    press("filter")
    check("Filter refines", layer.featureCount() == 12, (layer.subsetString(), layer.featureCount()))
    press("undo")
    check("Undo goes back to the first click, not further", layer.featureCount() == 24, layer.subsetString())
    press("unfilter")
    check("Unfilter takes back both panels", layer.subsetString() == "", layer.subsetString())
    press("undo")
    check("and Undo gives both back", layer.featureCount() == 24, (layer.subsetString(), layer.featureCount()))
    press("unfilter")
    modules.save(model.without_row(store.read_modules(project), stars["id"]))
    settle(600)

    # --- one of the two in its own panel ----------------------------------------------------------------------------
    require("the panel below leaves the dock", panels.detach(b))
    settle(1200)
    check("the one above stays in the dock alone", shown()[0] == a and shown()[1] in (None,), shown())
    click("filtering")
    check("FILTERING opens with EXPLORING, the other panel in its own", shown() == ("exploring", "filtering")
          and sections.is_open(b), (shown(), sections.is_open(b)))
    click(a)
    check("the panel of the dock does without FILTERING", shown() == (a, None) and sections.is_open(b), shown())
    click("filtering")
    sections.open_section(b)
    settle(400)
    check("asked for, the panel apart brings its mate in the dock", shown() == (a, None), shown())
    panels.attach(b)
    settle(1200)
    click("filtering")
    click(b)
    check("back in the dock, they open together again", shown() == (a, b), shown())
    require("the panel above leaves the dock", panels.detach(a))
    settle(1200)
    check("the one below stays, without EXPLORING", shown() == (None, b), shown())
    panels.attach(a)
    settle(1200)
    check("back above, EXPLORING has not come in between", shown()[1] == b and shown()[0] in (None, a), shown())

    # --- a layout being edited --------------------------------------------------------------------------------------
    click("filtering")
    click(b)
    require("the session of the panel opens", editor.begin_panel(b))
    settle(800)
    click("exploring")
    check("while a layout is edited, the panels stay as the user opens them", shown() == ("exploring", b), shown())
    editor.finish()
    settle(800)
    click("filtering")
    click(b)
    check("the session over, the duo opens as before", shown() == (a, b), shown())

    # --- the project ------------------------------------------------------------------------------------------------
    path = str(WORK / "duo.qgz")
    require("the project is saved", project.write(path))
    require("the project is read again", project.read(path))
    until(lambda: modules.tab(below) is not None and idle(), 30)
    settle(2500)
    check("the duo is read with the project", model.duos(store.read_modules(project)) == {above: below},
          model.duos(store.read_modules(project)))
    click("filtering")
    click(a)
    check("and opens as before", shown() == (a, b), shown())

    # --- more panels than room --------------------------------------------------------------------------------------
    narrow = dock.minimumSizeHint().width(), sections.bottom_rail.minimumSizeHint().width()
    current = store.read_modules(project)
    for number in range(20):
        current = model.with_module(current, model.make_module(current, f"Panel {number}", "bottom"))
    started = time.monotonic()
    modules.save(current)
    settle(1500)
    print("twenty panels made in", round(time.monotonic() - started, 2), "s", flush=True)
    wide = dock.minimumSizeHint().width(), sections.bottom_rail.minimumSizeHint().width()
    check("twenty panels more do not widen the dock", wide[0] <= narrow[0] + 34, (narrow, wide))
    over = sections.bottom_rail.overflow()
    more = sections.bottom_rail.findChild(QPushButton, "pushButton_rail_more")
    check("the ones without room are behind a button", bool(over) and more.isVisible(), over)
    shot("03_twenty_two_panels.png")
    menu = sections.bottom_rail.more_menu()
    check("its menu names them", len(menu.actions()) == len(over) and menu.actions()[-1].text() == "Panel 19",
          [action.text() for action in menu.actions()])
    menu.actions()[-1].trigger()
    settle(400)
    last = model.section_key(current[-1]["id"])
    check("the last one opens, with its chip", shown()[1] == last and sections.bottom_rail.chip(last).isVisible(), shown())
    shot("04_last_of_twenty_two.png")
    started = time.monotonic()
    for _turn in range(10):
        modules.refresh_status()
    print("status of twenty-two panels", round((time.monotonic() - started) * 100, 1), "ms", flush=True)
    modules.save(store.read_modules(project)[:2])
    settle(1200)

    # --- one of the two goes ----------------------------------------------------------------------------------------
    click("filtering")
    click(b)
    modules.delete(above)
    settle(800)
    check("the panel above deleted, the other one stays alone", shown() == (None, b)
          and "duo" not in store.read_modules(project)[0], (shown(), store.read_modules(project)[0].get("duo")))
    modules.delete(below)
    settle(800)
    check("with no panel left, EXPLORING and FILTERING are back", shown() == ("exploring", "filtering"), shown())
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
