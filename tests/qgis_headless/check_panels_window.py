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
- in zones, with a fourth panel that waits for Filter (« Filter directly » of the dock unticked; a chart, statistics,
  a list): each widget in its zone of the half of its block, the same controls; a choice in a list updates a tile and
  a figure; the Filter of the banner applies that panel and no other; a layout session shows columns, its end zones; a
  widget added, removed, moved, a split and a panel deleted; columns kept with the project; 1600, 900 and 600 px wide;
  a tile, its order and a block sized, kept, reset; back to the dock with every row in its place;
- its map, hidden until « Map » shows it: at the right of the blocks, the visible layers of the project on the view
  of QGIS, drawn filtered as the panels filter; a view of its own, kept as the layers shown go to none and come
  back, then « Same view as QGIS », the map of QGIS turned too; the time and the heights the map of QGIS shows; kept
  with the project, which holds no view of it; in columns, its handle held a column away; 1280, 900, 760 and 600 px
  wide; Escape and F11 with the focus in it; let go when the window closes and when the plugin unloads;
- three duos alone in the window (lists, charts and statistics, nothing to show): a block each under one title, as
  wide as they ask, wide, narrow (four in 1000 px: no widget cut), beside the map; moved and sized from the menu,
  the keys and the title of a block, reset; the band of a duo grey, the colour of the selection, blue, the same in
  the dock; that of another block, on its own layer, grey all along, its « Clear » leaving the choices of the first;
- the plugin unloaded with the window open leaves nothing behind; loaded again (as at the next start of QGIS), the
  window comes back with its panels.

The first part is in columns (the user chooses them in the banner): the widths of the columns are its subject.
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback
from xml.etree import ElementTree
import zipfile

