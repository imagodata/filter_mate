"""Custom panels without the mouse, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE):

    docker run --rm --init -m 4g --network none -v "$PWD:/src:ro" qgis/qgis:ltr bash -c "mkdir -p /tmp/s/filter_mate \\
        /tmp/work && cp -r /src/. /tmp/s/filter_mate && FM_LAYOUT_GUI_WORK=/tmp/work FM_LAYOUT_GUI_SOURCE=/tmp/s \\
        dbus-run-session -- xvfb-run -a -s '-screen 0 1600x1000x24' qgis --nologo --noversioncheck --noplugins \\
        --lang en --profiles-path /tmp/work/profiles --profile bench \\
        --code /tmp/s/filter_mate/tests/qgis_headless/check_panel_keyboard.py; cat /tmp/work/checks.log"

The unit tests stand a QGroupBox in for QgsCollapsibleGroupBox, which takes the keyboard from its making and holds an
arrow no layout places: only the real one shows a stop where nothing is, or an arrow left for the end.

What it holds:

- Tab goes down a panel in the order it is shown, each widget once, on no card and no scroll area, then out of it, in
  either layout of the panel, after a widget was changed or moved; the same tile by tile on the page of the window;
- each stop has a name that says its widget, and shows that the keyboard is on it;
- a small button is framed when the keyboard is on it, not after a click, and none changes its size; the arrow of a
  group and « All » are 24 px;
- the arrow of a group folds it with Space, its name follows; « Go to » leaves the keyboard on the card;
- a bar chosen with Space filters as a click; Ctrl+C copies the statistics; Ctrl+Z in a number or in the list of a
  field with nothing typed takes back the filter, of its own panel in the panels window too, and the field keeps the
  keyboard for the next one;
- in a series of spatial filters, the button of each comes before its fields.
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
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QApplication, QGroupBox, QPushButton, QScrollArea, QStyle, QStyleOptionGroupBox, QToolButton,
)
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
Key, Reason = Qt.Key, Qt.FocusReason


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "custom panels without the mouse",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    RESULTS.append({"label": label, "passed": bool(condition), "detail": str(detail)[:1500]})
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"{'PASS' if condition else 'FAIL'} {label}" + (f": {str(detail)[:1500]}" if not condition else "")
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


def tabbed(first, inside, presses=120):
    """What Tab goes through from ``first``, itself included, while ``inside`` holds; then where it went."""
    first.setFocus(Reason.TabFocusReason)
    found, now = [], QApplication.focusWidget()
    while now is not None and inside(now) and now not in found and len(found) < presses:
        found.append(now)
        QTest.keyClick(now, Key.Key_Tab)
        now = QApplication.focusWidget()
    return found, now


def first_stop(widgets):
    """Where Tab comes in: a card takes the keyboard from a click only."""
    from filter_mate.ui.widgets import tab_chain
    return next(stop for widget in widgets for stop in tab_chain.stops(widget)
                if stop.isVisible() and int(stop.focusPolicy()) & int(Qt.FocusPolicy.TabFocus))


def said(widget):
    return f"{type(widget).__name__} {widget.objectName()} « {widget.accessibleName()} »"


def look(widget):
    """``widget`` as it is drawn in its window, with 2 px around it."""
    window = widget.window()
    place = widget.rect().translated(widget.mapTo(window, QPoint(0, 0))).adjusted(-2, -2, 2, 2)
    return window.grab(place).toImage()


def changed(one, other):
    if one.size() != other.size():
        return -1
    return sum(one.pixel(x, y) != other.pixel(x, y) for x in range(one.width()) for y in range(one.height()))


def arrow_of(card):
    return next(button for button in card.findChildren(QToolButton) if button.objectName() == "collapseButton")


def in_view(widget):
    """Scroll what holds ``widget`` until it shows, as Tab does."""
    parent = widget.parentWidget()
    while parent is not None and not widget.isWindow():
        if isinstance(parent, QScrollArea):
            parent.ensureWidgetVisible(widget)
        parent = None if parent.isWindow() else parent.parentWidget()


def frame_of(widget, reason):
    """How many pixels of ``widget`` differ with the keyboard on it, given for ``reason``; -1: its size does."""
    in_view(widget)
    now = QApplication.focusWidget()
    if now is not None:
        now.clearFocus()
    settle(30)
    plain = look(widget)
    widget.setFocus(reason)
    settle(30)
    return changed(plain, look(widget))


def unframed(stops):
    """The stops where nothing, or less than a side of a frame, shows that the keyboard is there."""
    found = []
    for stop in stops:
        pixels = frame_of(stop, Reason.TabFocusReason)
        print(f"  {pixels:5} px {stop.width()}x{stop.height()} {said(stop)}", flush=True)
        if pixels < min(stop.width(), stop.height()):
            found.append((pixels, said(stop)))
    return found


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    layer, dock = start()
    modules, sections, panels = dock._fm_modules, dock._fm_sections, dock._fm_panels
    from filter_mate.adapters.modules import runner, store
    from filter_mate.core.modules import model
    from filter_mate.ui.styles.mockup_design import plugin_is_dark, tokens
    from filter_mate.ui.widgets import tab_chain

    def rest(wait=700):
        settle(wait)
        until(lambda: modules._feedback is None and not runner.pass_running() and not modules._auto and idle(), 30)
        settle(400)

    def framed(button):
        """Whether ``button`` draws the frame of the keyboard: its first two lines in the text colour of FilterMate."""
        text, image = QColor(tokens(plugin_is_dark(button))["fm_text"]).name(), button.grab().toImage()
        return [image.pixelColor(image.width() // 2, line).name() for line in (0, 1)] == [text, text]

    def stored(module_id):
        return next(module for module in store.read_modules(QgsProject.instance()) if module["id"] == module_id)

    panel = None
    for widget in (dict(kind="values", field="type", title="Types"), dict(kind="range", field="stars", title="Stars"),
                   dict(kind="chart", field="type", title="Bars"), dict(kind="summary", field="stars", title="Stats"),
                   dict(kind="chart", field="stars", mode="histogram", title="Histogram"),
                   dict(kind="values", field="old", title="Old"),
                   dict(kind="stat", aggregate="count", title="Count")):
        widget = dict(widget, layer=layer.id())
        if panel is None:
            panel = modules.create("Places", widget=widget)
        else:
            modules.save_widget(panel, widget)
        settle(150)
    rest(1500)
    key = model.section_key(panel)
    sections.open_section(key)
    rest(1000)
    dock.window().activateWindow()

    def tab():
        return modules.tab(panel)

    def row_id(title):
        return next(row["id"] for row in tab().widgets() if row["title"] == title)

    def control(title):
        return tab().control(row_id(title))

    def holder(title):
        return tab()._views[row_id(title)][3]

    def title_of(widget, shown):
        """The widget of the panel ``widget`` belongs to."""
        return next((row["title"] for row in shown.widgets() for view in (shown._views[row["id"]],)
                     if widget in (view[0], view[3]) or view[3].isAncestorOf(widget)
                     or view[1].isAncestorOf(widget)), "")

    # --- the order, the names and the frames, in the dock ---------------------------------------------------
    first_titles = [row["title"] for row in tab().widgets()]
    moved = [first_titles[index] for index in (2, 0, 1, 3, 4, 5, 6)]
    for turn, (layout, order) in enumerate((("groups", first_titles), ("rows", first_titles), ("groups", moved)), 1):
        module = stored(panel)
        rows = {row["title"]: row for row in module["rows"]}
        module = dict(module, layout=layout, rows=[rows[title] for title in order])
        modules.save(model.with_module([item for item in modules.modules() if item["id"] != panel], module))
        rest()
        when = f"{layout}, turn {turn}"
        titles = [row["title"] for row in tab().widgets()]
        require(f"{when}: the panel shows its widgets in the order asked", titles == order, titles)
        start_at = first_stop(holder(title) for title in titles)
        found, out = tabbed(start_at, tab().isAncestorOf)
        print(when, [said(stop) for stop in found], "then", out and said(out), flush=True)
        gone = [title_of(stop, tab()) for stop in found]
        visits = [title for index, title in enumerate(gone) if title and (not index or gone[index - 1] != title)]
        arrows = [stop for stop in found if stop.objectName() == "collapseButton"]
        folds = [title for title in titles if holder(title).is_card()]
        check(f"{when}: Tab goes down the widgets as they are shown, each once",
              visits == [title for title in titles if title in folds or title != "Count"], (visits, titles))
        check(f"{when}: then out of the panel", out is not None and not tab().isAncestorOf(out), out)
        check(f"{when}: no stop on a card nor on a scroll area",
              not [stop for stop in found if isinstance(stop, (QGroupBox, QScrollArea))],
              [said(stop) for stop in found])
        check(f"{when}: the arrow of each card, in its place", [title_of(arrow, tab()) for arrow in arrows] == folds
              and folds, (len(arrows), folds))
        check(f"{when}: every stop of a widget has a name that says it",
              all(title in stop.accessibleName() for stop, title in zip(found, gone) if title),
              [said(stop) for stop, title in zip(found, gone) if title and title not in stop.accessibleName()])
        small = [(said(arrow), arrow.size()) for arrow in arrows if min(arrow.width(), arrow.height()) < 24]
        check(f"{when}: the arrows are 24 px at the least", not small, small)
        over = []
        for title in folds:
            option, card = QStyleOptionGroupBox(), holder(title)
            card.initStyleOption(option)
            label = card.style().subControlRect(QStyle.ComplexControl.CC_GroupBox, option,
                                                QStyle.SubControl.SC_GroupBoxLabel, card)
            arrow = arrow_of(card)
            if arrow.geometry().right() > label.left():
                over.append((title, arrow.geometry(), label))
        check(f"{when}: and none covers the title beside it", not over, over)
        none = unframed(found)
        check(f"{when}: what has the keyboard shows it", not none, none)
        found[len(found) // 2].setFocus(Reason.TabFocusReason)
        settle(100)
        dock.grab().save(str(SHOTS / f"dock_{turn}_{layout}.png"))
    holder("Stars").setFocus(Reason.OtherFocusReason)  # as « Go to » does
    given = QApplication.focusWidget()
    QTest.keyClick(given, Key.Key_Tab)
    check("a widget gone to has the keyboard itself, Tab then goes into it", given is holder("Stars")
          and holder("Stars").isAncestorOf(QApplication.focusWidget()), (given, QApplication.focusWidget()))
    chart = control("Bars").chart
    texts = {chart.palette().text().color().name(), control("Stats").table.palette().windowText().color().name()}
    check("charts and statistics in the text colour of FilterMate",
          texts in [{QColor(tokens(dark)["fm_text"]).name()} for dark in (True, False)], texts)

    # --- the arrow, a bar, the statistics --------------------------------------------------------------------
    card = holder("Stars")
    arrow = arrow_of(card)
    names = [arrow.accessibleName()]
    for _time in range(2):
        arrow.setFocus(Reason.TabFocusReason)
        QTest.keyClick(arrow, Key.Key_Space)
        rest(300)
        names.append(arrow.accessibleName())
    check("Space on the arrow folds the group, then unfolds it, and its name follows",
          names == ["Fold “Stars”", "Unfold “Stars”", "Fold “Stars”"], names)

    until(lambda: chart.bars and control("Histogram").chart.bars, 20)
    chart.setFocus(Reason.TabFocusReason)
    index = next(index for index, bar in enumerate(chart.bars) if bar.get("value") == "bar")
    for _press in range(index - chart._at):
        QTest.keyClick(chart, Key.Key_Down)
    check("the arrows go to a bar and choose nothing", chart._at == index and chart.picked is None, chart._at)
    QTest.keyClick(chart, Key.Key_Space)
    rest()
    check("Space chooses it as a click", (chart.picked or {}).get("values") == ["bar"] and chart.hasFocus(),
          chart.picked)
    dock.grab().save(str(SHOTS / "bar_chosen.png"))
    QTest.keyClick(chart, Key.Key_Escape)
    rest()
    check("Escape clears", chart.picked is None, chart.picked)
    histogram = control("Histogram").chart
    histogram.setFocus(Reason.TabFocusReason)
    QTest.keyClick(histogram, Key.Key_Space)
    QTest.keyClick(histogram, Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    rest()
    check("Shift and an arrow choose a range of the histogram", len(histogram.highlighted()) == 2, histogram.picked)
    QTest.keyClick(histogram, Key.Key_Escape)
    rest()

    table = control("Stats").table
    until(lambda: table.rows, 20)
    QApplication.clipboard().setText("before")
    table.setFocus(Reason.TabFocusReason)
    QTest.keyClick(table, Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    settle()
    copied = QApplication.clipboard().text()
    check("Ctrl+C copies the statistics, not the features of the layer", len(table.rows) > 1 and copied == "\n".join(
        f"{name}\t{value}" for name, value in table.rows), copied)

    # --- a click frames nothing -----------------------------------------------------------------------------
    field = control("Types").field
    require("the types are in a field", field is not None, control("Types"))  # an empty combo box is false
    ticks = list(field.popup.buttons)
    field.showPopup()
    settle(300)
    popup = QApplication.activePopupWidget()
    low = [(button.text(), button.size()) for button in ticks if button.height() < 24]
    check("« All » and « None » are 24 px high", ticks[0].isVisible() and not low, low)
    ticks[0].setFocus(Reason.TabFocusReason)
    settle(50)
    check("the keyboard frames « All »", framed(ticks[0]))
    popup.grab().save(str(SHOTS / "field_open.png"))
    popup.hide()
    settle(100)
    check("closed, the list keeps no frame", not framed(ticks[0]))

    # --- Undo -----------------------------------------------------------------------------------------------
    modules.set_direct(False)  # else an Undo gives the row its bound of before, and makes it again

    def filtered(low="40"):
        """One bound changed, then Filter."""
        box = control("Stars").low
        box.setFocus(Reason.TabFocusReason)
        box.selectAll()
        QTest.keyClicks(box, low)
        QTest.keyClick(box, Key.Key_Return)
        rest(600)
        modules.run(panel, "filter")
        rest(1200)
        return layer.subsetString()

    require("the panel filters", "30" in filtered("30"), layer.subsetString())
    require("the panel filters more", "40" in filtered(), layer.subsetString())
    box = control("Stars").low
    box.setFocus(Reason.TabFocusReason)
    for time_, left in (("once", "30"), ("again, the keyboard still there", "")):
        QTest.keyClick(QApplication.focusWidget() or dock, Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        rest(1200)
        shown = layer.subsetString()
        check(f"Ctrl+Z in a number with nothing typed takes back the filter, {time_}",
              (left in shown if left else shown == "") and QApplication.focusWidget() is box,
              (shown, QApplication.focusWidget()))
    require("the panel filters again", "40" in filtered(), layer.subsetString())
    box = control("Stars").low
    box.setFocus(Reason.TabFocusReason)
    box.selectAll()
    QTest.keyClicks(box, "7")
    QTest.keyClick(box, Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    typed = box.lineEdit().text()
    rest(900)
    check("while a number is typed, Ctrl+Z is its own", typed != "7" and "40" in layer.subsetString(),
          (typed, layer.subsetString()))
    field = control("Types").field
    field.showPopup()
    settle(300)
    now = QApplication.focusWidget()
    where = said(now) if now is not None else None
    QTest.keyClick(now or field, Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    rest(1200)
    print("Ctrl+Z in the list of a field, on", where, "->", repr(layer.subsetString()), flush=True)
    check("Ctrl+Z in the list of a field takes back the filter, and the field has the keyboard",
          layer.subsetString() == "" and now is not None and QApplication.focusWidget() is field,
          (where, layer.subsetString(), QApplication.focusWidget()))
    if QApplication.activePopupWidget() is not None:
        QApplication.activePopupWidget().hide()
    settle(200)

    # --- a series of spatial filters ------------------------------------------------------------------------
    series = modules.create("Series", widget=dict(kind="spatial", layer=layer.id(), title="First",
                                                  mode="multiple_selection", expression="type", targets=[]))
    modules.save_widget(series, dict(kind="spatial", layer=layer.id(), title="Second",
                                     mode="single_selection", expression="type", targets=[]))
    sections.open_section(model.section_key(series))
    rest(2000)
    spatial = modules.tab(series)
    buttons = [spatial._views[row["id"]][0] for row in spatial.widgets()]
    require("each has its button", len(buttons) == 2 and all(button.isVisible() for button in buttons), buttons)
    found, out = tabbed(buttons[0], spatial.isAncestorOf)
    print("series", [said(stop) for stop in found], "then", out and said(out), flush=True)
    gone = [title_of(stop, spatial) for stop in found]
    visits = [title for index, title in enumerate(gone) if title and (not index or gone[index - 1] != title)]
    check("a series: Tab goes down it, the button of each before its fields", visits == ["First", "Second"]
          and [found.index(button) for button in buttons if button in found] == [gone.index("First"),
                                                                                gone.index("Second")], gone)
    check("a series: every stop has a name that says its widget",
          all(title in stop.accessibleName() for stop, title in zip(found, gone) if title),
          [said(stop) for stop, title in zip(found, gone) if title and title not in stop.accessibleName()])
    none = unframed(found)
    check("a series: what has the keyboard shows it", not none, none)
    button = buttons[1]
    shown = button.isChecked()
    button.clearFocus()
    settle(50)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    settle(50)
    check("a click on the button of a widget leaves no frame on it", button.isChecked() != shown and not framed(button))
    dock.grab().save(str(SHOTS / "series.png"))
    modules.delete(series)
    rest()

    # --- the page of the panels window ----------------------------------------------------------------------
    other = modules.create("Figures", widget=dict(kind="range", field="stars", title="Other stars", layer=layer.id()))
    modules.save_widget(other, dict(kind="chart", field="old", title="Other bars", layer=layer.id()))
    rest(1000)
    menu = panels.build_menu(key, dock)
    next(action for action in menu.actions() if action.objectName() == "action_section_window_all").trigger()
    menu.deleteLater()
    rest(2500)
    window = panels._panels_window
    require("both panels are in the window, on its page", window is not None and window.isVisible()
            and window.shows_board() and len(window.board._lent) >= 9, window and sorted(window.board._lent))
    window.activateWindow()
    settle(300)
    board = window.board

    def page(when):
        grid_button = window.layout_buttons["grid"]
        found, out = tabbed(grid_button, window.isAncestorOf)
        print(when, [said(stop) for stop in found], flush=True)
        names = [name for name in board.shown_cells if board.tile(name) is not None]
        places = [next((index for index, stop in enumerate(found) if board.tile(name).isAncestorOf(stop)), None)
                  for name in names]
        check(f"{when}: Tab goes through the page tile by tile, as it is read",
              None not in places and places == sorted(places), list(zip(names, places)))
        inside = [next((name for name in names if board.tile(name).isAncestorOf(stop)), "") for stop in found]
        visits = [name for index, name in enumerate(inside) if name and (not index or inside[index - 1] != name)]
        check(f"{when}: each tile once, back at the start", len(visits) == len(names) and out is found[0], visits)
        check(f"{when}: no stop on a scroll area", not [stop for stop in found if isinstance(stop, QScrollArea)])
        nameless = [said(stop) for stop in found if not stop.accessibleName()
                    and not (isinstance(stop, QPushButton) and stop.text())]
        check(f"{when}: every stop has a name", not nameless, nameless)
        return found

    found = page("page")
    none = unframed(found)
    check("page: what has the keyboard shows it", not none, none)
    chart = control("Bars").chart
    chart.setFocus(Reason.TabFocusReason)
    settle(100)
    window.grab().save(str(SHOTS / "page.png"))
    times = []
    for wide in (1250, 1300, 1250, 1300):
        window.resize(wide, 800)
        settle(100)
        start_at = time.perf_counter()
        board.place()
        times.append(1000 * (time.perf_counter() - start_at))
        start_at = time.perf_counter()
        shown = [board._widget_of(name) for name in board.shown_cells]
        tab_chain.chain(board.surface, [widget for widget in shown if widget is not None])
        times.append(1000 * (time.perf_counter() - start_at))
    print("place, chain (ms):", [round(value, 1) for value in times], flush=True)
    check("the order of the page is put right in less than 20 ms", max(times[1::2]) < 20, times)
    module = stored(panel)
    module = dict(module, rows=[dict(row, low=5) if row["title"] == "Stars" else row for row in module["rows"]])
    modules.save(model.with_module([item for item in modules.modules() if item["id"] != panel], module))
    rest(1200)
    page("page, a widget built again")

    # A list is a window of its own: Ctrl+Z in it went to the dock, not to the panel of its tile
    sections.open_section("filtering")
    window.activateWindow()
    require("the panel filters from the page", "40" in filtered(), layer.subsetString())
    field = control("Types").field
    field.setFocus(Reason.TabFocusReason)
    field.showPopup()
    settle(300)
    now = QApplication.focusWidget()
    check("in the list of a field of the page, the keys are for its panel", now is not None
          and field.popup.isAncestorOf(now) and panels.zones_focus() == key, (now, panels.zones_focus()))
    QTest.keyClick(now or field, Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    rest(1200)
    check("Ctrl+Z in the list of a field of the page takes back the filter of its panel",
          layer.subsetString() == "" and QApplication.focusWidget() is field,
          (layer.subsetString(), QApplication.focusWidget()))
    field.popup.hide()
    settle(200)
    window.layout_buttons["columns"].click()
    rest(1200)
    shown = tab()
    start_at = first_stop(shown._views[row["id"]][3] for row in shown.widgets())
    found, out = tabbed(start_at, shown.isAncestorOf)
    gone = [title_of(stop, shown) for stop in found]
    visits = [title for index, title in enumerate(gone) if title and (not index or gone[index - 1] != title)]
    check("back in columns: Tab goes down the panel as it is shown",
          visits == [row["title"] for row in shown.widgets()], (visits, [said(stop) for stop in found]))
    window.grab().save(str(SHOTS / "columns.png"))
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
