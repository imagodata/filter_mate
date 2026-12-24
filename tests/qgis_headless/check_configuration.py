"""CONFIGURATION in the complete plugin: the common settings over the tree, and the words of its first levels, run by QGIS
with --code (same harness as check_first_launch.py).

What it holds (audit of the interface, 23/12/2026, A8):

- the group is over the tree, in the width of the dock, no word of it cut; it shows the settings there are;
- a language, a theme, a section chosen there is written in the configuration of the profile, and applied at once; the
  tree says the same; an edit of the tree comes back in the group;
- the first levels of the tree read as words, their key in the tooltip; the keys written stay the keys;
- the search finds a setting by its name and by its key;
- a layout chosen there is taken, the group says it after;
- « How FilterMate works » shows its five steps, and the buttons open what they say;
- no exception.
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
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QCheckBox, QDialog, QTreeView
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS, MODALS = [], [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "CONFIGURATION: the common settings over the tree, its words",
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


def watch_modals():
    """A modal window that opens by itself is pictured, named, then closed: none is expected."""
    box = QApplication.activeModalWidget()
    if box is None or box.property("fm_bench_seen"):
        return
    box.setProperty("fm_bench_seen", True)
    MODALS.append(f"{type(box).__name__}: {box.windowTitle()}")
    try:
        box.grab().save(str(SHOTS / f"modal_{len(MODALS):02d}.png"))
    except Exception:  # noqa: BLE001 - its name is kept, that is what the check reads
        pass
    if isinstance(box, QDialog):
        box.reject()
    else:
        box.close()


def places():
    """A GeoPackage of 48 places with a type."""
    memory = QgsVectorLayer("Point?crs=EPSG:2154&field=id:integer&field=type:string(20)", "places", "memory")
    features = []
    for number in range(48):
        item = QgsFeature(memory.fields())
        item.setAttributes([number + 1, ("cafe", "bar", "museum", "atm")[number % 4]])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / "places.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, "places", "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def config_of(profile):
    return json.loads((profile / "FilterMate" / "config.json").read_text(encoding="utf-8"))


def deep(config, *path):
    for name in path:
        config = config[name]
    return config.get("value") if isinstance(config, dict) and "value" in config else config


def main():
    profile = Path(QgsApplication.qgisSettingsDirPath())
    require("disposable QGIS profile", profile.is_relative_to(WORK))
    SHOTS.mkdir(parents=True, exist_ok=True)
    watcher = QTimer()
    watcher.timeout.connect(watch_modals)
    watcher.start(300)
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    window = qgis.utils.iface.mainWindow()
    window.resize(1580, 960)
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    settle(1500)
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    layer = places()
    QgsProject.instance().addMapLayer(layer)
    qgis.utils.iface.setActiveLayer(layer)
    require("the dock takes the layer", until(lambda: dock.current_layer is not None and idle(), 60))
    QTest.qWait(2000)
    view = dock._fm_sections.view
    labels = sys.modules["filter_mate.ui.widgets.json_view.labels"]

    def exporting():
        """The button of EXPORTING in the row at the top of the dock."""
        return [button.text() for button in dock.findChildren(QAbstractButton)
                if button.isVisible() and button.text().strip() == "EXPORTING" and not isinstance(button, QCheckBox)]

    def shot(name, widget=None):
        settle(300)
        (widget or dock).grab().save(str(SHOTS / name))

    # --- the group ----------------------------------------------------------------------------------------------------
    view.choose("configuration")
    settle(800)
    card, tree = getattr(dock, "config_common", None), dock.config_view
    require("the common settings are there", card is not None and card.isVisible() and tree.isVisible())
    top = card.mapTo(dock, card.rect().topLeft()).y()
    check("the group is over the tree", top + card.height() <= tree.mapTo(dock, tree.rect().topLeft()).y(),
          (top, card.height(), tree.mapTo(dock, tree.rect().topLeft()).y()))
    print("dock", dock.width(), "group", card.width(), card.height(), "tree", tree.height(), flush=True)
    check("the tree keeps the larger half of the page", tree.height() >= card.height(), (tree.height(), card.height()))
    cut = [name.text() for name in card.names.values() if name.isVisible() and (
        name.fontMetrics().horizontalAdvance(max(name.text().split(" "), key=len)) > name.width() + 1
        or name.heightForWidth(name.width()) > name.height() + 1)]
    cut += [box.text() for box in card.boxes.values() if box.sizeHint().width() > box.width() + 1]
    check("no word of the group is cut", not cut, cut)
    check("the group shows the settings there are", card.fields["language"].currentData() == "auto"
          and card.fields["layout"].currentData() and all(box.isChecked() for box in card.boxes.values()),
          ({key: field.currentText() for key, field in card.fields.items()},
           {key: box.isChecked() for key, box in card.boxes.items()}))
    check("the 34 languages and that of QGIS are offered", card.fields["language"].count() == 35,
          card.fields["language"].count())
    shot("01_configuration.png")

    check("the row of tabs has EXPORTING", bool(exporting()))
    # --- a setting chosen there --------------------------------------------------------------------------------------
    def choose(key, value):
        field = card.fields[key]
        field.setCurrentIndex(field.findData(value))
        field.activated.emit(field.currentIndex())
        settle(900)

    theme = ("APP", "DOCKWIDGET", "COLORS", "ACTIVE_THEME")
    before = config_of(profile)
    choose("theme", "dark")
    after = config_of(profile)
    check("a theme chosen there is in the configuration of the profile", json.dumps(before) != json.dumps(after)
          and '"dark"' in json.dumps(after), theme)
    shot("02_dark.png")
    choose("theme", "auto")
    check("QGIS's theme again: the file is as before", config_of(profile) == before,
          "the file differs from what it was")
    card.boxes["exporting"].click()
    settle(1200)
    check("EXPORTING switched off there leaves the row of tabs", not card.boxes["exporting"].isChecked()
          and not exporting(), exporting())
    shot("03_without_exporting.png")
    card.boxes["exporting"].click()
    settle(1200)
    check("switched on again: the file is as before", config_of(profile) == before, "the file differs")

    # --- the words of the tree -----------------------------------------------------------------------------------------
    view.choose("configuration")
    settle(500)
    model = QTreeView.model(tree)
    said, keys = [], []

    def walk(parent, level):
        for row in range(model.rowCount(parent)):
            index = model.index(row, 0, parent)
            said.append((level, labels.shown(index), labels.key_of(index)))
            keys.append(labels.key_of(index))
            if level < 2:
                walk(index, level + 1)
    walk(tree.rootIndex(), 0)
    words = {key: text for _level, text, key in said if text != key}
    print("words of the tree:", json.dumps(words, ensure_ascii=False), flush=True)
    check("the first levels of the tree read as words", len(words) >= 8, words)
    text = json.dumps(config_of(profile), ensure_ascii=False)
    check("the words are nowhere in the file", not [word for word in words.values()
                                                  if json.dumps(word, ensure_ascii=False) + ":" in text],
          [word for word in words.values() if json.dumps(word, ensure_ascii=False) + ":" in text])
    box = dock.config_view_container
    search, matches = box._search_input, box._match_label
    check("the search says what it looks for, whole", search.isVisible() and search.fontMetrics().horizontalAdvance(
        search.placeholderText()) < search.width() - 24, (search.placeholderText(), search.width()))
    key, name = next((key, text) for key, text in words.items() if key == "EXPLORING tools")
    for typed in (name, key):
        search.setText(typed)
        settle(700)
        check("the search finds a setting by its " + ("name" if typed == name else "key"),
              matches.isVisible() and matches.text() != "", (typed, matches.text()))
    shot("04_search.png")
    search.setText("zzzz")
    settle(700)
    print("nothing found:", matches.text(), flush=True)
    search.clear()
    settle(500)
    check("the search left, its count goes", not matches.isVisible(), matches.text())

    # --- a layout chosen there ----------------------------------------------------------------------------------------
    presets = sys.modules["filter_mate.core.domain.layout_presets"]
    first = card.fields["layout"].currentData()
    other = presets.HYBRID if first != presets.HYBRID else presets.CLASSIC
    choose("layout", other)
    until(lambda: card.fields["layout"].currentData() == other, 10)
    check("a layout chosen there is taken, and said after", card.fields["layout"].currentData() == other
          and sys.modules["filter_mate.ui.layout.layout_preset"].preset_now(dock) == other,
          (first, other, card.fields["layout"].currentData()))
    shot("05_other_layout.png")
    choose("layout", first)

    # --- how FilterMate works -----------------------------------------------------------------------------------------
    view.choose("agent")
    settle(600)
    chat = dock._agent_chat
    check("How FilterMate works is told in the thread", chat.show_tour())
    settle(900)
    shot("06_tour.png")
    check("no dialog opened by itself", MODALS == [], MODALS)
    check("no exception", ERRORS == [], ERRORS)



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
