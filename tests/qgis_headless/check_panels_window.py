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
- on its page (the default), with a fourth panel that waits for Filter (« Filter directly » of the dock unticked; a
  chart, statistics, a list): every widget of its panels a tile of one page, the same controls, read panel after
  panel under the head of each (the figures, what chooses, what shows); a choice in a list updates a tile and a
  figure; the Filter of the banner applies that panel and no other; a layout session shows columns, its end the page;
  a widget added, removed, moved, a split and a panel deleted; columns kept with the project; 1600, 900 and 600 px
  wide: twelve, six, one column, never across, never back to the columns; the tiles a project kept in zones, a page
  set, kept, read again, reset; back to the dock with every row in its place;
- its map, hidden until « Map » shows it: on the page, a tile at its top right, at every width; the visible layers of
  the project on the view of QGIS, drawn filtered as the panels filter; a view of its own, kept as the layers shown go
  to none and come back, then « Same view as QGIS », the map of QGIS turned too; the time and the heights the map of
  QGIS shows; in columns, in the middle of the blocks, kept with the project, which holds no view of it, its handle
  held a column away; 1280, 900, 760 and 600 px wide; Escape and F11 with the focus in it; let go when the window
  closes and when the plugin unloads;
- three duos alone in the window (lists, charts and statistics, nothing to show): on the page, a head for each panel,
  the band of a duo in the head of its panel below, the "⋯" of a tile and of a head, every widget whole (four panels
  in 1000 px: none cut); in columns, a block each under one title, as wide as they ask, wide, narrow, beside the map;
  moved and sized from the menu, the keys and the title of a block, reset; the band of a duo grey, the colour of the
  selection, blue, the same in the dock; that of another block, on its own layer, grey all along, its « Clear »
  leaving the choices of the first;
- the plugin unloaded with the window open leaves nothing behind; loaded again (as at the next start of QGIS), the
  window comes back with its panels.

