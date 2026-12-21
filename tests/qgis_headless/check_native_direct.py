"""« Filter directly » in EXPLORING and FILTERING, in the complete plugin, run by QGIS with --code.

Same harness as check_native_duo.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (Simon, 18/12/2026: « Une seule pour le dock », as the mockup has it):

- the menu of EXPLORING has « Filter directly » after « Follow the active layer », the menu of FILTERING has it too:
  one option for the whole dock, unticked in a new project, kept with the project;
- ticked, nothing is filtered by the tick itself; then each feature chosen in EXPLORING filters after a pause, by the
  path of the button: one filter for each choice, one step of Undo each, the band goes blue;
- nothing filters by itself after a filter, after Undo, after a change of word in FILTERING, nor when the project is
  read again; the option is still ticked then, and a choice filters again;
- Filter of the bar is off while nothing waits, with the tooltip of the panels, on again for a choice that waits;
  Undo and Unfilter stay;
- unticked, a choice waits for Filter again; a panel made while it is on filters at each choice too;
- « Centroids instead of outlines » changed after a filter turns Filter on again, and filters nothing by itself;
- another group chosen (One, Several, Expression) filters nothing; an expression typed filters nothing until Enter,
  which keeps it in its field, and Enter on the same one again nothing more (the review of 18/12/2026); unticked,
  Enter keeps it too and filters nothing, Filter then filters with it (20/12/2026);
- two features of the same name are two choices: the second one filters too.
- with « Replace », the list of One still offers every feature after a choice filtered: another one takes its place,
  without Unfilter (the bench of 20/12/2026: it offered only the feature the filter left, and NULL).
"""
import faulthandler
import json
import os
from pathlib import Path
import sys
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()
NAMES = ("Centre", "Port", "Gare", "Sainte-Anne", "Plateau", "Universit\u00e9")
STREETS = ("Libert\u00e9", "Gambetta", "Libert\u00e9", "Jaur\u00e8s")


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "« Filter directly » in EXPLORING and FILTERING",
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


