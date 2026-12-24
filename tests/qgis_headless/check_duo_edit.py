"""The pencil of a duo edits its two panels at once, in the complete plugin, run by QGIS with --code (asked on
18/12/2026).

Same harness as check_panel_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). The texts
are compared through QCoreApplication.translate: it passes with --lang fr as with --lang en.

What it holds:

- the pencil of the dock opens one session for the two panels of the duo; each says which half it is, the bar names
  both; Done ends it for both;
- a widget goes from one half to the other where it is put, by a move, by Alt+Down, by its menu; Undo gives it back,
  Redo moves it again; a widget the other half filters already stays where it is, and the panel says why;
- the foot of a chart or of a range makes it taller, with the arrows and with the mouse; « Taller » and « Shorter » of its
  menu too; the height is kept with the project and read again;
- the type of a widget changes from its menu: values to bars and back, a range to a histogram and back;
- during the session the chain links nothing and says why, nor does its entry in the list; another link ends the
  session and keeps what it did;
  another tab opened leaves the session as it is, the pencil brings its two halves back;
- in the panels window, the head of each column has a pencil beside ⧉: one half in the window, the other one in the
  dock, the session opens in place, its bar in the window, the half in the dock named; a widget goes from the window
  to the dock and back.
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
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMenu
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


def tr(text, context="LayoutEditor"):
    return QCoreApplication.translate(context, text)


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the session of a duo", "results": RESULTS, "exceptions": ERRORS,
              "elapsed_seconds": round(time.monotonic() - START, 2)}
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


def named(menu):
    """The actions of ``menu`` and of its submenus, by object name."""
    found = {}
    for action in menu.actions():
        if action.objectName():
            found[action.objectName()] = action
        if action.menu() is not None:
            found.update(named(action.menu()))
    return found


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
    profile_config.write_text(json.dumps(config), encoding="utf-8")  # the row of tabs, its chain: the default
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
    modules, sections, editor, panels = dock._fm_modules, dock._fm_sections, dock._fm_layout_editor, dock._fm_panels
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model, row_shape

    def rows(module_id):
        return next(module for module in store.read_modules(project) if module["id"] == module_id)["rows"]

    def row_of(module_id, title):
        return next((row for row in rows(module_id) if row.get("title") == title), None)

    def owner(title):
        return next((module["id"] for module in store.read_modules(project)
                     if any(row.get("title") == title for row in module["rows"])), None)

    def dock_shot(name):
        settle(400)
        dock.grab().save(str(SHOTS / name))

    def window_shot(name):
        settle(400)
        panels._panels_window.grab().save(str(SHOTS / name))

    def menu_of(row_id):
        menu = QMenu(dock)
        editor.add_shape_commands(menu, row_id)
        return menu, named(menu)

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    # --- a duo ------------------------------------------------------------------------------------------------------
    upper = modules.create("Choose", place="top", widget=dict(kind="values", layer=layer.id(), field="type",
                                                              title="Kinds"))
    modules.save_widget(upper, dict(kind="chart", layer=layer.id(), field="type", shape="bars", title="Bars"))
    lower = modules.create("Filter", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    modules.save_widget(lower, dict(kind="range", layer=layer.id(), field="stars", title="Stars"))
    modules.save_widget(lower, dict(kind="stat", layer=layer.id(), aggregate="count", title="Count"))
    modules.set_mate(upper, lower)
    a, b = model.section_key(upper), model.section_key(lower)
    settle(800)
    sections.open_section(b)
    settle(800)
    require("the two panels make a duo", model.duos(store.read_modules(project)) == {upper: lower},
            model.duos(store.read_modules(project)))

    # --- one session for the two halves -----------------------------------------------------------------------------
    QTest.mouseClick(editor.toggle, Qt.MouseButton.LeftButton)
    settle(1000)
    require("the pencil of the dock opens the session of the duo", editor.editing and editor._duo == (a, b),
            (editor.editing, editor._duo, editor.editing_host))
    check("both halves are edited, nothing else", editor.is_editing(a) and editor.is_editing(b)
          and not editor.is_editing("filtering") and editor.toggle.isChecked())
    tags = editor._half_tags
    check("each half says which it is", tags["upper"].isVisible() and tags["lower"].isVisible()
          and modules.tab(upper).isAncestorOf(tags["upper"]) and modules.tab(lower).isAncestorOf(tags["lower"])
          and tags["upper"].text() == tr("Upper half · what you choose")
          and tags["lower"].text() == tr("Lower half · what filters"), (tags["upper"].text(), tags["lower"].text()))
    whole = tr("EDIT LAYOUT") + " · Choose + Filter"
    check("the bar names both panels", whole in (editor.mode_label.text(), editor.mode_label.toolTip()),
          (editor.mode_label.text(), editor.mode_label.toolTip()))
    dock_shot("01_duo_session.png")

    # --- a widget goes from one half to the other -------------------------------------------------------------------
    count = row_of(lower, "Count")["id"]
    kinds_id = row_of(upper, "Kinds")["id"]
    require("Count goes to the panel above, second", editor.move_row(count, a, 1))
    settle(800)
    given = editor._selected
    check("it is the panel above's now", owner("Count") == upper and given == row_of(upper, "Count")["id"],
          (owner("Count"), given))
    check("placed where it was put", editor.positions()[a][:2] == [kinds_id, given], editor.positions()[a])
    dock_shot("02_count_above.png")
    editor.undo()
    settle(800)
    check("Undo gives it back to the panel below", owner("Count") == lower and count in editor.positions()[b],
          editor.positions())
    editor.redo()
    settle(800)
    check("Redo moves it again", owner("Count") == upper and editor.positions()[a][1] == row_of(upper, "Count")["id"],
          editor.positions())
    check("a widget the other half filters already stays", not editor.move_row(kinds_id, b, 0)
          and owner("Kinds") == upper)
    said = tr("“{panel}” already filters “{field}” of this layer: the widget stays where it is.").format(
        panel="Filter", field="Kinds")
    check("and the panel says why", modules.tab(upper).status() == (said, True), modules.tab(upper).status())
    dock_shot("03_refused.png")
    bars = row_of(upper, "Bars")["id"]
    stop = editor._key_stop(editor.rows[bars])
    stop.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(stop, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    settle(800)
    check("Alt+Down past the last widget above puts it first below", owner("Bars") == lower
          and editor.positions()[b][0] == row_of(lower, "Bars")["id"], editor.positions())
    menu, found = QMenu(dock), {}
    editor._add_half_move(menu, row_of(lower, "Bars")["id"])
    found = named(menu)
    check("its menu passes it to the upper panel", list(found) == ["action_layout_row_to_upper"]
          and found["action_layout_row_to_upper"].text() == tr("Move to the upper panel"), list(found))
    found["action_layout_row_to_upper"].trigger()
    settle(800)
    check("at the end of the panel above", owner("Bars") == upper
          and editor.positions()[a][-1] == row_of(upper, "Bars")["id"], editor.positions())
    menu.deleteLater()

    # --- the height of a widget -------------------------------------------------------------------------------------
    stars = row_of(lower, "Stars")["id"]
    tab = modules.tab(lower)
    grip = tab._grips[stars]
    check("the range has a grip at its foot", grip.isVisible() and grip.toolTip() == tr(
        "Height of the widget: drag, or arrows"))
    check("the count has none", not modules.tab(upper)._grips[row_of(upper, "Count")["id"]].isVisible())
    control = tab.control(stars)
    before = control.histogram.height()
    grip.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(grip, Qt.Key.Key_Down)
    settle(600)
    check("Down makes it taller, in the project", row_of(lower, "Stars").get("height") == row_shape.HEIGHT_STEP,
          row_of(lower, "Stars"))
    check("its histogram is that much taller", tab.control(stars).histogram.height() == before + row_shape.HEIGHT_STEP,
          (before, tab.control(stars).histogram.height()))
    middle = QPoint(grip.width() // 2, grip.height() // 2)
    QTest.mousePress(grip, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle)
    QTest.mouseMove(grip, middle + QPoint(0, 60))
    QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle + QPoint(0, 60))
    settle(600)
    check("pulled 60 px down, 60 px taller", row_of(lower, "Stars").get("height") == row_shape.HEIGHT_STEP + 60,
          row_of(lower, "Stars"))
    dock_shot("04_taller.png")
    menu, found = menu_of(stars)
    check("its menu has Taller and Shorter", found["action_layout_row_taller"].text() == tr("Taller")
          and found["action_layout_row_shorter"].text() == tr("Shorter"), list(found))
    found["action_layout_row_shorter"].trigger()
    settle(600)
    check("Shorter takes a step", row_of(lower, "Stars").get("height") == 60, row_of(lower, "Stars"))
    menu.deleteLater()

    # --- the type of a widget ---------------------------------------------------------------------------------------
    types = row_of(lower, "Types")["id"]
    menu, found = menu_of(types)
    offered = [name[len("action_layout_row_type_"):] for name in found if name.startswith("action_layout_row_type_")]
    check("a field of words: bars, values, a list to choose", offered == ["bars", "values", "pick"], offered)
    check("the menu says Change to", menu.findChild(QMenu, "menu_layout_row_type").title() == tr("Change to"))
    found["action_layout_row_type_bars"].trigger()
    settle(1000)
    check("the values become bars, the same field and name", row_of(lower, "Types")["kind"] == "chart"
          and row_of(lower, "Types")["field"] == "type" and row_of(lower, "Types")["id"] == types,
          row_of(lower, "Types"))
    dock_shot("05_types_as_bars.png")
    menu.deleteLater()
    menu, found = menu_of(types)
    found["action_layout_row_type_values"].trigger()
    settle(1000)
    check("and back to values", row_of(lower, "Types")["kind"] == "values", row_of(lower, "Types"))
    menu.deleteLater()
    menu, found = menu_of(stars)
    offered = [name[len("action_layout_row_type_"):] for name in found if name.startswith("action_layout_row_type_")]
    check("a number: a histogram and a range too", offered == ["bars", "values", "pick", "histogram", "range"], offered)
    check("its own is checked", found["action_layout_row_type_range"].isChecked()
          and not found["action_layout_row_type_range"].isEnabled())
    found["action_layout_row_type_histogram"].trigger()
    settle(1000)
    check("the range becomes a histogram, its height kept", row_of(lower, "Stars")["kind"] == "chart"
          and row_of(lower, "Stars").get("mode") == "histogram" and row_of(lower, "Stars").get("height") == 60,
          row_of(lower, "Stars"))
    dock_shot("06_stars_as_histogram.png")
    menu.deleteLater()
    menu, found = menu_of(stars)
    found["action_layout_row_type_range"].trigger()
    settle(1000)
    check("and back to a range", row_of(lower, "Stars")["kind"] == "range", row_of(lower, "Stars"))
    menu.deleteLater()

    # --- what links the panels, another tab -------------------------------------------------------------------------
    view = getattr(sections, "view", None)
    chain = getattr(view, "chain", None)
    if check("the row of tabs has its chain", chain is not None and chain.isVisible()):
        check("the chain says the session before any click", chain.toolTip() == tr(
            "Finish editing the layout to link or part the panels.", "DockChrome"), chain.toolTip())
        chain.click()
        settle(600)
        check("the chain links nothing during the session", editor.editing and model.duos(
            store.read_modules(project)) == {upper: lower})
        check("and says why", chain.toolTip() == tr("Finish editing the layout to link or part the panels.",
                                                    "DockChrome"), chain.toolTip())
        # « Choose the upper and the lower panels separately » of the list: the same guard as the chain
        apart = view.unchained
        listed = view.row.more_menu()
        entry = next((action for action in listed.actions() if action.objectName() == "action_duo_chain"), None)
        if check("the list has its entry that parts the halves", entry is not None,
                 [action.objectName() for action in listed.actions()]):
            said, say = [], view._say_editing  # a tooltip by the chain: QToolTip.text() is not read reliably here
            view._say_editing = lambda words: (said.append(words), say(words))
            try:
                entry.trigger()
                settle(400)
            finally:
                del view._say_editing
            check("which parts nothing during the session", editor.editing and view.unchained == apart
                  and sections.is_open(a) and sections.is_open(b), (view.unchained, apart))
            check("and says why", said == [tr("Finish editing the layout to link or part the panels.", "DockChrome")],
                  said)
        listed.deleteLater()
    sections.open_section("exporting")
    settle(600)
    check("another tab leaves the session as it is", editor.editing and editor._duo == (a, b))
    QTest.mouseClick(editor.toggle, Qt.MouseButton.LeftButton)
    settle(800)
    check("the pencil brings its two halves back", editor.editing and sections.is_open(a) and sections.is_open(b)
          and editor.toolbar.isVisible(), (sections.is_open(a), sections.is_open(b)))
    modules.set_mate(upper, "")
    settle(800)
    check("parting the duo ends its session", not editor.editing and model.duos(store.read_modules(project)) == {})
    check("and keeps what it did", owner("Count") == upper and row_of(lower, "Stars").get("height") == 60,
          (owner("Count"), row_of(lower, "Stars")))
    modules.set_mate(upper, lower)
    settle(800)

    # --- the project ------------------------------------------------------------------------------------------------
    path = str(WORK / "duo_edit.qgz")
    require("the project is saved", project.write(path))
    require("the project is read again", project.read(path))
    until(lambda: modules.tab(lower) is not None and idle(), 30)
    settle(2500)
    check("the height is read with the project", row_of(lower, "Stars").get("height") == 60, row_of(lower, "Stars"))
    tab = modules.tab(lower)
    check("and shown", tab.control(stars)._grown == 60, getattr(tab.control(stars), "_grown", None))

    # --- the panels window: one half there, the other one in the dock -----------------------------------------------
    require("the panel below goes to the panels window", panels.to_window(b))
    settle(1500)
    window = panels._panels_window
    column = window.column(b)
    pencil = getattr(column, "pencil", None)
    keys = QKeySequence("Ctrl+Shift+E").toString(QKeySequence.SequenceFormat.NativeText)
    check("its column has a pencil beside ⧉, which says its keys", pencil is not None and pencil.isVisible()
          and pencil.toolTip() == tr("Edit panel layout") + " (" + keys + ")", pencil.toolTip() if pencil else None)
    sections.open_section(a)
    settle(600)
    pencil.click()
    settle(1200)
    require("the pencil of the window opens the session of the duo", editor.editing and editor._duo == (a, b),
            (editor.editing, editor._duo))
    check("its bar is in the window", editor.editing_host == b and window.isAncestorOf(editor.toolbar)
          and editor.toolbar.isVisible(), editor.editing_host)
    check("the pencil says so", pencil.isChecked() and editor.toggle.isChecked())
    check("the half in the dock is named", tags["upper"].isVisible() and not window.isAncestorOf(tags["upper"])
          and window.isAncestorOf(tags["lower"]))
    window_shot("07_window_session.png")
    dock_shot("07_dock_half.png")
    tab = modules.tab(lower)
    grip = tab._grips[stars]
    grip.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(grip, Qt.Key.Key_Down)
    settle(600)
    check("the grip works in the window", grip.isVisible() and row_of(lower, "Stars").get("height") == 100,
          row_of(lower, "Stars"))
    require("a widget of the window goes to the half in the dock", editor.move_row(stars, a, 0))
    settle(1000)
    check("it is the panel above's, in the dock", owner("Stars") == upper and not window.isAncestorOf(
        modules.tab(upper).control(row_of(upper, "Stars")["id"])), owner("Stars"))
    window_shot("08_window_after_move.png")
    editor.undo()
    settle(1000)
    check("Undo brings it back to the window", owner("Stars") == lower and window.isAncestorOf(
        modules.tab(lower).control(stars)), owner("Stars"))
    check("Done ends the session of both", editor.finish() is not False and not editor.editing
          and not pencil.isChecked() and not tags["upper"].isVisible())
    panels.attach(b)
    settle(1200)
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