The first part is in columns (the user chooses them in the banner): the widths of the columns are its subject.
"""
import faulthandler
import json
import os
from pathlib import Path
import subprocess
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
faulthandler.dump_traceback_later(45, repeat=True)  # only of a bench that is stuck: see check()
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
    # Started again: with Python 3.13, reading the stack of a thread that runs may crash (three times on 26/12/2026)
    faulthandler.dump_traceback_later(45, repeat=True)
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


def arranged(board, zone=None, key=None):
    """The widgets on the page of the window as it is read (panel by panel, each row from the left): of the panel
    ``key``, or of them all; of ``zone`` only (« figures », « rail »: what chooses, « tiles »: what shows), or all."""
    from filter_mate.core.modules.panels_window import zone_of
    from filter_mate.core.modules.window_grid import by_panel
    lent = board._lent
    return [name for name in by_panel(board.shown_cells) if name in lent
            and (key is None or lent[name].member == key) and (zone is None or zone_of(lent[name].kind) == zone)]


def page_read(board):
    """The page of the window as it is read, panel by panel, but the map: the heads of the panels (``head:<panel>``) and
    the widgets."""
    from filter_mate.core.modules.window_grid import by_panel
    return [name for name in by_panel(board.shown_cells) if name != "map"]


def page_order(holder):
    """The page as it is read with nothing set: panel after panel in the order of the blocks, the panel above of a duo
    first; its head, then its widgets in the order of the zones (the figures, what chooses, what shows)."""
    from filter_mate.core.modules.panels_window import half_rows
    from filter_mate.core.modules.window_grid import head_of
    board = holder.board
    rows = dict(board._panels)
    out = []
    for name in holder.block_names():
        for key in holder._blocks[name].keys():
            out.append(head_of(key))
            out += [row for row, _zone in half_rows([(row, kind) for row, kind in rows.get(key, ())
                                                     if row in board._lent], holder.adjustments.get("order", ()))]
    return out


def on_page(board):
    """``{name: widget}`` of what the page shows: the tiles, the heads of the panels, the map."""
    from filter_mate.core.modules.window_grid import panel_of
    out = {}
    for name in board.shown_cells:
        widget = (board.window.window_map if name == "map" else board.head(panel_of(name)) if panel_of(name)
                  else board.tile(name))
        if widget is not None:
            out[name] = widget
    return out


def page_said(board):
    """``(columns, across, out, over)`` of the page of the window: the columns it shows, whether it scrolls across,
    what stands past its edges, the pairs one on another."""
    surface, area = board.surface, board.area
    shown = on_page(board)
    names = sorted(shown)
    out = [name for name in names if shown[name].geometry().left() < 0
           or shown[name].geometry().right() >= surface.width()]
    over = [(one, other) for index, one in enumerate(names) for other in names[index + 1:]
            if shown[one].geometry().intersects(shown[other].geometry())]
    across = area.horizontalScrollBar().maximum() > 0 or surface.width() > area.viewport().width()
    return board.shown_columns, across, out, over


def ratios(sizes):
    total = sum(sizes) or 1
    return [round(size / total, 2) for size in sizes]


def close(first, second, slack=0.04):
    return len(first) == len(second) and all(abs(a - b) <= slack for a, b in zip(first, second))


def contrast(button):
    """How far the lines of the icon of ``button`` are from its ground, as drawn (0 none, 255 black on white)."""
    image = button.grab().toImage()
    ratio, middle, reach = image.devicePixelRatio(), button.rect().center(), button.iconSize().width() // 2
    lights = [image.pixelColor(int(x * ratio), int(y * ratio)).lightness()
              for x in range(middle.x() - reach, middle.x() + reach)
              for y in range(middle.y() - reach, middle.y() + reach)]
    ground = sorted(lights)[len(lights) // 2]  # the icon is made of lines: the ground is most of its square
    return max(abs(light - ground) for light in lights)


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
    board = window().board
    check("it opens on its page, the default: a head for its panel, that says its name",
          window().chosen_layout == "grid" and window().shows_board() and window().stack.currentWidget() is board.area
          and board.head(f_key) is not None and board.head(f_key).title.full() == "Filters"
          and bool(board._lent) and all(board.surface.isAncestorOf(lent.control) for lent in board._lent.values()),
          (window().chosen_layout, sorted(board.shown_cells)))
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

    # On its page, as wide as two columns: the window was opened so before 24/12/2026, and the user may want it so.
    room = QGuiApplication.primaryScreen().availableGeometry()
    high = int(room.height() * 0.8)
    column = [room.x() + (room.width() - 760) // 2, room.y() + (room.height() - high) // 2, 760, high]
    layout = json.loads(project.readEntry("FilterMate", "ui_layout")[0])
    layout["window"].update(geometry=column, layout="grid")
    layout["window"].pop("sized", None)  # as before 26/12/2026: nothing says who gave it that size
    old, sized_path = QgsProject(), str(WORK / "panels-window-sized.qgz")
    old.read(project_path)
    old.writeEntry("FilterMate", "ui_layout", json.dumps(layout))
    require("a project saved with the window as it opened before", old.write(sized_path))

    narrowed_path = str(WORK / "panels-window-narrowed.qgz")
    layout["window"]["geometry"] = [room.x() + int(room.width() * 0.15), *column[1:]]  # by its right side
    old.writeEntry("FilterMate", "ui_layout", json.dumps(layout))
    require("another one, its window narrowed before 26/12/2026", old.write(narrowed_path))

    def opens_sized(path=sized_path):
        project.clear()
        settle(1200)
        require("it opens", project.read(path))
        until(lambda: window() is not None and window().isVisible(), 20)
        settle(1200)
        return window().geometry()

    narrow = opens_sized(narrowed_path)
    check("narrowed by a side before the project said so, it stays so", (narrow.width(), narrow.height())
          == (column[2], column[3]), (narrow, column))
    wide = opens_sized()
    check("where it opened before, of that size: it opens as wide as a new one", wide.width() >= 1100, wide)
    window().resize(column[2], column[3])
    settle(600)
    require("sized by the user, the project is saved", project.write())
    narrow = opens_sized()
    check("it opens as the user sized it, be it the width of two columns", (narrow.width(), narrow.height())
          == (column[2], column[3]), (narrow, column))
    shot("02_sized_by_the_user.png")
    project.clear()
    settle(1200)
    require("the project opens again after that one", project.read(project_path))
    until(lambda: window() is not None and window().isVisible(), 20)
    settle(1200)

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

    # --- its page ---------------------------------------------------------------------------------------------------
    grid_checks(locals())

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


def grid_checks(scope):
    """The window on its page, with a fourth panel that waits for Filter: a chart of bars, statistics and a list."""
    from filter_mate.core.modules.window_grid import head_of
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
    holder.layout_buttons["grid"].click()
    settle(1500)
    board = holder.board
    require("the window shows its page", board.active and holder.shows_board()
            and holder.stack.currentWidget() is board.area, (
        holder.width(), holder.chosen_layout, board._edited(), board._plan() is None, [
            [(values.itemAt(index).widget() or values.itemAt(index)).__class__.__name__ + ":" + (
                values.itemAt(index).widget().objectName() if values.itemAt(index).widget() else "")
             for index in range(values.count())]
            for values in (holder.page(key)._values for key in holder.members)]))
    figures = arranged(board, "figures")
    chooses = {key: arranged(board, "rail", key) for key in holder.members if arranged(board, "rail", key)}
    tiles = {key: arranged(board, "tiles", key) for key in holder.members if arranged(board, "tiles", key)}
    check("the count is a figure", figures == [row_id(counter, "Count")], figures)
    check("the lists choose in their panel",
          chooses == {f_key: [row_id(filters, "Types")], m_key: [row_id(mixed, "Old ones")]}, chooses)
    check("the charts and the statistics are tiles of their panel", tiles == {
        p_key: [row_id(pie, "Pie")], m_key: [row_id(mixed, "Bars"), row_id(mixed, "Stars")]}, tiles)
    check("a panel alone, one block each, in the order of the tabs of the dock",
          sorted(holder.block_names()) == sorted(holder.members)
          and all(holder.block_of(key).keys() == [key] for key in holder.members), holder.block_names())
    check("the page is read panel after panel in the order of the blocks: its head, then its widgets in the order of "
          "the zones (the figures, what chooses, what shows)", page_read(board) == page_order(holder),
          (page_read(board), page_order(holder), holder.members))
    tab_of = {key: modules.tab(key[len("module_"):]) for key in panels.windowed()}
    lent_ok = all(lent.control is lent.owner._views[row][1] and board.surface.isAncestorOf(lent.control)
                  and lent.frame is board.tile(row) and lent.frame.isAncestorOf(lent.control)
                  and not lent.holder.isAncestorOf(lent.control)
                  and lent.frame.objectName() == ("frame_panels_window_figure" if row in figures
                                                  else "frame_panels_window_tile")
                  for row, lent in board._lent.items())
    check("the same controls as in the rows, lent to the tiles of the page, a figure on a tile of its own",
          lent_ok and len(board._lent) == 6,
          [(row, lent.frame.objectName(), board.surface.isAncestorOf(lent.control))
           for row, lent in board._lent.items()])
    check("the margin buttons stay in their panels", all(
        tab.keys.isAncestorOf(view[0]) for tab in tab_of.values() for view in tab._views.values()))
    heads = {key: board.head(key) for key in holder.members}
    check("each panel has a head on the page, that says its name; no block is shown",
          all(head is not None and board.surface.isAncestorOf(head) and head.title.full() == holder.title_of(key)
              and head_of(key) in board.shown_cells for key, head in heads.items())
          and heads[f_key].title.full() == "Filters" and not holder.columns_area.isVisible(),
          {key: head and head.title.full() for key, head in heads.items()})
    types = board.tile(row_id(filters, "Types"))
    check("a tile says the name of its widget", types is not None and types.title.full() == "Types",
          types and types.title.full())
    check("1600 px: twelve columns", board.shown_columns == 12, (board.shown_columns, board.surface.width()))
    shot("10_grid_1600.png")

    # A choice in a tile: a tile and a figure follow.
    before = count(counter)
    tick(filters, "Types", ("bar",), False)
    check("a value unticked in a tile of the page filters the layer",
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
    board.refresh_banner()
    settle(600)
    board.refresh_banner()
    filter_button = holder.action_buttons["filter"]
    check("the banner says the panel that waits", until(lambda: filter_button.isEnabled(), 10)
          and filter_button.toolTip().endswith(": Mixed"), filter_button.toolTip())
    size = holder.size()
    holder.resize(900, 700)
    settle(800)
    board.refresh_banner()
    settle(300)
    notes = {note.property("fm_note"): note for note in holder.notes.findChildren(
        type(holder.heading), "label_panels_window_note")}
    waits = notes.get("pending")
    check("at 900 px what waits is read, what lacks room ends with an ellipsis", board.active and waits is not None
          and len(waits.shown_text()) >= 10 and len(notes["status"].shown_text()) >= 8 and all(note.shown_text() in ("", note.text())
                                                    or note.shown_text().endswith("…") for note in notes.values()),
          [(note.width(), note.shown_text(), note.text()) for note in notes.values()])
    shot("13_grid_900_waiting.png")
    # Filter that can be clicked was white on white, and smaller than the three others (27/12/2026).
    actions = holder.action_buttons
    check("Filter is drawn on its ground when it can be clicked", filter_button.isEnabled()
          and contrast(filter_button) > 120, contrast(filter_button))
    check("its icon is of the size of the others", len({(button.iconSize().width(), button.height())
                                                        for button in actions.values()}) == 1,
          {name: (button.iconSize().width(), button.height()) for name, button in actions.items()})
    dock._theme_manager.set_theme("dark")  # as CONFIGURATION does (ConfigController)
    dock.apply_dynamic_dimensions()
    settle(800)
    board.refresh_banner()
    settle(300)
    check("dark, the window open: Filter is drawn on its ground too", filter_button.isEnabled()
          and contrast(filter_button) > 120, contrast(filter_button))
    shot("13c_grid_900_waiting_dark.png")
    dock._theme_manager.set_theme("default")
    dock.apply_dynamic_dimensions()
    settle(800)
    board.refresh_banner()
    settle(300)
    check("light again, Filter as before", filter_button.isEnabled() and contrast(filter_button) > 120,
          contrast(filter_button))
    # A dock whose buttons have no icon: words on the buttons of the banner leave the notes no room at 900 px. They go
    # on a line of their own under the actions, what waits for Filter whole.
    kept = {name: (button.icon(), button.text()) for name, button in holder.action_buttons.items()}
    for name, button in holder.action_buttons.items():
        button.setIcon(QIcon())
        button.setText(QCoreApplication.translate("SectionPanels", name.capitalize()))
    settle(400)
    board.refresh_banner()
    settle(300)
    waits = next((note for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")
                  if note.property("fm_note") == "pending"), None)
    check("words on its buttons, the notes go under them, what waits whole", holder.notes_below and waits is not None
          and waits.shown_text() == waits.text() and waits.width() >= waits.minimumSizeHint().width()
          and holder.notes.geometry().top() > filter_button.geometry().bottom(),
          (holder.notes_below, waits and (waits.width(), waits.shown_text()), holder.notes.geometry().getRect()))
    shot("13b_grid_900_words.png")
    for name, (icon, text) in kept.items():
        holder.action_buttons[name].setIcon(icon)
        holder.action_buttons[name].setText(text)
    holder.resize(size)
    settle(800)
    board.refresh_banner()
    settle(300)
    check("wide again, beside them", not holder.notes_below, holder.width())
    filter_button.click()
    check("its Filter applies that panel", until(lambda: done() and bool((stored(mixed) or {}).get("applied")), 30),
          stored(mixed))
    check("and no other", {module_id: (stored(module_id) or {}).get("applied") for module_id in
                           (filters, counter, pie)} == applied, applied)
    check("the figure follows the panel applied", until(lambda: left(count(counter)) == "12", 15),
          (count(counter), layer.subsetString()))
    board.refresh_banner()
    check("nothing waits any more", not filter_button.isEnabled(), filter_button.toolTip())
    check("the banner says the line of a panel the page does not show", until(lambda: board.refresh_banner() or any(
        note.property("fm_note") == "status" and note.text().startswith("Mixed: Filter applied")
        for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")), 10),
        [note.text() for note in holder.notes.findChildren(type(holder.heading))])
    undo = holder.action_buttons["undo"]
    check("Undo names the panels that can", undo.isEnabled() and "Mixed" in undo.toolTip(), undo.toolTip())
    review_checks(dict(scope, layer=layer, holder=holder, board=board, mixed=mixed, m_key=m_key))

    # A layout session on one of its panels: columns, then its page.
    require("a session opens on a panel of the window", editor.begin_panel(m_key))
    settle(800)
    check("the window shows columns while it is edited", not board.active and not holder.shows_board()
          and not board._lent and holder.stack.currentWidget() is holder.columns_area)
    check("the banner says so", "edited" in " ".join(label.text() for label in holder.notes.findChildren(
        type(holder.heading))), [label.text() for label in holder.notes.findChildren(type(holder.heading))])
    check("Done ends it, its page again", editor.finish() is not False and until(lambda: board.active, 5)
          and holder.stack.currentWidget() is board.area)

    # A widget added, removed, moved; a split; a panel deleted.
    modules.save_widget(mixed, dict(kind="stat", layer=layer.id(), aggregate="count", title="Mixed count"))
    settle(1000)
    added = row_id(mixed, "Mixed count")
    require("a figure added is lent to a tile of the page", until(lambda: added in board._lent, 5),
            sorted(board._lent))
    check("a figure added: a tile of its panel, with its figures; the page read as before",
          arranged(board, "figures", m_key)[-1:] == [added]
          and board._lent[added].frame.objectName() == "frame_panels_window_figure"
          and page_read(board) == page_order(holder), (arranged(board, None, m_key), page_read(board)))
    added_control = board._lent[added].control
    added_control.setObjectName("bench_removed_figure")
    tab_of[m_key].widget_command.emit("remove", added)
    settle(1000)
    check("removed, it leaves the page", added not in board._lent and added not in board.shown_cells,
          sorted(board.shown_cells))
    check("and its control is gone", not [widget for widget in QApplication.allWidgets()
                                          if widget.objectName() == "bench_removed_figure"])
    stars = row_id(mixed, "Stars")
    require("a session to move a widget", editor.begin_panel(m_key))
    settle(600)
    editor.move_row(stars, m_key, 0)
    settle(400)
    check("Done after a widget moved", editor.finish() is not False and until(lambda: board.active, 5))
    tiles = arranged(board, "tiles", m_key)
    check("moved first in its panel, it moves among the tiles",
          tiles.index(stars) < tiles.index(row_id(mixed, "Bars")), tiles)
    created = modules.split(mixed, parts=[{"title": "Stars apart", "widgets": [stars]}])
    require("a panel of the window is split", len(created) == 1, created)
    editor.finish()
    until(done, 30)
    settle(1200)
    check("what went with the split leaves the page", stars not in board._lent and stars not in board.shown_cells
          and board.active, sorted(board.shown_cells))
    apart = model.section_key(created[0])
    stars = row_id(created[0], "Stars")  # a widget of the new panel now
    check("the new panel opens in the window, its head and its tile with it", panels.to_window(apart) and until(
        lambda: stars in board._lent and board.head(apart) is not None, 5), sorted(board.shown_cells))
    board._lent[stars].control.setObjectName("bench_deleted_stars")
    modules.delete(created[0])
    settle(1200)
    check("deleted, its panel leaves the page, nothing of it left", apart not in panels.windowed()
          and stars not in board._lent and board.head(apart) is None and head_of(apart) not in board.shown_cells
          and not [widget for widget in QApplication.allWidgets() if not sip.isdeleted(widget)
                   and widget.objectName() == "bench_deleted_stars"], sorted(board.shown_cells))

    # Columns kept with the project.
    holder.layout_buttons["columns"].click()
    require("the project is saved in columns", project.write(project_path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(project_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 4, 20)
    settle(1500)
    holder = window()
    check("its window opens in columns", holder.chosen_layout == "columns" and not holder.board.active
          and holder.stack.currentWidget() is holder.columns_area, (holder.chosen_layout, panels.windowed()))
    holder.layout_buttons["grid"].click()
    board = holder.board
    holder.setGeometry(QRect(0, 0, 1600, 900))
    settle(1200)
    # Never the columns for want of room: fewer columns on the page, in the same order, down only.
    shapes = {}
    for width in (1600, 900, 600):
        holder.resize(width, 800)
        settle(800)
        shapes[width] = ("grid" if board.active else "columns", *page_said(board),
                         page_read(board) == page_order(holder), board.area.verticalScrollBar().maximum() > 0)
        shot(f"11_grid_{width}.png")
    check("1600 px: the page in twelve columns; 900 px: six; 600 px: one; in the same order, never across, every "
          "tile within the page and on no other",
          shapes[1600][:6] == ("grid", 12, False, [], [], True) and shapes[900][:6] == ("grid", 6, False, [], [], True)
          and shapes[600][:6] == ("grid", 1, False, [], [], True), shapes)
    check("600 px: the page scrolls down", shapes[600][6], shapes[600])
    holder.resize(1280, 720)
    settle(800)
    check("wide again, twelve columns", board.active and board.shown_columns == 12,
          (holder.width(), board.shown_columns))
    shot("11_grid_1280.png")

    # What the page starts from and what it keeps: kept with the project, read again, automatic again from the banner.
    board, holder = adjust_checks(dict(scope, project=project, holder=holder, board=board, mixed=mixed))
    relations_checks(dict(scope, project=project, holder=holder, board=board, mixed=mixed))

    # Back to the dock: every row in its place, with its margin button.
    m_tab = modules.tab(mixed)
    menu = board.menu(m_key)
    attach = next((action for action in menu.actions() if action.objectName() == "action_section_attach"), None)
    require("the menu of its head brings it back to the dock", attach is not None,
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
    """How wide the map shows among the blocks, in columns, when it is ``wanted`` that wide (None: half the room):
    never so wide that the blocks of both sides lack what they need, never narrower than its least
    (core/modules/panels_window.map_split)."""
    from filter_mate.core.modules.panels_window import MAP_LEAST, MAP_SHARE
    splitter = holder.splitter
    blocks = [holder._blocks[name] for name in holder.block_names()]
    frame = splitter.width() - splitter.contentsRect().width()
    room = holder.columns_scroll.viewport().width() - frame - splitter.handleWidth() * len(blocks)
    least = sum(max(block.minimumSizeHint().width(), block.minimumWidth()) for block in blocks)
    width = wanted if wanted else round(room * MAP_SHARE)
    return max(min(width, room - least), min(MAP_LEAST, room))


def map_checks(scope):
    """The map of the window: hidden until asked; on the page, a tile at its top right, at every width; the visible
    layers of the project on the view of QGIS, drawn filtered; a view of its own, then that of QGIS again; in columns,
    in the middle of the blocks, its width from its handle kept with the project; a block moved across it; 1280, 900,
    760 and 600 px wide, on the page and in columns. Left shown, for the window closed and the plugin unloaded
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
    holder.layout_buttons["grid"].click()
    holder.setGeometry(QRect(0, 0, 1280, 720))
    settle(800)
    window_map, board = holder.window_map, holder.board
    check("the map of the window is hidden until asked, « Map » in the banner of the dashboard",
          not holder.map_shown and window_map.isHidden() and window_map.canvas is None
          and holder.map_button.isVisible() and not holder.map_button.isChecked()
          and "map" not in (saved_window() or {}) and "map" not in board.shown_cells,
          (holder.map_shown, saved_window(), sorted(board.shown_cells)))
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

    cell = board.shown_cells.get("map")
    check("on the page, a tile as the others, at its top right",
          board.active and holder.map_on_page() and not holder.map_in_row()
          and window_map.parentWidget() is board.surface and window_map.isVisible() and board.shown_columns == 12
          and cell is not None and cell[0] + cell[2] == board.shown_columns and cell[1] == 0
          and window_map.geometry().right() < board.surface.width() and not page_said(board)[3],
          (cell, board.shown_columns, window_map.geometry(), board.surface.width(), page_said(board)))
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
    shot("20_map_grid_1280.png")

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

    # On the page at every width: a tile still, never hidden for want of room.
    hidden_note = QCoreApplication.translate("SectionPanels", "Map hidden: the window is too narrow")
    shapes = {}
    for wide in (900, 760, 600):
        holder.resize(wide, 720)
        settle(800)
        board.refresh_banner()
        settle(200)
        notes = [note.text() for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")]
        _columns, across, out, over = page_said(board)
        shapes[wide] = ("grid" if board.active else "columns", window_map.isVisible() and "map" in board.shown_cells,
                        hidden_note in notes, across, out, over)
        shot(f"2{2 + (900, 760, 600).index(wide)}_map_grid_{wide}.png")
    check("900, 760 and 600 px: the page, the map a tile of it, within it and on no other tile; no note that it is "
          "hidden", all(shape == ("grid", True, False, False, [], []) for shape in shapes.values()), shapes)
    holder.resize(1280, 720)
    settle(800)

    # In columns: in the middle of the blocks, as the mockup has it; its width from its handle, kept with the project
    # (not a step of the layout).
    holder.layout_buttons["columns"].click()
    settle(800)
    row = map_row(holder)
    cut = row.index("map") if "map" in row else 0
    check("in columns, in the middle of the blocks, half the room unless the blocks of both sides need more",
          not board.active and holder.map_in_row() and not holder.map_on_page()
          and window_map.parentWidget() is holder.splitter and window_map.isVisible() and row == map_middle(holder)
          and all(x_of(holder._blocks[name]) < x_of(window_map) for name in row[:cut])
          and all(x_of(holder._blocks[name]) > x_of(window_map) for name in row[cut + 1:])
          and abs(window_map.width() - map_given(holder)) <= 2,
          (row, window_map.width(), map_given(holder), splitter_said(holder)))
    shot("21_map_columns.png")
    until(done, 30)
    settle(1000)  # what the plugin writes of the layer removed, before the project is said saved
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
    window_map, board = holder.window_map, holder.board
    canvas = window_map.canvas
    check("read again: in columns, the map shown, as wide, on the view of QGIS", holder.chosen_layout == "columns"
          and holder.map_shown and canvas is not None and canvas.isVisible() and window_map.width() == width
          and until(lambda: same(canvas.extent(), main_canvas.extent()), 10),
          (holder.map_state(), window_map.width(), canvas and canvas.extent().toString()))
    shot("20d_map_columns_1280_read_again.png")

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

    # On the page and back to columns, then narrower and narrower.
    holder.layout_buttons["grid"].click()
    settle(800)
    on_page = (board.active and holder.map_on_page() and window_map.parentWidget() is board.surface
               and window_map.isVisible() and "map" in board.shown_cells)
    holder.layout_buttons["columns"].click()
    settle(800)
    check("on the page, then in columns again: the map in the middle of the blocks, the columns as many, as wide",
          on_page and window_map.parentWidget() is holder.splitter and window_map.isVisible()
          and map_row(holder) == map_middle(holder) and len(holder.sizes()) == 3
          and window_map.width() == map_given(holder, width),
          (on_page, map_row(holder), holder.sizes(), window_map.width()))
    shot("21b_map_columns_again.png")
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
    shapes = {}
    for wide in (900, 760, 600):
        holder.resize(wide, 720)
        settle(800)
        board.refresh_banner()
        settle(200)
        notes = [note.text() for note in holder.notes.findChildren(type(holder.heading), "label_panels_window_note")]
        shapes[wide] = ("grid" if board.active else "columns", window_map.isVisible(), hidden_note in notes)
        shot(f"2{2 + (900, 760, 600).index(wide)}_map_columns_{wide}.png")
    check("in columns, 900 and 760 px: the map in the middle of the blocks; 600 px: hidden, and the banner says why",
          shapes == {900: ("columns", True, False), 760: ("columns", True, False), 600: ("columns", False, True)},
          shapes)
    holder.resize(1280, 720)
    settle(800)
    check("wide again, in the middle of the blocks", not board.active and window_map.isVisible()
          and map_row(holder) == map_middle(holder), map_row(holder))
    full = (window_map.width(), sum(holder.sizes()))
    holder.resize(1500, 720)  # no window manager here: full screen keeps its size, a wider window does not
    settle(800)
    check("wider: the map keeps the width its handle gave it (what the blocks leave it), the blocks take the rest",
          window_map.width() == map_given(holder, holder.map_width) and sum(holder.sizes()) >= full[1],
          (window_map.width(), map_given(holder, holder.map_width), holder.sizes(), full))
    menu = holder.menu_of(holder._blocks[holder.block_names()[0]])  # in columns: the banner has no "⋯"
    reset = next((action for action in menu.actions() if action.objectName()
                  == "action_panels_window_reset_layout"), None)
    require("the menu of a block offers to reset its width", reset is not None and reset.isEnabled())
    reset.trigger()
    menu.deleteLater()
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
    """Three duos in the window, alone in it. On its page: a head for each panel, the panel above first, the band of
    a duo in the head of its panel below; a widget with nothing to show in its tile all the same; every widget whole
    at 1600, 900 and 1000 px (four panels); the map a tile; the "⋯" of a tile and of a head, the way back of a head. In
    columns: each duo one block under one title, the panel above, its band, the panel below; as wide as their widgets
    ask (charts wider than lists that choose); beside the map, narrow; moved and sized from the menu, the keys and the
    title of a block, reset; one column of buttons at most per block. On the page again, the band grey at rest, the
    colour of the selection while a choice waits for Filter, blue once filtered, the same in the dock. The three panels
    of before come back after. On the page, the buttons of the margin of each duo in a row in the head of its panel
    above."""
    from filter_mate.core.modules import band_words
    import math
    from filter_mate.core.modules.panels_window import GAP
    from filter_mate.core.modules.window_grid import HEAD, ROW, head_of, least_of, size_of
    from filter_mate.ui.layout.panels_board import BELOW_GAP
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
        """In columns, short of room, the blocks fill it, each down to what it needs (``block_widths``); narrower
        still, each there, they scroll across. Never narrower than what they show."""
        return all(block.width() >= block.minimumSizeHint().width() for block in blocks) and (
            holder.splitter.width() <= holder.columns_scroll.viewport().width()
            or all(block.width() <= block.minimumSizeHint().width() + 2 for block in blocks))

    def cut():
        """The widgets lent to the page that do not show whole in their tile: narrower than they need, or past its
        edge (none: what is higher than its tile scrolls in it, never across)."""
        out = []
        for lent in board._lent.values():
            if not lent.control.isVisible():
                continue
            viewport = lent.frame.area.viewport()
            edge = lent.control.mapTo(viewport, QPoint(lent.control.width(), 0)).x()
            if edge > viewport.width() + 1 or lent.control.width() < lent.control.minimumSizeHint().width():
                out.append((lent.row_id, lent.control.width(), lent.control.minimumSizeHint().width(), edge,
                            viewport.width()))
        # The buttons of a margin in a head: on more lines under its name when it is narrow, never past its edges,
        # each within the margin
        for key, head in board._heads.items():
            margin = head.margin
            if margin is not None and margin.seated() and margin.isVisible():
                corner = margin.mapTo(head, QPoint(margin.width(), margin.height()))
                outside = [name for name, button in margin.buttons.items()
                           if button.isVisible() and not margin.rect().contains(button.geometry())]
                if corner.x() > head.width() or corner.y() > head.height() or outside:
                    out.append((key, "margin", corner.x(), corner.y(), head.width(), head.height(), outside))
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
    holder.layout_buttons["grid"].click()
    holder.setGeometry(QRect(0, 0, 1600, 900))
    settle(1500)
    board = holder.board
    blocks = [holder.block_of(upper) for upper, _lower in pairs]
    heads = {key: board.head(key) for pair in pairs for key in pair}
    read = page_read(board)
    check("on its page, a head for each panel of a duo, the panel above first, the duos in the order of the blocks",
          board.active and all(head is not None for head in heads.values()) and read == page_order(holder)
          and all(read.index(head_of(upper)) < read.index(head_of(lower)) for upper, lower in pairs),
          (read, page_order(holder)))
    # At rest a head is the name of its panel, on one line: its band comes with what it has to say (24/12/2026)
    check("the band of each duo in the head of its panel below, the one that filters, out of sight at rest; none in "
          "the head of its panel above", all(
              block is not None and heads[lower].band is block.band and heads[lower].isAncestorOf(block.band)
              and not block.band.isVisible() and not block.band_shown and block.band.state == band_words.REST
              and heads[upper].band is None and not heads[lower].by.isVisible()
              for block, (upper, lower) in zip(blocks, pairs)),
          [(block and block.band.state, heads[lower] and heads[lower].band is (block and block.band),
            block and block.band.isVisible(), heads[upper] and heads[upper].band)
           for block, (upper, lower) in zip(blocks, pairs)])
    listed = row_id(empty[1], "List")
    lent = board._lent.get(listed)
    # The zones folded such a tile to one line; the page keeps its place, its control says why
    check("a widget with nothing to show keeps its tile, of the size of its kind, and says why",
          lent is not None and not lent.folded and lent.control.isVisible()
          and (board.shown_cells.get(listed) or (0, 0))[2:] == size_of("results")
          and until(lambda: lent.control.note.isVisible() and bool(lent.control.note.text()), 10),
          lent and (lent.folded, board.shown_cells.get(listed), lent.control.note.text()))
    # The buttons of the margin of each duo (what is done on the map with its choice) in a row in the head of the
    # panel that holds it, the half that explores (6f): the same ones as in the dock, beside its name, the head as
    # high as without them (as high as its line: the sheets of the dock make it more than ``least_of(HEAD)``), one
    # row higher at most when they go under its name; none in the head of the panel below, no column of buttons
    least = least_of(HEAD)[1]

    def bare_rows(head):
        """The rows of a head without the buttons of its margin: under its name they take their height and
        ``BELOW_GAP``; beside it, what they are higher than the rest of its line."""
        margin, need = head.margin, head.need()
        if head.below.indexOf(margin) >= 0:
            need -= margin.height() + BELOW_GAP
        else:
            line = max([item.sizeHint().height() for item in map(head._row.itemAt, range(head._row.count()))
                        if item.layout() is not head.inline and not item.isEmpty()] or [0])
            need -= max(0, margin.height() - line)
        return max(least, math.ceil((need + GAP) / ROW))

    margins = {upper: (modules.tab(upper[len("module_"):]).actions, modules.tab(lower[len("module_"):]).actions)
               for upper, lower in pairs}
    check("on its page, the buttons of the margin of each duo in a row in the head of its panel above, beside its "
          "name, the head no higher; none below", bool(margins) and all(
              heads[upper].margin is above and heads[upper].inline.indexOf(above) >= 0 and above.isVisible()
              and above.width() > above.height() and above.buttons["zoom"].isVisible()
              and above.buttons["zoom"].height() == above.height() and above.buttons["more"].isVisible()
              and (board.shown_cells.get(head_of(upper)) or (0, 0, 0, 0))[3] == bare_rows(heads[upper])
              and not below.isVisible()
              and not above.room.isVisible() and not below.room.isVisible()
              for upper, (above, below) in margins.items()),
          {upper: (above.isVisible(), above.size(), heads[upper].inline.indexOf(above), board.shown_cells.get(
              head_of(upper)), bare_rows(heads[upper]) if heads[upper].margin is not None else None, below.isVisible())
           for upper, (above, below) in margins.items()})
    zoom = margins[pairs[0][0]][0].buttons["zoom"]
    check("the buttons of a head say what they do, as in the dock", zoom.isEnabled() and bool(zoom.toolTip())
          and zoom.accessibleName() == zoom.toolTip(), (zoom.isEnabled(), zoom.toolTip()))
    # « Edit the page » (6f): the buttons of each head greyed as the controls of the tiles, in view, the head as high;
    # « Done » gives them back. Here, where panels above hold them: the page of ``edit_checks`` has none
    rows = {upper: board.shown_cells.get(head_of(upper)) for upper in margins}
    holder.more_button.click()
    menu = holder.more_button.findChild(QMenu, "menu_panels_window_more")
    edit = next((action for action in (menu.actions() if menu else []) if action.objectName()
                 == "action_panels_window_edit"), None)
    if check("the banner offers to edit the page of the duos", edit is not None and edit.isEnabled()):
        edit.trigger()
        menu.close()
        settle(800)
        check("edited, the buttons of the margin of each duo greyed in the head of its panel above, in view, the head "
              "as high", board.editing and all(
                  heads[upper].margin is above and above.isVisible() and not above.isEnabled()
                  and board.shown_cells.get(head_of(upper)) == rows[upper]
                  for upper, (above, _below) in margins.items()),
              {upper: (above.isVisible(), above.isEnabled(), board.shown_cells.get(head_of(upper)), rows[upper])
               for upper, (above, _below) in margins.items()})
        holder.edit_button.click()  # « Done »
        settle(600)
        check("Done: the buttons of the heads usable again, where they were", not board.editing and all(
            heads[upper].margin is above and above.isVisible() and above.isEnabled()
            and heads[upper].inline.indexOf(above) >= 0 for upper, (above, _below) in margins.items()),
            {upper: (above.isVisible(), above.isEnabled()) for upper, (above, _below) in margins.items()})
    elif menu is not None:
        menu.close()
    check("1600 px: every widget of the page whole in its tile", not cut(), cut())
    shot("30_blocks_1600.png")

    # The "⋯" of a tile and of a head: the commands of their panel, then the menu of its chip; a head brings its panel
    # back to the dock.
    commands = ["action_panels_window_" + name for name in ("filter", "unfilter", "undo", "redo", "reset")]
    spread = row_id(lively[1], "Spread")
    menu = board.menu(pairs[0][1], board._lent.get(spread))
    tile_actions = [action.objectName() for action in menu.actions()]
    menu.deleteLater()
    menu = board.menu(pairs[0][1])
    head_actions = [action.objectName() for action in menu.actions()]
    menu.deleteLater()
    check("the ⋯ of a tile: the commands of its panel, then the menu of its chip; not the way back of a head",
          spread in board._lent and all(name in tile_actions for name in commands)
          and "action_section_attach" in tile_actions and "action_panels_window_back" not in tile_actions
          and tile_actions.index(commands[-1]) < tile_actions.index("action_section_attach"), tile_actions)
    check("the ⋯ of a head: the commands of its panel, « Bring back to the dock », then the menu of its chip",
          all(name in head_actions for name in commands) and "action_section_attach" in head_actions
          and head_actions.index(commands[-1]) < head_actions.index("action_panels_window_back")
          < head_actions.index("action_section_attach"), head_actions)

    holder.resize(900, 800)
    settle(1000)
    check("900 px: the page in six columns, nothing across, nothing on another, every widget whole",
          board.active and page_said(board) == (6, False, [], []) and not cut(), (page_said(board), cut()))
    shot("31_blocks_900.png")
    # Four panels in 1000 px (review of 19/12/2026): the lists and the ranges lent to the zones were cut under the
    # edge of a block narrower than they need
    panels.to_window(keys[0])
    holder.resize(1000, 800)
    settle(1500)
    check("four blocks in 1000 px: each widget of the page whole in its tile, nothing across",
          board.active and len(holder.block_names()) == 4 and not cut() and not page_said(board)[1],
          (holder.block_names(), cut(), page_said(board)))
    shot("31b_four_blocks_1000.png")
    back = board.head(keys[0]).back if board.head(keys[0]) is not None else None
    require("the head of a panel has its way back to the dock", back is not None)
    back.click()
    settle(600)
    check("its way back: the panel in the dock again, its head off the page", keys[0] not in panels.windowed()
          and board.head(keys[0]) is None and head_of(keys[0]) not in board.shown_cells, panels.windowed())
    holder.resize(1600, 900)
    settle(800)
    QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    settle(1200)
    window_map = holder.window_map
    cell = board.shown_cells.get("map")
    check("the map, a tile of the page at its top right, on no other, every widget whole",
          holder.map_on_page() and window_map.isVisible() and cell is not None
          and cell[0] + cell[2] == board.shown_columns and cell[1] == 0 and not page_said(board)[3] and not cut(),
          (cell, page_said(board), cut()))
    shot("32_blocks_map.png")

    # Columns: the blocks.
    holder.layout_buttons["columns"].click()
    settle(1200)
    check("in columns, each duo is one block: its panel above, its band back between them (out of sight at rest), "
          "its panel below",
          not board.active and all(
              block is not None and block is holder.block_of(lower) and block.keys() == [upper, lower]
              and block.halves.indexOf(holder.column(upper)) < block.halves.indexOf(block.band_slot)
              < block.halves.indexOf(holder.column(lower)) and block.band_slot.isAncestorOf(block.band)
              and not block.band.isVisible() and not block.band_slot.isVisible()
              and block.band.state == band_words.REST
              for block, (upper, lower) in zip(blocks, pairs)),
          [block and (block.keys(), block.band_slot.isAncestorOf(block.band), block.band.isVisible())
           for block in blocks])
    check("in columns, the map in the middle of the blocks: half the room, unless the blocks of both sides need more",
          window_map.isVisible() and holder.map_in_row() and map_row(holder) == map_middle(holder)
          and abs(window_map.width() - map_given(holder)) <= 2 and given_way(),
          (map_row(holder), window_map.width(), map_given(holder), [block.width() for block in blocks],
           splitter_said(holder)))
    shot("32b_blocks_map_columns.png")
    QTest.mouseClick(holder.map_button, Qt.MouseButton.LeftButton)
    settle(800)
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
    tops = [block.upper for block in blocks]
    check("the half above of each duo shows what chooses whole, nothing under its edge", all(
        top.area.verticalScrollBar().maximum() == 0 and top.height() >= top.need() for top in tops),
        [(top.height(), top.need(), top.area.verticalScrollBar().maximum()) for top in tops])
    margins = {block.name: [modules.tab(key[len("module_"):]).actions.isVisible() for key in block.keys()]
               for block in blocks}
    check("in columns, one column of buttons at most per block, never in the panel below",
          all(not shown[1] for shown in margins.values()), margins)
    shot("35_blocks_columns.png")
    holder.resize(900, 800)
    settle(1000)
    room = holder.columns_scroll.viewport().width()
    check("900 px in columns: the blocks give way to fit or scroll across, none narrower than what it shows",
          not board.active and given_way(), ([block.width() for block in blocks], holder.splitter.width(), room))
    holder.resize(1600, 900)
    settle(1000)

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

    # On its page again: the band of each duo back in the head of its panel below.
    holder.layout_buttons["grid"].click()
    settle(1000)
    check("on its page again, the band of each duo in the head of its panel below", board.active and all(
        board.head(lower) is not None and board.head(lower).band is block.band
        and board.head(lower).isAncestorOf(block.band) and not block.band.isVisible()
        for block, (_upper, lower) in zip(blocks, pairs)), [board.head(lower) and board.head(lower).band
                                                             for _upper, lower in pairs])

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
    check("the choice brings the band under the name of its panel; the other block keeps its name alone",
          until(lambda: band.isVisible(), 5) and blocks[0].band_shown and not other.isVisible()
          and not blocks[2].band_shown, (band.isVisible(), blocks[0].band_shown, other.isVisible()))
    shot("36_band_chosen.png")
    other._clear.click()
    settle(800)
    check("its « Clear » leaves the choice of the first block waiting", band.state == band_words.CHOSEN
          and bool(band.criteria()), (band.state, band.criteria()))
    board.refresh_banner()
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
    menu = board.menu(pairs[0][1])  # the "⋯" of the head of its panel below: the duo back in the dock, open there
    back = next((action for action in menu.actions() if action.objectName() == "action_panels_window_back"), None)
    require("the ⋯ of a head brings its panel back to the dock", back is not None,
            [action.objectName() for action in menu.actions()])
    back.trigger()
    menu.deleteLater()
    settle(800)
    check("« Bring back to the dock » of a head: its duo with it",
          not any(key in panels.windowed() for key in pairs[0]), panels.windowed())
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
    board.refresh_banner()  # Filter is on once something waits for it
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
    board.refresh_banner()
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
    names = ("project", "modules", "holder", "board", "shot", "filters", "counter", "pie", "mixed", "row_id")
    project, modules, holder, board, shot, filters, counter, pie, mixed, row_id = (scope[name] for name in names)
    layer = project.mapLayersByName("places")[0]  # the one of the project opened last
    tiles = arranged(board, "tiles")
    subset = layer.subsetString()
    panels, lender = scope["dock"]._fm_panels, board.lenders()[0]
    check("what holds the two tabs takes no room from the dashboard", holder.stack.geometry() == holder.pages.rect(),
          (holder.stack.geometry(), holder.pages.rect()))
    check("the page shows its panels", board.in_view(lender) is True)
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
    # What it shows, out of what its file holds without the filter of the panels (« 12 of 48 »): both read here
    whole = layer.clone()
    whole.setSubsetString("")
    shown, total = (number_text(sum(1 for _feature in one.getFeatures())) for one in (layer, whole))
    figure = QCoreApplication.translate("SectionPanels", "{count} of {total}").format(count=shown, total=total) \
        if subset else shown
    check("the layer they read is one card, with its features and the fields read", card is not None
          and list(drawn.cards) == [layer.id()] and card.name.text() == layer.name()
          and card.figure.text() == figure and {"type", "old"} <= set(card.fields),
          (list(drawn.cards), figure, card and (card.figure.text(), sorted(card.fields))))
    # Edited from the map (Relations A2): the « ⋯ » of each panel and its menu, the « + » of each field it reads
    menu = page.panel_menu(filters)
    entries = menu and [action.objectName() or action.menu().objectName() for action in menu.actions()]
    check("each panel has its « ⋯ », whose menu renames it, opens it with another and adds a widget to it",
          sorted(drawn.band_more) == sorted(drawn.band_labels) and entries is not None
          and {"action_relations_panel_rename", "menu_relations_panel_mates", "action_relations_panel_add_widget"}
          <= set(entries), (sorted(drawn.band_more), entries))
    if menu is not None:
        menu.deleteLater()
    check("each field read has its « + »: a widget on it", card is not None and sorted(card.adds) == sorted(
        card.fields), card and (sorted(card.adds), sorted(card.fields)))
    # Point 13 (23/12/2026): the tooltip of a widget promises a free place of the map only where its drop makes a panel
    tips = {key: button.toolTip() for key, button in drawn.node_buttons.items()}
    inside = [key for key in tips if page.in_window(*key)]
    check("a widget of a panel of the window says in its tooltip that it goes to another panel, no free place",
          bool(inside) and all(tips[key].endswith("\nDrag it to another panel.") and "free place" not in tips[key]
                               for key in inside), [(key, tips[key]) for key in inside][:2])
    check("a widget of a panel of the dock still promises a free place, as its drop makes a panel", all(
        "to a free place of the map to make a panel of its own." in tips[key] for key in tips if key not in inside),
        [(key, tips[key]) for key in tips if key not in inside][:2])
    check("what the tooltip promises is what the drop does", all(
        page.drops_free(*key) == (key not in inside) for key in tips), inside)
    check("one layer: no link", not drawn.pills and not drawn.plan.bonds)
    check("the padding of the frames of the dock does not reach the map", page.geometry() == holder.pages.rect()
          and page.area.contentsRect() == page.area.rect() and card.contentsRect().adjusted(-1, -1, 1, 1) == card.rect()
          and card.name.contentsRect() == card.name.rect() and page.title.contentsRect() == page.title.rect(),
          (page.geometry(), holder.pages.rect(), page.area.contentsRect(), card.contentsRect(), card.rect()))
    check("under the map, the page shows no panel: nothing is read for them", board.active
          and board.in_view(lender) is False)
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
          and holder.stack.isVisible() and board.in_view(lender) is True, holder.tab())
    QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
    settle(500)
    check("the map comes back with the widget that was clicked", holder.tab() == "relations"
          and drawn.focus() is not None and drawn.focus().row == chosen[1], drawn.focus())
    # The « + » of a field on the count, which only reads: it explores from then on, which the map says; put back
    from filter_mate.core.modules import roles
    editor = scope["dock"]._fm_layout_editor

    def counted():
        return next(module for module in modules.modules() if module["id"] == counter)
    before = [row["id"] for row in counted()["rows"]]
    role_said = QCoreApplication.translate("SectionPanels", "This panel explores now: its new widget chooses features.")
    QTest.mouseClick(drawn.node_buttons[shown], Qt.MouseButton.LeftButton)
    settle(300)
    now = drawn.cards.get(layer.id())  # the card as the map draws it now
    plus = now.adds.get("type") if now is not None else None  # several types shown: one to choose
    check("the count only reads before", roles.role(counted()) == roles.READ and plus is not None,
          (roles.role(counted()), now and sorted(now.adds)))
    if plus is not None:
        QTest.mouseClick(plus, Qt.MouseButton.LeftButton)
        settle(800)
        check("its « + » on a field: a widget that chooses, and the map says the count explores now",
              roles.role(counted()) == roles.EXPLORE and page.words.text().endswith(role_said),
              (roles.role(counted()), page.title.text(), page.words.text()))
        while editor.editing and editor.history.undo_stack:
            editor.undo()
            settle(200)
        if editor.editing:
            editor.finish()
        settle(800)
        check("undone, the count reads again with its widgets as they were", roles.role(counted()) == roles.READ
              and [row["id"] for row in counted()["rows"]] == before and not editor.editing,
              ([row["id"] for row in counted()["rows"]], before, editor.editing))
        if holder.tab() != "relations":
            QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
            settle(500)
    drawn.click(None)
    QTest.mouseClick(holder.tab_buttons["dashboard"], Qt.MouseButton.LeftButton)
    settle(800)
    check("back on the dashboard, the page is as it was", holder.tab() == "dashboard" and board.active
          and holder.shows_board() and holder.stack.isVisible() and not page.isVisible()
          and arranged(board, "tiles") == tiles, holder.tab())
    check("with the actions of the banner and the choice of the layout", not holder.legend.isVisible()
          and all(button.isVisible() for button in banner.values()) and holder.notes.isVisible()
          and all(button.isVisible() for button in holder.layout_buttons.values()) and holder.more_button.isVisible())
    moved_checks(scope, layer)


