"""The role of a custom panel and what the dock makes of it, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (core/modules/roles.py, decided on 21/12/2026):

- a panel made above FILTERING whose spatial filter has no layer ticked opens with FILTERING under it, and the Filter
  button is the one of FILTERING, as before;
- a layer ticked in that filter, FILTERING leaves from under the panel at once: the panel has the whole height, its
  margin of buttons, and the Filter button, which runs its widgets (it ran FILTERING, and the layers ticked in the
  panel were never filtered);
- its menu no longer offers FILTERING; the project keeps the link, and the tab of the panel opens it alone;
- the last layer unticked, FILTERING is back under it, on the layer the panel reads;
- one control for each rule of the table of the roles, on the panels of the recipe;
- the margin of buttons of a duo stands in the half that chooses, never in both, and stays in view above while the
  lower half is folded or shows the button of a spatial filter turned off.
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the role of a custom panel",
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
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    layer, shops = places(), places("shops")  # the shops stand where the places do: each place touches one shop
    project.addMapLayers([layer, shops])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    require("the two layers are known to the plugin", until(
        lambda: all(item.id() in plugin.app.PROJECT_LAYERS for item in (layer, shops)) and idle()))
    QTest.qWait(2500)
    modules, sections, panels = dock._fm_modules, dock._fm_sections, dock._fm_panels
    from filter_mate.adapters.modules import rows, store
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
        settle(400)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def kept(module_id):
        return next(item for item in modules.modules() if item["id"] == module_id)

    def control(module_id, number=0):
        tab = modules.tab(module_id)
        return tab.control(tab.widgets()[number]["id"])

    def tick(module_id, name):
        """A click on the box of the layer ``name`` in the list of the layers to filter, with the mouse: ticked when
        it was not, unticked when it was."""
        row = control(module_id)
        listed, boxes = row.targets.model(), row.targets.view()
        names = [listed.item(index).text() for index in range(listed.rowCount())]
        row.targets.showPopup()
        settle(600)
        box = boxes.visualRect(listed.index(names.index(name), 0))
        QTest.mouseClick(boxes.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(box.left() + 8, box.center().y()))
        settle(600)
        row.targets.hidePopup()
        settle(900)

    def offered(key):
        """What the menu of the panel offers about FILTERING: (the entries of « Opens with », ``{role: (checked,
        enabled)}`` of « Role ▸ », which took the place of « Open with FILTERING » in lot 3)."""
        menu = panels.build_menu(key, dock)
        every = [action for action in menu.actions()]
        holder = next((action for action in every if action.objectName() == "action_section_mates"), None)
        mates = [action.objectName()[len("action_panel_mate_"):] for action in holder.menu().actions()
                 if action.objectName()] if holder is not None else None
        roles_entry = next((action for action in every if action.objectName() == "action_panel_roles"), None)
        offers = {action.objectName()[len("action_panel_role_"):]: (action.isChecked(), action.isEnabled())
                  for action in roles_entry.menu().actions()} if roles_entry is not None else {}
        menu.deleteLater()
        return mates, offers

    def placed(key):
        """« Placement ▸ » of the menu of the panel (lot 3): ``{placement: (checked, enabled, drawn)}``."""
        menu = panels.build_menu(key, dock)
        holder = next((action for action in menu.actions() if action.objectName() == "action_panel_placement"), None)
        found = {action.objectName()[len("action_panel_place_"):]: (action.isChecked(), action.isEnabled(),
                                                                   not action.icon().isNull())
                 for action in holder.menu().actions()} if holder is not None else {}
        menu.deleteLater()
        return found

    def over():
        return idle() and not modules.working()

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    filter_button = dock.pushButton_action_filter

    # --- a panel above FILTERING, its spatial filter with no layer ticked ---------------------------------------------
    made = model.make_module(modules.modules(), "Around", "top")
    wanted = model.with_module(modules.modules(), made)
    row = rows.create_row(wanted, made["id"], "spatial", layer=layer.id(), mode="multiple_selection",
                          expression="type", targets=[], settings=dict(geometric_predicates=["Intersect"]))
    keys = [feature[row["key"]] for feature in list(layer.getFeatures())[:3]]
    wanted = model.with_row(wanted, made["id"], dict(row, chosen=keys))
    modules.save(model.with_duo(wanted, made["id"], "filtering"))
    panel, a = made["id"], model.section_key(made["id"])
    settle(600)
    click(a)
    settle(600)
    check("a panel above FILTERING whose spatial filter has no layer ticked opens with FILTERING under it",
          shown() == (a, "filtering") and view.explorer() == a, (shown(), view.explorer()))
    check("and the Filter button is the one of FILTERING", modules.active_id() is None, modules.active_id())
    check("its row says to tick the layers to filter", control(panel).error.isVisible()
          and kept(panel)["rows"][0]["targets"] == [], kept(panel)["rows"][0]["targets"])
    shot("01_no_layer_ticked.png")

    # --- a layer ticked: the panel filters by itself -----------------------------------------------------------------
    tick(panel, "shops")
    until(lambda: shown() == (a, None), 5)
    check("the layer ticked with the mouse is a target of the row",
          [target["layer_id"] for target in kept(panel)["rows"][0]["targets"]] == [shops.id()],
          kept(panel)["rows"][0]["targets"])
    check("a layer ticked, FILTERING leaves from under the panel at once", shown() == (a, None)
          and view.explorer() == "", (shown(), view.explorer()))
    check("the panel has the height FILTERING had", sections._splitter.sizes()[0] > 400, sections._splitter.sizes())
    check("it keeps its margin of buttons", modules.tab(panel).actions.isVisible())
    check("the Filter button is the one of the panel", modules.active_id() == panel, modules.active_id())
    check("the project keeps the link to FILTERING, as before", kept(panel).get("duo") == "filtering"
          and model.explorers(store.read_modules()) == [panel], kept(panel).get("duo"))
    tab = next((entry for entry in view.listed() if entry.key == a), None)
    check("the tab of the panel opens it alone", tab is not None and (tab.top, tab.bottom) == (a, ""), tab)
    mates, above = offered(a)
    check("its menu no longer offers FILTERING: « Role ▸ » says it filters, and greys « Explore »",
          mates is not None and "filtering" not in mates and above.get("filter") == (True, True)
          and above.get("explore") == (False, False), (mates, above))
    where = placed(a)
    check("« Placement ▸ » says it opens alone, drawn, and greys « Above FILTERING »",
          where.get("alone") == (True, True, True) and where.get("above") == (False, False, True)
          and set(where) == {"alone", "above", "duo", "window"}, where)
    shot("02_layer_ticked_alone.png")
    QTest.mouseClick(filter_button, Qt.MouseButton.LeftButton)
    settle(300)
    until(over, 60)
    settle(800)
    check("Filter runs the widgets of the panel: the shops that touch the three places chosen, and those places",
          bool(shops.subsetString()) and shops.featureCount() == 3 and layer.featureCount() == 3,
          (shops.subsetString(), shops.featureCount(), layer.subsetString(), layer.featureCount(),
           modules.tab(panel)._status.text()))
    modules.run(panel, "unfilter", confirmed=True)
    until(over, 60)
    settle(600)
    check("Unfilter of the panel gives the layers back", not shops.subsetString() and not layer.subsetString(),
          (shops.subsetString(), layer.subsetString()))
    click("exploring")
    check("EXPLORING and FILTERING open together, as ever", shown() == ("exploring", "filtering"), shown())
    click(a)
    check("clicked again, the tab of the panel opens it alone", shown() == (a, None), shown())

    # --- the last layer unticked: FILTERING is back ------------------------------------------------------------------
    def source():
        return dock.current_layer.name() if dock.current_layer is not None else None

    dock.comboBox_filtering_current_layer.setLayer(shops)  # FILTERING was left on another layer meanwhile
    left = until(lambda: source() == "shops", 8)
    tick(panel, "shops")
    until(lambda: shown() == (a, "filtering"), 5)
    check("the last layer unticked, FILTERING is back under the panel", kept(panel)["rows"][0]["targets"] == []
          and shown() == (a, "filtering") and view.explorer() == a, (kept(panel)["rows"][0]["targets"], shown()))
    check("with the Filter button", modules.active_id() is None, modules.active_id())
    until(lambda: source() == "places", 8)
    check("and it takes the layer the panel reads as its source, whatever layer it was left on",
          left and source() == "places", (left, source()))
    mates, above = offered(a)
    check("and its menu says it explores, above FILTERING", mates is not None and "filtering" not in mates
          and above.get("explore") == (True, True), (mates, above))
    where = placed(a)
    check("and « Placement ▸ » checks « Above FILTERING »", where.get("above") == (True, True, True)
          and not where.get("alone", (True,))[0], where)
    shot("03_unticked_filtering_back.png")

    # --- the table of the roles, on the panels of the recipe ---------------------------------------------------------
    from filter_mate.core.modules import roles
    check("role: a spatial filter with no layer ticked only chooses, the panel explores",
          roles.role(kept(panel)) == roles.EXPLORE, roles.role(kept(panel)))
    tick(panel, "shops")
    until(lambda: shown() == (a, None), 5)
    check("role: a layer ticked, the panel filters", roles.role(kept(panel)) == roles.FILTER
          and roles.explorers(modules.modules()) == [] and roles.own(modules.modules()) == [panel],
          roles.role(kept(panel)))
    modules.save_widget(panel, dict(kind="values", layer=layer.id(), field="type", title="Types"))
    settle(600)
    check("role: with a list beside its spatial filter the panel still filters, and still opens alone",
          roles.role(kept(panel)) == roles.FILTER and roles.chooses(kept(panel)) and shown() == (a, None),
          (roles.role(kept(panel)), shown()))
    lists = modules.create("Types", place="top", widget=dict(kind="values", layer=layer.id(), field="type",
                                                              title="Types"))
    figures = modules.create("Figures", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    settle(600)
    found = {name: roles.role(kept(name)) for name in (lists, figures)}
    check("role: a panel of a list explores, a panel of a figure reads",
          found == {lists: roles.EXPLORE, figures: roles.READ}, found)
    modules.set_mate(figures, lists)
    modules.above_filtering(figures)
    settle(600)
    check("role: a panel of figures the user puts above FILTERING explores, and FILTERING opens under it",
          roles.role(kept(figures)) == roles.EXPLORE and shown() == (model.section_key(figures), "filtering"),
          (roles.role(kept(figures)), shown()))
    shot("04_roles.png")

    # --- the margin of buttons of a duo: in the half that chooses, never in both ------------------------------------
    totals = modules.create("Totals", place="top", widget=dict(kind="stat", layer=layer.id(), aggregate="count",
                                                                title="Count"))
    chosen = modules.create("Chosen", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    modules.set_mate(chosen, totals)
    settle(600)
    click(model.section_key(totals))
    settle(600)

    def margins():
        return modules.tab(totals).actions.isVisible(), modules.tab(chosen).actions.isVisible()

    check("margin: figures above the list that chooses open together",
          shown() == (model.section_key(totals), model.section_key(chosen)), shown())
    check("margin: it stands in the lower panel, the one that chooses, and not in both", margins() == (False, True),
          margins())
    shot("05_margin_below.png")
    view.fold_below()
    until(lambda: margins() == (True, False), 5)
    check("margin: the lower panel folded, it stays in view, above", shown() == (model.section_key(totals), None)
          and margins() == (True, False), (shown(), margins()))
    click(model.section_key(totals))
    until(lambda: margins() == (False, True), 5)
    check("margin: the duo open again, it is back beside the list", margins() == (False, True), (shown(), margins()))
    modules.save_widget(totals, dict(kind="values", layer=layer.id(), field="type", title="Types"))
    settle(600)
    check("margin: the upper panel chooses too, the margin is back above, and not in both",
          margins() == (True, False), margins())
    shot("06_margin_above.png")

    # --- the lower half shows a button of its own (a spatial filter turned off): the margin stays in view, above ----
    counts = modules.create("Counts", place="top", widget=dict(kind="stat", layer=layer.id(), aggregate="count",
                                                                title="Count"))
    made = model.make_module(modules.modules(), "Near", "bottom")
    wanted = model.with_module(modules.modules(), made)
    near_row = rows.create_row(wanted, made["id"], "spatial", layer=layer.id(), mode="multiple_selection",
                               expression="type", targets=[], settings=dict(geometric_predicates=["Intersect"]))
    modules.save(model.with_row(wanted, made["id"], near_row))
    near = made["id"]
    modules.set_mate(near, counts)
    settle(600)
    click(model.section_key(counts))
    settle(600)

    def beside():
        return modules.tab(counts).actions.isVisible(), modules.tab(near).actions.isVisible()

    check("margin: figures above a spatial filter, it stands beside the spatial filter",
          shown() == (model.section_key(counts), model.section_key(near)) and beside() == (False, True),
          (shown(), beside()))
    modules.save(model.replaced_row(modules.modules(), dict(kept(near)["rows"][0], on=False)))
    until(lambda: beside() == (True, False), 5)
    check("margin: the spatial filter turned off, its button shows below and the margin stays in view, above",
          modules.tab(near).keys.isVisible() and beside() == (True, False),
          (modules.tab(near).keys.isVisible(), beside()))
    shot("07_margin_spatial_off.png")
    modules.save(model.replaced_row(modules.modules(), dict(kept(near)["rows"][0], on=True)))
    until(lambda: beside() == (False, True), 5)
    check("margin: turned on again, it is back beside the spatial filter", beside() == (False, True), beside())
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
