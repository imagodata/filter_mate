"""A long custom panel scrolled, in the complete plugin, run by QGIS with --code: 11 widgets, 3.5 times what the dock shows.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE):

    docker run --rm --init -m 4g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_panel_scroll.py; cat /tmp/work/checks.log"

The wheel is turned by the X server (XTest): Qt gives the focus to a field with a wheel policy only for a notch that
comes from the system, and hands only those on to the parent. One sent with QTest or sendEvent passes the checks of a
guard that lets every real one through.

What it holds:

- a notch over a number box, a list of the dock or a list of values that was not clicked scrolls the panel and
  changes nothing; once clicked, the field takes it; the same on the page of the panels window;
- what the panel says and « Reset all » are in view at the top, in the middle and at the bottom, below no widget that
  could be scrolled clear of them; a click on an error brings its row into view;
- in the middle, a widget above that grows or shrinks (a selection, an error, Reset all) moves nothing of what is
  looked at; at the top and at the bottom, the panel stays there;
- a layout session keeps the row looked at below its bar, on the way in and out; a form unfolded keeps its name in view;
- a panel detached, then brought back, shows the same row;
- at rest, its footer in view, nothing is laid out again;
- a shade at each edge beyond which there is more; a scroll bar of 8 px at least; the menu of the panel goes straight
  to a widget; on the page of the panels window, its tiles scroll down, under the scroll bar of the dock, on the
  background of the dock.
"""
import ctypes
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, QPoint, QRect, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QPushButton, QScrollArea, QWidget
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a long custom panel, scrolled",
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


_X = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X.XOpenDisplay.restype = ctypes.c_void_p
_X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
_XTEST.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
_XTEST.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
_DISPLAY = _X.XOpenDisplay(None)


def point(widget, place=None):
    at = widget.mapToGlobal(place or widget.rect().center())
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, at.x(), at.y(), 0)
    _X.XSync(_DISPLAY, 0)
    QTest.qWait(40)


def press(button):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, button, 1, 0)
    _XTEST.XTestFakeButtonEvent(_DISPLAY, button, 0, 0)
    _X.XSync(_DISPLAY, 0)
    QTest.qWait(80)


def wheel(widget, down=True, place=None):
    """A notch of the wheel of the mouse, the pointer over ``widget``."""
    point(widget, place)
    press(5 if down else 4)


def click(widget, place=None):
    point(widget, place)
    press(1)


def no_focus():
    widget = QApplication.focusWidget()
    if widget is not None:
        widget.clearFocus()
    settle(60)


def area_of(widget):
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    return parent


def seen(widget):
    return widget.isVisible() and widget.visibleRegion().boundingRect().height() >= widget.height() - 1


class Requests(QObject):
    """Counts the layout requests of the widget it watches."""
    number = 0

    def eventFilter(self, _watched, event):  # noqa: N802 - Qt override
        self.number += event.type() == QEvent.Type.LayoutRequest
        return False


