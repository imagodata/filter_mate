"""A GeoPackage export takes the panels along, in the complete plugin, run by QGIS with --code.

Same harness as check_native_duo.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds:

- the recap of the export says how many panels read the layers exported, their box ticked; without groups the box is
  there all the same;
- the project in the GeoPackage opens with these panels, their duo and the page of the panels window, under the layers
  of the file; a panel of a layer that is not exported is not in it, and nothing says the values of the features the
  filter left out;
- a list there filters, and a district chosen keeps its places: the link of the project came with the panels;
- the archive takes the file with its project;
- the box unticked, the GeoPackage holds the layers only; the next export of the session proposes the same;
- with a file for each layer, no panel is offered.
"""
import faulthandler
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
import traceback
import zipfile

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a GeoPackage export takes the panels along",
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
                if task.description().startswith(("FilterMate", "Filtering data", "Exporting data"))]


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


NAMES = ("Centre", "Port", "Gare")


def city():
    """Three districts; places of three types, a district each by its number; trees nobody exports."""
    quarters, places, trees = [], [], []
    for index, name in enumerate(NAMES):
        x, y = 650000 + index * 1000, 6860000
        ring = ",".join(f"{x + dx} {y + dy}" for dx, dy in ((0, 0), (900, 0), (900, 900), (0, 900), (0, 0)))
        quarters.append((f"POLYGON(({ring}))", (index + 1, name)))
        for number in range(12):
            places.append((f"POINT({x + 60 * number + 30} {y + 400})", (
                len(places) + 1, index + 1, ("cafe", "bar", "museum")[number % 3], number + (90 if number % 3 == 2 else 0))))
        trees.append((f"POINT({x + 100} {y + 100})", (index + 1, "secret oak")))
    return [make("Quartiers", "Polygon", ("id:integer", "nom:string(30)"), quarters),
            make("Lieux", "Point", ("id:integer", "quartier:integer", "type:string(20)", "stars:integer"), places),
            make("Arbres", "Point", ("id:integer", "sort:string(20)"), trees)]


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


