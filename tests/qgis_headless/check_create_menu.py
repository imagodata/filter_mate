"""« + » opens a menu of what to do with the active layer (PR 1 of the simplified creation of the panels), in the
complete plugin, run by QGIS with --code.

Same harness as check_pick_search.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json and
checks.log, the pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_create_menu.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of « Aménités » (40 points: ``id``, ``nom``, ``type``) and « Zones » (4 squares): the
menu of « + » says the active layer; « Explore » makes a panel above FILTERING with a list of one, the margin of
EXPLORING beside it, whose zoom goes to the feature chosen; « Explore » again opens it; another layer gets another
panel; « Add “Choose” of “Aménités” to “Zones” » adds the list to the panel open; « + » of the row of tabs opens the
same menu.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QTimer
from qgis.PyQt.QtWidgets import QApplication, QMenu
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "« + » opens a menu of what to do with the active layer",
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


def written(memory, name):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding, options.layerName = "GPKG", "UTF-8", name
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def amenities():
    """40 points 1 km apart: ``id`` 1 to 40, ``nom`` « Lieu 01 »..., ``type`` « école », « parc » or « musée »."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=nom:string(20)&field=type:string(10)",
                            "Aménités", "memory")
    features = []
    for number in range(1, 41):
        item = QgsFeature(memory.fields())
        item.setAttributes([number, f"Lieu {number:02}", ("école", "parc", "musée")[number % 3]])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + 1000 * number, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    return written(memory, "Aménités")


