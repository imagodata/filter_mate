"""EXPORTING writes what is ticked, and nothing else, in the complete plugin, run by QGIS with --code.

Same harness as check_native_duo.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (decided by the user on 24/12/2026: « oui, seules les lignes cochées »):

- a line that is not ticked has a field that cannot be used, and Export does not tick it: no projection, no styles, no
  folder, no archive, whatever its field shows;
- the format is the exception: nothing is written without one, the one shown is used and its line says so;
- a ticked line is written with what its field shows when Export is clicked;
- a project opened again has the lines it was saved with, and Export writes them.
"""
import faulthandler
import json
import os
import shutil
from pathlib import Path
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "EXPORTING writes what is ticked",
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
        ring = ",".join(f"{x + dx} {y + dy}" for dx, dy in ((0, 0), (900, 0), (900, 900), (0, 900), (0, 0)))
        quarters.append((f"POLYGON(({ring}))", (index + 1, name)))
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


KEYS = ("HAS_PROJECTION_TO_EXPORT", "HAS_STYLES_TO_EXPORT", "HAS_DATATYPE_TO_EXPORT", "HAS_OUTPUT_FOLDER_TO_EXPORT",
        "HAS_ZIP_TO_EXPORT")
LINES = dict(zip(KEYS, ("projection", "styles", "format", "folder", "zip")))


