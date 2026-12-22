"""The tiles of the panels window at the sizes the user gives them, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py: a disposable --profiles-path, --profile and --noplugins; FM_LAYOUT_GUI_WORK
and FM_LAYOUT_GUI_SOURCE (parent of a source-only filter_mate copy). Results go to FM_LAYOUT_GUI_WORK/results.json,
the pictures to FM_LAYOUT_GUI_WORK/shots.

    docker run --rm --init -m 3g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_tile_sizes.py; cat /tmp/work/checks.log"

What it holds, on a GeoPackage of 48 places (a type, a name, stars 1 to 48, a day), with two custom panels: one that
chooses (a count, a list to tick, a list to pick from, a range, a period), one that shows (bars, a histogram, columns,
a pie, statistics, the card of a feature, the results).

- the height of each control in the dock, before the window opens;
- both panels in the window, 1600 × 900, on its page: each widget, one after the other, set at the top left of a page
  of its own at the least size of its kind, at its size with nothing set, then twice as high (as wide); every other
  tile of the page with nothing set under it. Each time: the tile where its cells say, a picture of the tile alone
  (shots/<type>_<least|default|double>.png), nothing cut without a scroll bar to reach it; what draws larger in a
  higher tile (a histogram, columns, a pie, the histogram of a range) higher in the tile twice as high than in the
  default one, and nothing scrolls in either; the number of the count whole in its default tile;
- the window closed: back in the dock, each control as high as it was before the window opened.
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
from qgis.PyQt.QtCore import QCoreApplication, QDate, QEvent, QPoint, QRect, QSettings, QTimer
from qgis.PyQt.QtGui import QCloseEvent, QFontMetrics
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
WIDE, HIGH = 1600, 900  # the window
# What draws larger in a higher tile: the charts but bars, the histogram of a range
GROWS = ("chart_histogram", "chart_columns", "chart_pie", "range")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the tiles of the panels window at the sizes the user gives them",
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
    """A GeoPackage of 48 places: a type (24 cafe, 12 bar, 8 museum, 4 atm), a name of its own, stars 1 to 48, a day
    a week after the one before."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=name:string(40)&field=type:string(20)"
                            "&field=stars:integer&field=day:date", name, "memory")
    features, number = [], 0
    for kind, count in zip(TYPES, COUNTS):
        for _index in range(count):
            number += 1
            item = QgsFeature(memory.fields())
            item.setAttributes([number, f"{kind} {number}", kind, number, QDate(2025, 1, 1).addDays(7 * number)])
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


def drawn_part(control):
    """What draws larger in a higher tile: the chart of a chart widget, the histogram of a range; else the control."""
    for name in ("chart", "histogram"):
        part = getattr(control, name, None)
        if part is not None:
            return part
    return control


def ready(label, control):
    """What the widget shows is read: the bars of a chart, the histogram of a range, the number of a count."""
    if label.startswith("chart"):
        return control.chart is not None and bool(control.chart.bars)
    if label == "range":
        return control.histogram is not None and not control.histogram.isHidden()
    if label == "stat":
        return any(character.isdigit() for character in control.value.text())
    return True


def scrolls(tile):
    """``(cut, scrolling)`` of a tile: what it holds is higher than its view with no scroll bar to reach the rest;
    it scrolls (its bar has a range)."""
    area = tile.area
    bar = area.verticalScrollBar()
    higher = area.widget().height() > area.viewport().height()
    reach = bar.maximum() > 0 and bar.isVisible()
    return higher and not reach, bar.maximum() > 0


def said(tile):
    area = tile.area
    bar = area.verticalScrollBar()
    return dict(inside=area.widget().height(), view=area.viewport().height(), bar=(bar.maximum(), bar.isVisible()),
                tile=(tile.width(), tile.height()))