def moved_checks(scope, layer):
    """Follow-up of lot 6 (23/12/2026): a widget that chooses, moved from the map out of any session between two
    panels of the dock that apply by themselves. The one it left takes its condition back, the one it went to writes
    it; before, the condition stayed with the panel it left, and nothing there took it back. Both panels go after;
    a step that cannot be had is said and the bench goes on."""
    modules, holder, tick, done, stored, row_id, control = (
        scope[name] for name in ("modules", "holder", "tick", "done", "stored", "row_id", "control"))
    page = holder.relations
    was, before = modules.direct()[1], layer.subsetString()  # (its panels, whether it is on)
    modules.set_direct(True)  # every panel applies by itself
    giver = modules.create("Giver", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="All"))
    # Not « old » nor « type »: the other panels keep one value of each on the layer by now
    modules.save_widget(giver, dict(kind="values", layer=layer.id(), field="stars", title="Stars"))
    taker = modules.create("Taker", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="Some"))
    settle(1500)

    def holds(module_id):
        """A condition on « stars » among those the panel applied (not in what the other panels left, its base)."""
        applied = (stored(module_id) or {}).get("applied") or {}
        return any('"stars"' in condition for held in applied.values() for condition in held.get("conditions", ()))
    try:
        off = tuple(control(giver, "Stars").widget["values"][:2])
        tick(giver, "Stars", off, False)  # two of the places put aside: the panel filters by itself
        if not check("the panel that gives filters by itself", until(lambda: done() and holds(giver), 30),
                     (layer.subsetString()[:300], stored(giver).get("applied"))):
            return
        QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
        settle(800)
        page.refresh()
        settle(500)
        key = (giver, row_id(giver, "Stars"))
        if not check("the widget that gives is on the map", key in page.map.node_buttons,
                     sorted(page.map.node_buttons)):
            return
        page.move(key, taker)  # « Move to ▸ » from the map, out of any session: both panels are in the dock
        settle(300)
        check("moved out of any session, the panel it left takes its condition back and the other writes it",
              until(lambda: done() and not holds(giver) and holds(taker), 30) and '"stars"' in layer.subsetString(),
              (stored(giver).get("applied"), stored(taker).get("applied"), layer.subsetString()[:300]))
        if any(row["title"] == "Stars" for row in stored(taker)["rows"]):
            tick(taker, "Stars", off, True)  # everything kept again
            until(lambda: done() and not holds(taker), 30)
    finally:
        for module_id in (giver, taker):
            modules.delete(module_id)
            settle(500)
        modules.set_direct(was)
        until(done, 30)
        QTest.mouseClick(holder.tab_buttons["dashboard"], Qt.MouseButton.LeftButton)
        settle(800)
    check("the two panels gone, the layer has its filter of before", layer.subsetString() == before,
          (layer.subsetString()[:300], before[:300]))


