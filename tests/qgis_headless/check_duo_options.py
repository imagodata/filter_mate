"""The options of a duo, the history of the project in the list of the row and the keys that change tab, in the
complete plugin, run by QGIS with --code.

Same harness as check_panel_tabs.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (the mockup « Option : filtrer directement, sans barre » and the audit of 2026-12-18):

- the menu of either panel of a duo has « Filter directly » under « Opens with », unticked in a new project: one option
  for the whole dock (Simon, 18/12/2026), EXPLORING and FILTERING with it (tests/qgis_headless/check_native_direct.py);
- ticked while a choice waits in each panel, both are filtered at once and one Undo takes both back; from then on a
  choice in either panel filters by itself, without a click on Filter;
- unticked, a choice selects on the map and waits for Filter again; the layers keep the filter they have;
- while they filter directly and nothing waits, Filter of the bar is off and its tooltip says why; Undo, Redo and
  Unfilter stay (the mockup has no bar there: kept, as Undo and Compare serve as much);
- the list of the row ends with « Project history… », which shows the history over the bar;
- the row ends with the button of the panels window: a click opens the window with the panels of the project, the
  button stays pressed, a second click brings them back to the dock;
- Ctrl+PgDown and Ctrl+PgUp of the dock open the next button of the row and the one before, round the row;
- a filter of the dock and the predicates of a spatial filter of a panel are named in the language of QGIS.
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
from qgis.PyQt.QtGui import QHelpEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QPushButton, QToolTip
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the options of a duo, the history in the list, the keys of the tabs",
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
    modules, sections, panels = dock._fm_modules, dock._fm_sections, dock._fm_panels
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import model
    view = sections.view
    # QGIS started with --lang fr shows the plugin in French; with --lang en the texts are those of the code
    translated = QCoreApplication.translate("Modules", "Opens with") != "Opens with"
    print("a catalogue of another language is loaded:", translated, flush=True)

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                redo="pushButton_action_redo_filter", unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules.working(), 30)
        settle(700)

    def chosen():
        return sorted(feature["id"] for feature in layer.selectedFeatures())

    def autos():
        return {module["title"]: bool(module.get("auto")) for module in store.read_modules(project)}

    below = modules.create("Quality", widget=dict(kind="values", layer=layer.id(), field="type", title="Types"))
    above = modules.create("Places", place="top", mate=below, widget=dict(
        kind="range", layer=layer.id(), field="stars", title="Stars"))
    a, b = model.section_key(above), model.section_key(below)
    settle(900)
    require("the duo is open", view.on and sections.is_open(a) and sections.is_open(b), (view.on, view.row.current()))

    def control(module_id, kind):
        held = next(module for module in store.read_modules(project) if module["id"] == module_id)
        return modules.tab(module_id).control(next(row["id"] for row in held["rows"] if row["kind"] == kind))

    def tick(*names):
        """The list of the panel below, ``names`` alone ticked."""
        listed = control(below, "values")
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) in names
                               else Qt.CheckState.Unchecked)
        listed.flush()
        settle(800)

    def low(value):
        """The lower bound of the range of the panel above."""
        ranged = control(above, "range")
        ranged.low.setValue(value)
        ranged.flush()
        settle(800)

    def option(key):
        """(the menu of the panel ``key``, its entry « Filter directly »)."""
        menu = panels.build_menu(key, dock)
        return menu, next((action for action in menu.actions() if action.objectName() == "action_panel_direct"), None)

    def toggle(key):
        menu, direct = option(key)
        direct.trigger()
        settle(300)
        until(lambda: idle() and not modules.working() and not modules._auto, 30)
        settle(700)
        menu.deleteLater()

    # --- « Filter directly », in the menu of a panel of the duo -----------------------------------------------------
    menu, direct = option(b)
    names = [action.objectName() for action in menu.actions()]
    check("the menu of a panel of the duo has « Filter directly », unticked",
          direct is not None and direct.isCheckable() and not direct.isChecked() and direct.isEnabled(), names)
    check("it follows « Opens with »", direct is not None
          and names.index("action_panel_direct") == names.index("action_section_mates") + 1, names)
    whole = QCoreApplication.translate("Modules", "Each choice filters at once, without the Filter button: in the "
                                                  "panels, and in EXPLORING while FILTERING is beside it.")
    check("it says it is the option of the whole dock", direct is not None and direct.toolTip() == whole,
          direct and direct.toolTip())
    print("« Filter directly »:", direct.text(), "|", direct.toolTip(), flush=True)
    # Its tooltip is new on 18/12/2026: in the catalogues once i18n_direct_dock.json is in them
    check("its words are in the language of QGIS", (direct.text() != "Filter directly") == translated,
          (direct.text(), direct.toolTip()))
    menu.ensurePolished()
    menu.adjustSize()
    shot("01_menu_of_the_panel.png", menu)
    menu.deleteLater()
    tick("cafe", "bar")
    low(13)
    check("a choice in each panel selects on the map and filters nothing", chosen() == list(range(13, 37))
          and layer.subsetString() == "", (chosen(), layer.subsetString()))
    shot("02_choices_wait_for_filter.png")
    toggle(b)
    check("ticked, the two panels filter by themselves", autos() == {"Quality": True, "Places": True}, autos())
    check("what waited in both is filtered at once, without Filter", layer.featureCount() == 24 and not chosen(),
          (layer.subsetString(), layer.featureCount(), chosen()))
    shot("03_filtered_directly.png")
    from filter_mate.ui.controllers.action_tips import direct_tip
    check("Filter is off while nothing waits in panels that filter directly; Undo and Unfilter stay",
          not bar["filter"].isEnabled() and modules.direct_idle() and bar["undo"].isEnabled()
          and bar["unfilter"].isEnabled(),
          (bar["filter"].isEnabled(), modules.direct_idle(), bar["undo"].isEnabled(), bar["unfilter"].isEnabled()))
    QApplication.sendEvent(bar["filter"], QHelpEvent(QEvent.Type.ToolTip, QPoint(4, 4),
                                                     bar["filter"].mapToGlobal(QPoint(4, 4))))
    settle(200)
    print("the tooltip of Filter, off:", QToolTip.text() or "(not shown in this display)", "|", direct_tip(),
          flush=True)
    check("its tooltip says why, in the language of QGIS", QToolTip.text() in ("", direct_tip())
          and (direct_tip() != "These panels filter at each choice: nothing waits for Filter.") == translated,
          (QToolTip.text(), direct_tip()))
    QToolTip.hideText()
    press("undo")
    check("the filter taken back, the choices wait again and Filter is on", bar["filter"].isEnabled()
          and not modules.direct_idle(), (bar["filter"].isEnabled(), modules.direct_idle()))
    check("one Undo takes back what the tick filtered in both panels", layer.subsetString() == "",
          layer.subsetString())
    press("redo")
    check("one Redo gives it back", layer.featureCount() == 24, (layer.subsetString(), layer.featureCount()))
    tick("cafe")
    until(lambda: idle() and not modules.working() and layer.featureCount() == 12, 30)
    check("from then on a choice below filters by itself", layer.featureCount() == 12 and not chosen(),
          (layer.subsetString(), layer.featureCount()))
    low(20)
    until(lambda: idle() and not modules.working() and layer.featureCount() == 5, 30)
    check("and a choice above too", layer.featureCount() == 5, (layer.subsetString(), layer.featureCount()))
    menu, direct = option(a)
    check("the menu of the other panel says it is on", direct is not None and direct.isChecked())
    menu.deleteLater()
    toggle(a)
    check("unticked, neither panel filters by itself", autos() == {"Quality": False, "Places": False}, autos())
    check("the layers keep the filter they have", layer.featureCount() == 5, layer.featureCount())
    tick("cafe", "bar")
    check("a choice waits for Filter again", layer.featureCount() == 5 and bar["filter"].isEnabled(),
          (layer.featureCount(), bar["filter"].isEnabled()))
    press("filter")
    check("Filter applies it", layer.featureCount() == 17, (layer.subsetString(), layer.featureCount()))
    press("unfilter")
    check("Unfilter gives the layer back", layer.subsetString() == "", layer.subsetString())

    # --- the history of the project, in the list of the row ---------------------------------------------------------
    listed = view.row.more_menu()
    last = listed.actions()[-1]
    check("the list of the row ends with the history of the project", last.objectName() == "action_duo_history"
          and listed.actions()[-2].isSeparator(), [action.objectName() or "-" for action in listed.actions()])
    print("the entry of the history:", last.text(), flush=True)
    check("in the language of QGIS", (last.text() != "Project history…") == translated and last.text().endswith("…"),
          last.text())
    listed.ensurePolished()
    listed.adjustSize()
    shot("04_list_of_the_row.png", listed)
    history = dock._history_controller()
    require("the dock has its history", history is not None)
    last.trigger()
    settle(500)
    panel = history.panel
    check("it shows the history, over the bar", panel is not None and panel.isVisible()
          and panel.geometry().bottom() <= bar["undo"].mapToGlobal(bar["undo"].rect().topLeft()).y() + 2,
          panel and (panel.isVisible(), panel.geometry()))
    check("with the steps of the panels", panel is not None and panel.tree.topLevelItemCount() >= 3,
          panel and panel.tree.topLevelItemCount())
    if panel is not None:
        shot("05_history.png", panel)
        panel.hide()
    listed.deleteLater()
    lower = view.lower_row.more_menu()
    check("the row of the lower half has no such entry",
          "action_duo_history" not in [action.objectName() for action in lower.actions()])
    lower.deleteLater()

    # --- the panels window, from the row ----------------------------------------------------------------------------
    opener = view.row.findChild(QPushButton, "pushButton_duo_window")
    create = view.row.findChild(QPushButton, "pushButton_duo_create")
    away = opener is not None and getattr(view.row, "_window_away", False)
    if away:  # a row too narrow to name every panel beside it (QGIS 4, 290 px): the button gives its place
        listed = view.row.more_menu()
        named = [action for action in listed.actions() if action.objectName() == "action_duo_window"]
        check("the row ends with the button of the panels window, or the list has it when the row is narrow",
              not opener.isVisible() and len(named) == 1 and not named[0].isChecked()
              and not named[0].icon().isNull(), [action.objectName() for action in listed.actions()])
        listed.deleteLater()
    else:
        check("the row ends with the button of the panels window", opener is not None and opener.isVisible()
              and not opener.isChecked() and opener.geometry().x() > create.geometry().right()
              and opener.geometry().right() < view.row.width() and not opener.icon().isNull(),
              opener and (opener.isVisible(), opener.geometry(), view.row.width()))
    print("the button of the window:", opener.toolTip(), flush=True)
    check("its words are in the language of QGIS",
          opener.toolTip().startswith("Open the panels in their window") != translated, opener.toolTip())
    shot("07_row_with_the_window_button.png", view.row)
    QTest.mouseClick(opener, Qt.MouseButton.LeftButton)
    settle(1500)
    window = panels._panels_window
    check("a click opens the window with the panels of the project", window is not None and window.isVisible()
          and set(panels.windowed()) == {a, b}, (window is not None and window.isVisible(), panels.windowed()))
    check("the button stays in the row, pressed, to bring them back", opener.isVisible() and opener.isChecked()
          and view.row.isVisible() and opener.toolTip() != "" and panels.window_holds_all() is True,
          (opener.isVisible(), opener.isChecked(), opener.toolTip()))
    print("pressed, the button says:", opener.toolTip(), flush=True)
    if window is not None:
        shot("08_window.png", window)
    shot("09_dock_meanwhile.png")
    QTest.mouseClick(opener, Qt.MouseButton.LeftButton)
    settle(1500)
    check("a second click brings them back to the dock", not panels.windowed() and not opener.isChecked()
          and opener.isVisible() and (window is None or not window.isVisible()) and panels.window_holds_all() is False,
          (panels.windowed(), opener.isChecked()))
    check("at their places in the row", view.row.chip(a) is not None and len(view.row.walk()) == 4, view.row.walk())
    view.choose(view.row.walk()[2])
    settle(500)
    shot("10_back_in_the_dock.png")

    # --- Ctrl+PgDown and Ctrl+PgUp: the next tab, the one before ----------------------------------------------------
    keys = getattr(dock, "_fm_tab_shortcuts", [])
    check("the dock has the two keys", [shortcut.key().toString() for shortcut in keys] == ["Ctrl+PgDown", "Ctrl+PgUp"],
          [shortcut.key().toString() for shortcut in keys])
    try:
        from qgis.PyQt.QtGui import QAction
    except ImportError:  # PyQt5 before the shim
        from qgis.PyQt.QtWidgets import QAction
    try:
        from qgis.PyQt.QtGui import QShortcut as AnyShortcut
    except ImportError:  # QGIS < 3.34.2 (Qt5)
        from qgis.PyQt.QtWidgets import QShortcut as AnyShortcut
    wanted = {shortcut.key().toString() for shortcut in keys}
    window = qgis.utils.iface.mainWindow()
    taken = sorted({"%s: %s" % (action.objectName() or action.text(), sequence.toString())
                    for action in window.findChildren(QAction) for sequence in action.shortcuts()
                    if sequence.toString() in wanted})
    taken += sorted("%s (shortcut): %s" % (type(other.parent()).__name__, other.key().toString())
                    for other in window.findChildren(AnyShortcut)
                    if other not in keys and other.key().toString() in wanted)
    check("no action nor shortcut of QGIS holds these two keys", not taken, taken)
    walk = view.row.walk()
    check("the walk is the row: AGENT, the tabs, EXPORTING", walk[0] == "agent" and walk[-1] == "exporting"
          and len(walk) == 4, walk)
    start, seen = view.row.current(), []
    for _turn in walk:
        keys[0].activated.emit()
        settle(400)
        seen.append(view.row.current())
    at = walk.index(start)
    check("Ctrl+PgDown opens each button in turn and comes round", seen == walk[at + 1:] + walk[:at + 1], (start, seen))
    seen = []
    for _turn in walk:
        keys[1].activated.emit()
        settle(400)
        seen.append(view.row.current())
    check("Ctrl+PgUp goes the other way round", seen == list(reversed(walk[:at])) + list(reversed(walk[at:])),
          (start, seen))
    shot("06_back_on_the_duo.png")
    view.row.setFocus()
    settle(200)
    focus = QApplication.focusWidget()
    if focus is not None and (focus is dock or dock.isAncestorOf(focus)):
        before = view.row.current()
        QTest.keyClick(focus, Qt.Key.Key_PageDown, Qt.KeyboardModifier.ControlModifier)
        settle(400)
        check("typed with the focus in the dock, Ctrl+PgDown opens the next button",
              view.row.current() == walk[(walk.index(before) + 1) % len(walk)], (before, view.row.current()))
        QTest.keyClick(QApplication.focusWidget() or dock, Qt.Key.Key_PageUp, Qt.KeyboardModifier.ControlModifier)
        settle(400)
        check("and Ctrl+PgUp comes back", view.row.current() == before, (before, view.row.current()))
    else:
        print("no keyboard focus in this display: the keys are not typed", flush=True)

    # --- the words of the history and of the predicates, in the language of QGIS ------------------------------------
    from filter_mate.ui.widgets.spatial_row import predicate_word, summary_text
    plain = ["Intersect", "Contain", "Are within", "Cross"]
    words = [predicate_word(name) for name in plain]
    print("predicates:", words, flush=True)
    check("the predicates of a panel are in the language of QGIS", (words != plain) == translated
          and all(words) and (not translated or not set(words) & set(plain)), words)
    said = summary_text(dict(targets=[dict(layer_id="x", layer_name="Roads")], filter_source=True,
                             settings=dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                                           other_layers_combine_operator="", buffer_value=0.0,
                                           buffer_value_expression="")))
    # « Intersecte » holds « Intersect »: the word is compared whole
    check("and so is the summary of a spatial filter", said.startswith("Roads · ")
          and said.split(" · ")[1].split(" ")[0] == words[0].split(" ")[0], said)
    layer.setSubsetString('"stars" > 40')
    plugin.app._undo_redo_handler.push_filter_to_history(layer, {"task": {"layers": []}}, layer.featureCount(),
                                                         "ogr", 1)
    label = plugin.app.history_manager.peek_undo().description
    print("a filter of the dock in the history:", label, flush=True)
    check("a filter of the dock is named in the language of QGIS", label.endswith('"stars" > 40')
          and label.startswith("Filter: ") != translated and ":" in label, label)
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