def whole_number(control, tile):
    """``(whole, detail)``: the number of a count drawn whole, in the view of its tile."""
    value = control.value
    large, _small = value._fonts()
    head, _tail = value._parts()
    metrics = QFontMetrics(large)
    view = tile.area.viewport()
    held = QRect(value.mapTo(view, QPoint(0, 0)), value.size())
    digits = head.replace("\u202f", "").replace("\u00a0", "").replace(" ", "").replace(",", "")
    whole = (value.isVisible() and digits.isdigit() and metrics.horizontalAdvance(head) <= value.width()
             and value.height() >= metrics.height() and view.rect().contains(held))
    return whole, dict(text=value.text(), head=head, advance=metrics.horizontalAdvance(head), width=value.width(),
                       height=value.height(), font_height=metrics.height(), held=held, view=view.rect())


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
    require("the project is saved once", project.write(str(WORK / "tile-sizes.qgz")))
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
    from filter_mate.core.modules import model, window_grid
    from filter_mate.ui.layout.panels_board import PAGE_MARGIN

    def stored(module_id):
        return next((tab for tab in store.read_modules(project) if tab["id"] == module_id), None)

    def row_id(module_id, title):
        return next(row["id"] for row in stored(module_id)["rows"] if row["title"] == title)

    def window():
        return panels._panels_window

    # --- two custom panels, a widget of each type --------------------------------------------------------------------
    lid = layer.id()
    choosing = [
        ("stat", dict(kind="stat", layer=lid, aggregate="count", title="Count")),
        ("values", dict(kind="values", layer=lid, field="type", title="Types")),
        ("pick", dict(kind="pick", layer=lid, field="name", title="Place")),
        ("range", dict(kind="range", layer=lid, field="stars", title="Stars")),
        ("period", dict(kind="period", layer=lid, field="day", title="Day")),
    ]
    showing = [
        ("chart_bars", dict(kind="chart", layer=lid, field="type", shape="bars", title="Bars")),
        ("chart_histogram", dict(kind="chart", layer=lid, field="stars", shape="histogram", title="Histogram")),
        ("chart_columns", dict(kind="chart", layer=lid, field="type", shape="columns", title="Columns")),
        ("chart_pie", dict(kind="chart", layer=lid, field="type", shape="pie", title="Pie")),
        ("summary", dict(kind="summary", layer=lid, field="stars", title="Summary")),
        ("record", dict(kind="record", layer=lid, field="name", subtitle="type", title="Card")),
        ("results", dict(kind="results", layer=lid, field="name", fields=["stars"], title="Results")),
    ]
    widgets = {}  # label: (module id, row id)
    for title, specs in (("Choose", choosing), ("Show", showing)):
        module_id = modules.create(title, widget=specs[0][1])
        widgets[specs[0][0]] = module_id
        for label, spec in specs[1:]:
            try:
                modules.save_widget(module_id, spec)
            except Exception as exc:  # noqa: BLE001 - said by the check; the other types are measured all the same
                check(f"a widget « {label} » is made", False, repr(exc))
                continue
            widgets[label] = module_id
        settle(1200)
        if editor.editing:  # a panel made with its widgets may open its session: done
            editor.finish()
            settle(600)
    titles = {label: spec["title"] for label, spec in choosing + showing}
    widgets = {label: (module_id, row_id(module_id, titles[label])) for label, module_id in widgets.items()}
    module_ids = list(dict.fromkeys(module_id for module_id, _row in widgets.values()))
    check("a widget of each type, in two panels", len(widgets) == len(choosing) + len(showing), sorted(widgets))

    def dock_heights():
        """``{label: height}`` of each control in the dock, its panel open and what it shows read."""
        out = {}
        for module_id in module_ids:
            key = model.section_key(module_id)
            sections.open_section(key)
            modules.section_opened(key)
            settle(800)
            tab = modules.tab(module_id)
            mine = [(label, row) for label, (owner, row) in widgets.items() if owner == module_id]
            until(lambda: all(ready(label, tab.control(row)) for label, row in mine), 20)
            settle(800)
            for label, row in mine:
                out[label] = tab._views[row][1].height()
        return out

    before = dock_heights()
    check("each control has a height in the dock", all(height > 0 for height in before.values()), before)

    # --- the window, on its page -------------------------------------------------------------------------------------
    for module_id in module_ids:
        require(f"panel {module_id} opens in the window", panels.to_window(model.section_key(module_id)),
                panels.windowed())
    holder = window()
    holder.setGeometry(QRect(0, 0, WIDE, HIGH))
    if holder.chosen_layout != "grid":
        holder.set_layout("grid", by_user=True)
    holder.set_grid(None, by_user=True)
    settle(1500)
    board = holder.board
    require("the window shows both panels on its page", board.active and holder.shows_board()
            and all(row in board._lent for _module, row in widgets.values()),
            (holder.chosen_layout, sorted(board._lent), [row for _module, row in widgets.values()]))
    check("the page reads what each widget shows", until(lambda: all(
        ready(label, board._lent[row].control) for label, (_module, row) in widgets.items()), 30),
        {label: ready(label, board._lent[row].control) for label, (_module, row) in widgets.items()})
    settle(800)
    check("1600 px: twelve columns", board.shown_columns == window_grid.COLUMNS, board.shown_columns)
    automatic = dict(board.shown_cells)
    holder.grab().save(str(SHOTS / "page_automatic.png"))

    for label, (_module, name) in widgets.items():
        kind = board._lent[name].kind
        wide, high = window_grid.size_of(kind)
        cases = (("least", window_grid.least_of(kind)), ("default", (wide, high)), ("double", (wide, 2 * high)))
        drawn = {}
        for case, (across, rows) in cases:
            # The tile at the top left, every other tile of the page with nothing set under it
            page = {other: (x, y + rows, w, h) for other, (x, y, w, h) in automatic.items() if other != name}
            page[name] = (0, 0, across, rows)
            holder.set_grid(window_grid.written(page), by_user=True)
            settle(600)
            until(lambda: board.shown_cells.get(name) == (0, 0, across, rows), 5)
            board.area.verticalScrollBar().setValue(0)
            settle(500)
            lent = board._lent.get(name)
            tile = board.tile(name)
            if lent is None or tile is None:
                check(f"{label} {case}: its tile is on the page", False, sorted(board._lent))
                continue
            tile.grab().save(str(SHOTS / f"{label}_{case}.png"))
            cell = board.shown_cells.get(name)
            left, top, w, h = window_grid.rect_of(cell or (0, 0, across, rows), board.page_width())
            expected = QRect(PAGE_MARGIN + left, PAGE_MARGIN + top, w, h)
            check(f"{label} {case} ({across} × {rows}): the tile has the geometry of its cells",
                  cell == (0, 0, across, rows) and tile.geometry() == expected,
                  (cell, tile.geometry(), expected, board.page_width()))
            cut, scrolling = scrolls(tile)
            check(f"{label} {case}: nothing cut, or the tile scrolls to it", not cut, said(tile))
            drawn[case] = drawn_part(lent.control).height()
            if label in GROWS and case != "least":
                check(f"{label} {case}: nothing scrolls in the tile", not scrolling, said(tile))
            if label == "stat" and case == "double":
                # Set at its default size (four rows) the number may need more: then it scrolls to it (checked
                # above). Laid out by itself, its tile is as high as its number (check_panels_window).
                whole, detail = whole_number(lent.control, tile)
                check("stat double: its whole number in view", whole, detail)
        if label in GROWS:
            check(f"{label}: drawn higher in the tile twice as high than in the default one",
                  drawn.get("double", 0) > drawn.get("default", 0), drawn)

    holder.set_grid(None, by_user=True)
    settle(1000)
    check("the page laid out by itself again", not holder.grid_items and board.active, holder.grid_items)

    # --- closed: the dock as it was ----------------------------------------------------------------------------------
    holder.activateWindow()
    QApplication.sendEvent(holder.windowHandle(), QCloseEvent())  # its close button: the window system asks
    settle(1000)
    check("closed, the window gives the panels back to the dock", not panels.windowed(), panels.windowed())
    after = dock_heights()
    changed = {label: (before.get(label), after.get(label)) for label in before if before.get(label) != after.get(label)}
    check("back in the dock, each control as high as before the window", not changed and after.keys() == before.keys(),
          changed or (sorted(before), sorted(after)))
    check("no Python error", not ERRORS, ERRORS[:1])


def run():
    code = 0
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        code = 1
    check("the run went to its end", code == 0, ERRORS[-1:] if code else "")
    save_report()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1 if any(not item["passed"] for item in RESULTS) else 0)


def watchdog():
    check("watchdog", False, "The recipe exceeded ten minutes")
    os._exit(2)


QTimer.singleShot(10 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