def review_checks(scope):
    """Ctrl+Z and Ctrl+Y with the keyboard in a control lent to the page act on its panel, and on no other; a tile
    dragged by its name outside the edit of the page moves nothing; a click on the chip of a panel of the window
    brings it in front."""
    (holder, board, mixed, m_key, panels, sections, dock, stored, count, counter, filters, pie, done,
     row_id) = (scope[name] for name in ("holder", "board", "mixed", "m_key", "panels", "sections", "dock", "stored",
                                         "count", "counter", "filters", "pie", "done", "row_id"))
    others = {module_id: (stored(module_id) or {}).get("applied") for module_id in (filters, counter, pie)}
    layer = scope["layer"]

    def written():
        """Whether the layer holds the condition of the panel. Its count does not tell: undone, the choice waits
        again and the figures still say what Filter would give (« 12 of 48 »)."""
        return '"old"' in layer.subsetString()

    lent = board._lent[row_id(mixed, "Old ones")].control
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
        if real:  # the same from the tile of the filter: Qt hands its focus on when it is disabled
            frame = board._lent[row_id(mixed, "Old ones")].frame
            frame.setFocus()
            settle(300)
            for shortcut, kept in ((dock._on_undo_shortcut, False), (dock._on_redo_shortcut, True)):
                shortcut()
                check("from the tile of a filter too, " + ("Ctrl+Y" if kept else "Ctrl+Z"), until(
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

    # Outside the edit of the page (« Edit the page », ``edit_checks``) nothing moves: a tile pressed and dragged by
    # its name onto another stays where it is, the keyboard stays QGIS's, the page keeps nothing.
    cells = dict(board.shown_cells)
    tiles = arranged(board, "tiles", m_key)
    first, second = (board.tile(row) for row in tiles[:2])
    start = first.title.geometry().center()
    target = first.mapFrom(first.parentWidget(), second.geometry().center())
    for kind, place, button, buttons in (
            (QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, start + QPoint(20, 0), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseMove, target, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, target, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(first, QMouseEvent(kind, QPointF(place), QPointF(first.mapToGlobal(place)), button,
                                                  buttons, Qt.KeyboardModifier.NoModifier))
        settle(150)
    check("outside the edit, a tile dragged by its name onto another moves nothing, the keyboard stays where it was",
          board.shown_cells == cells and arranged(board, "tiles", m_key) == tiles and not holder.grid_items
          and QWidget.keyboardGrabber() is None, (tiles, arranged(board, "tiles", m_key), holder.grid_items))

    # The chip of a panel of the window: a click brings the window in front; a section opened by the program not.
    asked = []
    holder.bring_forward = lambda: asked.append("front")
    try:
        check("a panel shown on the page is open", sections.is_open(m_key))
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
    """What the page starts from and what it keeps: the tiles a project of before kept in zones, as sizes of the page,
    in their order; a page set, followed, kept with the project, read again, a widget added to it; reset."""
    from filter_mate.core.modules import window_grid
    project, project_path, modules, panels, window, row_id, mixed, filters, shot = (scope[name] for name in (
        "project", "project_path", "modules", "panels", "window", "row_id", "mixed", "filters", "shot"))
    holder, board = scope["holder"], scope["board"]
    m_key = "module_" + mixed
    layer = project.mapLayersByName("places")[0]
    # A second chart in the mixed panel: a pie, that draws larger in a taller tile (bars do not)
    modules.save_widget(mixed, dict(kind="chart", layer=layer.id(), field="type", shape="pie", title="Spread"))
    settle(1200)
    bars, spread = row_id(mixed, "Bars"), row_id(mixed, "Spread")
    holder.resize(WIDE, 720)
    settle(1000)
    tiles = arranged(board, "tiles", m_key)
    check("with nothing set, the page lays itself out: the chart added after the other, of the size of its kind",
          not holder.grid_items and board.shown_columns == 12 and tiles == [bars, spread]
          and (board.shown_cells.get(spread) or (0, 0))[2:] == window_grid.size_of("chart"),
          (tiles, board.shown_cells.get(spread)))
    # The rows of a tile came from its kind alone: a figure cut at half its height, a drop-down list in a tile of
    # twelve rows, a chart of four bars in a tile half empty (22/12/2026, the first captures of the page).
    fitted = {name: (lent.kind, lent.frame.room(lent.frame.height()) - lent.natural, lent.grows)
              for name, lent in board._lent.items() if not lent.folded}
    check("with nothing set, a tile is as high as what it holds: nothing cut, no row more than it needs",
          bool(fitted) and all(left >= 0 and (grows or left < window_grid.ROW)
                               for _kind, left, grows in fitted.values()),
          sorted(fitted.values(), key=str))
    figure = next((lent for lent in board._lent.values() if lent.frame.figure), None)
    held = QRect(figure.control.mapTo(figure.frame, QPoint(0, 0)), figure.control.size()) if figure else QRect()
    check("a figure shows its number whole in its tile", figure is not None
          and figure.control.height() >= figure.control.sizeHint().height() and figure.frame.rect().contains(held),
          figure and (held, figure.control.sizeHint().height(), figure.frame.rect()))

    # A project of before: its window in zones, the pie of the mixed panel three columns of its half wide and 336 px
    # high, the tiles of that half in another order. The page starts from them.
    require("the project is saved", project.write(project_path))
    layout = json.loads(project.readEntry("FilterMate", "ui_layout")[0])
    zoned_window = layout["window"]
    zoned_window.pop("grid", None)
    zoned_window["layout"] = "zones"
    zoned_window["zones"] = dict(zoned_window.get("zones") or {}, tiles={spread: {"span": 3, "height": 336}},
                                 order=[spread, bars])
    before = QgsProject()
    before.read(project_path)
    before.writeEntry("FilterMate", "ui_layout", json.dumps(layout))
    zones_path = str(WORK / "panels-window-zones.qgz")
    require("a project saved with its window in zones", before.write(zones_path))
    project.clear()
    settle(1500)
    require("that project opens", project.read(zones_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 4, 20)
    settle(1500)
    holder = window()
    board = holder.board
    holder.setGeometry(QRect(0, 0, WIDE, 720))
    settle(1200)
    zoned = window_grid.zone_sizes(holder.adjustments, {spread: "chart"}).get(spread)
    cell = board.shown_cells.get(spread)
    order = arranged(board, "tiles", m_key)
    chart = board._lent[spread].control.chart if spread in board._lent else None
    check("read, the window kept in zones opens on its page: the tile of the size it had there, in the order kept, "
          "its chart larger", holder.chosen_layout == "grid" and board.active and zoned == (9, 15)
          and cell is not None and cell[2:] == zoned and order == [spread, bars]
          and board.tile(spread).height() >= 336 and chart is not None and chart.offered > 0,
          (holder.chosen_layout, holder.adjustments, zoned, cell, order, chart is not None and chart.offered))
    shot("12_grid_from_zones.png")

    # A page set: two lists in each other's place, each of the size the other had (the page of 6d, read from the
    # project here).
    types, old_ones = row_id(filters, "Types"), row_id(mixed, "Old ones")
    page = dict(board.shown_cells)
    require("two lists on the page", types in page and old_ones in page, (page.get(types), page.get(old_ones)))
    page[types], page[old_ones] = page[old_ones], page[types]
    places = {name: board.tile(name).geometry() for name in (types, old_ones)}
    project.setDirty(False)
    holder.set_grid(window_grid.written(page), by_user=True)
    settle(800)
    check("a page set: the window follows it, the two lists in each other's place", holder.is_set()
          and board.shown_cells.get(types) == page[types] and board.shown_cells.get(old_ones) == page[old_ones]
          and board.tile(types).geometry() == places[old_ones] and board.tile(old_ones).geometry() == places[types],
          (board.shown_cells.get(types), page[types], board.tile(types).geometry(), places))
    kept = dict(holder.grid_items)
    check("kept with the window, not a change of the project to save",
          kept == window_grid.read(window_grid.written(page))
          and panels._window_memory.get("grid") == window_grid.written(kept) and not project.isDirty(),
          (panels._window_memory.get("grid"), project.isDirty()))
    shot("12_grid_set.png")
    require("the project is saved with its page", project.write(project_path))
    written = QgsProject()
    written.read(project_path)
    in_file = json.loads(written.readEntry("FilterMate", "ui_layout")[0] or "{}").get("window", {})
    check("the file holds the window on its page, the page as set", in_file.get("layout") == "grid"
          and window_grid.read(in_file.get("grid")) == kept, (in_file.get("layout"), in_file.get("grid")))
    project.clear()
    settle(1500)
    require("and opened again", project.read(project_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 4, 20)
    settle(1500)
    holder = window()
    board = holder.board
    holder.setGeometry(QRect(0, 0, WIDE, 720))
    settle(1200)
    check("read again: the page as set, the tile of the zones of its size", holder.grid_items == kept
          and board.active and board.shown_cells.get(types) == page[types]
          and board.shown_cells.get(old_ones) == page[old_ones]
          and (board.shown_cells.get(spread) or (0, 0))[2:] == zoned,
          (holder.grid_items == kept, board.shown_cells.get(types), board.shown_cells.get(spread)))

    holder, board = edit_checks(dict(scope, holder=holder, board=board, types=types))
    kept = dict(holder.grid_items)

    # A widget added to a page set: after the tiles of its panel; the page set stays as it was.
    layer = project.mapLayersByName("places")[0]  # the one of the project opened last
    modules.save_widget(mixed, dict(kind="stat", layer=layer.id(), aggregate="count", title="Kept count"))
    settle(1000)
    added = row_id(mixed, "Kept count")
    read = window_grid.by_panel(board.shown_cells)
    mates = [window_grid.head_of(m_key)] + [row for row, lent in board._lent.items()
                                            if lent.member == m_key and row != added]
    check("a widget added to a page set: a tile after those of its panel, the page set as it was",
          added in read and all(read.index(added) > read.index(mate) for mate in mates if mate in read)
          and holder.grid_items == kept and not page_said(board)[3], (read, mates, page_said(board)))
    modules.tab(mixed).widget_command.emit("remove", added)
    settle(1000)
    check("removed, its tile goes", added not in board.shown_cells and holder.grid_items == kept,
          sorted(board.shown_cells))

    # Automatic again from the banner: the page laid out by itself, without what the zones kept either.
    holder.more_button.click()
    menu = holder.more_button.findChild(QMenu, "menu_panels_window_more")
    reset = next((action for action in (menu.actions() if menu else []) if action.objectName()
                  == "action_panels_window_reset_layout"), None)
    require("the banner offers to reset the layout of the window", reset is not None and reset.isEnabled())
    reset.trigger()
    menu.close()
    settle(1000)
    check("reset: the page lays itself out again, the order and the sizes of the zones with it",
          not holder.grid_items and not holder.is_set() and holder.adjustments == {}
          and "grid" not in panels._window_memory and arranged(board, "tiles", m_key) == tiles
          and (board.shown_cells.get(spread) or (0, 0))[2:] == window_grid.size_of("chart"),
          (holder.grid_items, holder.adjustments, holder.map_width, arranged(board, "tiles", m_key),
           board.shown_cells.get(spread)))
    modules.tab(mixed)  # still there
    return board, holder


def mouse(*actions, seconds=20):
    """A real pointer does ``actions`` beside QGIS (x_mouse.py, the XTest extension of the X server: QGIS gets what a
    hand sends, the grab of the button included); the events of Qt are handled meanwhile."""
    process = subprocess.Popen(["python3", str(SOURCE / "filter_mate" / "tests" / "qgis_headless" / "x_mouse.py"),
                                *[str(action) for action in actions]])
    until(lambda: process.poll() is not None, seconds)
    settle(400)
    return process.poll() == 0


def at(widget, x=None, y=None):
    """The place of the screen of a point of ``widget`` (its centre by default)."""
    centre = widget.rect().center()
    point = widget.mapToGlobal(QPoint(centre.x() if x is None else x, centre.y() if y is None else y))
    return point.x(), point.y()


def drag(start, end, hold=0.3, before_release=()):
    """Press at ``start``, go to ``end`` step by step, wait, release."""
    return ["move", start[0], start[1], "sleep", 0.2, "down", 1, "sleep", 0.15, "drag", start[0] + 12, start[1],
            "drag", end[0], end[1], "sleep", hold, *before_release, "up", 1, "sleep", 0.3, "move", 5, 5, "sleep", 0.2]


def edit_checks(scope):
    """« Edit the page » (lot 6d), with a real pointer: a grip over each tile; a tile dragged lands where the rules of
    the grid say, a step undone and done again; an edge dragged sizes it, Alt+arrows move it; Escape in a drag keeps
    nothing; Done ends the edit; the page so set is kept with the project and read again."""
    from filter_mate.core.modules import window_grid
    project, project_path, panels, window, dock, shot = (scope[name] for name in (
        "project", "project_path", "panels", "window", "dock", "shot"))
    holder, board, name = scope["holder"], scope["board"], scope["types"]
    before = dict(holder.grid_items)
    check("outside the edit, no grip", not board.editing and not board._grips, sorted(board._grips))
    holder.more_button.click()
    menu = holder.more_button.findChild(QMenu, "menu_panels_window_more")
    edit = next((action for action in (menu.actions() if menu else []) if action.objectName()
                 == "action_panels_window_edit"), None)
    require("the menu of the banner offers to edit the page", edit is not None and edit.isEnabled())
    edit.trigger()
    menu.close()
    settle(800)
    check("edited: a grip over each tile, Done and the steps of the page in the banner, its ⋯ hidden",
          board.editing and set(board._grips) == set(board.shown_cells) and holder.edit_button.isVisible()
          and all(button.isVisible() for button in holder.edit_actions.values())
          and not holder.more_button.isVisible()
          and not any(button.isVisible() for button in holder.action_buttons.values()),
          (board.editing, sorted(set(board.shown_cells) - set(board._grips)), holder.edit_button.isVisible()))
    shot("13_grid_edit.png")
    editor = dock._fm_layout_editor
    check("the edit of the page is one session of the panels of the window: the page stays, no bar in the dock",
          editor.editing and editor.edits_window() and board.active and holder.shows_board()
          and not editor.toolbar.isVisible()
          and all(editor.is_editing(key) for key in holder.members),
          (editor.editing, editor.edits_window(), board.active, editor.toolbar.isVisible()))
    # The panels of this page are alone and below (no « place » top): none holds a margin, as in the dock; each head
    # keeps the one of its panel, hidden. Each margin a panel holds, if any, is greyed and in view; the duos of
    # ``blocks_checks`` hold one each, and the freeze is checked there too
    held = [head.margin for key, head in board._heads.items() if head.margin is not None and head.margin.seated()
            and getattr(dock._fm_modules.tab(key[len("module_"):]), "holds_margin", lambda: False)()]
    margins = [margin for margin in held if margin.isVisible()]
    check("edited, the buttons of any margin in the heads greyed as the controls of the tiles, still in view (6f)",
          len(margins) == len(held) and not any(margin.isEnabled() for margin in margins),
          (len(held), [margin.isEnabled() for margin in margins]))

    # A real drag of the tile of a list by its grip, two columns aside on its row
    holder.raise_()
    holder.activateWindow()
    board.area.ensureWidgetVisible(board.tile(name), 0, 40)
    settle(500)
    start = dict(board.shown_cells)
    x, y, wide, high = start[name]
    across = min(2, window_grid.COLUMNS - x - wide) if x + wide < window_grid.COLUMNS else -min(2, x)
    require("the list has room to move aside", across != 0, start[name])
    step = window_grid.pitch(board.page_width())
    grip = board._grips[name]
    begin = at(grip, grip.width() // 2, min(20, grip.height() // 2))
    end = (begin[0] + round(across * step), begin[1])
    moved = window_grid.moved(start, name, x + across, y)
    check("the pointer drags the tile", mouse(*drag(begin, end)) and until(lambda: board.gesture is None, 10))
    settle(600)
    check("dragged by the pointer, the tile lands where the rules of the grid say, the page kept with the window",
          holder.grid_items.get(name) == moved[name] and board.shown_cells.get(name) == moved[name]
          and panels._window_memory.get("grid") == window_grid.written(holder.grid_items),
          (start[name], moved[name], holder.grid_items.get(name), board.shown_cells.get(name)))
    landed = dict(holder.grid_items)
    shot("13_grid_moved.png")

    # Ctrl+Z, Ctrl+Y: steps of the page while it is edited, not of a filter
    focus = QApplication.focusWidget
    QApplication.focusWidget = staticmethod(lambda: grip)  # no window manager to say where the keyboard is
    try:
        dock._on_undo_shortcut()
        settle(600)
        check("Ctrl+Z while the page is edited: the tile where it was", holder.grid_items == before
              and board.shown_cells.get(name) == start[name], (holder.grid_items.get(name), start[name]))
        dock._on_redo_shortcut()
        settle(600)
        check("Ctrl+Y: where it was dragged again", holder.grid_items == landed, holder.grid_items.get(name))
    finally:
        QApplication.focusWidget = focus

    # Its right edge dragged a column narrower or wider, as it has room
    board.area.ensureWidgetVisible(board.tile(name), 0, 40)
    settle(400)
    start = dict(board.shown_cells)
    x, y, wide, high = start[name]
    more = 1 if x + wide < window_grid.COLUMNS else -1
    grip = board._grips[name]
    edge = next((band for band in grip.edges if band.edges == 1), None)  # RIGHT
    require("the tile has a right edge", edge is not None)
    begin = at(edge)
    end = (begin[0] + round(more * step), begin[1])
    sized = window_grid.sized(start, name, wide + more, high, board.least(name))
    check("the pointer drags the edge", mouse(*drag(begin, end)) and until(lambda: board.gesture is None, 10))
    settle(600)
    check("its right edge dragged, the tile is a column " + ("wider" if more > 0 else "narrower"),
          holder.grid_items.get(name) == sized[name] and board.shown_cells.get(name) == sized[name],
          (start[name], sized[name], holder.grid_items.get(name)))

    # Alt+Left, Alt+Right on its grip: a column to the side and back
    grip = board._grips[name]
    start = dict(board.shown_cells)
    x = start[name][0]
    key, back = ((Qt.Key.Key_Left, Qt.Key.Key_Right) if x > 0 else (Qt.Key.Key_Right, Qt.Key.Key_Left))
    QTest.keyClick(grip, key, Qt.KeyboardModifier.AltModifier)
    settle(500)
    gone = (board.shown_cells.get(name) or (0,))[0]
    grip = board._grips.get(name, grip)
    QTest.keyClick(grip, back, Qt.KeyboardModifier.AltModifier)
    settle(500)
    check("Alt+arrows on its grip move it a column aside and back", gone == x + (-1 if x > 0 else 1)
          and board.shown_cells.get(name) == start[name], (x, gone, board.shown_cells.get(name)))

    # A click on its grip (no drag): its settings in the drawer beside the page, which keeps its twelve columns
    inline = dock._fm_modules._inline
    board.area.ensureWidgetVisible(board.tile(name), 0, 40)
    settle(400)
    grip = board._grips[name]
    spot = at(grip, grip.width() // 2, min(20, grip.height() // 2))
    mouse("move", spot[0], spot[1], "sleep", 0.2, "down", 1, "sleep", 0.15, "up", 1, "sleep", 0.3)
    form = inline.drawn()
    check("a click on the grip of a tile opens its settings in the drawer; the page keeps its columns and its grips",
          until(lambda: holder.drawer.isVisible() and inline.drawn() is not None, 10)
          and getattr(inline.drawn(), "_row_id", "") == name and board.shown_columns == 12
          and set(board._grips) == set(board.shown_cells) and board.tile(name).isVisible(),
          (holder.drawer.isVisible(), form is not None and form._row_id, board.shown_columns))
    shot("13_grid_drawer.png")
    holder.drawer.close_button.click()
    settle(600)
    check("its button closes the drawer, the page still edited", not holder.drawer.isVisible()
          and inline.drawn() is None and board.editing, (holder.drawer.isVisible(), board.editing))

    # Escape in a drag: nothing kept
    kept = dict(holder.grid_items)
    board.area.ensureWidgetVisible(board.tile(name), 0, 40)
    settle(400)
    grip = board._grips[name]
    begin = at(grip, grip.width() // 2, min(20, grip.height() // 2))
    far = (begin[0] - round(step) if start[name][0] > 0 else begin[0] + round(step), begin[1])
    mouse(*drag(begin, far, before_release=("key", "Escape", "sleep", 0.3)))
    settle(600)
    check("Escape in a drag: the tile back where it was, nothing kept", board.gesture is None
          and holder.grid_items == kept and board.shown_cells.get(name) == kept.get(name),
          (holder.grid_items.get(name), kept.get(name)))

    # Done: the edit over, the banner as before
    page = dict(holder.grid_items)
    holder.edit_button.click()
    settle(600)
    check("Done ends the edit and its session: no grip, the ⋯ of the banner back, the buttons of the heads usable",
          not editor.editing and not board.editing and not board._grips
          and not holder.edit_button.isVisible() and holder.more_button.isVisible()
          and not any(button.isVisible() for button in holder.edit_actions.values())
          and all(not sip.isdeleted(margin) and margin.seated() and margin.isVisible()
                                    and margin.isEnabled() for margin in margins),
          [(margin.seated(), margin.isVisible(), margin.isEnabled()) for margin in margins
           if not sip.isdeleted(margin)])

    # Kept with the project, read again
    require("the project is saved with the page edited", project.write(project_path))
    project.clear()
    settle(1500)
    require("and opened again", project.read(project_path))
    until(lambda: window() is not None and window().isVisible() and len(panels.windowed()) == 4, 20)
    settle(1500)
    holder = window()
    board = holder.board
    holder.setGeometry(QRect(0, 0, WIDE, 720))
    settle(1200)
    check("read again: the page as it was edited", holder.grid_items == page and board.shown_cells.get(name)
          == page[name] and not board.editing, (holder.grid_items.get(name), page.get(name)))
    return holder, board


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
    check("watchdog", False, "The recipe exceeded twelve minutes")
    os._exit(2)


QTimer.singleShot(12 * 60 * 1000, watchdog)  # the edit of the page, a loaded machine
QTimer.singleShot(0, run)