def zones():
    memory = QgsVectorLayer("Polygon?crs=EPSG:2154&field=id:integer&field=nom:string(20)", "Zones", "memory")
    features = []
    for number in range(4):
        item = QgsFeature(memory.fields())
        item.setAttributes([number + 1, f"Zone {number + 1}"])
        left = 650000 + 10000 * number
        item.setGeometry(QgsGeometry.fromRect(QgsRectangle(left, 6855000, left + 10000, 6865000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    return written(memory, "Zones")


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
    places, areas = amenities(), zones()
    project.addMapLayers([places, areas])
    iface = qgis.utils.iface
    iface.setActiveLayer(places)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import runner
    from filter_mate.core.modules import model

    def done():
        return modules._feedback is None and not runner.pass_running() and not modules._auto and idle()

    def wait():
        settle(400)
        until(done, 60)
        settle(1200)
        until(done, 60)

    def shot(widget, name):
        settle(300)
        widget.grab().save(str(SHOTS / name))

    def current(layer):
        """The layer of EXPLORING: QGIS's active one, as a user clicks it in the Layers panel."""
        iface.setActiveLayer(layer)
        settle(900)
        if dock.current_layer is not layer:
            dock.current_layer_changed(layer, True)
            settle(900)
        until(done, 30)
        return dock.current_layer is layer

    def entries():
        menu = QMenu()
        modules.create_menu.build(menu)
        return menu, [("—" if action.isSeparator() else action.text(), action.isEnabled()) for action in menu.actions()]

    def action(menu, name):
        return next((item for item in menu.actions() if item.objectName() == name), None)

    def picks(module_id, layer):
        module = next((item for item in modules.modules() if item["id"] == module_id), {"rows": []})
        return [row for row in module.get("rows", []) if row.get("kind") == "pick" and row.get("layer_id") == layer.id()]

    require("Aménités is the layer of EXPLORING", current(places), dock.current_layer)
    menu, said = entries()
    check("the menu of + says the active layer", [text for text, _on in said] == [
        "Explore “Aménités”", "Filter “Aménités” by", "Figures of “Aménités”", "—", "Panels proposed for the project…",
        "Empty panel…", "Ask the agent"]
        and [on for _text, on in said] == [True, True, True, True, True, True, False], said)  # the agent is off here
    before = [item["id"] for item in modules.modules()]
    action(menu, "action_create_explore").trigger()
    wait()
    made = [item["id"] for item in modules.modules() if item["id"] not in before]
    explored = made[0] if len(made) == 1 else None
    rows = picks(explored, places) if explored else []
    made_module = next((item for item in modules.modules() if item["id"] == explored), {})
    check("explore makes a panel above FILTERING with a list of one", explored and len(rows) == 1
          and made_module.get("place") == "top" and made_module.get("duo") == "filtering"
          and rows[0].get("field") == "nom" and rows[0].get("key") in ("id", "fid")  # a GeoPackage: its fid
          and rows[0].get("mode", "single_selection") == "single_selection"
          and model.section_key(explored) in sections._pages, (made, rows, made_module.get("place"),
                                                               made_module.get("duo")))
    require("the panel is made", explored)
    key = model.section_key(explored)
    sections.open_section(key)
    modules.section_opened(key)
    settle(1500)
    tab = modules.tab(explored)
    margin = modules._margin
    holder = modules.tab(margin.holder(explored)) if callable(getattr(margin, "holder", None)) else tab
    tools = getattr(holder, "actions", None)
    check("the margin of EXPLORING stands beside it", tools is not None and tools.isVisible()
          and "zoom" in tools.tools(), tools.tools() if tools is not None else None)
    shot(dock, "01_explored.png")
    listed = tab.control(rows[0]["id"])
    until(lambda: listed.list.findText("Lieu 25") >= 0, 30)
    index = listed.list.findText("Lieu 25")
    listed.list.setCurrentIndex(index)
    listed.list.activated.emit(index)
    wait()
    row = picks(explored, places)[0]
    feature = next(places.getFeatures('"nom" = \'Lieu 25\''), None)
    check("a feature is chosen in its list", feature is not None and row.get("chosen") == [feature[row["key"]]],
          (index, row))
    check("what is chosen in it is selected, for FILTERING", feature is not None and until(
        lambda: places.selectedFeatureIds() == [feature.id()], 10), places.selectedFeatureIds())
    canvas = iface.mapCanvas()
    canvas.setExtent(QgsRectangle(0, 0, 1000, 1000))
    canvas.refresh()
    margin.act(explored, "zoom", False)
    settle(1500)
    point = feature.geometry().asPoint() if feature is not None else None
    check("zoom goes to the feature chosen", point is not None and canvas.extent().contains(point)
          and canvas.extent().width() < 40000, (canvas.extent().toString(), point))
    margin.act(explored, "pick", True)
    settle(600)
    check("its pick takes the layer on the map", iface.activeLayer() is places, iface.activeLayer())
    margin.act(explored, "pick", False)
    settle(300)
    count = len(modules.modules())
    sections.open_section("filtering") if "filtering" in sections._pages else None
    settle(600)
    menu, _said = entries()
    action(menu, "action_create_explore").trigger()
    settle(300)
    status = tab._status.text()  # said four seconds over what the panel says at rest: read at once
    check("and says it is there", "already there" in status, status)
    wait()
    check("explore again opens it, nothing made", len(modules.modules()) == count and tab.isVisible(),
          (count, len(modules.modules()), tab.isVisible()))
    require("Zones is the layer of EXPLORING", current(areas), dock.current_layer)
    menu, said = entries()
    check("the menu says the other layer", said and said[0][0] == "Explore “Zones”", said)
    action(menu, "action_create_explore").trigger()
    wait()
    zoned = [item["id"] for item in modules.modules() if item["id"] not in before and item["id"] != explored]
    check("another layer, another panel", len(zoned) == 1 and picks(zoned[0], areas), zoned)
    require("the panel of Zones is made", len(zoned) == 1)
    zkey = model.section_key(zoned[0])
    sections.open_section(zkey)
    modules.section_opened(zkey)
    settle(1200)
    require("Aménités again", current(places), dock.current_layer)
    sections.open_section(zkey)
    modules.section_opened(zkey)
    settle(900)
    menu, said = entries()
    add = action(menu, "action_create_add_choose")
    check("add choose of Aménités to the panel open", add is not None and add.text() == (
        "Add “Choose” of “Aménités” to “{}”".format(next(item["title"] for item in modules.modules()
                                                            if item["id"] == zoned[0]))), (said, modules.active_id()))
    if add is not None:
        add.trigger()
        wait()
    check("the list is added to it", len(picks(zoned[0], places)) == 1, picks(zoned[0], places))
    shot(dock, "02_added.png")

    # --- PR 2: « Filter “layer” by ▸ field » and « Figures of “layer” » ----------------------------------------------
    def rows_of(module_id):
        return next((item.get("rows", []) for item in modules.modules() if item["id"] == module_id), [])

    require("Aménités for filter by", current(places), dock.current_layer)
    menu, _said = entries()
    sub = action(menu, "menu_create_filter_by").menu()
    by_type = next((item for item in sub.actions() if item.objectName() == "action_create_filter_by_type"), None)
    # B6 (audit of 23/12/2026): the fields one reads first, those named like a key under a line
    check("filter by lists the fields, the keys last", by_type is not None and [
        item.objectName() for item in sub.actions() if not item.isSeparator()] == [
        "action_create_filter_by_" + name for name in ("nom", "type", "fid", "id")]
        and sub.actions()[2].isSeparator(),
        [item.objectName() for item in sub.actions()])
    if by_type is not None:
        by_type.trigger()
        wait()
    added = [row for row in rows_of(explored) if row.get("field") == "type"]
    check("filter by type adds its values to the exploration panel", len(added) == 1
          and added[0]["kind"] == "values" and added[0].get("layer_id") == places.id(), rows_of(explored))
    sections.open_section(zkey, by_user=True)  # another panel in view: the one filtered by comes back
    modules.section_opened(zkey)
    settle(900)
    modules.create_menu.filter_by("id")
    wait()
    added = [row for row in rows_of(explored) if row.get("field") == "id"]
    check("filter by id adds a range", len(added) == 1 and added[0]["kind"] == "range", rows_of(explored))
    check("and shows the panel it is added to", modules.tab(explored).isVisible(), modules.active_id())
    before_rows = len(rows_of(explored))
    modules.create_menu.filter_by("nom")
    settle(300)
    said_now = modules.tab(explored)._status.text()
    check("filter by nom again: already there", len(rows_of(explored)) == before_rows
          and "already there" in said_now, (len(rows_of(explored)), before_rows, said_now))
    wait()
    shot(dock, "04_filter_by.png")
    known = {item["id"] for item in modules.modules()}
    menu, _said = entries()
    action(menu, "action_create_figures").trigger()
    wait()
    counted = [item for item in modules.modules() if item["id"] not in known]
    rows = counted[0].get("rows", []) if len(counted) == 1 else []
    check("figures make a bottom panel with the count and a chart", len(counted) == 1
          and counted[0].get("place") == "bottom"
          and any(row["kind"] == "stat" and row.get("aggregate") == "count" for row in rows)
          and any(row["kind"] == "chart" for row in rows), [(item.get("title"), item.get("place"), item.get("rows"))
                                                              for item in counted])
    check("their titles are to be read", rows and not any("{}" in row.get("title", "") for row in rows),
          [row.get("title") for row in rows])
    if counted:
        key_figures = model.section_key(counted[0]["id"])
        sections.open_section(key_figures, by_user=True)
        modules.section_opened(key_figures)
        settle(1500)
        shot(dock, "05_figures.png")
    count = len(modules.modules())
    modules.create_menu.figures()
    settle(300)
    check("figures again open it", len(modules.modules()) == count, (count, len(modules.modules())))
    wait()
    view = getattr(sections, "view", None)
    row_plus = getattr(getattr(view, "row", None), "_create", None)
    opened = []
    real = modules.create_menu.popup
    modules.create_menu.popup = lambda anchor: (opened.append(anchor), real(anchor))
    try:
        if row_plus is not None and row_plus.isVisible():
            row_plus.click()
        else:
            modules.create_button.click()
        settle(600)
        shown = [widget for widget in QApplication.topLevelWidgets()
                 if isinstance(widget, QMenu) and widget.objectName() == "menu_create" and widget.isVisible()]
        check("the + of the row opens the same menu", opened and shown, (opened, shown))
        if shown:
            shot(shown[0], "03_menu.png")
            shown[0].close()
    finally:
        modules.create_menu.popup = real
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
