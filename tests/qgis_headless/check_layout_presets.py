"""The layouts offered by name (Classic, Hybrid, Separate panels: 23/12/2026), in the complete plugin, run by QGIS
with --code.

Same harness as check_panel_tabs.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- a configuration from before the layouts, its buttons under each section, is named Hybrid when the dock is built,
  and written so in config.json;
- the settings of the layouts (the bar of buttons, the headers, the rows, the heights) are not rows of the
  configuration tree while the layout has a name; they are with a custom one;
- a layout chosen in the tree, or by the agent, sets its settings and moves the sections: Separate panels takes
  every section that can leave the dock out, each with its own buttons; Classic brings them back, one bar for all;
- a section taken out or brought back by hand makes the layout custom, and put back it is the layout it was;
  every section taken out and brought back (as the tour does) leaves the name as it found it;
- the bar put at the top by the agent is custom; choosing custom puts nothing and the name says what there is;
- « Layout ▸ », in the list of the row of tabs, offers the three with their drawing, the one there is checked, and puts
  the one chosen in place (audit of 23/12/2026, A7);
- on a window of 1 000 pixels Separate panels stacks two panels, not three: AGENT is a tab of the panel of FILTERING,
  and EXPLORING shows its chooser; on a higher one AGENT has its own panel, and it keeps the place QGIS gave it on
  another side of the map.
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, QTimer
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
NAME = "APP.DOCKWIDGET.LAYOUT_PRESET"
BAR = "APP.DOCKWIDGET.ACTION_BAR_POSITION"
SIZING = "APP.DOCKWIDGET.PANEL_SIZING"
TREE_KEYS = ("ACTION_BAR_POSITION", "SECTION_HEADERS", "SECTION_HEIGHT", "PANEL_SIZING")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the layouts offered by name",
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


def until(condition, seconds=20):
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


def settle(wait=300):
    QTest.qWait(wait)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


def places():
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "places", "memory")
    features = []
    for number in range(12):
        item = QgsFeature(memory.fields())
        item.setAttributes([number])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / "places.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, "places", "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def main():
    require("disposable QGIS profile", Path(QgsApplication.qgisSettingsDirPath()).is_relative_to(WORK))
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    profile_config = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    profile_config.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
    # A configuration written before the layouts had names: the buttons under each section.
    del config["APP"]["DOCKWIDGET"]["LAYOUT_PRESET"]
    config["APP"]["DOCKWIDGET"]["ACTION_BAR_POSITION"]["value"] = "sections"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    QgsProject.instance().addMapLayer(places())
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle(), 60))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    from filter_mate.core.agent.settings_reference import leaf_values
    from filter_mate.adapters.agent import plugin_settings
    from filter_mate.ui.layout import layout_preset
    panels, manager = dock._fm_panels, dock._config_model_manager

    def value(path):
        return leaf_values(dock.CONFIG_DATA, [path]).get(path)

    def on_disk():
        data = json.loads(Path(profile_config).read_text(encoding="utf-8"))
        return leaf_values(data, [NAME]).get(NAME)

    def rows_shown():
        """Which settings of the layouts are rows of the configuration tree a user sees, and whether the layout
        is one."""
        view = dock.config_view
        from qgis.PyQt.QtWidgets import QTreeView
        section = layout_preset._section_item(QTreeView.model(view))
        shown = {}
        for row in range(section.rowCount()):
            key = layout_preset._json_key(section.child(row, 0))
            if key in TREE_KEYS + ("LAYOUT_PRESET",):
                shown[key] = not view.isRowHidden(row, section.index())
        return shown

    def choose_in_tree(name):
        """As the editor of the row does (ChoicesType.setModelData)."""
        item = manager._value_item(dock.config_model, NAME.split("."))
        manager._edit_leaf(item, name)
        settle(600)

    def place():
        return layout_preset.place_of(panels)

    # --- named when the dock is built -------------------------------------------------------------------------------
    check("a configuration from before the names, its buttons under each section, is named Hybrid",
          until(lambda: value(NAME) == "hybrid", 10), (value(NAME), value(BAR), place()))
    check("and written so in config.json", until(lambda: on_disk() == "hybrid", 5), on_disk())
    shown = rows_shown()
    check("the settings of the layouts are no rows of the tree while it has a name",
          shown.get("LAYOUT_PRESET") is True and not any(shown.get(key) for key in TREE_KEYS), shown)

    # --- Separate panels, chosen in the tree ---------------------------------------------------------------------------
    choose_in_tree("panels")
    check("Separate panels chosen in the tree takes every section that can leave the dock out",
          until(lambda: place() == "panels" and value(NAME) == "panels", 10),
          (place(), panels.detached(), value(NAME)))
    check("each with its own buttons, the panels sized by FilterMate",
          value(BAR) == "sections" and value(SIZING) == "auto" and dock._action_bar_manager.get_position() == "sections",
          (value(BAR), value(SIZING), dock._action_bar_manager.get_position()))

    # --- a section brought back by hand ---------------------------------------------------------------------------------
    back = next(key for key in panels.detached())
    panels.attach(back)
    check(f"{back} brought back by hand: the layout is custom", until(lambda: value(NAME) == "custom", 5),
          (back, value(NAME), place()))
    shown = rows_shown()
    check("and the settings of the layouts are rows of the tree", all(shown.get(key) for key in TREE_KEYS), shown)
    panels.detach(back)
    check("taken out again: Separate panels again", until(lambda: value(NAME) == "panels", 5), (value(NAME), place()))

    # --- Classic, chosen by the agent -----------------------------------------------------------------------------------
    plugin_settings.apply_values({NAME: "classic"})
    check("Classic chosen by the agent brings every section back, one bar for all",
          until(lambda: place() == "dock" and value(NAME) == "classic", 10)
          and value(BAR) == "bottom" and dock._action_bar_manager.get_position() == "bottom",
          (place(), panels.detached(), value(NAME), value(BAR)))
    check("written in config.json", until(lambda: on_disk() == "classic", 5), on_disk())
    shown = rows_shown()
    check("the rows of the layouts hidden again", not any(shown.get(key) for key in TREE_KEYS), shown)

    # --- every section out and back, as the tour does --------------------------------------------------------------
    panels.detach_all()
    settle()
    check("every section out with one bar for all is custom", until(lambda: value(NAME) == "custom", 5), value(NAME))
    panels.attach_all(window=False)
    check("brought back: Classic as it was", until(lambda: value(NAME) == "classic", 5), value(NAME))

    # --- a value outside the layouts --------------------------------------------------------------------------------------
    plugin_settings.apply_values({BAR: "top"})
    check("the bar at the top is custom", until(lambda: value(NAME) == "custom", 5), (value(NAME), value(BAR)))
    choose_in_tree("custom")
    check("choosing custom puts nothing", value(BAR) == "top" and value(NAME) == "custom", (value(BAR), value(NAME)))
    choose_in_tree("hybrid")
    check("Hybrid chosen: the buttons under each section, the sections in the dock",
          until(lambda: value(NAME) == "hybrid", 10) and value(BAR) == "sections" and place() == "dock",
          (value(NAME), value(BAR), place()))
    plugin_settings.apply_values({BAR: "bottom"})
    check("the bar put back under the sections by hand is Classic", until(lambda: value(NAME) == "classic", 5),
          value(NAME))
    settle(600)

    # --- « Layout ▸ », in the list of the row of tabs -----------------------------------------------------------------
    window = qgis.utils.iface.mainWindow()
    row = dock._fm_sections.view.row
    menu_name = "menu_duo_layout"
    lower = ("filtering", "exporting", "configuration")

    def layouts():
        """The entries of « Layout ▸ », read as the list opens."""
        menu = row.more_menu()
        submenu = next((action.menu() for action in menu.actions()
                        if action.menu() is not None and action.menu().objectName() == menu_name), None)
        return menu, ([] if submenu is None else submenu.actions())

    def choose(name):
        menu, entries = layouts()
        next(entry for entry in entries if entry.objectName() == "action_duo_layout_" + name).trigger()
        menu.deleteLater()
        settle(1200)

    def heights():
        return {"dock": dock.height(), **{key: panels.panel(key).height() for key in panels.detached()}}

    def grab(name):
        SHOTS.mkdir(parents=True, exist_ok=True)
        window.grab().save(str(SHOTS / name))

    window.resize(1600, 1000)
    settle(600)
    menu, entries = layouts()
    check("the list of the row of tabs offers the three layouts, each drawn, Classic checked",
          [entry.objectName()[len("action_duo_layout_"):] for entry in entries] == ["classic", "hybrid", "panels"]
          and [entry.isChecked() for entry in entries] == [True, False, False]
          and all(not entry.icon().isNull() and len(entry.toolTip()) > 30 for entry in entries),
          [(entry.text(), entry.isChecked(), entry.toolTip()) for entry in entries])
    if entries:
        entries[0].parentWidget().popup(dock.mapToGlobal(dock.rect().center()))
        settle(300)
        SHOTS.mkdir(parents=True, exist_ok=True)
        entries[0].parentWidget().grab().save(str(SHOTS / "layout_menu.png"))
        entries[0].parentWidget().close()
    menu.deleteLater()
    choose("panels")
    check("Separate panels chosen there, on a window of 1 000 pixels: AGENT is a tab of the panel of FILTERING",
          panels.groups() == (lower + ("agent",),) and value(NAME) == "panels", (panels.groups(), value(NAME), heights()))
    check("EXPLORING keeps the height of its chooser", dock.height() >= 280, heights())
    check("FILTERING, which was open, is the tab shown", panels.panel("filtering").current() == "filtering",
          panels.panel("filtering").current())
    grab("separate_1000.png")
    menu, entries = layouts()
    check("and it is the one checked", [entry.isChecked() for entry in entries] == [False, False, True])
    menu.deleteLater()
    choose("classic")
    check("Classic chosen there brings every section back", place() == "dock" and value(NAME) == "classic",
          (panels.groups(), value(NAME)))
    grab("classic_1000.png")

    # Shorter still (a laptop, QGIS not maximized): the dock has no height to give AGENT, which leaves first and was
    # left beside the dock, a column of its own (review of 24/12/2026)
    for high in (760, 700):
        window.resize(1600, high)
        settle(900)
        choose("panels")
        check("on a window of %d pixels too, never beside the dock" % high,
              panels.groups() == (lower + ("agent",),) and value(NAME) == "panels", (panels.groups(), heights()))
        grab("separate_%d.png" % high)
        choose("classic")

    window.resize(1600, 1500)
    settle(900)
    choose("panels")
    check("on a window of 1 500 pixels AGENT has its own panel", set(panels.groups()) == {lower, ("agent",)},
          (panels.groups(), heights(), window.height()))
    check("three panels in the column, each with room for more than its title",
          dock.height() >= 280 and panels.panel("agent").height() >= 200, heights())
    grab("separate_1500.png")
    window.resize(1600, 1000)
    settle(900)
    choose("panels")
    check("chosen again on a window that is shorter now: AGENT goes with FILTERING",
          panels.groups() == (lower + ("agent",),) and value(NAME) == "panels", (panels.groups(), heights()))
    choose("classic")
    window.resize(1600, 1000)
    settle(900)

    # AGENT put on the other side of the map by the user: QGIS keeps the place, no third panel in the column
    from qgis.PyQt.QtCore import Qt
    panels.detach("agent")
    settle(400)
    window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, panels.panel("agent"))
    settle(600)
    choose("panels")
    check("AGENT, already in a panel of its own on the left, stays there",
          set(panels.groups()) == {lower, ("agent",)}
          and window.dockWidgetArea(panels.panel("agent")) == Qt.DockWidgetArea.LeftDockWidgetArea,
          (panels.groups(), heights()))
    choose("classic")
    choose("panels")
    kept = panels.groups()
    side = window.dockWidgetArea(panels.panel("agent")) == Qt.DockWidgetArea.LeftDockWidgetArea
    check("taken out again it comes back there, or is a tab: never a third panel of the column",
          (set(kept) == {lower, ("agent",)} and side) or kept == (lower + ("agent",),), (kept, side, heights()))
    choose("classic")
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
