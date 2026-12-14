"""The panels window: custom panels side by side in a window of their own, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_split.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK and
FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json, the
pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_panels_window.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 48 places (a type: 24 cafe, 12 bar, 8 museum, 4 atm; half of each type old), with
three custom panels (the filters, a count, a pie):

- one panel, then every panel, open in the window from the menu of their chip: the same widgets, never in a panel of
  QGIS at the same time;
- a value unticked in one panel of the window updates the count of another, the other in the dock, then in the window
  too; the selection shows on the count;
- a panel of the window is edited (the bar of its session in view), renamed (its column follows), split (the new
  panel stays in the dock), deleted (it leaves the window);
- the panels come back to the dock at their places, and go back to the window at their widths; closed, the window
  gives them all back;
- what the window holds, its order, its widths and where it stands come back after the panels are read again and
  after the project is opened again, on the screen when the one it stood on is gone; full screen and back;
- the plugin unloaded with the window open leaves nothing behind; loaded again (as at the next start of QGIS), the
  window comes back with its panels.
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
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QRect, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication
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
WINDOW = "FilterMatePanelsWindow"


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "custom panels in the panels window",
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


def ratios(sizes):
    total = sum(sizes) or 1
    return [round(size / total, 2) for size in sizes]


def close(first, second, slack=0.04):
    return len(first) == len(second) and all(abs(a - b) <= slack for a, b in zip(first, second))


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
    layer = places()
    project.addMapLayer(layer)
    project_path = str(WORK / "panels-window.qgz")
    require("the project is saved once", project.write(project_path))
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections, editor, panels = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor, dock._fm_panels
    from filter_mate.adapters.modules import runner, store
    from filter_mate.core.modules import model

    def done():
        return modules._feedback is None and not runner.pass_running() and not modules._auto and idle()

    def stored(module_id):
        return next((tab for tab in store.read_modules(project) if tab["id"] == module_id), None)

    def control(module_id, title):
        tab = modules.tab(module_id)
        row = next(row for row in tab.widgets() if (row["title"] or row["kind"]) == title)
        return tab.control(row["id"])

    def row_id(module_id, title):
        return next(row["id"] for row in stored(module_id)["rows"] if (row["title"] or row["kind"]) == title)

    def count(module_id):
        return control(module_id, "Count").value.text()

    def tick(module_id, title, values, checked):
        listed = control(module_id, title)
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            if item.data(Qt.ItemDataRole.UserRole) in values:
                item.setCheckState(state)
        listed.flush()

    def menu_names(key):
        menu = panels.build_menu(key, dock)
        names = [action.objectName() for action in menu.actions()] if menu is not None else []
        if menu is not None:
            menu.deleteLater()
        return names

    def run_menu(key, name):
        menu = panels.build_menu(key, dock)
        action = next((action for action in menu.actions() if action.objectName() == name), None) if menu else None
        if action is not None:
            action.trigger()
        if menu is not None:
            menu.deleteLater()
        settle(600)
        return action is not None

    def window():
        return panels._panels_window

    def saved_window():
        return json.loads(project.readEntry("FilterMate", "ui_layout")[0] or "{}").get("window")

    def toolbox_order():
        toolbox = dock.toolBox_tabTools
        return [(toolbox.widget(index).objectName(), toolbox.isItemEnabled(index)) for index in range(toolbox.count())]

    def alone(key):
        """In the window and nowhere else: not in a panel of QGIS, its page in its column."""
        holder = window()
        column = holder.column(key) if holder is not None else None
        return (column is not None and panels.panel(key) is None and column.area.widget() is panels._page(key)
                and holder.isAncestorOf(panels._page(key)))

    def shot(name):
        settle(400)
        window().grab().save(str(SHOTS / name))

    # --- three custom panels -------------------------------------------------------------------------------------
    filters = modules.create("Filters", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    modules.save_widget(filters, dict(kind="values", layer=layer.id(), field="old", title="Old"))
    counter = modules.create("Figures", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    pie = modules.create("Pie", widget=dict(kind="chart", layer=layer.id(), field="type", shape="pie", title="Pie"))
    settle(1500)
    keys = [model.section_key(module_id) for module_id in (filters, counter, pie)]
    f_key, c_key, p_key = keys
    pages = {key: panels._page(key) for key in keys}
    tabs = {key: modules.tab(module_id) for key, module_id in zip(keys, (filters, counter, pie))}
    require("the three panels are in the dock", all(pages[key] is not None for key in keys)
            and not panels.windowed(), pages)
    dock_order = toolbox_order()
    check("their menu offers the panels window", "action_section_window" in menu_names(f_key)
          and "action_section_window_all" in menu_names(f_key), menu_names(f_key))
    check("not that of a section of FilterMate", not {"action_section_window", "action_section_window_all"}
          & set(menu_names("filtering")), menu_names("filtering"))

    # --- one panel, then every panel ------------------------------------------------------------------------------
    require("one panel opens in the window from its menu", run_menu(f_key, "action_section_window"))
    require("the window is open with it", window() is not None and window().isVisible()
            and panels.windowed() == (f_key,), panels.windowed())
    check("the window is a window of its own, child of that of QGIS", window().isWindow()
          and window().parentWidget() is qgis.utils.iface.mainWindow() and window().objectName() == WINDOW)
    check("its page is the one of the dock, the same widgets", alone(f_key) and pages[f_key].isAncestorOf(tabs[f_key])
          and modules.tab(filters) is tabs[f_key])
    check("the column says its title", window().column(f_key).title.full() == "Filters",
          window().column(f_key).title.full())
    check("the dock no longer shows it", f_key in sections.detached and not dock.isAncestorOf(pages[f_key]))
    check("its menu now brings it back to the dock", "action_section_attach" in menu_names(f_key)
          and "action_section_window" not in menu_names(f_key), menu_names(f_key))
    check("a step of the layout of the project", (saved_window() or {}).get("members") == [f_key], saved_window())

    # A choice in the window, the count in the dock.
    sections.open_section(c_key)
    modules.section_opened(c_key)
    settle(1500)
    check("the count reads the whole layer", until(lambda: count(counter) == "48", 15), count(counter))
    tick(filters, "Types", ("museum", "atm"), False)
    check("two values unticked in the window filter the layer without Filter",
          until(lambda: "cafe" in layer.subsetString() and done(), 30), layer.subsetString())
    check("the count in the dock follows", until(lambda: count(counter) == "36", 15), count(counter))

    require("every panel opens in the window from the menu", run_menu(c_key, "action_section_window_all"))
    check("all three in the window, in the order of the project", panels.windowed() == tuple(keys), panels.windowed())
    check("each one with its own widgets, in the window only", all(alone(key) for key in keys)
          and all(modules.tab(module_id) is tabs[key] for key, module_id in zip(keys, (filters, counter, pie))))
    check("the dock keeps the sections of FilterMate", sections.is_open("exploring") or bool(panels.in_dock()),
          panels.in_dock())
    settle(800)
    check("the three panels are in view", all(tabs[key].in_view() for key in keys),
          [tabs[key].in_view() for key in keys])
    tick(filters, "Types", ("bar",), False)
    check("a value unticked in one panel of the window filters the layer",
          until(lambda: "bar" not in layer.subsetString() and "cafe" in layer.subsetString() and done(), 30),
          layer.subsetString())
    check("the count of another panel of the window follows", until(lambda: count(counter) == "24", 15),
          count(counter))
    check("the pie too", until(lambda: [bar["value"] for bar in control(pie, "Pie").chart.bars] == ["cafe"], 15),
          control(pie, "Pie").chart.bars)
    shot("01_three_panels.png")
    layer.selectByIds([feature.id() for feature in layer.getFeatures()][:3])
    check("the selection shows on the count of the window",
          until(lambda: "/" in count(counter) and count(counter).startswith("3"), 15), count(counter))
    layer.removeSelection()
    check("and leaves it", until(lambda: count(counter) == "24", 15), count(counter))

    # --- edited, renamed, split, deleted in the window ----------------------------------------------------------
    require("the session of a panel of the window opens", editor.begin_panel(f_key))
    settle(800)
    check("the bar of its session is in the window, Done in view", window().isAncestorOf(editor.toolbar)
          and not editor.finish_button.visibleRegion().isEmpty(), editor.toolbar.parentWidget())
    order = list(editor.positions().get(f_key, ()))
    if len(order) == 2:
        editor.move_row(order[0], f_key, 1)
        settle(400)
        check("a widget moved in the window", list(editor.positions()[f_key]) == order[::-1], editor.positions())
        editor.undo()
        settle(400)
        check("Undo puts it back", list(editor.positions()[f_key]) == order, editor.positions())
    else:
        check("the session lists the two widgets of the panel", False, editor.positions())
    check("Done ends the session in the window", editor.finish() is not False and not editor.editing)
    settle(600)
    check("the panel stays in the window", alone(f_key) and panels.windowed() == tuple(keys), panels.windowed())

    modules.rename(pie, "Pie of the types")
    settle(600)
    check("renamed, its column follows", window().column(p_key).title.full() == "Pie of the types",
          window().column(p_key).title.full())

    before = layer.subsetString()
    created = modules.split(filters, parts=[{"title": "Age", "widgets": [row_id(filters, "Old")]}])
    require("a panel of the window is split", len(created) == 1, created)
    editor.finish()
    until(done, 30)
    settle(1200)
    age_key = model.section_key(created[0])
    check("the panel born of the split stays in the dock", not panels.in_window(age_key) and panels.panel(age_key) is None
          and age_key not in sections.detached, (panels.windowed(), sorted(sections.detached)))
    check("the panel split stays in the window, with what it kept", alone(f_key)
          and [row["kind"] for row in stored(filters)["rows"]] == ["values"], stored(filters)["rows"])
    check("the layer keeps its filter", layer.subsetString() == before or until(
        lambda: done() and "cafe" in layer.subsetString(), 20), (layer.subsetString(), before))
    check("the panel of the split opens in the window from its menu", run_menu(age_key, "action_section_window")
          and alone(age_key), panels.windowed())
    modules.delete(created[0])
    settle(1000)
    check("deleted, a panel leaves the window", age_key not in panels.windowed() and window().column(age_key) is None
          and panels.windowed() == tuple(keys), panels.windowed())

    # --- back to the dock at their places, back to the window at their widths -------------------------------------
    holder = window()
    holder.set_order([c_key, f_key, p_key])
    holder.resize(1200, 700)
    settle(300)
    holder.set_sizes([500, 300, 400])
    holder.splitter.splitterMoved.emit(500, 1)  # as when the user drags a handle
    settle(300)
    widths = ratios(holder.sizes())
    holder.setGeometry(QRect(140, 90, 1200, 700))
    settle(600)
    place = holder.geometry()
    shot("02_reordered.png")
    # Its first pass sizes the dock to what its sections ask, whatever moved (a panel of QGIS as well): from here on
    # the dock has its width.
    dock_width = dock.width()
    for key in (f_key, c_key):
        holder.column(key).back.click()
        settle(600)
    check("back by its button, each panel is in the dock again", panels.windowed() == (p_key,)
          and all(dock.isAncestorOf(pages[key]) and key not in sections.detached for key in (f_key, c_key)),
          panels.windowed())
    holder.column(p_key).back.click()
    settle(800)
    check("with no panel left, the window closes", not holder.isVisible() and panels.windowed() == ())
    check("the dock has them again at their places", toolbox_order() == dock_order, (toolbox_order(), dock_order))
    check("the dock keeps its width", abs(dock.width() - dock_width) <= 4, (dock.width(), dock_width))
    for key in (c_key, f_key, p_key):
        panels.to_window(key)
    settle(800)
    check("opened again, the window stands where it was", window().geometry() == place, (window().geometry(), place))
    check("each panel gets its width again", close(ratios(window().sizes()), widths), (window().sizes(), widths))

    # --- what the window holds comes back ------------------------------------------------------------------------
    settle(600)
    kept = (list(panels.windowed()), ratios(window().sizes()), window().geometry())
    check("the layout of the project holds the window", (saved_window() or {}).get("members") == kept[0],
          saved_window())
    modules.reload()
    settle(2500)
    check("read again, the panels are back in the window in their order", window() is not None
          and window().isVisible() and list(panels.windowed()) == kept[0], panels.windowed())
    check("with the widgets read again, in the window only", all(alone(key) for key in keys)
          and all(window().isAncestorOf(modules.tab(module_id)) for module_id in (filters, counter, pie)))
    check("at their widths", close(ratios(window().sizes()), kept[1]), (window().sizes(), kept[1]))
    check("where the window stood", window().geometry() == kept[2], (window().geometry(), kept[2]))
    check("a panel read again still filters, the count in the window follows",
          until(lambda: count(counter) == "24", 15), count(counter))

    # Moved with no step of the layout: written with the project all the same.
    window().setGeometry(QRect(200, 120, 1100, 620))
    settle(600)
    kept = (kept[0], kept[1], window().geometry())
    require("the project is saved with the window", project.write(project_path))
    written = QgsProject()
    written.read(project_path)
    in_file = json.loads(written.readEntry("FilterMate", "ui_layout")[0] or "{}").get("window", {})
    check("the place of the window moved since the last step is in the file",
          in_file.get("geometry") == [200, 120, 1100, 620], in_file)
    project.clear()
    settle(1500)
    check("another project: the window gives its panels back and closes", not panels.windowed()
          and (window() is None or not window().isVisible()), panels.windowed())
    require("the project opens again", project.read(project_path))
    check("the panels are in the window again in their order",
          until(lambda: list(panels.windowed()) == kept[0] and window() is not None and window().isVisible(), 20),
          panels.windowed())
    settle(1500)
    check("at their widths, where it stood", close(ratios(window().sizes()), kept[1])
          and window().geometry() == kept[2], (window().sizes(), window().geometry(), kept))
    layer = project.mapLayersByName("places")[0]
    check("opened again, a choice still filters and the count follows", until(lambda: done(), 20) and (
        tick(filters, "Types", ("bar",), True) or until(lambda: count(counter) == "36", 30)), count(counter))

    # Saved on another set of screens: the screen it stood on is gone.
    layout = json.loads(project.readEntry("FilterMate", "ui_layout")[0])
    layout["window"]["geometry"] = [5200, 2400, 1100, 650]
    away = QgsProject()
    away.read(project_path)
    away.writeEntry("FilterMate", "ui_layout", json.dumps(layout))
    away_path = str(WORK / "panels-window-away.qgz")
    require("a project saved with the window on a screen gone", away.write(away_path))
    project.clear()
    settle(1200)
    require("that project opens", project.read(away_path))
    until(lambda: window() is not None and window().isVisible(), 20)
    settle(1200)
    room = QGuiApplication.primaryScreen().availableGeometry()
    check("the window opens whole on the screen of QGIS", window() is not None and window().isVisible()
          and room.contains(window().geometry()) and window().width() == 1100,
          (window().geometry() if window() else None, room))

    # --- full screen and back --------------------------------------------------------------------------------------
    holder = window()
    normal = holder.geometry()
    holder.full_button.click()
    check("its button puts it full screen", until(lambda: holder.isFullScreen(), 5) and holder.full_button.inward)
    shot("03_full_screen.png")
    holder.activateWindow()
    QTest.keyClick(holder, Qt.Key.Key_Escape)
    check("Escape leaves full screen where it was", until(lambda: not holder.isFullScreen(), 5)
          and until(lambda: holder.geometry() == normal, 5), (holder.geometry(), normal))
    QTest.keyClick(holder, Qt.Key.Key_F11)
    check("F11 puts it full screen", until(lambda: holder.isFullScreen(), 5))
    QTest.keyClick(holder, Qt.Key.Key_F11)
    check("F11 again leaves it", until(lambda: not holder.isFullScreen(), 5))

    # --- closed, then unloaded ------------------------------------------------------------------------------------
    holder.close()
    settle(800)
    check("closed, the window gives every panel back to the dock", not panels.windowed()
          and all(dock.isAncestorOf(panels._page(key)) for key in keys), panels.windowed())
    check("at their places", [name for name, _on in toolbox_order()] == [name for name, _on in dock_order]
          and all(on for _name, on in toolbox_order()), toolbox_order())
    check("the layout says so, and keeps where it stood", (saved_window() or {}).get("members") == []
          and bool((saved_window() or {}).get("geometry")), saved_window())
    panels.all_to_window()
    settle(800)
    require("the window is open again before the plugin unloads", window() is not None and window().isVisible()
            and len(panels.windowed()) == 3)
    widgets = [panels._page(key) for key in keys] + [window()]
    qgis.utils.unloadPlugin("filter_mate")
    settle(1500)
    orphans = [widget for widget in QApplication.topLevelWidgets() if not sip.isdeleted(widget)
               and (widget.objectName() == WINDOW or widget in widgets[:-1])]
    check("unloaded, no window and no page is left on its own", not orphans, [w.objectName() for w in orphans])
    check("nothing of it stays in view", all(sip.isdeleted(widget) or not widget.isVisible() for widget in widgets))

    # As at the next start of QGIS with this project open: the plugin loads again, the window comes back.
    require("the plugin loads again", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("its dock initializes again", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                  and plugin.app.dockwidget.widgets_initialized and idle()))
    again = plugin.app.dockwidget._fm_panels
    check("loaded again, the window holds its panels again",
          until(lambda: again._panels_window is not None and again._panels_window.isVisible()
                and set(again.windowed()) == set(keys), 20), again.windowed())
    qgis.utils.unloadPlugin("filter_mate")
    settle(1500)
    check("unloaded again, no window is left", not [widget for widget in QApplication.topLevelWidgets()
                                                    if not sip.isdeleted(widget) and widget.objectName() == WINDOW])
    check("no unhandled Python exception", not ERRORS, ERRORS[:1])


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