def steps(dock, layers, click, shot, view):
    from unittest import mock
    from qgis.core import QgsCoordinateReferenceSystem
    from qgis.PyQt.QtWidgets import QFileDialog
    native, project, parts = dock._fm_native, QgsProject.instance(), dock.widgets["EXPORTING"]

    def widget(key):
        return parts[key]["WIDGET"]

    def options():
        return dock.project_props["EXPORTING"]

    def ticked():
        """The lines that are ticked: the box, its key and the option all say so, or the one that differs is named."""
        found = []
        for key, name in LINES.items():
            said = (native.exporting.lines["exporting." + name].box.isChecked(), widget(key).isChecked(),
                    bool(options().get(key)))
            if any(said):
                found.append(name if all(said) else f"{name} {said}")
        return found

    def tick(name, path=None):
        """A click on the box of the line; ``path``: what is answered to the dialog it opens."""
        box = native.exporting.lines["exporting." + name].box
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=str(path or "")), \
                mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(path or ""), "")):
            box.click()
            settle(300)

    def export(folder):
        """Export is clicked: the files that come in ``folder``."""
        before = {item.name for item in folder.iterdir()} \
            if folder.exists() else set()
        started = []
        dock.launchingTask.connect(started.append)
        dock.pushButton_action_export.click()
        settle(300)
        recap = getattr(dock, "_export_recap_dialog", None)
        if recap is not None:
            recap.accept()
        dock.launchingTask.disconnect(started.append)
        until(idle, 60)
        settle(1200)
        return started, sorted({item.name for item in folder.iterdir()} - before) if folder.exists() else []

    def crs_of(path):
        layer = QgsVectorLayer(str(path), "written", "ogr")
        return layer.crs().authid() if layer.isValid() else "not a layer"

    ordinary = str(WORK / "ordinary.qgz")
    require("the project is saved", project.write(ordinary), project.error())
    until(idle, 30)
    click("exporting")
    settle(600)
    require("EXPORTING in cards", native.exporting.on)
    check("nothing is ticked to begin with", ticked() == [], ticked())
    fields = {name: widget(key[4:]).isEnabled() for key, name in LINES.items()}
    check("the field of a line that is not ticked cannot be used", not any(fields.values()), fields)
    check("two of them show something", widget("PROJECTION_TO_EXPORT").crs().isValid()
          and bool(widget("STYLES_TO_EXPORT").currentText()), widget("STYLES_TO_EXPORT").currentText())

    require("two layers are chosen", pick(native.exported, "Lieux", "Arbres"))
    settle(300)
    first = WORK / "first"
    first.mkdir()
    tick("format")
    kinds = widget("DATATYPE_TO_EXPORT")
    kinds.setCurrentIndex(next(row for row in range(kinds.count()) if kinds.itemText(row).lower() == "geojson"))
    tick("folder", first)
    check("the format and the folder are ticked", ticked() == ["format", "folder"], ticked())
    started, files = export(first)
    check("Export starts", started == ["export"], started)
    check("Export ticked nothing by itself", ticked() == ["format", "folder"], ticked())
    check("two files, without styles", sorted(Path(name).suffix for name in files) == [".geojson"] * 2, files)
    shot("01_two_lines.png")

    # --- the projection and the styles, ticked ----------------------------------------------------------------------
    second = WORK / "second"
    second.mkdir()
    tick("folder")
    check("unticked, the folder is empty", ticked() == ["format"] and not widget("OUTPUT_FOLDER_TO_EXPORT").text(),
          ticked())
    tick("folder", second)
    kinds.setCurrentIndex(next(row for row in range(kinds.count()) if kinds.itemText(row).upper() == "GPKG"))
    tick("projection")
    tick("styles")
    widget("PROJECTION_TO_EXPORT").setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    settle(300)
    check("four lines", ticked() == ["projection", "styles", "format", "folder"], ticked())
    kinds.setCurrentIndex(next(row for row in range(kinds.count()) if "SHAPE" in kinds.itemText(row).upper()
                               or kinds.itemText(row).upper() == "SHP"))
    _started, files = export(second)
    shapes = [name for name in files if name.endswith(".shp")]
    check("written with what they say", len(shapes) == 2
          and all(crs_of(second / name) == "EPSG:3857" for name in shapes)
          and any(name.lower().endswith((".qml", ".sld")) for name in files), files)
    shot("02_four_lines.png")

    # --- another project, then this one again -----------------------------------------------------------------------
    def opens(path):
        require(f"{Path(path).name} opens", project.read(path), project.error())
        until(lambda: dock.current_layer is not None and idle(), 60)
        settle(2500)
        if not native.exporting.layers.isVisible():
            click("exporting")
        settle(600)

    require("the project is saved with its lines", project.write(ordinary), project.error())
    until(idle, 30)
    shutil.copy(ordinary, WORK / "other.qgz")  # a file FilterMate never saw
    opens(str(WORK / "other.qgz"))
    check("a project never seen has no line ticked, and nothing of the one before", ticked() == []
          and not widget("OUTPUT_FOLDER_TO_EXPORT").text() and native.exported.names() == []
          and widget("PROJECTION_TO_EXPORT").crs() == project.crs(),
          (ticked(), widget("OUTPUT_FOLDER_TO_EXPORT").text(), widget("PROJECTION_TO_EXPORT").crs().authid(),
           project.crs().authid(), native.exported.names()))
    tick("projection")
    dock.set_exporting_properties()  # as a change of section does
    check("its projection ticked is its own, and stays", ticked() == ["projection"]
          and widget("PROJECTION_TO_EXPORT").crs() == project.crs(), widget("PROJECTION_TO_EXPORT").crs().authid())
    tick("projection")
    tick("styles")
    check("one line for the other project", ticked() == ["styles"], ticked())
    shot("03_other_project.png")
    opens(ordinary)
    check("opened again, the project has its lines", ticked() == ["projection", "styles", "format", "folder"],
          (ticked(), options()))
    check("and what they say", widget("PROJECTION_TO_EXPORT").crs().authid() == "EPSG:3857"
          and widget("OUTPUT_FOLDER_TO_EXPORT").text() == str(second)
          and "SHAPE" in kinds.currentText().upper(), (options(), kinds.currentText()))
    check("their fields can be used", all(widget(key[4:]).isEnabled() for key in KEYS[:4]))
    check("its layers to export too", native.exported.names() == ["Arbres", "Lieux"], native.exported.names())
    shot("04_opened_again.png")
    opens(str(WORK / "other.qgz"))
    check("and the other project its own", ticked() == ["styles"], (ticked(), options()))
    opens(ordinary)

    # --- unticked again ---------------------------------------------------------------------------------------------
    for name in list(ticked()):
        tick(name.split(" ")[0])
    check("all unticked", ticked() == [], ticked())
    if native.exported.names() == []:
        pick(native.exported, "Lieux")
    before = {item.name for item in second.iterdir()}
    started, _files = export(WORK)
    check("without a format, Export uses the one shown and ticks its line, no other", started == ["export"]
          and ticked() == ["format"] and widget("DATATYPE_TO_EXPORT").isEnabled(), (started, ticked()))
    check("without a folder, it does not write in the one unticked", before == {item.name for item in second.iterdir()})
    shot("05_unticked.png")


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