def steps(dock, layers, click, shot, view):
    from unittest import mock
    from qgis.core import QgsRelation
    from qgis.PyQt.QtWidgets import QCheckBox, QFileDialog
    from filter_mate.adapters.modules import links, store
    from filter_mate.core.modules import model
    native, project, parts = dock._fm_native, QgsProject.instance(), dock.widgets["EXPORTING"]
    districts, places, trees = layers

    def widget(key):
        return parts[key]["WIDGET"]

    def tick(name, path=None):
        box = native.exporting.lines["exporting." + name].box
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=str(path or "")), \
                mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(path or ""), "")):
            box.click()
            settle(300)

    def export(answer=None):
        """Export is clicked and its recap accepted, once ``answer`` ticked what it wants there."""
        dock.pushButton_action_export.click()
        settle(400)
        recap = dock._export_recap_dialog
        require("the recap of the export opens", recap is not None)
        said = answer(recap) if answer else None
        recap.accept()
        until(idle, 60)
        settle(1500)
        return said

    def embedded(path):
        """``(name, text)`` of the project a GeoPackage holds; None without one."""
        base = sqlite3.connect(str(path))
        try:
            found = base.execute("SELECT name, content FROM qgis_projects").fetchall()
        except sqlite3.OperationalError:
            return None
        finally:
            base.close()
        if not found:
            return None
        (name, content), = found
        content = content.decode() if isinstance(content, bytes) else content
        with zipfile.ZipFile(io.BytesIO(bytes.fromhex(content))) as archive:
            return name, archive.read(archive.namelist()[0]).decode("utf-8")

    # --- the project ------------------------------------------------------------------------------------------------
    relation = QgsRelation()
    relation.setId("lieux_quartier")
    relation.setName("Lieux du quartier")
    relation.setReferencedLayer(districts.id())
    relation.setReferencingLayer(places.id())
    relation.addFieldPair("quartier", "id")
    project.relationManager().addRelation(relation)
    require("the link of the project is read", relation.isValid() and len(links.declared(project)) == 1)
    project.setTitle("Ville")
    modules = dock._fm_modules
    lower = modules.create("Lieux", widget=dict(kind="values", layer=places.id(), field="type", title="Types", look=""))
    modules.save_widget(lower, dict(kind="range", layer=places.id(), field="stars", title="Notes"))
    modules.save_widget(lower, dict(kind="stat", layer=places.id(), aggregate="count", title="Nombre"))
    upper = modules.create("Quartiers", place="top", widget=dict(kind="values", layer=districts.id(), field="nom",
                                                                title="Noms", look=""))
    modules.create("Arbres", widget=dict(kind="values", layer=trees.id(), field="sort", title="Essences"))
    modules.set_mate(upper, lower)
    settle(800)
    panels = dock._fm_panels
    require("a panel stands on the page of the window", panels.to_window(model.section_key(lower)))
    settle(1000)
    here = store.read_modules(project)
    require("three panels, one duo", len(here) == 3 and model.duos(here) == {upper: lower}, model.duos(here))
    require("museums are filtered out", places.setSubsetString("\"type\" <> 'museum'") and places.featureCount() == 24)
    ordinary = str(WORK / "ordinary.qgz")
    require("the project is saved", project.write(ordinary), project.error())
    until(idle, 30)

    # --- the export ---------------------------------------------------------------------------------------------------
    click("exporting")
    settle(600)
    require("two layers are chosen", pick(native.exported, "Quartiers", "Lieux"))
    tick("format")
    kinds = widget("DATATYPE_TO_EXPORT")
    kinds.setCurrentIndex(next(row for row in range(kinds.count()) if kinds.itemText(row).upper() == "GPKG"))
    out = WORK / "out"
    out.mkdir()
    tick("folder", out)
    tick("zip", WORK / "ville.zip")

    def boxes(recap):
        settle(300)
        recap.grab().save(str(SHOTS / "01_recap.png"))
        return [(box.text(), box.isEnabled(), box.isChecked()) for box in recap.findChildren(QCheckBox)]

    groups, along = export(boxes)
    check("no group: its box cannot be used", groups[1:] == (False, False), groups)
    check("the box of the panels says two, ticked", "(2)" in along[0] and along[1:] == (True, True), along)
    written = sorted(out.rglob("*.gpkg"))
    require("one GeoPackage is written", len(written) == 1, written)
    path = written[0]
    found = embedded(path)
    require("it holds a project", found is not None)
    name, text = found
    panels_text = re.search(r"<FilterMate>.*</FilterMate>", text, re.S)
    require("with the panels", panels_text is not None)
    said = panels_text.group(0)
    check("nothing of the layer that stays", "Arbres" not in text and "oak" not in text)
    check("nothing of the features left out", "museum" not in said and '"maximum": 101' not in said, said[:600])
    archives = sorted(WORK.glob("*.zip"))
    inside = None
    if archives:
        with zipfile.ZipFile(archives[0]) as archive:
            member = next((one for one in archive.namelist() if one.endswith(".gpkg")), None)
            if member:
                (WORK / "unzipped.gpkg").write_bytes(archive.read(member))
                inside = embedded(WORK / "unzipped.gpkg")
    check("the archive takes the file with its project", inside == found, (archives, inside and inside[0]))

    # --- the project of the GeoPackage ----------------------------------------------------------------------------------
    require("the project of the GeoPackage opens", project.read(f"geopackage:{path}?projectName={name}"),
            project.error())
    until(lambda: dock.current_layer is not None and idle(), 60)
    settle(3500)
    there = store.read_modules(project)
    shown, wide = qgis.utils.iface.mapCanvas().extent(), QgsRectangle()
    for layer in project.mapLayers().values():
        wide.combineExtentWith(layer.extent())
    check("the map opens on the layers of the file", not wide.isEmpty() and shown.contains(wide)
          and shown.width() * shown.height() < 40 * wide.width() * wide.height(), (shown.toString(0), wide.toString(0)))
    check("two panels, still a duo", [module["title"] for module in there] == ["Lieux", "Quartiers"]
          and model.duos(there) == {upper: lower}, there)
    read = [store.layer_of(row, project) for module in there for row in module["rows"]]
    check("their widgets read the layers of the file", len(read) == 4 and all(
        layer is not None and str(path) in layer.source() for layer in read),
        [layer and layer.source() for layer in read])
    check("under their own ids", all(row["layer_id"] == layer.id() for row, layer in zip(
        (row for module in there for row in module["rows"]), read)))
    listed = next(row for row in there[0]["rows"] if row["kind"] == "values")
    ranged = next(row for row in there[0]["rows"] if row["kind"] == "range")
    check("the list and the range say what the file holds", listed["values"] == ["bar", "cafe"]
          and (ranged["minimum"], ranged["maximum"]) == (0, 10), (listed["values"], ranged))
    check("the link came along", len(links.declared(project)) == 1
          and [relation.isValid() for relation in project.relationManager().relations().values()] == [True],
          project.relationManager().relations().keys())
    lower_key, upper_key = model.section_key(lower), model.section_key(upper)
    check("the panel stands on the page of the window", panels.windowed() == (lower_key,), panels.windowed())
    if panels._panels_window is not None:
        panels._panels_window.grab().save(str(SHOTS / "02_window.png"))

    def tick_values(module_id, *names):
        rows = next(module for module in store.read_modules(project) if module["id"] == module_id)["rows"]
        control = modules.tab(module_id).control(next(row["id"] for row in rows if row["kind"] == "values"))
        for index in range(control.values.count()):
            item = control.values.item(index)
            item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) in names
                               else Qt.CheckState.Unchecked)
        control.flush()
        settle(600)

    def press(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle(300)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(800)

    def left(layer):
        return sum(1 for _feature in layer.getFeatures())  # featureCount() is not known of a filter just written

    lieux = next(layer for layer in read if layer.name() == "Lieux")
    quartiers = next(layer for layer in read if layer.name() == "Quartiers")
    check("24 places in the file, no filter", lieux.featureCount() == 24 and not lieux.subsetString(),
          (lieux.featureCount(), lieux.subsetString()))
    click(upper_key)
    settle(500)
    tick_values(lower, "cafe")
    press(dock.pushButton_action_filter)
    check("a type chosen filters its layer", left(lieux) == 12, (left(lieux), lieux.subsetString()))
    tick_values(upper, "Port")
    press(dock.pushButton_action_filter)
    check("a district chosen filters the districts", left(quartiers) == 1,
          (left(quartiers), quartiers.subsetString()))
    settle(1500)
    shot("03_dock.png")
    if panels._panels_window is not None:
        panels._panels_window.grab().save(str(SHOTS / "04_window_filtered.png"))
        words = [label.text() for label in panels._panels_window.findChildren(QLabel) if label.isVisible()]
        check("the count of the places follows the district by the link", "4 of 24" in words, words)

    # --- the box unticked -------------------------------------------------------------------------------------------------
    require("the first project opens again", project.read(ordinary), project.error())
    until(lambda: dock.current_layer is not None and idle(), 60)
    settle(3000)
    check("with its three panels, as they were", store.read_modules(project) == here)
    if not native.exporting.layers.isVisible():
        click("exporting")
    settle(600)
    if native.exported.names() != ["Lieux", "Quartiers"]:
        require("two layers are chosen again", pick(native.exported, "Quartiers", "Lieux"))
    if not widget("DATATYPE_TO_EXPORT").isEnabled():
        tick("format")
    kinds.setCurrentIndex(next(row for row in range(kinds.count()) if kinds.itemText(row).upper() == "GPKG"))

    def without(recap):
        recap._panels_cb.setChecked(False)
    export(without)
    written = sorted(out.rglob("*.gpkg"))
    check("without the panels, the file holds the layers only", [embedded(one) for one in written] == [None], written)

    def ticked(recap):
        return recap._panels_cb.isChecked()
    check("the next export proposes the same", export(ticked) is False)
    dock.checkBox_batch_exporting_output_folder.setChecked(True)
    settle(300)
    check("a file for each layer: no panel is offered", export(lambda recap: recap.offers_panels()) is False)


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