def start():
    settings = QSettings()
    settings.setValue("FilterMate/discord_welcome_dismissed", True)
    settings.setValue("FilterMate/whats_new_seen", 99)
    settings.setValue("FilterMate/agent/starter_sources_offered", "1")
    stored = Path(QgsApplication.qgisSettingsDirPath()) / "FilterMate" / "config.json"
    stored.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads((SOURCE / "filter_mate/config/config.default.json").read_text(encoding="utf-8"))
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = False
    stored.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    layer = places()
    QgsProject.instance().addMapLayer(layer)
    QgsProject.instance().write(str(WORK / "project.qgz"))
    qgis.utils.updateAvailablePlugins()
    require("FilterMate loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("the dock is ready", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                       and plugin.app.dockwidget.widgets_initialized and idle()))
    qgis.utils.iface.mainWindow().resize(1500, 950)
    QTest.qWait(2500)
    return layer, plugin.app.dockwidget


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    layer, dock = start()
    modules, sections, editor, panels = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor, dock._fm_panels
    from filter_mate.adapters.modules import runner
    from filter_mate.core.modules import model

    def rest(wait=700):
        settle(wait)
        until(lambda: modules._feedback is None and not runner.pass_running() and not modules._auto and idle(), 30)
        settle(600)

    panel = None
    for widget in (dict(kind="values", field="type", title="Types"), dict(kind="range", field="stars", title="Stars"),
                   dict(kind="values", field="old", title="Old"), dict(kind="stat", aggregate="count", title="Count"),
                   dict(kind="chart", field="type", shape="pie", title="Pie"),
                   dict(kind="chart", field="type", title="Bars"), dict(kind="summary", field="stars", title="Stats"),
                   dict(kind="chart", field="stars", mode="histogram", title="Histogram"),
                   dict(kind="values", field="id", title="Ids"), dict(kind="chart", field="old", title="Bars old"),
                   dict(kind="stat", aggregate="mean", field="stars", title="Mean")):
        widget = dict(widget, layer=layer.id())
        if panel is None:
            modules.set_direct(True)  # « Filter directly » of the dock: the panel filters at each choice
            panel = modules.create("Big", widget=widget)
        else:
            modules.save_widget(panel, widget)
        settle(150)
    rest(2000)
    key = model.section_key(panel)
    sections.open_section(key)
    rest(1200)

    def tab():
        return modules.tab(panel)

    def ids():
        return {row["title"]: row["id"] for row in tab().widgets()}

    def control(title):
        return tab().control(ids()[title])

    def holder(title):
        return tab()._views[ids()[title]][3]

    def bar():
        return area_of(tab()).verticalScrollBar()

    def top(title):
        return holder(title).mapTo(area_of(tab()).viewport(), QPoint(0, 0)).y()

    def away():
        """The pointer out of the panel, no field in use."""
        _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, 500, 400, 0)
        _X.XSync(_DISPLAY, 0)
        no_focus()

    def go(where):
        away()
        bar().setValue({"top": 0, "middle": bar().maximum() // 2, "bottom": bar().maximum()}[where])
        settle(400)

    def first():
        return next(title for title in ids() if top(title) >= 0)

    require("the panel is at least twice what the dock shows",  # it has the whole dock: EXPLORING is not above it
            tab().height() >= 2 * area_of(tab()).viewport().height(),
            f"{tab().height()} for {area_of(tab()).viewport().height()}")

    # --- the wheel -----------------------------------------------------------------------
    dock.window().activateWindow()
    go("top")
    box = control("Stars").high
    value, place = box.value(), bar().value()
    wheel(box)
    check("a notch over a number never clicked scrolls the panel and leaves the number",
          box.value() == value and bar().value() > place and not box.hasFocus(),
          f"{value} -> {box.value()}, panel {place} -> {bar().value()}")
    rest()
    check("and filters nothing", layer.subsetString() == "", layer.subsetString())
    go("top")
    click(box, QPoint(12, box.height() // 2))
    place = bar().value()
    wheel(box)
    check("once clicked, the number takes the wheel", box.value() == value - 1 and bar().value() == place,
          f"{value} -> {box.value()}, panel {place} -> {bar().value()}")
    box.setValue(value)
    rest()
    tab().reset_button.click()
    rest()

    go("top")
    click(box, QPoint(12, box.height() // 2))
    used = box.hasFocus()
    for down in (True, True, True, False, False):  # away, and back under the pointer
        wheel(holder("Old") if seen(holder("Old")) else tab().keys, down)
    place = bar().value()
    wheel(box, down=False)
    check("clicked, then scrolled away, a number that comes back under the pointer leaves the wheel to the panel",
          used and box.value() == value and bar().value() < place,
          f"{value} -> {box.value()}, panel {place} -> {bar().value()}")

    go("top")
    field, values = control("Ids").field, control("Ids").values
    area_of(tab()).ensureWidgetVisible(field)
    settle(400)
    place, said = bar().value(), field.names()
    wheel(field, down=False)
    check("the field of a list of values lets the panel scroll", field.names() == said and bar().value() < place,
          f"panel {place} -> {bar().value()}, {len(said)} -> {len(field.names())}")
    area_of(tab()).ensureWidgetVisible(field)
    settle(400)
    place = bar().value()
    click(field, QPoint(20, field.height() // 2))
    settle(300)
    wheel(values.viewport())
    check("open, its list scrolls, not the panel", values.isVisible() and values.verticalScrollBar().value() > 0
          and bar().value() == place, (values.isVisible(), values.verticalScrollBar().value(), place, bar().value()))
    values.verticalScrollBar().setValue(0)
    field.hidePopup()
    settle(200)

    sections.open_section("filtering")
    settle(800)
    tried, changed, policies = 0, [], []
    for box in dock.findChildren(QWidget):
        if (not isinstance(box, (QComboBox, QAbstractSpinBox)) or not box.property("fm_wheel_guarded")
                or not box.isVisible() or not box.isEnabled() or box.visibleRegion().isEmpty()):
            continue
        away()

        def said(box=box):
            return box.currentIndex() if isinstance(box, QComboBox) else box.value()
        before = said()
        wheel(box)
        after = said()
        away()
        wheel(box, down=False)
        tried += 1
        if not before == after == said():
            changed.append((box.objectName(), before, after, said()))
        if box.focusPolicy() == Qt.FocusPolicy.WheelFocus:
            policies.append(box.objectName())
    check("the fields of the sections of FilterMate keep their value under the wheel", tried and not changed,
          f"{tried} tried, changed: {changed}, still take the focus: {policies}")
    sections.open_section(key)
    settle(900)

    # --- where it is: shades at the edges, the menu that goes to a widget -----------------------------------
    from filter_mate.ui.widgets.scroll_cues import CUES_NAME, ScrollCues

    def cues():
        return area_of(tab()).findChild(ScrollCues, CUES_NAME)

    def shades():
        made = cues()
        return None if made is None else (made.top.isVisible(), made.bottom.isVisible())

    for where, shown in (("top", (False, True)), ("middle", (True, True)), ("bottom", (True, False))):
        go(where)
        check(f"at the {where}, a shade at each edge beyond which there is more", shades() == shown, shades())
        dock.grab().save(str(SHOTS / f"cues_{where}.png"))
    width = bar().width()
    check("the scroll bar is wide enough to be taken with the mouse", width >= 8, width)
    tab().set_status("Changes to apply · click Filter", True)
    go("middle")
    viewport = area_of(tab()).viewport()
    over = tab().footer.mapTo(viewport, QPoint(0, 0)).y()
    check("over the footer, the bottom shade stays above it", cues().bottom.isVisible()
          and cues().bottom.geometry().bottom() < over and over < viewport.height(),
          f"shade {cues().bottom.geometry()}, footer at {over} of {viewport.height()}")
    dock.grab().save(str(SHOTS / "cues_footer.png"))
    tab().set_status("", False)
    rest()
    check("the right click on the scroll bar is its menu",
          bar().contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu, bar().contextMenuPolicy())
    go("top")
    dock.window().activateWindow()
    menu = panels.build_menu(key, dock)
    go_to = next((action for action in menu.actions() if action.objectName() == "action_section_go_to"), None)
    entries = [action for action in go_to.menu().actions() if action.objectName() == "action_scroll_to_row"] \
        if go_to is not None else []
    check("the menu of the panel goes to each of its widgets, by its name",
          [action.text() for action in entries] == list(ids()), [action.text() for action in entries])
    for title in ("Bars old", "Old"):
        next(action for action in entries if action.text() == title).trigger()
        settle(500)
        check(f"chosen, « {title} » shows from its name and has the keyboard, no field of it the wheel",
              seen(holder(title)) and (0 <= top(title) <= 12 or bar().value() == bar().maximum())
              and QApplication.focusWidget() is holder(title),
              f"top {top(title)}, focus {QApplication.focusWidget()}")
    no_focus()

    # --- what the panel says ----------------------------------------------------------------
    types = control("Types")
    types.values.item(0).setCheckState(Qt.CheckState.Unchecked)
    types.flush()
    rest()
    said = "The layer places cannot be filtered: the provider refused the expression."
    tab().set_status(said, True, cause=ids()["Types"])
    for where in ("top", "middle", "bottom"):
        go(where)
        check(f"at the {where}, the error and « Reset all » are in view",
              seen(tab()._status) and seen(tab().reset_button),
              f"status {tab()._status.visibleRegion().boundingRect()} of {tab()._status.rect()}, footer at "
              f"{tab().footer.geometry()}, room at {tab().footer.room.geometry()}")
        dock.grab().save(str(SHOTS / f"error_{where}.png"))
    check("its footer holds the words and the button, nothing else",
          [child for child in tab().footer.findChildren(QWidget) if child not in (tab()._status, tab().reset_button)]
          == [], [type(child).__name__ for child in tab().footer.findChildren(QWidget)])
    check("at the bottom, the last widget is whole above them",
          holder("Mean").mapTo(tab(), holder("Mean").rect().bottomLeft()).y() < tab().footer.y())
    click(tab()._status)
    settle(400)
    check("a click on the error brings its row into view", seen(holder("Types")), top("Types"))
    tab().set_status("word " * 120, True)
    settle(300)
    check("a long error takes three lines and is whole in its tooltip",
          tab()._status.height() <= 3 * tab()._status.fontMetrics().lineSpacing() + 1
          and tab()._status.toolTip() == "word " * 120 and tab().status()[0] == "word " * 120, tab()._status.height())
    dock.grab().save(str(SHOTS / "error_long.png"))
    tab().set_status("", False)
    tab().reset_button.click()
    rest()
    go("top")
    check("at rest, what the panel says is under its last row and covers none",
          tab().reset_button.isHidden() and (tab().footer.isHidden()  # the band over the splitter says it
                                             or tab().footer.y() == tab().footer.room.y()),
          f"{tab().status()} at {tab().footer.y()}, room at {tab().footer.room.y()}")

    # --- what changes above -----------------------------------------------------------------
    def untick():
        for index in range(1, control("Types").values.count()):
            control("Types").values.item(index).setCheckState(Qt.CheckState.Unchecked)
        control("Types").flush()

    def back():
        layer.removeSelection()
        tab().set_error(ids()["Types"], "")
        tab().reset_button.click()

    changes = (("values unticked", untick),
               ("a selection", lambda: layer.selectByIds([item.id() for item in layer.getFeatures()][:3])),
               ("an error of a widget above", lambda: tab().set_error(
                   ids()["Types"], "Its filter was replaced by the one of a later widget of this panel.")),
               ("« Reset all »", back))
    for label, change in changes:
        go("middle")
        title = first()
        before, heights = top(title), tab().height()
        change()
        rest()
        check(f"in the middle, {label}: what is looked at does not move", abs(top(title) - before) <= 1,
              f"{title} {before} -> {top(title)}, page {heights} -> {tab().height()}")
    for label, change in changes:
        go("bottom")
        change()
        rest()
        check(f"at the bottom, {label}: still at the bottom", bar().value() == bar().maximum(),
              f"{bar().value()} of {bar().maximum()}")
    for label, change in changes:
        go("top")
        change()
        rest()
        check(f"at the top, {label}: still at the top", bar().value() == 0, bar().value())

    go("middle")
    title, before = first(), top(first())
    tab().set_error(ids()["Types"], "Its filter was replaced by the one of a later widget of this panel.")
    QTest.qWait(30)
    wheel(holder(title))
    place = bar().value()
    settle(700)
    check("a notch right after a change is kept: the panel does not go back", bar().value() == place and
          top(title) < before, f"{place} -> {bar().value()}")
    tab().set_error(ids()["Types"], "")
    rest()

    # --- another section, a layout session ---------------------------------------------------
    go("middle")
    title, before = first(), top(first())
    sections.open_section("filtering")
    settle(700)
    sections.open_section(key)
    settle(900)
    check("another section and back: the same row at the same place", abs(top(title) - before) <= 1,
          f"{title} {before} -> {top(title)}")

    require("a layout session begins", editor.begin_panel(key))
    settle(1000)
    covered = editor.toolbar.height()
    check("in the session, the row looked at is in view, clear of its bar",
          covered <= top(title) + 1 and seen(holder(title)), f"{title} {before} -> {top(title)}, bar {covered}")
    dock.grab().save(str(SHOTS / "session.png"))
    for name in ("Histogram", "Pie", "Mean"):
        fold = holder(name).findChild(QWidget, "toolButton_module_row_fold_" + ids()[name].replace(".", "_"))
        bar().setValue(bar().value() + top(name) - editor.toolbar.height() - 40)
        settle(400)
        before = top(name)
        click(fold)
        settle(700)
        check(f"the settings of {name} unfolded by a click: its name is in view, clear of the bar",
              tab()._unfolded() == ids()[name] and editor.toolbar.height() - 1 <= top(name)
              <= area_of(tab()).viewport().height() - 30, f"{before} -> {top(name)}, bar {editor.toolbar.height()}")
        dock.grab().save(str(SHOTS / f"form_{name}.png"))
    tab().toggle_form(ids()["Mean"])
    settle(400)
    go("middle")  # the pointer out of the panel: the row under it would be the one held
    title = next(name for name in ids() if top(name) >= editor.toolbar.height())
    before = (top(title), bar().value(), bar().maximum())
    click(editor.finish_button)  # it had the keyboard, or a tool of a row: hidden, they hand it to the first field
    settle(1000)
    check("the session over, the row looked at is in view", not editor.editing and 0 <= top(title) + 1 and not
          holder(title).visibleRegion().isEmpty(), f"{title} {before} -> {top(title)}, {bar().value()} of {bar().maximum()}")

    # --- out of the dock and back ---------------------------------------------------------------
    def choose(name):
        menu = panels.build_menu(key, dock)
        next(action for action in menu.actions() if action.objectName() == name).trigger()
        rest(1200)

    go("middle")
    require("a second session begins", editor.begin_panel(key))
    settle(800)
    title = next(name for name in ids() if top(name) >= editor.toolbar.height())
    holder(title).findChild(QWidget, "toolButton_module_row_fold_" + ids()[title].replace(".", "_")).setFocus()
    before = (top(title), bar().value(), bar().maximum())
    editor.finish()
    settle(1000)
    check("ended from the keyboard of a row, the same", 0 <= top(title) + 1 and not
          holder(title).visibleRegion().isEmpty(),
          f"{title} {before} -> {top(title)}, {bar().value()} of {bar().maximum()}")

    go("middle")
    title, before = first(), top(first())
    choose("action_section_detach")
    check("in a panel of its own, it shows the same row", holder(title).isVisible()
          and (abs(top(title) - before) <= 1 or bar().value() == bar().maximum()),
          f"{title} {before} -> {top(title)}, {bar().value()} of {bar().maximum()}")
    go("middle")
    title, before = first(), top(first())
    choose("action_section_attach")
    check("back in the dock, the same row", abs(top(title) - before) <= 1 and bar().value() > 0,
          f"{title} {before} -> {top(title)}, {bar().value()} of {bar().maximum()}")
    choose("action_section_window")
    window = panels._panels_window
    window.setGeometry(QRect(0, 0, 1280, 420))  # the tiles of this panel ask for more: its page scrolls down
    settle(1500)
    board = window.board
    area = board.area  # the page of the window: down only, every widget of its panels a tile on it
    lent = next(item for item in board._lent.values() if getattr(item.control, "low", None) is not None)
    box, value = lent.control.low, lent.control.low.value()
    window.activateWindow()
    area.ensureWidgetVisible(box)
    no_focus()
    wheel(box, down=False)
    check("on the page of the window too, a notch over a number never clicked leaves it",
          board.active and box.value() == value, f"{value} -> {box.value()}")
    window.grab().save(str(SHOTS / "grid.png"))
    down = area.verticalScrollBar()
    last = max((item for item in board._lent.values() if item.member == key),
               key=lambda item: item.frame.geometry().bottom())
    down.setValue(down.maximum())
    settle(400)
    check("the page goes down to the last tile of the panel",
          down.maximum() > 0 and down.value() == down.maximum() and seen(last.frame),
          f"{down.value()} of {down.maximum()}, {last.row_id} seen: {seen(last.frame)}")
    window.grab().save(str(SHOTS / "grid_bottom.png"))
    away()
    # Over the margin of the page, at its right: no tile there
    wheel(area.viewport(), down=False, place=QPoint(area.viewport().width() - 4, 4))
    check("a notch over its page scrolls it back up", down.value() < down.maximum(),
          f"{down.value()} of {down.maximum()}")
    check("its scroll bar is drawn as in the dock", down.width() == width and down.isVisible(),
          f"{down.width()} for {width} in the dock")
    made = board.cues
    check("a shade says its page goes on below and above", made.top.isVisible() and made.bottom.isVisible(),
          (made.top.isVisible(), made.bottom.isVisible()))
    listed = [title for title, _tile in made.rows()]
    check("the menu of its scroll bar lists the tiles of the page", len(listed) == len(board._lent) and all(listed),
          f"{len(listed)} for {len(board._lent)}: {listed[:4]}")
    window.resize(1280, 720)
    settle(800)
    image = window.grab().toImage()
    view = area.viewport()
    grounds = {"widget_panels_window_page"}  # between the tiles, around them
    spot = next((QPoint(x, y) for y in range(view.height() // 2, view.height() - 2, 2)
                 for x in range(2, view.width() - 2, 6)
                 if getattr(view.childAt(QPoint(x, y)), "objectName", lambda: "")() in grounds), None)
    from filter_mate.ui.styles.mockup_design import plugin_is_dark, tokens
    ground = QColor(tokens(plugin_is_dark(dock))["fm_bg"]).name()  # the background of the dock
    under = image.pixelColor(view.mapTo(window, spot)).name() if spot is not None else None
    check("its widgets on the background of the window", under == ground, f"{under} on {ground} at {spot}")
    choose("action_section_attach")
    check("back from the page, the row looked at in the dock before", abs(top(title) - before) <= 1,
          f"{title} {before} -> {top(title)}, {bar().value()} of {bar().maximum()}")

    # --- the list of a spatial filter, made again by each pass -----------------------------------------
    others = places("others")
    QgsProject.instance().addMapLayer(others)
    rest(1500)
    from filter_mate.adapters.modules import rows as row_kinds
    listed = modules.modules()
    made = row_kinds.create_row(listed, panel, "spatial", layer=others.id(), mode="multiple_selection",
                                expression="type", targets=[layer.id()],
                                settings=dict(geometric_predicates=["Intersect"]))
    modules.save(model.with_row(listed, panel, dict(made, title="Others")))
    rest(1500)
    sections.open_section(key)  # the new layer put FILTERING in front
    rest()
    row = control("Others")
    row.selection.setChecked(True)
    settle(600)

    def listing():
        return row.control.list_widgets[row.control.currentLayer().id()]

    first_list = listing()
    for again in (False, True):
        if again:
            row.refill()
            rest(1500)
        away()
        area_of(tab()).ensureWidgetVisible(listing())
        settle(400)
        place, inside = bar().value(), listing().verticalScrollBar().value()
        wheel(listing().viewport(), down=False)
        check("the list of a spatial filter lets the panel scroll" + (", made again by a pass too" if again else ""),
              listing().count() > 8 and listing().verticalScrollBar().value() == inside and bar().value() < place
              and (listing() is first_list) != again, f"{listing().count()} lines, list {inside} -> "
              f"{listing().verticalScrollBar().value()}, panel {place} -> {bar().value()}")

    # --- at rest, nothing is laid out again ---------------------------------------------------------
    go("middle")
    tab().set_status("Waiting", True)
    settle(800)
    counted = Requests()
    tab().installEventFilter(counted)
    QTest.qWait(1500)
    tab().removeEventFilter(counted)
    check("with its footer in view, a panel at rest is not laid out again and again", counted.number < 20,
          f"{counted.number} layout requests in 1.5 s")
    tab().set_status("", False)

    # --- in the upper stack -------------------------------------------------------------------------
    # Laid out bare there, the panel made the stack as tall as its eleven widgets: the lower stack left the dock and
    # its last rows were cut (16/12/2026, a dashboard of three charts and lists moved to the top).
    modules.move(panel, "top")
    sections.open_section(key)
    rest(1500)
    splitter = dock.splitter_main
    lower = splitter.widget(1)

    def in_dock(widget):
        return widget.isVisible() and widget.mapTo(dock, QPoint(0, widget.height())).y() <= dock.height() + 1

    dock.grab().save(str(SHOTS / "top_stack.png"))
    check("moved to the top, the panel scrolls in its stack", area_of(tab()) is not None
          and sections.top.isAncestorOf(area_of(tab())) and bar().maximum() > 0,
          f"{area_of(tab())}, {bar().maximum()}")
    check("alone in its tab, it has the height of the dock and no more", in_dock(sections.top) and not lower.isVisible()
          and sections.top.height() <= splitter.height(),
          f"top {sections.top.height()}, below {lower.isVisible()}, in {splitter.height()}")
    go("bottom")
    check("its last widget is reached", seen(holder("Mean")), top("Mean"))
    choose("action_section_detach")
    check("in a panel of its own, it leaves the stack and scrolls there", key in sections.detached
          and area_of(tab()) is not None and not sections.top.isAncestorOf(tab()) and bar().maximum() > 0,
          area_of(tab()))
    choose("action_section_attach")
    sections.open_section(key)
    rest()
    check("back in the upper stack, it scrolls there again", sections.top.isAncestorOf(area_of(tab()) or tab())
          and area_of(tab()) is sections._areas.get(key) and tab().isVisible() and bar().maximum() > 0,
          f"ours {area_of(tab()) is sections._areas.get(key)}, shown {tab().isVisible()}, {bar().maximum()}, "
          f"detached {key in sections.detached}")
    dock.grab().save(str(SHOTS / "top_stack_back.png"))
    sections.open_section("exploring")
    rest()
    check("another section opened above, the panel and its area fold", not tab().isVisible()
          and not sections._areas[key].isVisible())
    modules.move(panel, "bottom")
    sections.open_section(key)
    rest(1500)
    check("back below, it scrolls in the tool box and its area above is gone", key not in sections._areas
          and sections.top.isAncestorOf(tab()) is False and bar().maximum() > 0, area_of(tab()))

    # --- deleted from the right click on its chip, one panel alone ----------------------------------------
    other = modules.create("Small", widget=dict(kind="stat", aggregate="count", title="Count", layer=layer.id()))
    rest(1500)
    if editor.editing:
        editor.finish()
        rest()
    menu = panels.build_menu(key, dock)
    names = [action.objectName() for action in menu.actions() if action.objectName()]
    check("the right click on the chip of a panel deletes it", "action_section_delete" in names, names)
    next(action for action in menu.actions() if action.objectName() == "action_section_delete").trigger()
    menu.deleteLater()
    settle(400)
    asked = modules._menus[-1] if modules._menus else None
    check("after asking first", asked is not None and asked.isVisible())
    if asked is not None:
        asked.findChild(QPushButton, "pushButton_module_confirm").click()
    rest(1500)
    left = [module["id"] for module in modules.modules()]
    check("that panel alone goes, its chip with it", panel not in left and other in left
          and key not in sections.bottom_rail.sections() and key not in sections.top_rail.sections()
          and model.section_key(other) in sections.bottom_rail.sections() + sections.top_rail.sections(), left)
    check("its filter goes with it", layer.subsetString() == "", layer.subsetString())
    check("no Python error", not ERRORS, ERRORS[:1])


def run():
    code = 0
    try:
        main()
    except Exception:
        exception(*sys.exc_info())
        code = 1
    check("the run went to its end", code == 0, ERRORS[-1:] if code else "")
    os._exit(1 if any(not item["passed"] for item in RESULTS) else 0)


QTimer.singleShot(8 * 60 * 1000, lambda: os._exit(2))
QTimer.singleShot(0, run)
