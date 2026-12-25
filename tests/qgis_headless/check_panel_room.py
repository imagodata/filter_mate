"""The handle between two panels goes where their widgets ask for it, in the complete plugin, run by QGIS with --code.

Same harness as check_panels_window.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (asked on 16/12/2026: the handle follows the panels and the number of their widgets):

- EXPLORING with FILTERING keeps its share, as in 5.1.1, until the handle is double-clicked;
- a short panel is whole, and the long one beside it has the rest; a list shows more values in the height left;
- a widget added moves the handle; a widget filtered, a group folded below, a choice do not;
- a handle dragged is kept for this pair alone, and given back by a double click;
- a taller or shorter dock is shared again by what the panels need;
- a project saved as another keeps the place of its handles, and each of the two files has its own from then on
  (asked on 25/12/2026);
- AGENT is always in the dock: its chip beside the panels, its conversation above any of them.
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QWidget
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the handle between two panels",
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
    config["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"] = True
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
    modules, sections, editor = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor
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

    splitter, window = sections._splitter, qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    settle(800)

    def needs(key):
        page = sections._pages[key]
        return page.natural_height()

    def seen(key):
        """The height the dock shows of a panel."""
        return sections._pages[key].parentWidget().height()

    def scrolls(key):
        return needs(key) > seen(key)

    def told():
        return splitter.sizes(), {key: (needs(key), seen(key)) for key in shown() if key and key.startswith("module_")}

    def drag(by):
        handle = splitter.handle(1)
        origin = handle.mapToGlobal(handle.rect().center())

        def send(kind, shift, button, buttons):
            at = origin + QPoint(0, shift)
            QApplication.sendEvent(handle, QMouseEvent(kind, QPointF(handle.mapFromGlobal(at)), QPointF(at), button,
                                                       buttons, Qt.KeyboardModifier.NoModifier))
            QApplication.processEvents()
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        send(QEvent.Type.MouseButtonPress, 0, left, left)
        for step in range(1, 5):
            send(QEvent.Type.MouseMove, by * step // 4, none, left)
        send(QEvent.Type.MouseButtonRelease, by, left, none)
        settle(300)

    def twice():
        QTest.mouseDClick(splitter.handle(1), Qt.MouseButton.LeftButton)
        settle(400)

    def widget(kind, title, **more):
        return dict(dict(kind=kind, layer=layer.id(), title=title), **more)

    click("exporting")
    click("filtering")
    usual = splitter.sizes()
    check("EXPLORING and FILTERING share the dock as before", shown() == ("exploring", "filtering")
          and abs(usual[0] / sum(usual) - sections._share) < .02, (usual, sections._share))
    twice()
    fitted = splitter.sizes()
    check("a double click on the handle fits them: FILTERING whole, the rest to EXPLORING", fitted[0] > usual[0] + 100
          and sections._pages["filtering"].sizeHint().height() <= seen("filtering"), (usual, fitted))
    shot("01_native_fitted.png")

    def view(key):
        """The scroll area the tool box puts around a page."""
        return sections._pages[key].parentWidget().parentWidget()

    def cut(key):
        """How much of the rows of a page is out of sight on the right, behind a scroll bar or under the edge."""
        page = sections._pages[key]
        rows = [row for row in page.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                if row.isVisible()]
        return max(row.geometry().right() for row in rows) - page.visibleRegion().boundingRect().right()

    # QGIS 4.4 opened the dock 17 px narrower than the rows of FILTERING: a bar across, that took their height too
    check("no row of FILTERING is cut on the right", cut("filtering") <= 0,
          (dock.width(), cut("filtering"), view("filtering").viewport().width()))
    drag(40)
    check("nor when it is too short, beside its scroll bar", view("filtering").verticalScrollBar().isVisible()
          and cut("filtering") <= 0, (splitter.sizes(), dock.width(), view("filtering").viewport().width(), cut("filtering")))
    shot("01b_native_short.png")
    twice()
    check("a double click fits them again", abs(splitter.sizes()[0] - fitted[0]) <= 1, (fitted, splitter.sizes()))
    drag(-60)
    check("dragged, the handle is the user's again", splitter.sizes()[0] == fitted[0] - 60, splitter.sizes())
    click("exporting")
    check("for the other sections too, as before", abs(splitter.sizes()[0] - (fitted[0] - 60)) <= 1, splitter.sizes())
    check("no row of EXPORTING is cut on the right", cut("exporting") <= 0, (dock.width(), cut("exporting")))
    click("filtering")

    # --- a short panel and a long one -------------------------------------------------------------------------------
    above = modules.create("Short", place="top", widget=widget("stat", "Count", aggregate="count"))
    below = modules.create("Long", mate=above, widget=widget("values", "Types", field="type"))
    a, b = model.section_key(above), model.section_key(below)
    settle(1200)
    check("two short panels: both whole, the handle right under the cards of the upper one", shown() == (a, b)
          and not scrolls(a) and not scrolls(b) and seen(a) - needs(a) < 120, told())
    one = splitter.sizes()
    modules.save_widget(below, widget("chart", "Bars", field="type", shape="bars"))
    settle(900)
    two = splitter.sizes()
    # since 17/12/2026 what two short panels leave goes below (core/modules/room.py): the upper one has no height to give
    check("a widget added to the one below leaves the handle there", abs(two[0] - one[0]) <= 1 and not scrolls(a),
          (one, two, told()))
    modules.save_widget(below, widget("values", "Ids", field="id"))
    for title, field in (("Stars", "stars"), ("Numbers", "id")):
        modules.save_widget(below, widget("chart", title, field=field, mode="histogram"))
    # a list takes one line since the two forms of a panel: four charts to be longer than the dock
    modules.save_widget(below, widget("chart", "Old", field="old", shape="bars"))
    settle(900)
    three = splitter.sizes()
    check("with too many below, the short one is whole and the long one scrolls", three[0] <= two[0] and not scrolls(a)
          and scrolls(b), (two, three, told()))
    check("the short one wastes no height", seen(a) - needs(a) < 120, told())
    shot("02_short_and_long.png")

    # --- what does not move it --------------------------------------------------------------------------------------
    chart = next(row["id"] for row in store.read_modules(project)[1]["rows"] if row["title"] == "Bars")
    settle(5200)  # the panels have settled
    modules.run(below, "filter")
    until(idle, 20)
    layer.setSubsetString("\"type\" = 'cafe'")
    settle(1500)
    check("a layer filtered does not move it", splitter.sizes() == three, (three, splitter.sizes()))
    layer.setSubsetString("")
    settle(800)
    holder = modules.tab(below)._views[chart][3]
    check("the bars of the chart are in the panel", holder.isVisibleTo(dock), chart)

    # --- a handle dragged -------------------------------------------------------------------------------------------
    drag(90)
    mine = splitter.sizes()
    check("the handle goes where it is dragged", mine[0] == three[0] + 90, (three, mine))
    modules.save_widget(below, widget("stat", "Count", aggregate="count"))
    settle(900)
    check("and stays there when a widget comes", splitter.sizes() == mine, (mine, splitter.sizes()))
    click("filtering")
    check("EXPLORING and FILTERING keep their own place", abs(splitter.sizes()[0] - (fitted[0] - 60)) <= 1,
          splitter.sizes())
    click(a)
    check("the pair finds its own again", splitter.sizes() == mine, (mine, splitter.sizes()))
    twice()
    check("a double click gives it back to the panels", abs(splitter.sizes()[0] - three[0]) <= 1,
          (three, splitter.sizes()))

    # --- a long list above one figure: one line, as the figure -------------------------------------------------------
    long_list = modules.create("Many", place="top", widget=widget("values", "Ids", field="id"))
    figure = modules.create("One", mate=long_list, widget=widget("stat", "Count", aggregate="count"))
    c, d = model.section_key(long_list), model.section_key(figure)
    settle(1200)
    listed = modules.tab(long_list).control(store.read_modules(project)[2]["rows"][0]["id"])
    check("a long list above one figure asks for no more than its field", shown() == (c, d) and not scrolls(c)
          and not scrolls(d) and listed.height() < 60, (told(), listed.height()))
    listed.field.showPopup()
    settle(200)
    check("its values are in what the field opens", listed.values.isVisible() and listed.values.count() > 15
          and listed.values.height() > 8 * listed.values.sizeHintForRow(0),
          (listed.values.count(), listed.values.height(), listed.values.sizeHintForRow(0)))
    listed.field.hidePopup()
    check("the panel itself does not scroll", modules.tab(long_list).height() <= seen(c),
          (modules.tab(long_list).height(), seen(c)))
    shot("03_list_and_figure.png")

    # --- another height ---------------------------------------------------------------------------------------------
    before = splitter.sizes()
    window.resize(1580, 730)  # the list and the figure ask for 410 px, the lower stack never has less than 150
    settle(900)
    small = splitter.sizes()
    check("a shorter dock: the figure is still whole", sum(small) < sum(before) - 100 and not scrolls(d)
          and modules.tab(long_list).height() <= seen(c), (before, told()))
    window.resize(1580, 960)
    settle(900)
    check("the dock as before, the handle too", splitter.sizes() == before, (before, splitter.sizes()))

    # --- a layout being edited --------------------------------------------------------------------------------------
    require("the session of a panel opens", editor.begin_panel(d))
    settle(900)
    while_edited = splitter.sizes()
    settle(600)
    check("the handle stays while a panel is edited", splitter.sizes() == while_edited, (while_edited, splitter.sizes()))
    editor.finish()
    settle(900)
    check("and is back after", splitter.sizes() == before, (before, splitter.sizes()))

    # --- AGENT ------------------------------------------------------------------------------------------------------
    chip = sections.top_rail.chip("agent")
    check("AGENT is in the dock beside the panels", chip is not None and chip.isVisible(), chip)
    click("agent")
    check("AGENT opens above the panel", shown() == ("agent", d), shown())
    check("with the most of the height, the figure whole under it", splitter.sizes()[0] > 400 and not scrolls(d), told())
    shot("04_agent_above.png")
    click(b)
    check("another pair opens, the chip of AGENT is still there", shown() == (a, b) and chip.isVisible(), shown())
    click("agent")
    check("AGENT above a long panel keeps more than half of the height", shown() == ("agent", b)
          and abs(splitter.sizes()[0] - .58 * sum(splitter.sizes())) <= 2, splitter.sizes())
    shot("05_agent_and_long.png")
    click("filtering")
    check("EXPLORING comes back with FILTERING, AGENT stays in the rail", shown() == ("exploring", "filtering")
          and chip.isVisible(), shown())

    # --- a project saved as another ---------------------------------------------------------------------------------
    first, copy, quick = (WORK / f"{name}.qgz" for name in ("first", "copy", "quick"))

    def saves(path):
        require(f"saved as {path.name}", project.write(str(path)), project.error())

    def place():
        """Where the handle is with the two panels open."""
        for key in (a, b):
            if key not in shown():
                click(key)
        settle(300)
        return splitter.sizes()[0] if shown() == (a, b) else shown()

    def opens(path):
        require(f"{path.name} opens", project.read(str(path)), project.error())
        require("with its panels", until(lambda: idle() and a in sections._pages and b in sections._pages, 60))
        settle(1500)
        return place()

    place()
    drag(60)
    of_first = place()
    check("a handle dragged before the project is saved", of_first != three[0], (three, of_first))
    saves(first)
    settle(700)
    saves(copy)
    settle(700)
    check("saved as another, the handle does not move", place() == of_first, (of_first, place()))
    drag(-110)
    of_copy = place()
    settle(700)
    check("the first file opens with its place", opens(first) == of_first, (of_first, place()))
    check("the copy with the one dragged in it", of_copy != of_first and opens(copy) == of_copy, (of_copy, place()))
    shot("06_copy.png")
    saves(quick)
    project.clear()  # with no turn of the event loop
    settle(800)
    check("closed at once, a copy has the place of the project all the same", opens(quick) == of_copy, (of_copy, place()))
    opens(first)
    saves(copy)
    settle(700)
    opens(quick)
    check("written over, a file opens with the place of the project written there", opens(copy) == of_first,
          (of_first, place()))

    # --- the width of the rows, the sections listed otherwise ---------------------------------------------------------
    sections.open_section("filtering")
    settle(500)
    window.resizeDocks([dock], [200], Qt.Orientation.Horizontal)  # as narrow as it goes
    settle(500)
    wide, source = dock.width(), dock.comboBox_filtering_current_layer
    named = places("long")
    named.setName("Places of the town, with their type, their stars and what is old among them")
    project.addMapLayer(named)
    settle(500)
    source.setLayer(named)
    settle(800)
    check("a layer with a long name does not widen the dock", source.currentText().startswith("Places of the town")
          and dock.width() == wide and cut("filtering") <= 0, (source.currentText(), wide, dock.width(), cut("filtering")))
    line, name_edit = source._fm_name_line, source.lineEdit()

    def written():
        """The columns of the first letters of the source layer with ink in them, and their darkest dot."""
        image = name_edit.grab().toImage()
        paper = image.pixelColor(image.width() - 1, 0)
        dots = {(x, y): image.pixelColor(x, y) for x in range(60) for y in range(image.height())}
        inked = {spot for spot, dot in dots.items() if abs(dot.lightness() - paper.lightness()) > 60}
        return sorted({x for x, _y in inked}), sorted({y for _x, y in inked}), min(
            (dot.lightness() for dot in dots.values()), default=0)

    said = line.shown() or ""
    check("its name reads from its beginning, and says there is more", said.startswith("Places of the")
          and said.endswith("\u2026") and name_edit.cursorPosition() == 0, (said, name_edit.cursorPosition()))
    ours = written()
    name_edit.removeEventFilter(line)
    of_qt = written()
    name_edit.installEventFilter(line)
    check("where Qt writes it, in the colour of the fields", ours[0] and ours[:2] == of_qt[:2]
          and abs(ours[2] - of_qt[2]) <= 12, (ours, of_qt))
    sections.room.fit()
    settle(500)
    segments, key = dock.mQgsSpinBox_filtering_buffer_segments, dock.pushButton_checkable_filtering_buffer_value
    key.setChecked(True)
    settle(500)
    segments.setValue(segments.maximum())
    settle(300)
    edit = segments.lineEdit()
    said = edit.fontMetrics().boundingRect(edit.text()).width()
    check("the most segments have their room in the narrowest dock", edit.text() == str(segments.maximum())
          and said <= edit.contentsRect().width() and dock.width() == wide,
          (edit.text(), said, edit.contentsRect().width(), segments.width(), dock.width()))
    shot("07a_long_name.png")
    sections.set_headers("stacked")
    settle(800)
    sections.open_section("filtering")
    settle(500)
    window.resizeDocks([dock], [200], Qt.Orientation.Horizontal)
    settle(500)
    check("stacked: no row of FILTERING is cut either", cut("filtering") <= 0,
          (dock.width(), cut("filtering"), dock.minimumWidth()))
    # closed, a list of layers says how many names it does not show
    from filter_mate.ui.widgets.check_field import closed_text
    from qgis.PyQt.QtGui import QHelpEvent
    from qgis.PyQt.QtWidgets import QStyleOptionComboBox
    targets, target_key = dock.checkableComboBoxLayer_filtering_layers_to_filter, dock.pushButton_checkable_filtering_layers_to_filter
    other = places("other")
    other.setName("Trees of the town planted along its streets since the year 1950")
    project.addMapLayer(other)
    settle(800)
    # the one that comes is taken as the source, and leaves the list
    source.setLayer(next(each for each in project.mapLayers().values() if each.name() == "places"))
    target_key.setChecked(True)

    def listed():
        return [targets.model().item(row).text() for row in range(targets.count())]
    require("the two layers with a long name are listed", until(lambda: sum(
        name.startswith(("Trees of", "Places of")) for name in listed()) == 2, 20), listed())
    settle(500)
    for row in range(targets.count()):
        item = targets.model().item(row)
        if item.text().startswith(("Trees of", "Places of")):
            item.setCheckState(Qt.CheckState.Checked)  # as a click does: no signal but the one of the model
    settle(500)
    option = QStyleOptionComboBox()
    targets.initStyleOption(option)
    names, said = targets.checkedItems(), closed_text(targets, option, targets.checkedItems())
    check("a closed list of layers says there are more names than it shows", len(names) == 2
          and said.startswith("Places of") and said.endswith("\u2026 +1"), (names, said))
    spot = QPoint(8, 8)
    QCoreApplication.sendEvent(targets, QHelpEvent(QEvent.Type.ToolTip, spot, targets.mapToGlobal(spot)))
    check("its tooltip gives them all", all(name in targets.toolTip() for name in names), targets.toolTip())
    shot("07_stacked.png")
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