def make(name, geometry, fields, rows):
    memory = QgsVectorLayer(f"{geometry}?crs=EPSG:2154&" + "&".join("field=" + f for f in fields), name, "memory")
    features = []
    for wkt, values in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes(list(values))
        item.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path + "|layername=" + name, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def city():
    import random
    rng = random.Random(5)
    quarters, points = [], {"Lieux": [], "Arbres": [], "Arrets": []}
    for index, name in enumerate(NAMES):
        x, y = 650000 + (index % 3) * 1000, 6860000 - (index // 3) * 1000
        quarters.append((f"POLYGON(({x} {y},{x+900} {y},{x+900} {y+900},{x} {y+900},{x} {y}))", (index + 1, name)))
        for layer, count in (("Lieux", 12), ("Arbres", 15), ("Arrets", 6)):
            for _ in range(count if index == 0 else count // 2 + index):
                points[layer].append((f"POINT({x + rng.uniform(20, 880)} {y + rng.uniform(20, 880)})",
                                      (len(points[layer]) + 1, rng.choice(("cafe", "bar", "museum")))))
    layers = [make("Quartiers", "Polygon", ("id:integer", "nom:string(30)"), quarters)]
    for name, rows in points.items():
        layers.append(make(name, "Point", ("id:integer", "type:string(20)"), rows))
    # Two streets of the same name, as in many towns: two choices, not one
    streets = [(f"LINESTRING({650100 + 400 * index} 6860100,{650100 + 400 * index} 6858500)", (index + 1, name))
               for index, name in enumerate(STREETS)]
    layers.append(make("Rues", "LineString", ("id:integer", "nom:string(30)"), streets))
    return layers


def pick(field, *names):
    """The rows of these names, in the list the field opens, by clicks; then Escape."""
    QTest.mouseClick(field, Qt.MouseButton.LeftButton)
    settle(250)
    model = field.list.model()
    for name in names:
        row = next(row for row in range(model.rowCount()) if str(model.index(row, 0).data()).startswith(name))
        QTest.mouseClick(field.list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         field.list.visualRect(model.index(row, 0)).center())
        settle(250)
    QTest.keyClick(field.list, Qt.Key.Key_Escape)
    settle(200)
    return not field.popup.isVisible()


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
    layers = city()
    for layer in reversed(layers):
        project.addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(layers[0])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    from filter_mate.adapters.modules import store
    from filter_mate.ui.controllers.action_tips import FILTER_BUTTON, direct_tip
    native, panels, modules = dock._fm_native, dock._fm_panels, dock._fm_modules
    cards, choice = native.filtering, native.choice
    require("the cards and the band", cards is not None and cards.on and cards.joined and choice.on)
    require("« Filter directly » of EXPLORING is made with them", getattr(dock, "_fm_direct", None) is not None)
    strip = native.extras()._strip
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                redo="pushButton_action_redo_filter", unfilter="pushButton_action_unfilter").items()}
    translated = QCoreApplication.translate("Modules", "Opens with") != "Opens with"
    print("a catalogue of another language is loaded:", translated, flush=True)
    launched = []  # each task the dock is asked, as its button asks it

    def asked(name):
        launched.append(name)
        if name == "filter":  # who asked it, in out.log
            print("filter asked:", " < ".join(f"{frame.name}:{frame.lineno}" for frame in
                                              reversed(traceback.extract_stack()[-10:-1])), flush=True)
    dock.launchingTask.connect(asked)

    def filters():
        return launched.count("filter")

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    def quarters():
        return project.mapLayersByName("Quartiers")[0]

    def names():
        return sorted(feature["nom"] for feature in quarters().getFeatures())

    def box():
        return dock.mFeaturePickerWidget_exploring_single_selection.findChild(QComboBox)

    def choose(name, nth=0):
        """One feature, by its row in the list (the ``nth`` of that name): a gesture of the user (``activated``)."""
        listed = box()
        if not until(lambda: name in [listed.itemText(row) for row in range(listed.count())], 10):
            print(f"{name} is not in the list:", [listed.itemText(row) for row in range(listed.count())],
                  repr(listed.lineEdit().text() if listed.lineEdit() else None), repr(dock.current_layer.subsetString()),
                  flush=True)
        row = [row for row in range(listed.count()) if listed.itemText(row) == name][nth]
        listed.setCurrentIndex(row)
        listed.activated.emit(row)

    def landed_on(count, condition):
        """The filter number ``count`` asked by itself is over, ``condition`` holds, the band is blue."""
        until(lambda: filters() >= count, 10)
        settle(300)
        until(lambda: idle() and condition() and strip.state() == "kept", 60)
        settle(1200)
        return filters() == count and condition() and strip.state() == "kept"

    def group(key):
        """One of the segments One, Several, Expression clicked."""
        QTest.mouseClick(choice.segments(choice.current()).button(key), Qt.MouseButton.LeftButton)
        settle(300)

    def landed(count, wanted):
        """The filter number ``count`` asked by itself is over: the layer shows ``wanted``, the band is blue."""
        until(lambda: filters() >= count, 10)
        settle(300)
        until(lambda: idle() and names() == wanted and strip.state() == "kept", 60)
        settle(1200)

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(300)
        until(idle, 60)
        settle(1200)

    def entry(key):
        """(the menu of ``key``, its entry « Filter directly », the names of its entries)."""
        menu = panels.build_menu(key, dock)
        actions = [action.objectName() for action in menu.actions()]
        return menu, next((action for action in menu.actions() if action.objectName() == "action_panel_direct"),
                          None), actions

    def toggle(key):
        menu, direct, _names = entry(key)
        direct.trigger()
        settle(400)
        menu.deleteLater()

    def stays(count, seconds=3.0):
        """Nothing more is filtered by itself for a while."""
        return not until(lambda: filters() > count, seconds) and filters() == count

    # --- the entry, in the menus of EXPLORING and FILTERING ---------------------------------------------------------
    menu, direct, actions = entry("exploring")
    check("the menu of EXPLORING has « Filter directly », unticked", direct is not None and direct.isCheckable()
          and not direct.isChecked() and direct.isEnabled(), actions)
    check("after « Follow the active layer », as in the mockup", direct is not None
          and actions.index("action_panel_direct") == actions.index("action_exploring_follow_layer") + 1, actions)
    print("« Filter directly »:", direct.text(), "|", direct.toolTip(), flush=True)
    check("its name is in the language of QGIS", (direct.text() != "Filter directly") == translated, direct.text())
    menu.ensurePolished()
    menu.adjustSize()
    shot("01_menu_of_exploring.png", menu)
    menu.deleteLater()
    menu, direct, actions = entry("filtering")
    check("the menu of FILTERING has it too", direct is not None and not direct.isChecked(), actions)
    menu.deleteLater()

    # --- ticked: each choice in EXPLORING filters -------------------------------------------------------------------
    require("the layers to filter", pick(cards.field, "Lieux", "Arbres"))
    settle(600)
    before = filters()
    toggle("exploring")
    check("ticked, it is kept with the project", store.direct() is True
          and project.readBoolEntry("FilterMate", "filter_directly", False)[0] is True)
    check("the tick filters nothing by itself", stays(before) and not quarters().subsetString(),
          (launched, quarters().subsetString()))
    choose("Centre")
    check("the choice does not filter at once: after a pause", filters() == before, launched)
    landed(before + 1, ["Centre"])
    check("a feature chosen in EXPLORING filters by itself", filters() == before + 1 and names() == ["Centre"],
          (launched, names()))
    check("as the button: the band is blue", strip.state() == "kept", (strip.state(), strip.value()))
    check("Filter is off, nothing waits; Undo and Unfilter stay", until(lambda: not bar["filter"].isEnabled(), 5)
          and bar["undo"].isEnabled() and bar["unfilter"].isEnabled() and modules.direct_idle(),
          {name: button.isEnabled() for name, button in bar.items()})
    tip = dock._action_tips.idle_text(FILTER_BUTTON)
    print("the tooltip of Filter, off:", tip, flush=True)
    check("its tooltip is the one of the panels", tip == direct_tip(), tip)
    compare = getattr(getattr(getattr(dock, "_controller_integration", None), "compare_controller", None), "button",
                      None)
    print("Compare:", compare is not None and compare.isVisible(), compare is not None and compare.isEnabled(),
          flush=True)
    shot("02_first_choice_filtered.png")
    check("nothing more after the filter: the lists read again choose nothing", stays(before + 1), launched)
    check("Filter stays off", not bar["filter"].isEnabled())

    press(cards.ways.button("add"))
    check("a word changed in FILTERING filters nothing by itself", stays(before + 1), launched)
    check("the choice waits for it: Filter is on", until(lambda: bar["filter"].isEnabled(), 5)
          and strip.state() == "chosen", (bar["filter"].isEnabled(), strip.state()))
    shot("03_word_changed_waits.png")
    choose("Port")
    landed(before + 2, ["Centre", "Port"])
    check("a second feature chosen filters by itself too", filters() == before + 2
          and names() == ["Centre", "Port"], (launched, names()))
    check("Filter is off again", until(lambda: not bar["filter"].isEnabled(), 5) and strip.state() == "kept",
          (bar["filter"].isEnabled(), strip.state()))
    shot("04_second_choice_filtered.png")

    press(bar["undo"])
    check("one Undo takes back the second filter alone", until(lambda: names() == ["Centre"], 15), names())
    press(bar["undo"])
    check("a second Undo takes back the first", until(lambda: names() == sorted(NAMES), 15), names())
    check("Undo filters nothing by itself", stays(before + 2), launched)
    press(cards.ways.button("replace"))
    shot("05_after_two_undo.png")

    # --- the project read again -------------------------------------------------------------------------------------
    filename = WORK / "direct.qgz"
    require("the project saves", project.write(filename.as_posix()), project.error())
    count = filters()
    require("the project reloads", project.read(filename.as_posix()), project.error())
    app = plugin.app
    until(lambda: dock.widgets_initialized and idle() and not getattr(app, "_loading_new_project", False)
          and not getattr(app, "_initializing_project", False), 60)
    settle(2500)
    qgis.utils.iface.setActiveLayer(quarters())
    settle(2000)
    check("read again, the option is still on", store.direct() is True)
    menu, direct, actions = entry("exploring")
    check("and still ticked in the menu", direct is not None and direct.isChecked(), actions)
    menu.deleteLater()
    check("and nothing filters by itself at the opening", stays(count, 5) and not quarters().subsetString(),
          (launched[count:], quarters().subsetString()))
    shot("06_project_read_again.png")
    choose("Gare")
    landed(count + 1, ["Gare"])
    check("a choice filters again", filters() == count + 1 and names() == ["Gare"], (launched[count:], names()))
    shot("07_choice_after_reading.png")

    # --- unticked, from FILTERING --------------------------------------------------------------------------------
    toggle("filtering")
    check("unticked, the project says it off", store.direct() is False
          and project.readBoolEntry("FilterMate", "filter_directly", True) == (False, True))
    check("the layer keeps its filter", names() == ["Gare"], names())
    count = filters()
    choose("Gare")  # the one the layer shows: Filter would leave it so
    press(cards.ways.button("add"))
    choose("Port")
    check("a choice waits for Filter again", stays(count) and until(lambda: bar["filter"].isEnabled(), 5),
          (launched[count:], bar["filter"].isEnabled()))
    press(bar["filter"])
    check("Filter applies it", until(lambda: names() == ["Gare", "Port"], 15) and filters() == count + 1, names())
    press(bar["unfilter"])
    check("Unfilter gives the layer back", until(lambda: not quarters().subsetString(), 15),
          quarters().subsetString())

    # --- a panel made while it is on -------------------------------------------------------------------------------
    toggle("exploring")
    made = modules.create("Later", allow_empty=True)
    settle(900)
    held = {module["id"]: module for module in store.read_modules(project)}
    check("a panel made while it is on filters at each choice too", held.get(made, {}).get("auto") is True,
          held.get(made))
    menu, direct, actions = entry("module_" + made)
    check("its menu says it is on", direct is not None and direct.isChecked(), actions)
    menu.deleteLater()
    dock._fm_sections.open_section("filtering")  # EXPLORING and FILTERING again, in the place of the panel
    settle(900)
    require("EXPLORING and FILTERING shown together again", native.joined is True and store.direct() is True,
            (native.joined, store.direct()))

    # --- « Centroids instead of outlines » after a filter -----------------------------------------------------------
    require("the quarters are the source layer", dock.current_layer == quarters())
    require("the streets are a layer to filter too", pick(cards.field, "Rues"))
    settle(600)
    count = filters()
    choose("Sainte-Anne")
    check("a choice filters, the streets with it", landed_on(count + 1, lambda: names() == ["Sainte-Anne"]),
          (launched[count:], names()))
    check("Filter is off", until(lambda: not bar["filter"].isEnabled(), 5))
    box_of_centroids = cards.target_centroids
    require("« Centroids instead of outlines » can be ticked", box_of_centroids.isEnabled(),
            box_of_centroids.toolTip())
    box_of_centroids.click()
    settle(600)
    check("« Centroids » changed: Filter is on again, the band says the choice waits",
          until(lambda: bar["filter"].isEnabled() and strip.state() == "chosen", 5),
          (bar["filter"].isEnabled(), strip.state()))
    check("and nothing is filtered by itself", stays(count + 1), launched[count:])
    shot("08_centroids_wait_for_filter.png")
    box_of_centroids.click()
    settle(600)
    check("« Centroids » as they were: what the layers hold, Filter off again",
          until(lambda: not bar["filter"].isEnabled() and strip.state() == "kept", 5),
          (bar["filter"].isEnabled(), strip.state()))
    press(bar["unfilter"])

    # --- « Replace »: the next choice takes the place of the last one, without Unfilter ----------------------------
    # Before an expression is typed: while the lists are linked, it filters the list of One too (asked on 24/11/2026)
    press(cards.ways.button("replace"))
    count = filters()
    choose("Centre")
    check("« Replace »: a choice filters", landed_on(count + 1, lambda: names() == ["Centre"]),
          (launched[count:], names()))

    def offered():
        return [box().itemText(row) for row in range(box().count())]
    check("the list of One still offers every quarter, not only the one the filter left",
          until(lambda: all(name in offered() for name in NAMES), 10), offered())
    shot("08b_replace_offers_every_quarter.png")
    choose("Port")
    check("another quarter chosen takes the place of the first one, without Unfilter",
          landed_on(count + 2, lambda: names() == ["Port"]), (launched[count:], names()))
    press(bar["unfilter"])

    # --- another group, an expression typed (the review of 18/12/2026) -------------------------------------------
    field = dock.mFieldExpressionWidget_exploring_custom_selection
    field.setExpression("\"nom\" = 'Centre'")  # set before: valid, and not what the layers hold
    settle(600)
    count = filters()
    group("custom_selection")
    check("another group chosen filters nothing by itself", choice.current() == "custom_selection"
          and stays(count), (choice.current(), launched[count:]))
    line = field.findChild(QComboBox).lineEdit()
    line.clear()
    QTest.keyClicks(line, "\"nom\" =")
    settle(900)  # a pause longer than the one of a choice, in an expression QGIS cannot read
    QTest.keyClicks(line, " 'Plateau'")
    settle(900)  # a pause in an expression QGIS reads
    check("an expression typed filters nothing, with pauses", stays(count) and line.text() == "\"nom\" = 'Plateau'",
          (line.text(), launched[count:]))
    shot("09_expression_typed_waits.png")
    QTest.keyClick(line, Qt.Key.Key_Return)
    check("Enter filters it", landed_on(count + 1, lambda: names() == ["Plateau"]), (launched[count:], names()))
    QTest.keyClick(line, Qt.Key.Key_Return)
    check("Enter on the same one again filters nothing more", stays(count + 1), launched[count:])
    shot("10_expression_validated.png")
    group("single_selection")
    check("back to One filters nothing by itself", choice.current() == "single_selection" and stays(count + 1),
          (choice.current(), launched[count:]))
    press(bar["unfilter"])

    # --- unticked: Enter keeps the expression for Filter (Simon, 20/12/2026: « Corriger »; it emptied the field) ---
    toggle("filtering")
    require("unticked from FILTERING", store.direct() is False, store.direct())
    group("custom_selection")
    count = filters()
    line = field.findChild(QComboBox).lineEdit()
    line.clear()
    QTest.keyClicks(line, "\"nom\" = 'Port'")
    QTest.keyClick(line, Qt.Key.Key_Return)
    settle(900)
    check("unticked, Enter keeps the expression in its field and filters nothing",
          stays(count) and line.text() == "\"nom\" = 'Port'" and field.expression() == "\"nom\" = 'Port'",
          (line.text(), field.expression(), launched[count:]))
    shot("10b_unticked_enter_keeps.png")
    check("Filter is on for it", until(lambda: bar["filter"].isEnabled(), 5))
    press(bar["filter"])
    check("Filter filters with it", until(lambda: names() == ["Port"], 15) and filters() == count + 1,
          (launched[count:], names()))
    press(bar["unfilter"])
    group("single_selection")
    toggle("filtering")
    require("ticked again", store.direct() is True, store.direct())

    # --- two features of the same name ---------------------------------------------------------------------------
    streets = project.mapLayersByName("Rues")[0]
    qgis.utils.iface.setActiveLayer(streets)
    require("the streets are the source layer", until(lambda: dock.current_layer == streets and idle(), 15))
    settle(1500)
    if choice.current() != "single_selection":
        group("single_selection")
    press(cards.ways.button("add"))  # the list offers what a filter hides too
    count = filters()
    choose("Libert\u00e9")
    first = landed_on(count + 1, lambda: bool(streets.subsetString()))
    check("the first of two streets of the same name filters", first, (launched[count:], streets.subsetString()))
    held = streets.subsetString()
    check("Filter is off: it is what the layer holds", until(lambda: not bar["filter"].isEnabled(), 5))
    choose("Libert\u00e9", 1)
    check("the second one is another choice: it filters too", landed_on(count + 2, lambda: True)
          and streets.subsetString() != held, (launched[count:], held, streets.subsetString()))
    shot("11_second_street_of_the_same_name.png")
    press(bar["unfilter"])
    press(cards.ways.button("replace"))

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
