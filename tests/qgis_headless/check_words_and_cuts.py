"""Words and cuts of the dock, in the complete plugin, run by QGIS with --code (lot U3 of the audit of 23/12/2026).

Same harness as check_native_duo.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE), in the
language QGIS is started in (``--lang``).

What it holds:

- the ends of a buffer are said in the language of the user (« Rond », « Plat », « Carré ») and stored by their key;
- a buffer has 8 segments per quarter circle unless its layer says otherwise;
- the names of the sections are never translated (« FILTERING », not « FILTRAGE »);
- the list of one feature of EXPLORING leaves its line empty while nothing is chosen, where QGIS wrote « NULL », and
  what the user types in it stays;
- the keys are written in the tooltips of what they do: Undo, Redo, the pencil, the list of the tabs, the badge.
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
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import QAbstractButton, QComboBox, QLabel, QTabWidget, QToolBox
from qgis.PyQt.QtTest import QTest
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "words and cuts (lot U3 of the audit of 23/12/2026)",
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


NAMES = ("Centre", "Port", "Gare", "Sainte-Anne", "Plateau", "Universit\u00e9")


def city():
    import random
    rng = random.Random(5)
    quarters, points = [], {"Lieux": [], "Arbres": [], "Arrets": []}
    for index, name in enumerate(NAMES):
        x, y = 650000 + (index % 3) * 1000, 6860000 - (index // 3) * 1000
        quarters.append((f"POLYGON(({x} {y},{x + 900} {y},{x + 900} {y + 900},{x} {y + 900},{x} {y}))", (index + 1, name)))
        for layer, count in (("Lieux", 12), ("Arbres", 15), ("Arrets", 6)):
            for _ in range(count if index == 0 else count // 2 + index):
                points[layer].append((f"POINT({x + rng.uniform(20, 880)} {y + rng.uniform(20, 880)})",
                                      (len(points[layer]) + 1, rng.choice(("cafe", "bar", "museum")))))
    layers = [make("Quartiers", "Polygon", ("id:integer", "nom:string(30)"), quarters)]
    for name, rows in points.items():
        layers.append(make(name, "Point", ("id:integer", "type:string(20)"), rows))
    return layers


def pick(field, *names):
    """The rows of these names, in the list the field opens, by clicks; then Escape."""
    QTest.mouseClick(field, Qt.MouseButton.LeftButton)
    settle(250)
    opened = field.popup.isVisible() and field.list.isVisible()
    model = field.list.model()
    for name in names:
        row = next(row for row in range(model.rowCount()) if str(model.index(row, 0).data()).startswith(name))
        QTest.mouseClick(field.list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         field.list.visualRect(model.index(row, 0)).center())
        settle(250)
        opened = opened and field.popup.isVisible()
    field.popup.grab().save(str(SHOTS / (field.objectName() + ".png")))
    QTest.keyClick(field.list, Qt.Key.Key_Escape)
    settle(200)
    return opened and not field.popup.isVisible()


def said(keys):
    """``keys`` as the system writes them (« Ctrl+Maj+E » in a French Qt)."""
    return QKeySequence(keys).toString(QKeySequence.SequenceFormat.NativeText)


def steps(dock, layers, click, shot, view):
    native = dock._fm_native
    quarters, places, trees, stops = layers
    cards = native.filtering
    # The language of the run, read in a word of the catalogue this lot did not touch
    french = QCoreApplication.translate("Modules", "Spatial filter") == "Filtre spatial"
    require("the cards of the duo", cards is not None and cards.on)

    # --- the ends of a buffer: a word of the language, a key of the plugin ---------------------------------------
    ends, segments = dock.comboBox_filtering_buffer_type, dock.mQgsSpinBox_filtering_buffer_segments
    words = [ends.itemText(row) for row in range(ends.count())]
    check("the ends of a buffer are said in the language", words == (
        ["Rond", "Plat", "Carr\u00e9"] if french else ["Round", "Flat", "Square"]), words)
    check("and kept by their key", [ends.itemData(row) for row in range(ends.count())] == ["Round", "Flat", "Square"],
          [ends.itemData(row) for row in range(ends.count())])
    check("8 segments for a layer that said nothing", segments.value() == 8
          and dock.PROJECT_LAYERS[quarters.id()]["filtering"]["buffer_segments"] == 8,
          (segments.value(), dock.PROJECT_LAYERS[quarters.id()]["filtering"].get("buffer_segments")))

    # --- the names of the sections are no words to translate ----------------------------------------------------
    texts = [widget.text() for widget in dock.findChildren(QLabel)]
    texts += [widget.text() for widget in dock.findChildren(QAbstractButton)]
    for box in dock.findChildren(QToolBox):
        texts += [box.itemText(row) for row in range(box.count())]
    for tabs in dock.findChildren(QTabWidget):
        texts += [tabs.tabText(row) for row in range(tabs.count())]
    wrong = sorted({text for text in texts if text.strip().upper() in ("FILTRAGE", "EXPORT", "EXPORTATION")})
    check("FILTERING and EXPORTING keep their names", not wrong, wrong)

    # --- the list of one feature: no « NULL » where nothing is chosen ---------------------------------------------
    # Once the plugin is done starting: a second after its dock shows, it reads the layer again and puts the feature
    # it remembers back in this list, over what is being typed there (``_ensure_ui_enabled_after_startup``).
    settle(3000)
    until(lambda: not getattr(dock, "_deferred_layer_changes", None) and idle(), 15)
    picker = dock.mFeaturePickerWidget_exploring_single_selection
    combo = picker.findChild(QComboBox)
    edit = combo.lineEdit()
    null = QgsApplication.nullRepresentation()
    invitation = QCoreApplication.translate("AgentWidgets", "Type a name")
    check("nothing chosen: its line is empty", until(lambda: edit.text() == "", 10), repr(edit.text()))
    check("and invites to type a name", edit.placeholderText() == invitation
          and (invitation == "Tapez un nom" if french else invitation == "Type a name"), edit.placeholderText())
    check("its entry is still the empty one of QGIS", combo.itemText(combo.currentIndex()) == null
          and not picker.feature().isValid(), (combo.currentIndex(), combo.itemText(combo.currentIndex())))
    popup = combo.completer().popup() if combo.completer() is not None else None
    check("no list opened by itself", not combo.view().isVisible() and (popup is None or not popup.isVisible()))
    shot("02_nothing_chosen.png")
    changes = []
    picker.featureChanged.connect(lambda *_args: changes.append(picker.feature().id()))
    picker.setFeature(1)
    check("a feature chosen is written", until(lambda: edit.text() == "Centre", 10), repr(edit.text()))
    from filter_mate.ui.widgets.custom_widgets import clear_feature_picker_feature, feature_picker_is_empty
    clear_feature_picker_feature(picker)
    check("cleared: empty again, and the plugin reads it empty", until(
        lambda: edit.text() == "" and feature_picker_is_empty(picker), 10), (repr(edit.text()), changes))
    del changes[:]
    settle(600)
    check("emptying the line chose nothing", not changes and not picker.feature().isValid(), changes)
    edit.setFocus()
    QTest.keyClicks(edit, "Por")
    settle(900)
    check("what is typed stays", edit.text() == "Por", repr(edit.text()))
    shot("03_typed.png")
    QTest.keyClick(edit, Qt.Key.Key_Escape)
    settle(300)
    picker.setFeature(2)
    check("the list still chooses", until(lambda: edit.text() == "Port" and picker.feature().isValid(), 10),
          repr(edit.text()))

    # --- the keys, in the tooltips of what they do --------------------------------------------------------------
    editor = dock._fm_layout_editor
    check("the pencil says its keys", editor.toggle.toolTip().endswith("(" + said("Ctrl+Shift+E") + ")")
          and len(editor.toggle.toolTip()) > len(said("Ctrl+Shift+E")) + 4, editor.toggle.toolTip())
    listed = view.row._more.toolTip().split("\n")
    check("the list of the tabs says the keys that walk them", len(listed) == 2 and said("Ctrl+PgDown") in listed[1]
          and said("Ctrl+PgUp") in listed[1], listed)
    badge = dock.backend_indicator_label.toolTip().split("\n")
    check("the badge says the key that loads the layers again", badge[-1].startswith("F5")
          and (("rechargement" in badge[-1].lower()) if french else ("Reloading" in badge[-1])), badge)
    undo, redo = dock.pushButton_action_undo_filter, dock.pushButton_action_redo_filter
    check("nothing to undo: no keys promised", said("Ctrl+Z") not in undo.toolTip().split("\n")[0], undo.toolTip())
    require("it opens, stays open and closes", pick(cards.field, "Lieux"))
    settle(600)
    QTest.mouseClick(dock.pushButton_action_filter, Qt.MouseButton.LeftButton)
    check("a filter", until(lambda: idle() and places.subsetString() != "", 30), places.subsetString())
    check("Undo says its keys with what it undoes", until(
        lambda: undo.toolTip().split("\n")[0].endswith("(" + said("Ctrl+Z") + ")"), 10), undo.toolTip())
    QTest.mouseClick(undo, Qt.MouseButton.LeftButton)
    check("undone", until(lambda: idle() and places.subsetString() == "", 30), places.subsetString())
    check("Redo says its keys", until(
        lambda: redo.toolTip().split("\n")[0].endswith("(" + said("Ctrl+Y") + ")"), 10), redo.toolTip())
    # --- an end chosen: its word on the row, its key in the layer (the layers to filter open the buffer) ------------
    cards.options.setCollapsed(False)
    settle(400)
    distance, spin = dock.pushButton_checkable_filtering_buffer_value, dock.mQgsDoubleSpinBox_filtering_buffer_value
    require("with a layer to filter, the distance can be set", distance.isEnabled())
    if not distance.isChecked():  # the ends and the segments go with the switch of the distance
        distance.click()
    spin.setValue(90)
    ends.setCurrentIndex(2)
    settle(900)
    kept = dock.PROJECT_LAYERS[quarters.id()]["filtering"]
    check("an end chosen is written by its key", kept["buffer_type"] == "Square" == ends.currentData()
          and ends.currentText() == words[2] and kept["has_buffer_type"], (
              kept["buffer_type"], ends.currentText(), kept.get("has_buffer_type"), kept.get("buffer_value")))
    shot("04_ends.png")
    ends.setCurrentIndex(0)
    settle(600)
    check("and a round one after it", dock.PROJECT_LAYERS[quarters.id()]["filtering"]["buffer_type"] == "Round",
          dock.PROJECT_LAYERS[quarters.id()]["filtering"]["buffer_type"])
    spin.setValue(0)
    distance.click()
    settle(600)
    shot("05_end.png")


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
    view = dock._fm_sections.view
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    def click(key):
        chip = view.row.chip(key)
        QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        settle(300)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    steps(dock, layers, click, shot, view)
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