from qgis.core import (
    Qgis, QgsApplication, QgsDateTimeRange, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
    QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import (QCoreApplication, QDate, QDateTime, QEvent, QPoint, QPointF, QRect, QSettings, Qt,
                              QTime, QTimer)
from qgis.PyQt.QtGui import QCloseEvent, QGuiApplication, QIcon, QImage, QMouseEvent, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QMenu, QMessageBox, QWidget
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


def places(name="places", empty=False):
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), stars 1 to 48, half of each type old;
    with the same fields and no place at all (``empty``)."""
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
    if not empty:
        memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def zones_of(name, spans):
    """A GeoPackage of districts, one rectangle each across the line of the places: ``{name: (west, east)}`` in x."""
    memory = QgsVectorLayer("Polygon?crs=EPSG:2154&field=id:integer&field=name:string(20)", name, "memory")
    features = []
    for number, (named, (west, east)) in enumerate(spans.items(), start=1):
        item = QgsFeature(memory.fields())
        item.setAttributes([number, named])
        item.setGeometry(QgsGeometry.fromRect(QgsRectangle(west, 6859990, east, 6860010)))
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


def arranged(zones, zone, key=None):
    """The widgets of ``zone`` (« figures », « rail »: what chooses, « tiles ») in zones: of the half of ``key``, or
    half after half in the order of the blocks."""
    holder = zones.window
    keys = [key] if key else [name for block in holder.block_names() for name in holder.block_of(block).keys()]
    return [row for name in keys for row, where in zones._arranged.get(name, ()) if where == zone]


def ratios(sizes):
    total = sum(sizes) or 1
    return [round(size / total, 2) for size in sizes]


def close(first, second, slack=0.04):
    return len(first) == len(second) and all(abs(a - b) <= slack for a, b in zip(first, second))


def left(text):
    """The number a count says first: what the choices of the panels leave, before the features of the whole layer
    (« 24 of 48 »)."""
    return text.split(" ")[0]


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
        if hasattr(listed, "choices"):  # two or three values side by side: a click keeps one of them, or all
            kept = [str(index) for index, value in enumerate(listed.widget["values"]) if value not in values]
            assert len(kept) == 1, kept
            QTest.mouseClick(listed.choices.button("all" if checked else kept[0]), Qt.MouseButton.LeftButton)
            listed.flush()
            return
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
    modules.set_direct(True)  # « Filter directly » of the dock: the panels filter at each choice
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
    check("it opens in zones, the default", window().chosen_layout == "zones")
    window().layout_buttons["columns"].click()
    check("the user chooses columns in its banner", window().chosen_layout == "columns"
          and window().stack.currentWidget() is window().columns_area)

    # A choice in the window, the count in the dock.
    sections.open_section(c_key)
    modules.section_opened(c_key)
    settle(1500)
    check("the count reads the whole layer", until(lambda: left(count(counter)) == "48", 15), count(counter))
    tick(filters, "Types", ("museum", "atm"), False)
    check("two values unticked in the window filter the layer without Filter",
          until(lambda: "cafe" in layer.subsetString() and done(), 30), layer.subsetString())
    check("the count in the dock follows", until(lambda: left(count(counter)) == "36", 15), count(counter))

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
    check("the count of another panel of the window follows", until(lambda: left(count(counter)) == "24", 15),
          count(counter))
    check("the pie too", until(lambda: [bar["value"] for bar in control(pie, "Pie").chart.bars if bar["count"]] == ["cafe"], 15),
          control(pie, "Pie").chart.bars)
    shot("01_three_panels.png")
    layer.selectByIds([feature.id() for feature in layer.getFeatures()][:3])
    check("the selection shows on the count of the window",
          until(lambda: "/" in count(counter) and count(counter).startswith("3"), 15), count(counter))
    layer.removeSelection()
    check("and leaves it", until(lambda: left(count(counter)) == "24", 15), count(counter))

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
        holder.block_of(key).back.click()
        settle(600)
    check("back by its button, each panel is in the dock again", panels.windowed() == (p_key,)
          and all(dock.isAncestorOf(pages[key]) and key not in sections.detached for key in (f_key, c_key)),
          panels.windowed())
    holder.block_of(p_key).back.click()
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
          until(lambda: left(count(counter)) == "24", 15), count(counter))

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
    check("in columns, as the user chose before the project was saved", window().chosen_layout == "columns"
          and window().stack.currentWidget() is window().columns_area, window().chosen_layout)
    check("at their widths, where it stood", close(ratios(window().sizes()), kept[1])
          and window().geometry() == kept[2], (window().sizes(), window().geometry(), kept))
    layer = project.mapLayersByName("places")[0]
    check("opened again, a choice still filters and the count follows", until(lambda: done(), 20) and (
        tick(filters, "Types", ("bar",), True) or until(lambda: left(count(counter)) == "36", 30)), count(counter))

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

    # --- zones ------------------------------------------------------------------------------------------------------
    zones_checks(locals())

    # --- its map ----------------------------------------------------------------------------------------------------
    map_checks(locals())

    # --- three duos, a block each -----------------------------------------------------------------------------------
    blocks_checks(locals())

    # --- closed, then unloaded ------------------------------------------------------------------------------------
    holder = window()
    holder.activateWindow()
    QApplication.sendEvent(holder.windowHandle(), QCloseEvent())  # its close button: the window system asks
    settle(800)
    check("closed, the window lets the canvas of its map go", holder.window_map.canvas is None
          and not map_canvases(), map_canvases())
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
    check("opened again, its map is made again", until(lambda: window().window_map.canvas is not None
                                                       and window().window_map.canvas.isVisible(), 10))
    widgets = [panels._page(key) for key in keys] + [window()]
    qgis.utils.unloadPlugin("filter_mate")
    settle(1500)
    check("unloaded, no canvas of the map is left", not map_canvases(), map_canvases())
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
    check("and its map, shown", until(lambda: again._panels_window.map_shown
                                      and again._panels_window.window_map.canvas is not None, 10))
    qgis.utils.unloadPlugin("filter_mate")
    settle(1500)
    check("unloaded again, no window is left", not [widget for widget in QApplication.topLevelWidgets()
                                                    if not sip.isdeleted(widget) and widget.objectName() == WINDOW])
    check("no unhandled Python exception", not ERRORS, ERRORS[:1])


def zones_checks(scope):
    """The window in zones, with a fourth panel that waits for Filter: a chart of bars, statistics and a list."""
    names = ("project", "project_path", "layer", "modules", "sections", "editor", "panels", "dock", "keys", "model",
             "done", "stored", "control", "row_id", "count", "tick", "window", "saved_window", "shot", "filters",
             "counter", "pie", "runner")
    (project, project_path, layer, modules, sections, editor, panels, dock, keys, model, done, stored, control, row_id,
     count, tick, window, saved_window, shot, filters, counter, pie, runner) = (scope[name] for name in names)
    f_key, c_key, p_key = keys
    until(done, 30)
    layer = project.mapLayersByName("places")[0]  # the one of the project opened last
    mixed = modules.create("Mixed", widget=dict(kind="chart", layer=layer.id(), field="type", title="Bars"))
    modules.save_widget(mixed, dict(kind="summary", layer=layer.id(), field="stars", title="Stars"))
    modules.save_widget(mixed, dict(kind="values", layer=layer.id(), field="old", title="Old ones"))
    settle(1200)
    if editor.editing:  # a panel made with its widgets may open its session: done
        editor.finish()
        settle(600)
    m_key = model.section_key(mixed)
    require("the fourth panel opens in the window", panels.to_window(m_key) and panels.windowed()[-1] == m_key,
            panels.windowed())
    holder = window()
    holder.setGeometry(QRect(0, 0, 1600, 900))
    holder.layout_buttons["zones"].click()
    settle(1500)
    zones = holder.zones
    require("the window shows zones", zones.active and holder.shows_zones(), (
        holder.width(), holder.chosen_layout, zones._edited(), zones._plan() is None, [
            [(values.itemAt(index).widget() or values.itemAt(index)).__class__.__name__ + ":" + (
                values.itemAt(index).widget().objectName() if values.itemAt(index).widget() else "")
             for index in range(values.count())]
            for values in (holder.page(key)._values for key in holder.members)]))
    figures = arranged(zones, "figures")
    chooses = {key: arranged(zones, "rail", key) for key in holder.members if arranged(zones, "rail", key)}
    tiles = {key: arranged(zones, "tiles", key) for key in holder.members if arranged(zones, "tiles", key)}
    check("the count is a figure", figures == [row_id(counter, "Count")], figures)
    check("the lists choose in the half of their panel",
          chooses == {f_key: [row_id(filters, "Types")], m_key: [row_id(mixed, "Old ones")]}, chooses)
    check("the charts and the statistics are tiles of their panel", tiles == {
        p_key: [row_id(pie, "Pie")], m_key: [row_id(mixed, "Bars"), row_id(mixed, "Stars")]}, tiles)
    check("a panel alone, one block each, in the order of the tabs of the dock",
          sorted(holder.block_names()) == sorted(holder.members)
          and all(holder.block_of(key).keys() == [key] for key in holder.members), holder.block_names())
    tab_of = {key: modules.tab(key[len("module_"):]) for key in panels.windowed()}
    lent_ok = all(lent.control is lent.owner._views[row][1] and zones._halves[lent.member].isAncestorOf(lent.control)
                  and holder.block_of(lent.member).isAncestorOf(lent.control)
                  and not lent.holder.isAncestorOf(lent.control) for row, lent in zones._lent.items())
    check("the same controls as in the rows, lent to the half of their block", lent_ok and len(zones._lent) == 6,
          sorted(zones._lent))
    check("the margin buttons stay in their panels", all(
        tab.keys.isAncestorOf(view[0]) for tab in tab_of.values() for view in tab._views.values()))
    group = zones._halves[f_key].group
    check("what chooses is in one group, under the title of its block",
          group.isAncestorOf(zones._lent[row_id(filters, "Types")].frame)
          and holder.block_of(f_key).title.full() == "Filters", holder.block_of(f_key).title.full())
    shot("10_zones_1600.png")

    # A choice in the rail: a tile and a figure follow.
    before = count(counter)
    tick(filters, "Types", ("bar",), False)
    check("a value unticked in the rail filters the layer",
          until(lambda: "bar" not in layer.subsetString() and done(), 30), (before, layer.subsetString()))
    check("the figure follows", until(lambda: left(count(counter)) == "24", 15), (before, count(counter)))
    check("the tile of the pie follows", until(lambda: [bar["value"] for bar in control(pie, "Pie").chart.bars if bar["count"]]
                                               == ["cafe"], 15), control(pie, "Pie").chart.bars)

    # The Filter of the banner names its panel. « Filter directly » of the dock unticked: the fourth panel waits for
    # Filter (nothing waits in the others).
    until(done, 30)
    modules.set_direct(False)
    applied = {module_id: (stored(module_id) or {}).get("applied") for module_id in (filters, counter, pie)}
    tick(mixed, "Old ones", (0, "0"), False)
    zones.refresh_banner()
    settle(600)
    zones.refresh_banner()
    filter_button = holder.action_buttons["filter"]
    check("the banner says the panel that waits", until(lambda: filter_button.isEnabled(), 10)
          and filter_button.toolTip().endswith(": Mixed"), filter_button.toolTip())
    size = holder.size()
    holder.resize(900, 700)
    settle(800)
    zones.refresh_banner()
    settle(300)
    notes = {note.property("fm_note"): note for note in holder.notes.findChildren(
        type(holder.heading), "label_panels_window_note")}
    waits = notes.get("pending")
    check("at 900 px what waits is read, what lacks room ends with an ellipsis", zones.active and waits is not None
          and len(waits.shown_text()) >= 10 and len(notes["status"].shown_text()) >= 8 and all(note.shown_text() in ("", note.text())
                                                    or note.shown_text().endswith("…") for note in notes.values()),
          [(note.width(), note.shown_text(), note.text()) for note in notes.values()])
    shot("13_zones_900_waiting.png")
    # A dock whose buttons have no icon: words on the buttons of the banner leave the notes no room at 900 px. They go
    # on a line of their own under the actions, what waits for Filter whole.
    kept = {name: (button.icon(), button.text()) for name, button in holder.action_buttons.items()}
    for name, button in holder.action_buttons.items():
        button.setIcon(QIcon())
        button.setText(QCoreApplication.translate("SectionPanels", name.capitalize()))
    settle(400)
    zones.refresh_banner()
    settle(300)
    waits = next((note for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")
                  if note.property("fm_note") == "pending"), None)
    check("words on its buttons, the notes go under them, what waits whole", holder.notes_below and waits is not None
          and waits.shown_text() == waits.text() and waits.width() >= waits.minimumSizeHint().width()
          and holder.notes.geometry().top() > filter_button.geometry().bottom(),
          (holder.notes_below, waits and (waits.width(), waits.shown_text()), holder.notes.geometry().getRect()))
    shot("13b_zones_900_words.png")
    for name, (icon, text) in kept.items():
        holder.action_buttons[name].setIcon(icon)
        holder.action_buttons[name].setText(text)
    holder.resize(size)
    settle(800)
    zones.refresh_banner()
    settle(300)
    check("wide again, beside them", not holder.notes_below, holder.width())
    filter_button.click()
    check("its Filter applies that panel", until(lambda: done() and bool((stored(mixed) or {}).get("applied")), 30),
          stored(mixed))
    check("and no other", {module_id: (stored(module_id) or {}).get("applied") for module_id in
                           (filters, counter, pie)} == applied, applied)
    check("the figure follows the panel applied", until(lambda: left(count(counter)) == "12", 15),
          (count(counter), layer.subsetString()))
    zones.refresh_banner()
    check("nothing waits any more", not filter_button.isEnabled(), filter_button.toolTip())
    check("the banner says the line of a panel the zones do not show", until(lambda: zones.refresh_banner() or any(
        note.property("fm_note") == "status" and note.text().startswith("Mixed: Filter applied")
        for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")), 10),
        [note.text() for note in holder.notes.findChildren(type(holder.heading))])
    undo = holder.action_buttons["undo"]
    check("Undo names the panels that can", undo.isEnabled() and "Mixed" in undo.toolTip(), undo.toolTip())
    review_checks(dict(scope, layer=layer, holder=holder, zones=zones, mixed=mixed, m_key=m_key))

    # A layout session on one of its panels: columns, then zones.
    require("a session opens on a panel of the window", editor.begin_panel(m_key))
    settle(800)
    check("the window shows columns while it is edited", not zones.active and not holder.shows_zones()
          and not zones._lent)
    check("the banner says so", "edited" in " ".join(label.text() for label in holder.notes.findChildren(
        type(holder.heading))), [label.text() for label in holder.notes.findChildren(type(holder.heading))])
    check("Done ends it, zones again", editor.finish() is not False and until(lambda: zones.active, 5))

    # A widget added, removed, moved; a split; a panel deleted.
    modules.save_widget(mixed, dict(kind="stat", layer=layer.id(), aggregate="count", title="Mixed count"))
    settle(1000)
    added = row_id(mixed, "Mixed count")
    check("a figure added is lent to the figures of its half, last", arranged(zones, "figures", m_key)[-1:] == [added]
          and added in zones._lent, zones._arranged.get(m_key))
    added_control = zones._lent[added].control
    added_control.setObjectName("bench_removed_figure")
    tab_of[m_key].widget_command.emit("remove", added)
    settle(1000)
    check("removed, it leaves the zones", added not in zones._lent and added not in arranged(zones, "figures"),
          zones._arranged.get(m_key))
    check("and its control is gone", not [widget for widget in QApplication.allWidgets()
                                          if widget.objectName() == "bench_removed_figure"])
    stars = row_id(mixed, "Stars")
    require("a session to move a widget", editor.begin_panel(m_key))
    settle(600)
    editor.move_row(stars, m_key, 0)
    settle(400)
    check("Done after a widget moved", editor.finish() is not False and until(lambda: zones.active, 5))
    tiles = arranged(zones, "tiles", m_key)
    check("moved first in its panel, it moves among the tiles",
          tiles.index(stars) < tiles.index(row_id(mixed, "Bars")), tiles)
    created = modules.split(mixed, parts=[{"title": "Stars apart", "widgets": [stars]}])
    require("a panel of the window is split", len(created) == 1, created)
    editor.finish()
    until(done, 30)
    settle(1200)
    check("what went with the split leaves the zones", stars not in zones._lent and zones.active, sorted(zones._lent))
    apart = model.section_key(created[0])
    stars = row_id(created[0], "Stars")  # a widget of the new panel now
    check("the new panel opens in the window, its tile with it", panels.to_window(apart) and until(
        lambda: stars in zones._lent, 5), sorted(zones._lent))
    zones._lent[stars].control.setObjectName("bench_deleted_stars")
    modules.delete(created[0])
    settle(1200)
    check("deleted, its panel leaves the zones, nothing of it left", apart not in panels.windowed()
          and stars not in zones._lent and not [widget for widget in QApplication.allWidgets()
                                                if not sip.isdeleted(widget)
                                                and widget.objectName() == "bench_deleted_stars"], sorted(zones._lent))

    # Columns kept with the project.
    holder.layout_buttons["columns"].click()
    require("the project is saved in columns", project.write(project_path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(project_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 4, 20)
    settle(1500)
    holder = window()
    check("its window opens in columns", holder.chosen_layout == "columns" and not holder.zones.active,
          (holder.chosen_layout, panels.windowed()))
    holder.layout_buttons["zones"].click()
    zones = holder.zones
    holder.setGeometry(QRect(0, 0, 1600, 900))
    settle(1200)
    shapes = {}
    for width in (1600, 900, 600):
        holder.resize(width, 800)
        settle(800)
        room = holder.columns_scroll.viewport().width()
        least = all(holder.block_of(name).width() >= holder.block_of(name).minimumSizeHint().width()
                    for name in holder.block_names())
        shapes[width] = ("zones" if zones.active else "columns",
                         "filled" if holder.splitter.width() == room else "across" if holder.splitter.width() > room
                         else "short", least)
    check("1600 px: zones, the blocks fill the window; 900 px: they scroll across, none cut; 600 px: columns",
          shapes[1600] == ("zones", "filled", True) and shapes[900] == ("zones", "across", True)
          and shapes[600][0] == "columns" and shapes[600][2], shapes)
    holder.resize(1280, 720)
    settle(800)
    check("wide again, zones", zones.active, holder.width())
    shot("11_zones_1280.png")

    # What the user sets over the automatic arrangement: kept with the project, through the columns and back,
    # automatic again from the banner.
    zones, holder = adjust_checks(dict(scope, project=project, holder=holder, zones=zones, mixed=mixed))
    relations_checks(dict(scope, project=project, holder=holder, zones=zones, mixed=mixed))

    # Back to the dock: every row in its place, with its margin button.
    m_tab = modules.tab(mixed)
    menu = zones.menu(m_key)
    attach = next((action for action in menu.actions() if action.objectName() == "action_section_attach"), None)
    require("the menu of its group brings it back to the dock", attach is not None,
            [action.objectName() for action in menu.actions()])
    attach.trigger()
    menu.deleteLater()
    settle(1000)
    values = m_tab._values
    holders = [values.itemAt(index).widget() for index in range(values.count()) if values.itemAt(index).widget()]
    check("back in the dock, its rows are in their order", holders == [m_tab._views[row["id"]][3]
                                                                       for row in m_tab.widgets()],
          [holder_.objectName() for holder_ in holders])
    check("each control in its row, under its name", all(
        view[3].layout().indexOf(view[1]) == 1 and view[3].layout().indexOf(view[2]) == 2
        for view in m_tab._views.values()))
    check("with its margin button", all(view[0].isHidden() == bool(view[0].property("fm_keyless"))
                                        and m_tab.keys.isAncestorOf(view[0]) for view in m_tab._views.values()), [
        (view[0].objectName(), view[0].isHidden()) for view in m_tab._views.values()])
    modules.delete(mixed)
    settle(1000)
    until(done, 30)
    modules.set_direct(True)  # the map: the panels filter at each choice again


def map_canvases():
    """The canvases of the map of the window still alive."""
    return [widget for widget in QApplication.allWidgets()
            if not sip.isdeleted(widget) and widget.objectName() == "mapCanvas_panels_window"]


def map_row(holder):
    """What the row of the blocks shows from the left: the name of each block, « map » for the map."""
    splitter = holder.splitter
    return [("map" if widget is holder.window_map else widget.name)
            for widget in map(splitter.widget, range(splitter.count())) if not widget.isHidden()]


def map_middle(holder):
    """The row with the map in the middle of the blocks (chosen by Simon on 20/12/2026): the first half at its left."""
    names = holder.block_names()
    cut = (len(names) + 1) // 2
    return names[:cut] + ["map"] + names[cut:]


def map_given(holder, wanted=None):
    """How wide the map shows when it is ``wanted`` that wide (None: half the room): never so wide that the blocks of
    both sides lack what they need, never narrower than its least (core/modules/panels_window.map_split)."""
    from filter_mate.core.modules.panels_window import MAP_LEAST, MAP_SHARE, ZONE_LEAST
    splitter = holder.splitter
    blocks = [holder._blocks[name] for name in holder.block_names()]
    frame = splitter.width() - splitter.contentsRect().width()
    room = holder.columns_scroll.viewport().width() - frame - splitter.handleWidth() * len(blocks)
    least = sum(max(block.minimumSizeHint().width(), block.minimumWidth(),
                    ZONE_LEAST if holder.zones.active else 0) for block in blocks)
    width = wanted if wanted else round(room * MAP_SHARE)
    return max(min(width, room - least), min(MAP_LEAST, room))


def map_checks(scope):
    """The map of the window: hidden until asked, in the middle of the blocks, the visible layers of the project on
    the view of QGIS, drawn filtered; a view of its own, then that of QGIS again; kept with the project; a block moved
    across it; in columns; 1280, 900, 760 and 600 px wide. Left shown, for the window closed and the plugin unloaded
    after."""
    import numpy
    names = ("project", "project_path", "panels", "window", "saved_window", "tick", "filters", "done", "shot")
    project, project_path, panels, window, saved_window, tick, filters, done, shot = (scope[name] for name in names)
    main_canvas = qgis.utils.iface.mapCanvas()
    until(done, 30)
    layer = project.mapLayersByName("places")[0]  # the one of the project opened last
    hidden = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "hidden", "memory")
    project.addMapLayer(hidden)
    project.layerTreeRoot().findLayer(hidden.id()).setItemVisibilityChecked(False)
    until(done, 30)
    holder = window()
    holder.setGeometry(QRect(0, 0, 1280, 720))
    settle(800)
    window_map, zones = holder.window_map, holder.zones
    check("the map of the window is hidden until asked, « Map » in the banner of the dashboard",
          not holder.map_shown and window_map.isHidden() and window_map.canvas is None
          and holder.map_button.isVisible() and not holder.map_button.isChecked()
          and "map" not in (saved_window() or {}), (holder.map_shown, saved_window()))
    main_canvas.setExtent(layer.extent().buffered(12))
    main_canvas.refresh()
    settle(600)

    def same(extent, of):
        """``extent`` shows the whole of ``of``, around the same centre, fitted to another size."""
        slack = max(of.width(), of.height()) * 0.02
        return (abs(extent.center().x() - of.center().x()) <= slack
                and abs(extent.center().y() - of.center().y()) <= slack
                and extent.width() >= of.width() - slack and extent.height() >= of.height() - slack
                and min(extent.width() / of.width(), extent.height() / of.height()) <= 1.05)

    def x_of(widget):
        return widget.mapTo(holder, QPoint(0, 0)).x()

    project.setDirty(False)
    QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    require("« Map » shows it, its canvas made", until(lambda: window_map.canvas is not None
                                                      and window_map.canvas.isVisible(), 10)
            and holder.map_shown and holder.map_button.isChecked())
    canvas = window_map.canvas
    refreshed = []
    canvas.mapCanvasRefreshed.connect(lambda: refreshed.append(True))

    def painted():
        """The pixels of the map of the window that are not its background, once it has drawn."""
        drawn = len(refreshed)
        canvas.refresh()
        until(lambda: len(refreshed) > drawn and not canvas.isDrawing(), 20)
        settle(200)
        image = canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        bits = image.constBits()
        bits.setsize(image.sizeInBytes())
        rows = numpy.frombuffer(bits, numpy.uint8).reshape(image.height(), image.bytesPerLine())
        pixels = rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)[:, :, :3]
        color = canvas.canvasColor()  # B, G, R in memory
        return int(numpy.count_nonzero((pixels != (color.blue(), color.green(), color.red())).any(axis=2)))

    row = map_row(holder)
    cut = row.index("map") if "map" in row else 0
    check("in zones, in the middle of the blocks, half the room unless the blocks of both sides need more",
          zones.active and window_map.parentWidget() is holder.splitter and row == map_middle(holder)
          and all(x_of(holder._blocks[name]) < x_of(window_map) for name in row[:cut])
          and all(x_of(holder._blocks[name]) > x_of(window_map) for name in row[cut + 1:])
          and abs(window_map.width() - map_given(holder)) <= 2,
          (row, window_map.width(), map_given(holder), splitter_said(holder)))
    tree = sorted(one.id() for one in project.layerTreeRoot().checkedLayers())
    check("it holds the visible layers of the project", until(
        lambda: sorted(one.id() for one in canvas.layers()) == tree, 10) and hidden.id() not in tree,
        ([one.name() for one in canvas.layers()], tree))
    check("it opens on the view of QGIS, in its CRS", until(lambda: same(canvas.extent(), main_canvas.extent()), 10)
          and canvas.mapSettings().destinationCrs() == main_canvas.mapSettings().destinationCrs(),
          (canvas.extent().toString(), main_canvas.extent().toString()))
    check("QGIS does not take it for one of its map views", canvas not in qgis.utils.iface.mapCanvases())
    check("showing it is no change of the project to save", not project.isDirty())

    tick(filters, "Types", ("cafe",), True)
    tick(filters, "Types", ("bar", "museum", "atm"), False)
    until(lambda: done() and "cafe" in layer.subsetString() and "bar" not in layer.subsetString(), 30)
    few, few_pixels = layer.featureCount(), painted()
    tick(filters, "Types", ("bar", "museum", "atm"), True)
    until(lambda: done() and layer.featureCount() > few, 30)
    many, many_pixels = layer.featureCount(), painted()
    check("a panel filters: the map of the window draws fewer features", few < many and 0 < few_pixels < many_pixels,
          (few, few_pixels, many, many_pixels, layer.subsetString()))
    shot("20_map_zones_1280.png")

    seen = main_canvas.extent()
    mine = canvas.extent()
    middle = QPointF(canvas.viewport().rect().center())
    QApplication.sendEvent(canvas.viewport(), QWheelEvent(
        middle, QPointF(canvas.viewport().mapToGlobal(middle.toPoint())), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    check("the wheel zooms it out, the map of QGIS stays",
          until(lambda: canvas.extent().width() > mine.width() * 1.2, 5) and main_canvas.extent() == seen,
          (canvas.extent().toString(), mine.toString(), main_canvas.extent().toString()))
    mine = canvas.extent()
    main_canvas.zoomByFactor(0.5)
    settle(400)
    check("the map of QGIS zoomed in, it keeps its own view", canvas.extent() == mine,
          (canvas.extent().toString(), mine.toString()))
    # Only the first layers of a project bring the view of QGIS back: not layers shown again.
    root = project.layerTreeRoot()
    node = root.findLayer(layer.id())
    views = []
    node.setItemVisibilityChecked(False)  # the only layer shown unticked: none left
    settle(400)
    none_left = not canvas.layers()
    node.setItemVisibilityChecked(True)
    settle(600)
    views.append(canvas.extent().toString(0))
    root.setItemVisibilityCheckedRecursive(False)  # the whole tree, as the group of every layer
    settle(400)
    node.setItemVisibilityCheckedParentRecursive(True)
    settle(600)
    views.append(canvas.extent().toString(0))
    node.setItemVisibilityChecked(False)  # the only layer shown, another one in its place
    other = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer", "other", "memory")
    project.addMapLayer(other)
    until(done, 30)
    settle(600)
    in_place = [one.name() for one in canvas.layers()] == ["other"]
    views.append(canvas.extent().toString(0))
    project.removeMapLayer(other.id())
    node.setItemVisibilityChecked(True)
    until(done, 30)
    settle(600)
    check("its own view stays as the layers shown go to none and come back, or another takes their place",
          none_left and in_place and canvas.extent() == mine and views == [mine.toString(0)] * 3,
          (mine.toString(0), views, none_left, in_place, main_canvas.extent().toString(0)))
    QTest.mouseClick(window_map.same_view_button, Qt.MouseButton.LeftButton)
    check("« Same view as QGIS » takes that view again", until(lambda: same(canvas.extent(), main_canvas.extent()), 5),
          (canvas.extent().toString(), main_canvas.extent().toString()))

    def turned(of):
        """What ``of`` shows in its own turned frame: its centre, its width and height in map units, its rotation."""
        settings = of.mapSettings()
        step, size = settings.mapUnitsPerPixel(), settings.outputSize()
        return settings.visibleExtent().center(), size.width() * step, size.height() * step, of.rotation()

    def whole():
        """It shows the whole of what the map of QGIS shows, as turned, around the same centre, no larger."""
        (centre, wide, high, angle), (its_centre, its_wide, its_high, its_angle) = turned(canvas), turned(main_canvas)
        slack = max(its_wide, its_high) * 0.01
        return (abs(angle - its_angle) < 1e-6 and centre.distance(its_centre) <= slack and wide >= its_wide - slack
                and high >= its_high - slack and min(wide / its_wide, high / its_high) <= 1.01)

    upright = canvas.scale() / main_canvas.scale()
    main_canvas.setRotation(30)
    main_canvas.refresh()
    settle(400)
    QTest.mouseClick(window_map.same_view_button, Qt.MouseButton.LeftButton)
    shown = until(whole, 5)
    ratio = canvas.scale() / main_canvas.scale()
    check("the map of QGIS turned, « Same view as QGIS » shows what it shows, turned too, at the same scale as upright",
          shown and abs(ratio / upright - 1) < 0.01,
          (round(upright, 4), round(ratio, 4), [(round(one[1]), round(one[2]), one[3]) for one in
                                                (turned(canvas), turned(main_canvas))]))
    shot("20b_map_turned.png")
    main_canvas.setRotation(0)
    main_canvas.refresh()
    settle(400)
    QTest.mouseClick(window_map.same_view_button, Qt.MouseButton.LeftButton)
    until(lambda: canvas.rotation() == 0 and same(canvas.extent(), main_canvas.extent()), 5)
    holder.show_tab("relations")
    settle(300)
    check("over the map of the relations, « Map » is not in the banner and the map draws nothing",
          holder.map_button.isHidden() and canvas.isFrozen())
    holder.show_tab("dashboard")
    settle(300)
    check("back on the dashboard, both again", holder.map_button.isVisible() and not canvas.isFrozen())
    project.removeMapLayer(hidden.id())
    settle(400)
    check("a layer removed from the project, it draws on", window_map.canvas is canvas
          and sorted(one.id() for one in canvas.layers()) == tree)

    # The time the map of QGIS shows (its temporal controller), and its heights (its elevation range).
    dated = QgsVectorLayer("Point?crs=EPSG:2154&field=day:datetime", "dated", "memory")
    first = QDateTime(QDate(2024, 1, 1), QTime(12, 0))
    features = []
    for number in range(12):
        feature = QgsFeature(dated.fields())
        feature.setAttributes([first.addDays(number)])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650012 + 2 * number, 6860003)))
        features.append(feature)
    dated.dataProvider().addFeatures(features)
    timed = dated.temporalProperties()
    timed.setMode(Qgis.VectorTemporalMode.FeatureDateTimeInstantFromField)
    timed.setStartField("day")
    timed.setIsActive(True)
    project.addMapLayer(dated)
    until(done, 30)
    settle(600)
    always = painted()
    all_time = main_canvas.temporalRange()
    main_canvas.setTemporalRange(QgsDateTimeRange(first.addDays(-1), first.addDays(2)))  # 3 days of the 12
    followed = until(lambda: canvas.temporalRange() == main_canvas.temporalRange(), 5)
    few_days = painted()
    shot("20c_map_three_days.png")
    check("it shows the time the map of QGIS shows: fewer dated features drawn", followed
          and canvas.mapSettings().isTemporal() and few_days < always,
          (followed, canvas.temporalRange().begin().toString(Qt.DateFormat.ISODate), always, few_days))
    main_canvas.setTemporalRange(all_time)
    check("all the time again: all drawn again", until(lambda: not canvas.mapSettings().isTemporal(), 5)
          and abs(painted() - always) <= always * 0.01)
    if hasattr(main_canvas, "setZRange"):
        from qgis.core import QgsDoubleRange
        all_heights = main_canvas.zRange()
        main_canvas.setZRange(QgsDoubleRange(0, 10))
        heights = until(lambda: canvas.zRange() == main_canvas.zRange(), 5)
        main_canvas.setZRange(all_heights)
        check("it shows the heights the map of QGIS shows", heights
              and until(lambda: canvas.zRange() == main_canvas.zRange() == all_heights, 5))
    else:
        check("no elevation range on the map of QGIS: none to follow", not hasattr(canvas, "zRange"))
    project.removeMapLayer(dated.id())
    until(done, 30)
    settle(600)

    # Its width from its handle, kept with the project: not a step of the layout.
    until(done, 30)
    settle(1000)  # what the plugin writes of the layer removed, before the project is said saved
    # In zones a block keeps a tile whole, the splitter lets it go narrower (review of 20/12/2026: 709 px kept for a
    # map shown 438 px wide): what is kept is what shows
    splitter = holder.splitter
    splitter.moveSplitter(0, splitter.indexOf(window_map))  # as far as the blocks at its left would be nothing
    settle(600)
    beside = holder._blocks[map_row(holder)[map_row(holder).index("map") - 1]]
    check("in zones, its handle dragged as far as it goes: the width kept is the one shown, the block beside it too",
          zones.active and holder.map_width == window_map.width()
          and holder.adjustments.get("widths", {}).get(beside.name) == beside.width(),
          (holder.map_width, window_map.width(), holder.adjustments, beside.width(), splitter_said(holder)))
    shot("20e_map_zones_widest.png")
    holder.zones.reset_layout()
    settle(600)
    project.setDirty(False)
    from filter_mate.core.modules.panels_window import MAP_LEAST
    splitter = holder.splitter
    target = window_map.width() - 40 if window_map.width() >= MAP_LEAST + 40 else window_map.width() + 40
    splitter.moveSplitter(window_map.x() + window_map.width() - target - splitter.handleWidth(),
                          splitter.indexOf(window_map))  # the handle at its left
    settle(600)
    width = window_map.width()
    check("its handle sets its width, kept with the window", holder.map_state() == {"shown": True, "width": width}
          and abs(width - target) <= 2, (holder.map_state(), width, target, splitter.sizes()))
    check("a width set is no change of the project to save", not project.isDirty())
    require("the project is saved with the map shown", project.write(project_path))
    with zipfile.ZipFile(project_path) as archive:
        inner = next(name for name in archive.namelist() if name.endswith(".qgs"))
        canvases = [node.get("name") for node in ElementTree.fromstring(archive.read(inner)).iter("mapcanvas")]
    check("the project file holds the view of the map of QGIS, none of the map of the window",
          canvases == ["theMapCanvas"], canvases)
    written = QgsProject()
    written.read(project_path)
    in_file = json.loads(written.readEntry("FilterMate", "ui_layout")[0] or "{}").get("window", {})
    check("the file says the map shown, its width", in_file.get("map") == {"shown": True, "width": width}, in_file)
    project.clear()
    settle(1500)
    check("another project: the window closes, the canvas of its map let go", window_map.canvas is None
          and not map_canvases(), map_canvases())
    require("the project opens again", project.read(project_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 3, 20)
    settle(1500)
    holder = window()
    holder.setGeometry(QRect(0, 0, 1280, 720))
    settle(1000)
    window_map, zones = holder.window_map, holder.zones
    canvas = window_map.canvas
    check("read again: the map shown, as wide, on the view of QGIS", holder.map_shown and canvas is not None
          and canvas.isVisible() and window_map.width() == width
          and until(lambda: same(canvas.extent(), main_canvas.extent()), 10),
          (holder.map_state(), window_map.width(), canvas and canvas.extent().toString()))
    shot("20d_map_zones_1280_read_again.png")

    # A block moved beside it crosses it, and stays on that side: kept with the window.
    names = holder.block_names()
    last = holder._blocks[names[-1]]
    holder.move_block(last, -1)
    settle(800)
    crossed = names + ["map"]
    check("a block moved beside the map crosses it, kept with the window", map_row(holder) == crossed
          and (panels._window_memory.get("zones") or {}).get("blocks") == crossed
          and x_of(last) < x_of(window_map), (map_row(holder), panels._window_memory.get("zones")))
    shot("26_map_crossed_1280.png")
    holder.move_block(last, 1)
    settle(800)
    check("moved back across it: the middle again", map_row(holder) == map_middle(holder), map_row(holder))

    # Columns, then narrower and narrower.
    holder.layout_buttons["columns"].click()
    settle(800)
    check("in columns, in the middle of the blocks, the columns as many, as wide",
          window_map.parentWidget() is holder.splitter and window_map.isVisible()
          and map_row(holder) == map_middle(holder) and len(holder.sizes()) == 3
          and window_map.width() == map_given(holder, width), (map_row(holder), holder.sizes(), window_map.width()))
    shot("21_map_columns.png")
    splitter = holder.splitter
    splitter.moveSplitter(0, splitter.indexOf(window_map))  # as far as the blocks at its left would be nothing
    settle(400)
    blocks = [holder._blocks[name] for name in holder.block_names()]
    check("in columns, its handle leaves the blocks what they need, and the width kept is the one shown",
          holder.map_width == window_map.width()
          and all(block.width() >= block.minimumSizeHint().width() - 1 for block in blocks)
          and splitter.width() <= holder.columns_scroll.viewport().width(),
          (window_map.width(), holder.map_width, [block.width() for block in blocks], splitter_said(holder)))
    set_before = dict(holder.adjustments.get("widths", {}))
    handle = splitter.handle(splitter.indexOf(window_map))
    QTest.mouseDClick(handle, Qt.MouseButton.LeftButton)
    settle(400)
    check("a double click on its handle gives it, and the block beside it, their automatic widths again",
          holder.map_width is None and bool(set_before) and not holder.adjustments.get("widths")
          and abs(window_map.width() - map_given(holder)) <= 2,
          (holder.map_width, set_before, holder.adjustments, window_map.width(), map_given(holder)))
    holder.set_map_width(width, by_user=True)
    settle(400)
    holder.layout_buttons["zones"].click()
    settle(800)
    shapes = {}
    for wide in (900, 760, 600):
        holder.resize(wide, 720)
        settle(800)
        zones.refresh_banner()
        settle(200)
        notes = [note.text() for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")]
        shapes[wide] = ("zones" if zones.active else "columns", window_map.isVisible(),
                        QCoreApplication.translate("SectionPanels", "Map hidden: the window is too narrow") in notes)
        shot(f"2{2 + (900, 760, 600).index(wide)}_map_{wide}.png")
    check("900 and 760 px: zones, the map in the middle of the blocks; 600 px: columns, the map hidden and the banner "
          "says why",
          shapes == {900: ("zones", True, False), 760: ("zones", True, False), 600: ("columns", False, True)}, shapes)
    holder.resize(1280, 720)
    settle(800)
    check("wide again, in the middle of the blocks", zones.active and window_map.isVisible()
          and map_row(holder) == map_middle(holder), map_row(holder))
    full = (window_map.width(), sum(holder.sizes()))
    holder.resize(1500, 720)  # no window manager here: full screen keeps its size, a wider window does not
    settle(800)
    check("wider: the map keeps the width its handle gave it (what the blocks leave it), the blocks take the rest",
          window_map.width() == map_given(holder, holder.map_width) and sum(holder.sizes()) >= full[1],
          (window_map.width(), map_given(holder, holder.map_width), holder.sizes(), full))
    holder.more_button.click()
    menu = holder.more_button.findChild(QMenu, "menu_panels_window_more")
    reset = next((action for action in (menu.actions() if menu else []) if action.objectName()
                  == "action_panels_window_reset_layout"), None)
    require("the banner offers to reset its width", reset is not None and reset.isEnabled())
    reset.trigger()
    menu.close()
    settle(600)
    check("reset: the map in the middle, half the room again (what the blocks leave it)", holder.map_width is None
          and map_row(holder) == map_middle(holder) and abs(window_map.width() - map_given(holder)) <= 2,
          (holder.map_state(), map_row(holder), window_map.width(), map_given(holder)))
    shot("25_map_1500_reset.png")
    holder.full_button.click()
    entered = until(lambda: holder.isFullScreen(), 5) and window_map.isVisible() and not window_map.canvas.isFrozen()
    holder.full_button.click()
    back = until(lambda: not holder.isFullScreen(), 5)
    check("full screen and back, the map stays shown and drawn", entered and back and window_map.isVisible()
          and not window_map.canvas.isFrozen())
    # The focus in the map, whose canvas takes every key: Escape and F11 are the window's all the same.
    canvas = window_map.canvas
    holder.full_button.click()
    entered = until(lambda: holder.isFullScreen(), 5)
    holder.activateWindow()
    canvas.setFocus()
    settle(300)
    focus = QApplication.focusWidget()
    said = holder.full_button.toolTip() == QCoreApplication.translate("SectionPanels", "Leave full screen (Esc)")
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    check("Escape with the focus in the map leaves full screen, as its button says", entered and said
          and until(lambda: not holder.isFullScreen(), 5), (entered, said, focus and focus.objectName()))
    QTest.keyClick(canvas, Qt.Key.Key_F11)
    full = until(lambda: holder.isFullScreen(), 5)
    QTest.keyClick(canvas, Qt.Key.Key_F11)
    check("F11 with the focus in the map puts it full screen and back", full
          and until(lambda: not holder.isFullScreen(), 5), full)
    holder.resize(1280, 720)
    settle(600)


def blocks_checks(scope):
    """Three duos in the window, alone in it: each one block under one title, the panel above, its band, the panel
    below; as wide as their widgets ask (charts wider than lists that choose), the tile of a duo with nothing to show
    folded to one line; wide, narrow, beside the map; moved and sized from the menu, the keys and the title of a
    block, reset; one column of buttons at most per block; the band grey at rest, the colour of the selection while
    a choice waits for Filter, blue once filtered, the same in the dock. The three panels of before come back after."""
    from filter_mate.core.modules import band_words
    from filter_mate.core.modules.panels_window import ZONE_LEAST
    names = ("project", "modules", "panels", "sections", "editor", "window", "keys", "model", "done", "tick", "shot",
             "row_id")
    (project, modules, panels, sections, editor, window, keys, model, done, tick, shot, row_id) = (
        scope[name] for name in names)

    def said(text):
        return QCoreApplication.translate("SectionPanels", text)

    def send(widget, kind, place, button, buttons):
        QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(place), QPointF(widget.mapToGlobal(place)), button,
                                                   buttons, Qt.KeyboardModifier.NoModifier))

    until(done, 30)
    sites, nothing = places("sites"), places("nothing", empty=True)
    project.addMapLayers([sites, nothing])
    settle(600)

    def given_way():
        """Short of room, the blocks fill it, each down to what it needs (``block_widths``); narrower still, each
        there, they scroll across. Never narrower than what they show."""
        floors = [max(block.minimumSizeHint().width(), ZONE_LEAST) for block in blocks]
        return all(block.width() >= block.minimumSizeHint().width() for block in blocks) and (
            holder.splitter.width() <= holder.columns_scroll.viewport().width()
            or all(block.width() <= floor + 2 for block, floor in zip(blocks, floors)))

    def cut():
        """The widgets lent to the zones that do not show whole in their half (none: the blocks scroll across)."""
        out = []
        for lent in zones._lent.values():
            column = holder.column(lent.member)
            if column is None or not lent.control.isVisible():
                continue
            viewport = column.zone_area.viewport()
            edge = lent.control.mapTo(viewport, QPoint(lent.control.width(), 0)).x()
            if edge > viewport.width() + 1 or lent.control.width() < lent.control.minimumSizeHint().width():
                out.append((lent.row_id, lent.control.width(), lent.control.minimumSizeHint().width(), edge,
                            viewport.width()))
        return out

    def duo(title, above, below):
        lower = modules.create(title + " below", widget=below[0])
        for widget in below[1:]:
            modules.save_widget(lower, widget)
        upper = modules.create(title, place="top", mate=lower, widget=above)
        settle(800)
        if editor.editing:  # a panel made with its widgets may open its session: done
            editor.finish()
            settle(400)
        return upper, lower

    lively = duo("Sites", dict(kind="values", layer=sites.id(), field="type", title="Kinds"), [
        dict(kind="chart", layer=sites.id(), field="type", shape="bars", title="Spread"),
        dict(kind="summary", layer=sites.id(), field="stars", title="Stars")])
    lists = duo("Ratings", dict(kind="range", layer=sites.id(), field="stars", title="Stars range"), [
        dict(kind="values", layer=sites.id(), field="old", title="Old")])
    # A list to choose in needs values: on a layer with no feature, a count above (0) and a list of results below
    empty = duo("Nothing", dict(kind="stat", layer=nothing.id(), aggregate="count", title="Count left"), [
        dict(kind="results", layer=nothing.id(), field="type", fields=["stars"], title="List")])
    duos = (lively, lists, empty)
    direct = modules.direct()
    # « Filter directly » of the dock unticked: a choice waits for Filter, the band in the colour of the selection
    modules.set_direct(False)
    settle(600)
    pairs = [tuple(model.section_key(module_id) for module_id in pair) for pair in duos]
    moved = [panels.to_window(key) for pair in pairs for key in pair]
    holder = window()
    for key in keys:  # the three panels of before back in the dock: the duos alone in the window
        holder.block_of(key).back.click()
        settle(400)
    require("three duos in the window, alone", all(moved) and sorted(panels.windowed()) == sorted(
        key for pair in pairs for key in pair), (moved, panels.windowed()))
    if holder.map_shown:
        QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    holder.layout_buttons["zones"].click()
    holder.setGeometry(QRect(0, 0, 1600, 900))
    settle(1500)
    zones = holder.zones
    blocks = [holder.block_of(upper) for upper, _lower in pairs]
    check("each duo is one block: its panel above, its band, its panel below", zones.active and all(
        block is not None and block is holder.block_of(lower) and block.keys() == [upper, lower]
        and block.halves.indexOf(holder.column(upper)) < block.halves.indexOf(block.band_slot)
        < block.halves.indexOf(holder.column(lower)) for block, (upper, lower) in zip(blocks, pairs)),
        [block and block.keys() for block in blocks])
    names = holder.block_names()
    check("the blocks in the order of the tabs of the dock", len(names) == 3
          and [names.index(block.name) for block in blocks] == [0, 1, 2], names)
    upper, lower = (holder.column(key) for key in pairs[0])
    check("its name once, each half said by a line", blocks[0].title.full() == "Sites"
          and upper.title.full() == said("Top · what you choose")
          and lower.title.full() == said("Bottom · what filters · {}").format("Sites below")
          and upper.header.isVisible() and lower.header.isVisible(),
          (blocks[0].title.full(), upper.title.full(), lower.title.full()))
    room = holder.columns_scroll.viewport().width()
    widths = [block.width() for block in blocks]
    check("as wide as they ask: a chart and statistics wider than lists that choose, the window filled",
          widths[0] > widths[1] and holder.splitter.width() == room, (widths, holder.splitter.width(), room))
    folded = zones._lent.get(row_id(empty[1], "List"))
    check("a tile with nothing to show is one line that says why", folded is not None and until(
        lambda: folded.folded, 10) and folded.control.isHidden() and folded.frame.fold_button.isVisible()
        and folded.frame.title.text() == "List · " + folded.control.note.text(),
        folded and (folded.folded, folded.frame.title.text(), folded.frame.height()))
    margins = {block.name: [modules.tab(key[len("module_"):]).actions.isVisible() for key in block.keys()]
               for block in blocks}
    check("in zones, no column of buttons in a block", not any(any(shown) for shown in margins.values()), margins)
    check("its band between the halves, grey at rest", all(
        block.band.isVisible() and block.band.state == band_words.REST for block in blocks),
        [block.band.state for block in blocks])
    tops = [block.upper for block in blocks]
    check("the half above of each duo shows what chooses whole, nothing under its edge", all(
        top.zone_area.verticalScrollBar().maximum() == 0 and top.height() >= top.need() for top in tops),
        [(top.height(), top.need(), top.zone_area.verticalScrollBar().maximum()) for top in tops])
    shot("30_blocks_1600.png")
    holder.resize(900, 800)
    settle(1000)
    room = holder.columns_scroll.viewport().width()
    check("900 px: zones still, the blocks give way to fit or scroll across, none narrower than what it shows",
          zones.active and given_way(), ([block.width() for block in blocks], holder.splitter.width(), room))
    shot("31_blocks_900.png")
    # Four blocks in 1000 px (review of 19/12/2026): the lists and the ranges lent to the zones were cut under the
    # edge of a block narrower than they need
    panels.to_window(keys[0])
    holder.resize(1000, 800)
    settle(1500)
    check("four blocks in 1000 px: each widget of the zones whole, the blocks scroll across rather than cut one",
          zones.active and len(holder.block_names()) == 4 and not cut(),
          (holder.block_names(), cut(), [block.width() for block in blocks], holder.splitter.width()))
    shot("31b_four_blocks_1000.png")
    holder.block_of(keys[0]).back.click()
    settle(600)
    holder.resize(1600, 900)
    settle(800)
    QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    settle(1200)
    window_map = holder.window_map
    check("the map in the middle of the blocks: half the room, unless the blocks of both sides need more",
          window_map.isVisible() and map_row(holder) == map_middle(holder)
          and abs(window_map.width() - map_given(holder)) <= 2 and given_way(),
          (map_row(holder), window_map.width(), map_given(holder), [block.width() for block in blocks],
           splitter_said(holder)))
    shot("32_blocks_map.png")
    QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    settle(800)

    # Moved and sized: its menu, its keys, its title dragged; kept with the window, reset from its menu.
    menu = holder.menu_of(blocks[0])
    actions = {action.objectName(): action for action in menu.actions()}
    check("its menu moves it, widens it, brings it back, resets the window",
          {"action_panels_window_move_left", "action_panels_window_move_right", "action_panels_window_wider",
           "action_panels_window_narrower", "action_panels_window_automatic_width", "action_panels_window_back",
           "action_panels_window_reset_layout"} <= set(actions)
          and actions["action_panels_window_move_right"].text() == said("Move right"), sorted(actions))
    actions["action_panels_window_move_right"].trigger()
    menu.deleteLater()
    settle(400)
    check("« Move right »: after the next one, kept with the window",
          holder.block_names() == [blocks[1].name, blocks[0].name, blocks[2].name]
          and (panels._window_memory.get("zones") or {}).get("blocks") == holder.block_names(), holder.block_names())
    QTest.keyClick(blocks[0].header, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    settle(400)
    check("Alt+Left on its title: back in front", holder.block_names()[0] == blocks[0].name, holder.block_names())
    narrow = blocks[1].width()
    for _step in range(2):
        menu = holder.menu_of(blocks[1])
        next(action for action in menu.actions() if action.objectName() == "action_panels_window_wider").trigger()
        menu.deleteLater()
        settle(300)
    check("« Wider » twice: 80 px wider, kept", abs(blocks[1].width() - (narrow + 80)) <= 2
          and (panels._window_memory.get("zones") or {}).get("widths", {}).get(blocks[1].name) == narrow + 80,
          (narrow, blocks[1].width(), holder.adjustments, splitter_said(holder)))
    head = blocks[2].header
    start = QPoint(20, head.height() // 2)
    target = head.mapFrom(holder.splitter, QPoint(blocks[0].geometry().left() + 10, 5))
    send(head, QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send(head, QEvent.Type.MouseMove, start + QPoint(30, 0), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    send(head, QEvent.Type.MouseMove, target, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    line = holder._drop_line
    dragged = holder.moving is blocks[2] and line is not None and line.isVisible()
    shot("33_block_dragged.png")
    send(head, QEvent.Type.MouseButtonRelease, target, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    settle(400)
    check("its title dragged: a line shows where it lands, it lands there", dragged
          and holder.block_names()[0] == blocks[2].name and holder.moving is None, holder.block_names())
    shot("34_blocks_moved.png")
    menu = holder.menu_of(blocks[0])
    next(action for action in menu.actions() if action.objectName() == "action_panels_window_reset_layout").trigger()
    menu.deleteLater()
    settle(600)
    check("« Reset the layout of the window »: the order of the tabs, their widths again", holder.adjustments == {}
          and holder.block_names() == [block.name for block in blocks] and abs(blocks[1].width() - narrow) <= 2,
          (holder.block_names(), blocks[1].width(), narrow))

    # Columns: one column of buttons at most per block, that of the panel above.
    holder.layout_buttons["columns"].click()
    settle(1000)
    margins = {block.name: [modules.tab(key[len("module_"):]).actions.isVisible() for key in block.keys()]
               for block in blocks}
    check("in columns, one column of buttons at most per block, never in the panel below", not zones.active
          and all(not shown[1] for shown in margins.values()), margins)
    shot("35_blocks_columns.png")
    holder.layout_buttons["zones"].click()
    settle(1000)

    # The band of the duo: grey, the colour of the selection, blue; the same in the dock.
    band = blocks[0].band
    tick(lively[0], "Kinds", ("cafe",), True)
    tick(lively[0], "Kinds", ("bar", "museum", "atm"), False)
    check("a choice waits for Filter: the band in the colour of the selection, with its sign",
          until(lambda: band.state == band_words.CHOSEN, 10) and band.sign.isVisible() and bool(band.criteria()),
          (band.state, band.criteria(), band.figures.text()))
    # The band of a block says its own panels (review of 19/12/2026): « Nothing », on a layer of its own, is not told
    # what waits or what is kept in « Sites », and its « Clear » takes back none of the choices there.
    other = blocks[2].band
    settle(600)
    check("another block, on its own layer, stays grey while a choice waits in the first", until(
        lambda: other.state == band_words.REST, 5) and not other.criteria(), (other.state, other.criteria()))
    shot("36_band_chosen.png")
    other._clear.click()
    settle(800)
    check("its « Clear » leaves the choice of the first block waiting", band.state == band_words.CHOSEN
          and bool(band.criteria()), (band.state, band.criteria()))
    zones.refresh_banner()
    settle(600)
    holder.action_buttons["filter"].click()
    check("Filter: the band blue, its link removes the filter", until(
        lambda: done() and "cafe" in sites.subsetString() and band.state == band_words.KEPT, 30)
        and band.filtered and band._clear.text() == QCoreApplication.translate("DockChrome", "Unfilter"),
        (band.state, sites.subsetString(), band._clear.text()))
    settle(600)
    check("two blocks, one filtered: the other stays grey, its link « Clear », not « Unfilter »",
          other.state == band_words.REST and not other.filtered
          and other._clear.text() == QCoreApplication.translate("DockChrome", "Clear"),
          (other.state, other.filtered, other._clear.text(), other.figures.text()))
    shot("37_band_kept.png")
    told = band.criteria()
    blocks[0].back.click()  # the duo back in the dock, open there: its band says the same
    settle(800)
    sections.open_section(pairs[0][0])
    dock_band = sections.view.band
    check("back in the dock, its band says the same", until(
        lambda: dock_band.isVisible() and dock_band.state == band_words.KEPT, 10) and dock_band.criteria() == told,
        (dock_band.state, dock_band.criteria(), told))
    scope["dock"].grab().save(str(SHOTS / "38_band_kept_dock.png"))
    for key in pairs[0]:
        panels.to_window(key)
    settle(800)
    band = holder.block_of(pairs[0][0]).band
    check("in the window again, the same", until(lambda: band.state == band_words.KEPT, 10)
          and band.criteria() == told, (band.state, band.criteria()))
    band._clear.click()
    check("its link « Unfilter »: the layer whole again, the choice still waits", until(
        lambda: done() and not sites.subsetString() and band.state == band_words.CHOSEN, 30),
        (band.state, sites.subsetString()))
    band._clear.click()
    check("« Clear »: nothing chosen, grey again", until(
        lambda: band.state == band_words.REST and not band.criteria(), 10), (band.state, band.criteria()))
    shot("39_band_rest.png")

    # A layer filtered by two blocks (decided on 20/12/2026): « Ratings » chooses on « sites » too. Once « Sites »
    # filtered it, the band of « Ratings » names « Sites », in grey; its « Unfilter » asks first.
    ratings, sites_band = holder.block_of(pairs[1][0]).band, band
    cancel, asked, clicks = QMessageBox.StandardButton.Cancel, [], [0]

    def answer(text, click, attempts=50):
        """The question of « Unfilter » of a block, answered by its button ``text`` (None: Cancel) once it shows; not
        once another « Unfilter » is clicked (``click``): one that asked nothing would answer the next question."""
        if click != clicks[0]:
            return
        box = next((widget for widget in QApplication.topLevelWidgets() if isinstance(widget, QMessageBox)
                    and widget.objectName() == "messageBox_panels_window_unfilter" and widget.isVisible()), None)
        if box is None:
            if attempts:
                QTimer.singleShot(100, lambda: answer(text, click, attempts - 1))
            return
        asked.append((box.parent() is holder, box.text(), box.informativeText(),
                      sorted(button.text() for button in box.buttons() if button is not box.button(cancel)),
                      box.defaultButton().text()))
        box.grab().save(str(SHOTS / "37c_unfilter_asked_{}.png".format(len(asked))))
        next((button for button in box.buttons() if button.text() == text), box.button(cancel)).click()

    def unfilter(text, band=None):
        """« Unfilter » of the band of « Ratings » (or ``band``), its question answered by ``text``."""
        clicks[0] += 1
        QTimer.singleShot(200, lambda click=clicks[0]: answer(text, click))
        (band or ratings)._clear.click()
        settle(800)
        until(done, 30)
        settle(600)

    tick(lively[0], "Kinds", ("cafe",), True)
    tick(lively[0], "Kinds", ("bar", "museum", "atm"), False)
    settle(600)
    zones.refresh_banner()  # Filter is on once something waits for it
    settle(600)
    holder.action_buttons["filter"].click()
    require("« Sites » filters « sites » again", until(lambda: done() and "cafe" in sites.subsetString(), 30),
            sites.subsetString())
    check("a block on a layer another block filtered: grey, its words name that block, its link « Unfilter »",
          until(lambda: ratings.state == band_words.REST and ratings.filtered, 10)
          and "« Sites »" in ratings.figures.toolTip()
          and ratings._clear.text() == QCoreApplication.translate("DockChrome", "Unfilter"),
          (ratings.state, ratings.filtered, ratings.figures.toolTip(), ratings._clear.text()))
    shot("37b_band_named.png")
    keep = said("Keep the filter of “{other}”").format(other="Sites")
    remove = said("Remove the filter of “{other}”").format(other="Sites")
    unfilter(None)
    check("its « Unfilter » asks once, in the window: it filtered nothing itself, remove the filter of « Sites » (the "
          "default)?", asked == [(True, said("“{other}” filters {layers}.").format(other="Sites", layers="sites"),
                                  said("Remove its filter?"), [remove], remove)], asked)
    check("cancelled: the filter of « Sites » stays", "cafe" in sites.subsetString()
          and sites_band.state == band_words.KEPT, (sites.subsetString(), sites_band.state))
    tick(lists[1], "Old", (1, "1"), False)  # « Ratings » keeps the places of before only
    settle(600)
    zones.refresh_banner()
    settle(600)
    holder.action_buttons["filter"].click()
    check("both blocks filter it: the band of each names the other, « also », in blue", until(
        lambda: done() and "old" in sites.subsetString() and ratings.state == sites_band.state == band_words.KEPT,
        30) and "cafe" in sites.subsetString() and "« Sites »" in ratings.figures.toolTip()
        and "« Ratings »" in sites_band.figures.toolTip(),
        (sites.subsetString(), ratings.state, ratings.figures.toolTip(), sites_band.figures.toolTip()))
    shot("37d_band_also.png")
    unfilter(keep)
    check("« Keep »: what « Ratings » filtered is taken back, the filter of « Sites » stays", len(asked) == 2
          and "cafe" in sites.subsetString() and "old" not in sites.subsetString()
          and sites_band.state == band_words.KEPT, (asked[1:], sites.subsetString(), sites_band.state))
    modules.act(lists[0], "undo")
    check("one step of Undo puts the filter of « Ratings » back", until(
        lambda: done() and "old" in sites.subsetString() and "cafe" in sites.subsetString(), 30),
        sites.subsetString())
    settle(600)
    unfilter(None)
    check("cancelled: nothing removed", len(asked) == 3 and "old" in sites.subsetString()
          and "cafe" in sites.subsetString(), (len(asked), sites.subsetString()))
    unfilter(said("Remove it too"))
    check("« Remove it too »: the layer whole again", len(asked) == 4 and until(
        lambda: done() and not sites.subsetString(), 30), (len(asked), sites.subsetString()))

    # A spatial filter (review of 20/12/2026): « Areas », a block alone, keeps the sites within 5 m of the west
    # district, as the panel below a duo does (intersection and a distance); « Ratings » adds its own on them since.
    # The filter of « Areas » counts as long as what it left is there: each block names the other « also », and
    # « Keep » of either takes back its own filter alone.
    def shown():
        return sum(1 for _feature in sites.getFeatures())

    districts = zones_of("districts", {"west": (650000.5, 650010.5), "east": (650030.5, 650048.5)})
    project.addMapLayer(districts)
    settle(600)
    from filter_mate.adapters.modules import rows as row_kinds
    made = model.make_module(modules.modules(), "Areas")
    listed = model.with_module(modules.modules(), made)
    row = row_kinds.create_row(listed, made["id"], "spatial", layer=districts.id(), mode="multiple_selection",
                               expression='"name"', targets=[sites.id()], filter_source=False,
                               settings=dict(geometric_predicates=["Intersect"], buffer_value=5.0))
    west = next(districts.getFeatures("\"name\" = 'west'"))[row["key"]]
    modules.save(model.with_row(listed, made["id"], dict(row, chosen=[west])))
    areas = made["id"]
    sections.open_section(model.section_key(areas))
    settle(800)
    panels.to_window(model.section_key(areas))
    settle(1000)
    areas_band = holder.block_of(model.section_key(areas)).band
    modules.act(areas, "filter")
    require("« Areas » filters « sites » within 5 m of the west district", until(
        lambda: done() and 0 < shown() < 48, 30) and "old" not in sites.subsetString(),
        (shown(), sites.subsetString()[:300]))
    around = shown()
    tick(lists[1], "Old", (1, "1"), False)  # its choice of before: the places of before only
    settle(600)
    modules.act(lists[0], "filter")
    applied = QCoreApplication.translate("Modules", "Filter applied · {count} layer(s)").format(count=1)
    check("« Ratings » filters them too: each block names the other « also », in blue, the spatial one too; the line "
          "of « Areas » says its filter applied, as its band", until(
              lambda: done() and "old" in sites.subsetString() and areas_band.state == ratings.state == band_words.KEPT
              and modules.tab(areas)._status.text().startswith(applied), 30)
          and 0 < shown() < around and "« Areas »" in ratings.figures.toolTip()
          and "« Ratings »" in areas_band.figures.toolTip(),
          (shown(), around, areas_band.state, ratings.state, areas_band.figures.toolTip(), ratings.figures.toolTip(),
           modules.tab(areas)._status.text()))
    shot("37e_spatial_also.png")
    unfilter(keep.replace("Sites", "Areas"))
    check("« Unfilter » of « Ratings » asks about « Areas »; « Keep »: the spatial filter stays, its own goes",
          len(asked) == 5 and asked[-1][1] == said("“{other}” filters {layers} too.").format(other="Areas",
                                                                                            layers="sites")
          and until(lambda: shown() == around, 10) and "old" not in sites.subsetString(),
          (asked[4:], shown(), around, sites.subsetString()[:300]))
    modules.act(lists[0], "undo")
    require("one step of Undo puts the filter of « Ratings » back on the spatial one", until(
        lambda: done() and "old" in sites.subsetString() and shown() < around, 30), sites.subsetString()[:300])
    settle(600)
    unfilter(keep.replace("Sites", "Ratings"), areas_band)
    check("« Unfilter » of « Areas » asks about « Ratings »; « Keep »: what its spatial filter left is taken out, the "
          "filter of « Ratings » stays", len(asked) == 6 and asked[-1][1] == said(
              "“{other}” filters {layers} too.").format(other="Ratings", layers="sites")
          and until(lambda: shown() == 24, 10) and "old" in sites.subsetString(),
          (asked[5:], shown(), sites.subsetString()[:300]))
    shot("37f_spatial_taken_back.png")
    unfilter(None)  # nothing shared any more: no question, the layer whole
    check("« Areas » holds nothing there any more: « Unfilter » of « Ratings » asks nothing", len(asked) == 6
          and until(lambda: done() and not sites.subsetString(), 30), (asked[6:], sites.subsetString()))

    # What « Areas » replaced, no one's any more (review of 20/12/2026): « Ratings » keeps the places of before, the
    # « — » of « Areas » replaces that by its zone, « Ratings » keeps the new places on it since. « Keep » of « Areas »
    # put the places of before back with the new ones: an empty layer. Now the layer is left as it is.
    modules.act(lists[0], "filter")
    require("« Ratings » keeps the places of before", until(
        lambda: done() and "old" in sites.subsetString() and shown() == 24, 30), (shown(), sites.subsetString()))
    modules.act(areas, "filter")
    require("« Areas » replaces that by the sites of its zone", until(
        lambda: done() and "old" not in sites.subsetString() and shown() == around, 30), (shown(), sites.subsetString()))
    tick(lists[1], "Old", (0, "0"), False)  # the new places
    settle(600)
    modules.act(lists[0], "filter")
    require("« Ratings » keeps the new places on the zone", until(
        lambda: done() and "old" in sites.subsetString() and 0 < shown() < around, 30), (shown(), sites.subsetString()))
    held, kept = sites.subsetString(), shown()
    unfilter(keep.replace("Sites", "Ratings"), areas_band)
    check("« Keep » of « Areas »: the places of before are no one's any more, never put back: the layer is left as it "
          "is, still filtered by « Areas »", len(asked) == 7 and asked[-1][1] == said(
              "“{other}” filters {layers} too.").format(other="Ratings", layers="sites")
          and sites.subsetString() == held and shown() == kept and sites.id() in next(
              module for module in modules.modules() if module["id"] == areas)["applied"],
          (asked[6:], shown(), kept, sites.subsetString()[:300]))
    unfilter(said("Remove it too"))
    check("« Remove it too » of « Ratings »: the layer whole again", len(asked) == 8 and until(
        lambda: done() and not sites.subsetString(), 30), (asked[7:], sites.subsetString()[:300]))

    modules.set_direct(direct)
    # The duos go, the three panels of before come back.
    for module_id in [areas] + [module_id for pair in duos for module_id in pair]:
        modules.delete(module_id)
        settle(500)
    project.removeMapLayers([sites.id(), nothing.id(), districts.id()])
    settle(600)
    for key in keys:
        panels.to_window(key)
    settle(800)
    holder = window()
    if not holder.map_shown:
        QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    holder.resize(1280, 720)
    settle(800)
    require("the three panels of before in the window again", sorted(panels.windowed()) == sorted(keys)
            and holder.map_shown, panels.windowed())


def relations_checks(scope):
    """The second tab of the window: the map of what the panels of the project read, which changes nothing."""
    from filter_mate.ui.widgets.row_controls import number_text
    names = ("project", "modules", "holder", "zones", "shot", "filters", "counter", "pie", "mixed", "row_id")
    project, modules, holder, zones, shot, filters, counter, pie, mixed, row_id = (scope[name] for name in names)
    layer = project.mapLayersByName("places")[0]  # the one of the project opened last
    tiles = arranged(zones, "tiles")
    subset = layer.subsetString()
    panels, lender = scope["dock"]._fm_panels, zones.lenders()[0]
    check("what holds the two tabs takes no room from the dashboard", holder.stack.geometry() == holder.pages.rect(),
          (holder.stack.geometry(), holder.pages.rect()))
    check("the zones show their panels", zones.in_view(lender) is True)
    QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
    settle(800)
    least = holder.minimumSizeHint().width()  # over the map, no widget clicked
    page, banner = holder.relations, holder.action_buttons
    drawn = page.map
    check("the tab « Relations » shows the map in the place of the panels", holder.tab() == "relations"
          and page.isVisible() and not holder.stack.isVisible(), holder.tab())
    check("the banner shows its legend, not the actions on the panels nor their layout", holder.legend.isVisible()
          and not any(button.isVisible() for button in banner.values()) and not holder.notes.isVisible()
          and not any(button.isVisible() for button in holder.layout_buttons.values())
          and not holder.more_button.isVisible())
    check("a band for each panel of the project", sorted(drawn.band_labels) == sorted(
        module["id"] for module in modules.modules()), sorted(drawn.band_labels))
    wanted = {(filters, row_id(filters, "Types")), (counter, row_id(counter, "Count")), (pie, row_id(pie, "Pie")),
              (mixed, row_id(mixed, "Bars")), (mixed, row_id(mixed, "Old ones"))}
    check("a row for each of their widgets", wanted <= set(drawn.node_buttons), sorted(drawn.node_buttons))
    card = drawn.cards.get(layer.id())
    check("the layer they read is one card, with its features and the fields read", card is not None
          and list(drawn.cards) == [layer.id()] and card.name.text() == layer.name()
          and card.figure.text() == number_text(layer.featureCount()) and {"type", "old"} <= set(card.fields),
          (list(drawn.cards), card and (card.figure.text(), sorted(card.fields))))
    check("one layer: no link", not drawn.pills and not drawn.plan.bonds)
    check("the padding of the frames of the dock does not reach the map", page.geometry() == holder.pages.rect()
          and page.area.contentsRect() == page.area.rect() and card.contentsRect().adjusted(-1, -1, 1, 1) == card.rect()
          and card.name.contentsRect() == card.name.rect() and page.title.contentsRect() == page.title.rect(),
          (page.geometry(), holder.pages.rect(), page.area.contentsRect(), card.contentsRect(), card.rect()))
    check("under the map, the zones show no panel: nothing is read for them", zones.active
          and zones.in_view(lender) is False)
    check("the map holds in the window without a scroll bar across", drawn.width() <= page.area.viewport().width()
          and not page.area.horizontalScrollBar().isVisible(), (drawn.width(), page.area.viewport().width()))
    check("everything is in the map: no row over another, none outside", all(
        drawn.rect().contains(button.geometry()) for button in drawn.node_buttons.values())
        and not [(one.objectName(), other.objectName()) for one in drawn.node_buttons.values()
                 for other in drawn.node_buttons.values() if one is not other
                 and one.geometry().intersects(other.geometry())])
    shot("relations.png")
    chosen = (filters, row_id(filters, "Types"))
    QTest.mouseClick(drawn.node_buttons[chosen], Qt.MouseButton.LeftButton)
    settle(300)
    check("a widget clicked says where it chooses", (page.title.text(), page.words.text()) == (
        "Types chooses in places", "No other layer follows."), (page.title.text(), page.words.text()))
    check("the other widgets fade, its layer stays", drawn.node_buttons[chosen].isChecked()
          and all(button.graphicsEffect() is not None for key, button in drawn.node_buttons.items() if key != chosen)
          and card.graphicsEffect() is None and card.property("fm_touched") is True)
    shot("relations_widget.png")
    shown = (counter, row_id(counter, "Count"))
    QTest.mouseClick(drawn.node_buttons[shown], Qt.MouseButton.LeftButton)
    settle(300)
    check("a count only shows", (page.title.text(), page.words.text()) == (
        "Count shows", "It reads places and changes nothing."), (page.title.text(), page.words.text()))
    QTest.mouseClick(drawn.node_buttons[shown], Qt.MouseButton.LeftButton)
    settle(300)
    check("clicked again, the whole map is back", drawn.focus() is None and page.title.text() == "What the panels read"
          and all(button.graphicsEffect() is None for button in drawn.node_buttons.values()))
    check("the map changed nothing", layer.subsetString() == subset, (layer.subsetString(), subset))
    QTest.mouseClick(drawn.node_buttons[chosen], Qt.MouseButton.LeftButton)
    settle(300)
    check("the window is no wider for what a widget clicked says", holder.minimumSizeHint().width() == least,
          (holder.minimumSizeHint().width(), least))
    key = list(holder.members)[0]
    panels.raise_panel(key)  # a section opened by the agent, a session, a project
    settle(300)
    check("a panel opened by something else than the user leaves the map in view", holder.tab() == "relations")
    panels.raise_panel(key, by_user=True)  # its chip clicked in the dock
    settle(500)
    check("a panel asked for by the user brings the dashboard back", holder.tab() == "dashboard"
          and holder.stack.isVisible() and zones.in_view(lender) is True, holder.tab())
    QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
    settle(500)
    check("the map comes back with the widget that was clicked", holder.tab() == "relations"
          and drawn.focus() is not None and drawn.focus().row == chosen[1], drawn.focus())
    drawn.click(None)
    QTest.mouseClick(holder.tab_buttons["dashboard"], Qt.MouseButton.LeftButton)
    settle(800)
    check("back on the dashboard, the zones are as they were", holder.tab() == "dashboard" and zones.active
          and holder.shows_zones() and holder.stack.isVisible() and not page.isVisible()
          and arranged(zones, "tiles") == tiles, holder.tab())
    check("with the actions of the banner and the layout of the zones", not holder.legend.isVisible()
          and all(button.isVisible() for button in banner.values()) and holder.notes.isVisible()
          and all(button.isVisible() for button in holder.layout_buttons.values()) and holder.more_button.isVisible())


def review_checks(scope):
    """Ctrl+Z and Ctrl+Y with the keyboard in a control lent to the zones act on its panel, and on no other; a
    gesture interrupted gives the keyboard back; a click on the chip of a panel of the window brings it in front."""
    (holder, zones, mixed, m_key, panels, sections, dock, stored, count, counter, filters, pie, done,
     row_id) = (scope[name] for name in ("holder", "zones", "mixed", "m_key", "panels", "sections", "dock", "stored",
                                         "count", "counter", "filters", "pie", "done", "row_id"))
    others = {module_id: (stored(module_id) or {}).get("applied") for module_id in (filters, counter, pie)}
    layer = scope["layer"]

    def written():
        """Whether the layer holds the condition of the panel. Its count does not tell: undone, the choice waits
        again and the figures still say what Filter would give (« 12 of 48 »)."""
        return '"old"' in layer.subsetString()

    lent = zones._lent[row_id(mixed, "Old ones")].control
    sections.open_section("filtering")
    settle(600)
    was = all(getattr(dock, f"pushButton_action_{name}").isVisible() for name in ("filter", "undo_filter",
                                                                                  "redo_filter", "unfilter"))
    check("the buttons of the dock are on screen before", was)
    holder.activateWindow()
    lent.setFocus()
    settle(400)
    real = QApplication.focusWidget() is lent or lent.isAncestorOf(QApplication.focusWidget())
    focus = QApplication.focusWidget
    if not real:  # no window manager to give the window the keyboard: where the focus is, said
        QApplication.focusWidget = staticmethod(lambda: lent)
    try:
        check("the keyboard in a lent control names its panel" + ("" if real else " (focus said)"),
              panels.zones_focus() == m_key, panels.zones_focus())
        modules = dock._fm_modules
        modules._focus_changed(None, lent)
        settle(600)
        buttons = [getattr(dock, f"pushButton_action_{name}") for name in ("filter", "undo_filter", "redo_filter",
                                                                           "unfilter")]
        check("its focus leaves the buttons of the dock where they are: in the dock, on screen",
              all(button.window() is not holder and button.isVisible() for button in buttons) or not was,
              [(button.objectName(), button.window() is holder, button.isVisible()) for button in buttons])
        dock._on_undo_shortcut()
        check("Ctrl+Z there undoes the filter of that panel", until(
            lambda: done() and not (stored(mixed) or {}).get("applied") and not written()
            and left(count(counter)) == "12", 30), (stored(mixed), count(counter), layer.subsetString()))
        check("and of no other", {module_id: (stored(module_id) or {}).get("applied") for module_id in
                                  (filters, counter, pie)} == others)
        dock._on_redo_shortcut()
        check("Ctrl+Y there redoes it", until(
            lambda: done() and bool((stored(mixed) or {}).get("applied")) and written()
            and left(count(counter)) == "12", 30), (stored(mixed), count(counter), layer.subsetString()))
        if real:  # the same from the frame of the filter: Qt hands its focus on when it is disabled
            frame = zones._lent[row_id(mixed, "Old ones")].frame
            frame.setFocus()
            settle(300)
            for shortcut, kept in ((dock._on_undo_shortcut, False), (dock._on_redo_shortcut, True)):
                shortcut()
                check("from the frame of a filter too, " + ("Ctrl+Y" if kept else "Ctrl+Z"), until(
                    lambda: done() and bool((stored(mixed) or {}).get("applied")) is kept and written() is kept
                    and left(count(counter)) == "12", 30) and panels.zones_focus() == m_key,
                    (QApplication.focusWidget(), count(counter), layer.subsetString()))
                settle(300)
        QApplication.focusWidget = staticmethod(lambda: holder.more_button)  # the banner: in no control
        check("in the banner, no panel is named", panels.zones_focus() is None, panels.zones_focus())
        dock._on_undo_shortcut()
        settle(600)
        check("and Ctrl+Z there undoes nothing", bool((stored(mixed) or {}).get("applied"))
              and left(count(counter)) == "12" and {module_id: (stored(module_id) or {}).get("applied")
                                               for module_id in (filters, counter, pie)} == others)
    finally:
        QApplication.focusWidget = focus

    # A drag of a tile in its half: the keyboard stays QGIS's; the window deactivated (Alt+Tab), it is cancelled.
    tiles = arranged(zones, "tiles", m_key)
    first, second = (zones._lent[row].frame for row in tiles[:2])
    start = first.title.geometry().center()
    for kind, place, buttons in ((QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton),
                                 (QEvent.Type.MouseMove, start + QPoint(20, 0), Qt.MouseButton.LeftButton),
                                 (QEvent.Type.MouseMove, first.mapFrom(first.parentWidget(),
                                                                       second.geometry().center()),
                                  Qt.MouseButton.LeftButton)):
        QApplication.sendEvent(first, QMouseEvent(kind, QPointF(place), QPointF(first.mapToGlobal(place)),
                                                  Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove
                                                  else Qt.MouseButton.NoButton, buttons,
                                                  Qt.KeyboardModifier.NoModifier))
        settle(150)
    check("a tile dragged by its name: the others make room, the keyboard stays where it was",
          zones.gesture is not None and QWidget.keyboardGrabber() is None, (zones.gesture, QWidget.keyboardGrabber()))
    QApplication.sendEvent(holder, QEvent(QEvent.Type.WindowDeactivate))
    settle(300)
    check("the window deactivated: the drag is cancelled, nothing kept",
          zones.gesture is None and arranged(zones, "tiles", m_key) == tiles
          and "order" not in holder.adjustments, (zones.gesture, holder.adjustments))

    # The chip of a panel of the window: a click brings the window in front; a section opened by the program not.
    asked = []
    holder.bring_forward = lambda: asked.append("front")
    try:
        check("a panel shown in the zones is open", sections.is_open(m_key))
        sections.open_section(m_key)
        check("opened by the program, the window stays where it is", asked == [], asked)
        sections._on_top_chip(m_key)
        check("a click on its chip brings it in front", asked == ["front"], asked)
    finally:
        del holder.bring_forward


def splitter_said(holder):
    """What the splitter of the blocks has: its width, its least, its sizes, its handles, the room of its view."""
    splitter = holder.splitter
    return (splitter.width(), splitter.contentsRect().width(), splitter.minimumWidth(), splitter.sizes(),
            [splitter.handle(index).width() for index in range(1, splitter.count())], splitter.handleWidth(),
            holder.columns_scroll.viewport().width(), [splitter.widget(index).minimumSizeHint().width()
                                                        for index in range(splitter.count())])


WIDE = 1600  # the window of ``adjust_checks``


def adjust_checks(scope):
    """A tile wider and higher, the tiles of a half in another order, a block wider: kept, saved, read again, reset."""
    project, project_path, modules, panels, window, row_id, mixed, shot = (scope[name] for name in (
        "project", "project_path", "modules", "panels", "window", "row_id", "mixed", "shot"))
    holder, zones = scope["holder"], scope["zones"]
    m_key = "module_" + mixed
    layer = project.mapLayersByName("places")[0]
    # A second tile in the half of the mixed panel: a pie, that draws larger in a taller tile (bars do not)
    modules.save_widget(mixed, dict(kind="chart", layer=layer.id(), field="type", shape="pie", title="Spread"))
    settle(1200)
    bars, spread = row_id(mixed, "Bars"), row_id(mixed, "Spread")
    project.setDirty(False)
    # Four blocks of a tile at least each (280 px): wide enough for the block set wider to hold two tiles side by side.
    # Narrower, a width set gives way to what the others need (review of 19/12/2026)
    holder.resize(WIDE, 720)
    settle(1000)
    tiles = arranged(zones, "tiles", m_key)
    block = holder.block_of(m_key)
    automatic = block.width()
    wider = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
    steps = 0  # Alt+Shift+Right on the title of the block: 40 px wider each time, until its tiles have two columns
    while steps < 5 or zones._halves[m_key].columns[1] < 2 and steps < 12:
        QTest.keyClick(block.header, Qt.Key.Key_Right, wider)
        settle(100)
        steps += 1
    grown = automatic + steps * 40
    zones.key(zones._lent[bars].frame, "Alt+Right")  # the keys move the tile after the next one
    zones._set_sizes(spread, span=2, height=336)  # where an edge dragged lands (unit tests drag them)
    settle(1000)
    order = arranged(zones, "tiles", m_key)
    frame = zones._lent[spread].frame
    grid = zones._halves[m_key].tiles_grid
    chart = zones._lent[spread].control.chart
    check("the keys moved the tile after the next one in its half", len(tiles) == 2
          and order.index(bars) == tiles.index(bars) + 1, (tiles, order))
    check(f"the keys on its title made the block {steps * 40} px wider", abs(block.width() - grown) <= 2
          and holder.adjustments.get("widths", {}).get(m_key) == grown,
          (automatic, block.width(), holder.adjustments.get("widths"), splitter_said(holder)))
    check("the tile spans two columns, as high as set, its chart larger",
          grid.getItemPosition(grid.indexOf(frame))[3] == 2 and frame.height() >= 336 and chart.offered > 0,
          (grid.getItemPosition(grid.indexOf(frame)), frame.height(), chart.offered, zones._halves[m_key].columns))
    kept = dict(holder.adjustments)
    check("all three kept with the window", kept.get("widths", {}).get(m_key) == grown
          and kept.get("tiles", {}).get(spread) == {"span": 2, "height": 336} and bars in kept.get("order", []), kept)
    check("a size set is not a change of the project to save", not project.isDirty())
    shot("12_zones_adjusted.png")
    holder.resize(600, 720)
    settle(800)
    check("narrow, columns: no chart keeps the height of its tile, its panel shares what it has left",
          not zones.active and chart.offered <= 96, chart.offered)
    holder.resize(WIDE, 720)
    settle(1000)
    check("wide again: what the user set is back", zones.active and holder.adjustments == kept
          and arranged(zones, "tiles", m_key) == order and abs(block.width() - (grown)) <= 2
          and chart.offered > 0, (holder.adjustments, block.width()))
    require("the project is saved with what was set in zones", project.write(project_path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(project_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 4, 20)
    settle(1500)
    holder = window()
    zones = holder.zones
    holder.setGeometry(QRect(0, 0, WIDE, 720))
    settle(1200)
    frame = zones._lent.get(spread).frame if spread in zones._lent else None
    grid = zones._halves[m_key].tiles_grid if m_key in zones._halves else None
    block = holder.block_of(m_key)
    check("read again: the order, the span, the height, the width of the block", holder.adjustments == kept
          and zones.active and arranged(zones, "tiles", m_key) == order
          and block is not None and abs(block.width() - (grown)) <= 2
          and frame is not None and grid.getItemPosition(grid.indexOf(frame))[3] == 2 and frame.height() >= 336,
          (holder.adjustments, block and block.width(), sorted(zones._lent)))
    holder.more_button.click()
    menu = holder.more_button.findChild(QMenu, "menu_panels_window_more")
    reset = next((action for action in (menu.actions() if menu else []) if action.objectName()
                  == "action_panels_window_reset_layout"), None)
    require("the banner offers to reset the layout of the window", reset is not None and reset.isEnabled())
    reset.trigger()
    menu.close()
    settle(1000)
    check("reset: the automatic arrangement again", holder.adjustments == {} and abs(block.width() - automatic) <= 2
          and arranged(zones, "tiles", m_key) == tiles and zones._lent[spread].control.chart.offered == 0,
          (holder.adjustments, block.width(), automatic))
    modules.tab(mixed)  # still there
    return zones, holder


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
    check("watchdog", False, "The recipe exceeded eight minutes")
    os._exit(2)


QTimer.singleShot(8 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
