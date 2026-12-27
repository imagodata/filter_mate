"""« Save as », in the complete plugin, run by QGIS with --code: the copy goes on with what the project held.

Same harness as check_native_duo.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE).

What it holds (asked by the user on 24/12/2026: « corrige « Enregistrer sous » »):

- the copy has, at once and when it is opened again, the lines of EXPORTING, the settings of the layers, the favorites
  with their usage of the project it was made from, and a filter set before is taken off after;
- what is set in the copy is the copy's: the first file opens as it was left;
- a project just saved stays without a change to save, and nothing is asked at its next opening;
- also when it is closed at once, when it is written over a project known, when QGIS cannot write it (the project that
  was to be written over keeps what it had), and when it is stored in a GeoPackage;
- also when it is saved before FilterMate is opened in the session, on screen or not by then, be it in a GeoPackage and
  opened again; and a new project written over one known then starts with nothing of it;
- be it saved twice and its backup opened, or saved as another extension writes a file aside, which QGIS may refuse. A
  project FilterMate never saw, written over one that has layers of it, keeps what is of these layers only;
- with FilterMate open too, a file another extension writes aside meanwhile does not take the place of the copy;
- the backup QGIS keeps beside a .qgs, opened by hand, has what is kept of its file; put back in its place, so has the
  file, also when another project was written over it by mistake: the two have each other's then.
"""
import faulthandler
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMessageBox
import qgis.utils

faulthandler.enable()
faulthandler.dump_traceback_later(45, repeat=True)  # only of a bench that is stuck: see check()
sys.dont_write_bytecode = True
WORK = Path(os.environ["FM_LAYOUT_GUI_WORK"])
SOURCE = Path(os.environ["FM_LAYOUT_GUI_SOURCE"])
SHOTS = WORK / "shots"
RESULTS, ERRORS = [], []
START = time.monotonic()


def save_report():
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a project saved as another",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def check(label, condition, detail=""):
    # Started again: with Python 3.13, reading the stack of a thread that runs may crash (three times on 26/12/2026)
    faulthandler.dump_traceback_later(45, repeat=True)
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


def ticked_in(dock):
    """The lines of EXPORTING ticked, on screen and in what is kept: said with both when they differ."""
    options, lines = dock.project_props["EXPORTING"], dock._fm_native.exporting.lines
    found = {name: (lines["exporting." + name].box.isChecked(), bool(options.get(key))) for key, name in LINES.items()}
    return [name if all(said) else f"{name} {said}" for name, said in found.items() if any(said)]


def held_by(plugin, quarters):
    """What FilterMate shows of the project on screen."""
    dock = plugin.app.dockwidget
    return {"lines": ticked_in(dock), "folder": dock.widgets["EXPORTING"]["OUTPUT_FOLDER_TO_EXPORT"]["WIDGET"].text(),
            "layers": dock._fm_native.exported.names(),
            "distance": float(dock.PROJECT_LAYERS[quarters]["filtering"].get("buffer_value") or 0),
            "favorites": {item.name: item.use_count for item in plugin.app.favorites_manager.get_all_favorites()}}


def rows_of(app, query, *values):
    connection = sqlite3.connect(app.db_file_path)
    try:
        return connection.execute(query, values).fetchall()
    finally:
        connection.close()


def known_in(app, path):
    """The projects the database has for this file."""
    return [row[0] for row in rows_of(app, "SELECT project_id FROM fm_projects WHERE project_name = ? "
                                           "AND project_path = ?", Path(path).name, str(Path(path).parent))]


def filtermate_closed():
    """The plugin as at the start of QGIS: loaded, its panel not opened."""
    QgsProject.instance().clear()
    settle(800)
    qgis.utils.unloadPlugin("filter_mate")
    settle(1500)
    require("the plugin is loaded again", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    settle(1000)
    require("FilterMate is not opened", qgis.utils.plugins["filter_mate"].app is None)
    return qgis.utils.plugins["filter_mate"]


def filtermate_opens(plugin, quarters, picture):
    project = QgsProject.instance()
    qgis.utils.iface.setActiveLayer(project.mapLayer(quarters))
    plugin.run()
    require("the dock opens then", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    settle(2500)
    dock = plugin.app.dockwidget
    qgis.utils.iface.setActiveLayer(project.mapLayer(quarters))
    settle(800)
    if not dock._fm_native.exporting.layers.isVisible():
        dock._fm_sections.open_section("exporting")
    settle(800)
    dock.grab().save(str(SHOTS / picture))
    return plugin.app, dock


def save_as(path):
    """As QgisApp::fileSaveAs: the name first, which QgsProject.write(path) does not say before QGIS 4."""
    QgsProject.instance().setFileName(str(path))
    return QgsProject.instance().write()


def saved_before_opening(first, before, of_first, quarters):
    """FilterMate is closed; the project ``first`` is opened, saved as another, and FilterMate is opened then."""
    project, early = QgsProject.instance(), WORK / "early.qgz"
    plugin = filtermate_closed()
    require("a project opens without FilterMate", project.read(str(first)), project.error())
    settle(500)
    require("and is saved as another", project.write(str(early)), project.error())
    settle(500)
    app, dock = filtermate_opens(plugin, quarters, "06_before_opening.png")
    of_early = app.project_uuid
    check("saved before FilterMate is opened, the copy holds what the first file held", held_by(plugin, quarters)
          == before, (held_by(plugin, quarters), before))
    check("in a row of its own", of_early != of_first and known_in(app, early) == [of_early],
          (of_early == of_first, known_in(app, early)))
    check("it opens without a change to save", not project.isDirty())
    dock._fm_native.exporting.lines["exporting.styles"].box.click()
    settle(500)
    require("the first file opens again", project.read(str(first)), project.error())
    until(lambda: dock.current_layer is not None and idle(), 60)
    settle(2500)
    check("what is set in the copy stays in it", app.project_uuid == of_first and held_by(plugin, quarters) == before,
          (app.project_uuid == of_first, held_by(plugin, quarters)))
    # What QGIS says, in its order, of a project made from a template and of one written aside by another extension
    from filter_mate.adapters.project_identity import SavedBeforeOpening
    watch = SavedBeforeOpening(project)
    project.read(str(first))
    project.setFileName("")  # as QgisApp::fileNewFromTemplate
    save_as(WORK / "made.qgz")
    check("a project made from a template is no copy of it", [copy.first.name for copy in watch.stop()] == [""])
    project.read(str(first))
    watch = SavedBeforeOpening(project)
    project.write(str(WORK / "named.qgz"))
    settle(300)
    project.write(str(WORK / "aside.qgz"))
    project.setFileName(str(WORK / "named.qgz"))
    settle(300)
    found = watch.stop()
    check("written aside and named back, it is still a copy, the other one none",
          [(copy.first.name, copy.saved.name) for copy in found if copy.kept] == [(first.name, "named.qgz")], found)
    project.setFileName("")
    watch = SavedBeforeOpening(project)
    save_as(WORK / "at the question.qgz")  # « Save the current project? », Yes, then the other one is read
    project.read(str(first))
    settle(300)
    found = watch.stop()
    check("saved at the question QGIS asks before it opens another one, it is known", [
        (copy.first.name, copy.saved.name, copy.kept) for copy in found] == [("", "at the question.qgz", True)], found)
    broken = WORK / "broken.qgs"
    require("a .qgs", project.write(str(broken)), project.error())
    shutil.copy(broken, f"{broken}~")
    broken.write_text("not a project any more", encoding="utf-8")
    project.read(str(first))
    watch = SavedBeforeOpening(project)
    require("the file is not read", not project.read(str(broken)))
    require("its backup is", project.read(f"{broken}~"), project.error())  # as QgisApp::addProject
    project.setFileName(str(broken))
    settle(300)
    require("and is saved in its place", project.write(), project.error())
    settle(300)
    found = watch.stop()
    check("the backup of a file QGIS cannot read, saved in its place, is no other project", found == [], found)
    # A .qm of one message, for the languages this QGIS may say it speaks
    qm = bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd" "4200000008" "0000000000000000" "6900000001" "01")
    for name in {"en", "en_US", "fr", QgsApplication.locale(), str(QSettings().value("locale/userLocale", "en"))}:
        (WORK / f"spoken_{name}.qm").write_bytes(qm)
    project.read(str(first))
    require("a .qgs beside its translation", project.write(str(WORK / "spoken.qgs")), project.error())
    said, watch = [], SavedBeforeOpening(project)
    project.projectSaved.connect(lambda: said.append(Path(project.fileName()).name))
    require("it opens", project.read(str(WORK / "spoken.qgs")), project.error())
    settle(300)
    found = watch.stop()
    check("QGIS writes the translated one as it reads it", len(said) == 1 and said[0].startswith("spoken_"), said)
    check("which is the same project", [(copy.first.name, copy.itself, copy.kept) for copy in found]
          == [("spoken.qgs", True, True)], found)
    # A file QGIS cannot read: the empty project has its name
    project.clear()
    watch = SavedBeforeOpening(project)
    (WORK / "lost.qgz").write_text("not a project any more", encoding="utf-8")
    require("another one is not read", not project.read(str(WORK / "lost.qgz")))
    settle(300)
    check("the project has its name all the same", Path(project.fileName()).name == "lost.qgz", project.fileName())
    require("it is made again there", project.write(), project.error())
    settle(300)
    found = watch.stop()
    check("made again under its name, it is no other project", found == [], found)
    (WORK / "lost too.qgz").write_text("not a project any more", encoding="utf-8")
    require("one more is not read", not project.read(str(WORK / "lost too.qgz")) and project.error())
    project.clear()
    watch = SavedBeforeOpening(project)
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154", "New", "memory"))
    check("a new project is one to save as soon as it has a layer", project.isDirty() and bool(project.error()))
    require("a new project is saved after that", save_as(WORK / "after an error.qgz"), project.error())
    settle(300)
    found = watch.stop()
    check("the error of the file not read says nothing of it", [copy.first.name for copy in found] == [""], found)
    project.clear()
    watch = SavedBeforeOpening(project)
    project.setDirty(True)
    require("QGIS cannot save a new one", not save_as(WORK / "no such folder" / "new.qgz") and project.error())
    settle(300)
    print("said to be saved all the same:", not project.isDirty(), flush=True)
    require("it is saved elsewhere", save_as(WORK / "after a refusal.qgz"), project.error())
    settle(300)
    found = watch.stop()
    check("nor does that of a save", [(copy.first.name, copy.saved.name) for copy in found]
          == [("", "after a refusal.qgz")], found)
    watch = SavedBeforeOpening(project)
    require("QGIS cannot save it", not save_as(WORK / "no such folder" / "again.qgz"))
    settle(300)
    project.clear()
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154", "New", "memory"))
    check("the project closed leaves its error to the next one", project.isDirty() and bool(project.error()))
    require("another new one is saved", save_as(WORK / "after a refusal too.qgz"), project.error())
    settle(300)
    found = watch.stop()
    check("nor does it of a project made since", [(copy.first.name, copy.saved.name) for copy in found]
          == [("", "after a refusal too.qgz")], found)
    # Stored in a database, written over by someone else
    town = f"geopackage:{WORK / 'Lieux.gpkg'}?projectName=town"
    project.read(str(first))
    watch = SavedBeforeOpening(project)
    require("stored in a GeoPackage", save_as(town), project.error())
    settle(1200)  # QGIS says when to the second
    require("and again", project.write(), project.error())
    settle(300)
    copy = watch._copies[-1]
    check("when it was written there is known", len(copy.after or ()) == 1 and copy.after != copy.before,
          (copy.before, copy.after))
    project.clear()
    settle(1200)
    other = QgsProject()
    require("someone else saves it", other.write(town), other.error())
    require("it opens", project.read(town), project.error())
    settle(300)
    found = watch.stop()
    check("it is said so", [copy.first and copy.first.name for copy in found] == [first.name, None], found)
    project.read(str(first))
    watch = SavedBeforeOpening(project)
    require("a copy", save_as(WORK / "again and again.qgz"), project.error())
    settle(300)
    require("opened again", project.read(str(WORK / "again and again.qgz")), project.error())
    require("saved in place", project.write(), project.error())
    settle(300)
    found = watch.stop()
    check("is nobody else's", [copy.first and copy.first.name for copy in found] == [first.name], found)
    settle(1500)


def written_over_before_opening(first, before, of_first, quarters):
    """FilterMate is closed; projects are written over those it knows, new ones and copies, then left or not."""
    project, app = QgsProject.instance(), qgis.utils.plugins["filter_mate"].app
    over, on_screen = WORK / "again.qgz", WORK / "quick.qgz"
    town = f"geopackage:{WORK / 'Quartiers.gpkg'}?projectName=early"
    of_over, of_on_screen = known_in(app, over), known_in(app, on_screen)
    require("two projects known", len(of_over) == len(of_on_screen) == 1, (of_over, of_on_screen))

    def new_one(path):
        """As QgisApp::fileNewFromTemplate, then « Save as » and Yes."""
        require("a project is read as a template", project.read(str(first)), project.error())
        project.setFileName("")
        settle(400)
        require("the new one is written over a project known", save_as(path), project.error())
        settle(400)

    def nothing_of_it(name, was, plugin, path):
        now, row = held_by(plugin, quarters), known_in(plugin.app, path)
        check(f"{name}, it has none of the lines, the layers, the favorites of the project it was written over",
              now["lines"] == [] and now["folder"] == "" and now["layers"] == [] and "of the copy" not in
              now["favorites"], now)
        check(f"{name}, its row is its own", len(row) == 1 and row != was, (row, was))

    plugin = filtermate_closed()
    new_one(over)
    require("a project known opens", project.read(str(first)), project.error())
    settle(400)
    require("and is stored in a GeoPackage", project.write(town), project.error())
    settle(400)
    require("another one opens", project.read(str(WORK / "found.qgz")), project.error())
    settle(400)
    require("then the one in the GeoPackage again", project.read(town), project.error())
    settle(400)
    app, dock = filtermate_opens(plugin, quarters, "07_geopackage_before.png")
    check("stored in a GeoPackage and opened again before FilterMate is, it holds what the first file held",
          held_by(plugin, quarters) == before, (held_by(plugin, quarters), before))
    check("in a row of its own too", app.project_uuid != of_first and not project.isDirty(), app.project_uuid)
    require("the new one opens", project.read(str(over)), project.error())
    until(lambda: dock.current_layer is not None and idle(), 60)
    settle(2500)
    nothing_of_it("a new project left before FilterMate is opened", of_over, plugin, over)

    plugin = filtermate_closed()
    new_one(on_screen)
    filtermate_opens(plugin, quarters, "08_new_over_known.png")
    nothing_of_it("a new project on screen", of_on_screen, plugin, on_screen)


def limits_before_opening(first, before, quarters):
    """The four limits left on 26/12/2026, but for the one of the panels window (check_panels_window)."""
    from filter_mate.adapters.project_identity import SavedBeforeOpening
    project, plugin = QgsProject.instance(), qgis.utils.plugins["filter_mate"]
    plain, hidden, kept, missing = WORK / "plain.qgs", WORK / "hidden.qgs", WORK / "kept.qgz", WORK / "no such folder"

    def opens(path):
        require(f"{path.name} opens", project.read(str(path)), project.error())
        until(lambda: plugin.app.dockwidget.current_layer is not None and idle(), 60)
        settle(2500)
        qgis.utils.iface.setActiveLayer(project.mapLayer(quarters))
        settle(800)

    def writes_aside(path, done, boxed=False):
        """An extension that keeps a copy of what is saved, names the project back, and may say so in a box."""
        def slot():
            if not busy:
                busy.append(True)
                back = project.fileName()
                done.append(project.write(str(path)))
                project.setFileName(back)
                if boxed:
                    box = QMessageBox(QMessageBox.Icon.Information, "Kept", "A copy is kept")
                    QTimer.singleShot(600, box.accept)
                    box.exec()
                busy.clear()
        busy = []
        return slot

    # --- three projects known, with all that is kept of the first one; one that is not -------------------------------
    for path in (plain, hidden, kept):
        opens(first)
        require(f"{path.name} is saved", save_as(path), project.error())
        settle(800)
        check(f"{path.name} is known, with what the first one has", held_by(plugin, quarters) == before,
              held_by(plugin, quarters))
        if path != hidden:  # in no file: what a file carries of its favorites is its own
            for name in ("Quartiers", "Lieux"):
                plugin.app.favorites_manager.add_favorite(
                    f"kept, of {name}", '"id" > 1', layer_name=name, layer_id=project.mapLayersByName(name)[0].id())
    row = {path: known_in(plugin.app, path) for path in (plain, kept)}
    opens(hidden)
    plugin.app.dockwidget._fm_native.exporting.lines["exporting.styles"].box.click()
    settle(500)
    require("one of them is set otherwise", held_by(plugin, quarters) != before)
    unseen = WORK / "unseen.qgz"
    shutil.copy(first, unseen)

    # --- a file aside that QGIS refuses, whoever is told first that the project is saved -----------------------------
    plugin = filtermate_closed()
    for name in ("said.qgz", "said.qgs"):
        for aside in ("aside.qgz", "aside.qgs"):
            for told_first, boxed in ((True, False), (False, False), (True, True), (False, True)):
                project.read(str(first))
                refused = []
                slot = writes_aside(missing / aside, refused, boxed)
                if told_first:
                    project.projectSaved.connect(slot)
                watch = SavedBeforeOpening(project)
                if not told_first:
                    project.projectSaved.connect(slot)
                saved, error = save_as(WORK / name), project.error()
                settle(300)
                project.projectSaved.disconnect(slot)
                found = watch.stop()
                copies = [(copy.first.name, copy.saved.name) for copy in found if copy.kept and copy.first]
                check(f"{name} saved, {aside} refused, the extension told {'first' if told_first else 'last'}"
                      f"{', in a box' if boxed else ''}: a copy",
                      saved and refused == [False] and copies == [(first.name, name)], (saved, refused, error, found))

    # --- the same with FilterMate opened then; a backup opened; a layer in common ------------------------------------
    refused = []
    slot = writes_aside(missing / "aside.qgz", refused)
    project.projectSaved.connect(slot)
    require("the first one opens", project.read(str(first)), project.error())
    require("it is saved over one known", save_as(hidden), project.error())
    print("said by QGIS, the project saved and the file aside refused:", project.error(), flush=True)
    settle(500)
    project.projectSaved.disconnect(slot)
    check("the file aside is refused", refused == [False], refused)

    require("a project is read as a template", project.read(str(first)), project.error())
    project.setFileName("")
    settle(300)
    require("the new one is written over a .qgs known", save_as(plain), project.error())
    settle(1200)
    require("and saved again", project.write(), project.error())
    settle(300)
    project.clear()
    plain.write_text("not a project any more", encoding="utf-8")
    require("the file is not read", not project.read(str(plain)))
    require("its backup is", project.read(f"{plain}~"), project.error())  # as QgisApp::addProject
    project.setFileName(str(plain))
    settle(300)
    require("and is saved in its place", project.write(), project.error())
    settle(300)

    require("a project never seen opens", project.read(str(unseen)), project.error())
    for name in ("Lieux", "Arbres"):  # those to export
        project.removeMapLayer(project.mapLayersByName(name)[0].id())
    project.addMapLayer(QgsVectorLayer("Point?crs=EPSG:2154", "New", "memory"))  # else it is the same one, as before
    settle(300)
    require("it is written over one known", save_as(kept), project.error())
    settle(500)
    app, _dock = filtermate_opens(plugin, quarters, "09_layers_in_common.png")
    now = held_by(plugin, quarters)
    check("of the project written over, what is of its layers stays", now["distance"] == before["distance"]
          and "kept, of Quartiers" in now["favorites"] and known_in(app, kept) == row[kept],
          (now, known_in(app, kept), row[kept]))
    check("and nothing else: no line, no layer to export, no favorite of a layer that is not there",
          (now["lines"], now["folder"], now["layers"]) == ([], "", []) and "kept, of Lieux" not in now["favorites"], now)
    places = {row[0] for row in rows_of(app, "SELECT DISTINCT layer_id FROM fm_project_layers_properties "
                                             "WHERE fk_project = ?", app.project_uuid)}
    check("nor their settings", places and places <= set(project.mapLayers()), (places, list(project.mapLayers())))
    opens(hidden)
    check("a file aside refused, the project saved has all the same what the first one had",
          held_by(plugin, quarters) == before, (held_by(plugin, quarters), before))
    check("in one row", len(known_in(app, hidden)) == 1 and not project.isDirty(), known_in(app, hidden))
    opens(plain)
    now = held_by(plugin, quarters)
    check("the backup of a new project saved twice has nothing of the project it was written over", (
        now["lines"], now["folder"], now["layers"]) == ([], "", []) and set(now["favorites"]) == set(before["favorites"])
        and known_in(app, plain) != row[plain], (now, known_in(app, plain), row[plain]))
    opens(first)
    check("and the first one is as it was", held_by(plugin, quarters) == before, held_by(plugin, quarters))

    # --- with FilterMate open, which is told before the extension ----------------------------------------------------
    for name, folder, boxed in (("open.qgz", missing, False), ("open.qgs", missing, False),
                                ("open too.qgz", WORK, False), ("open too.qgs", WORK, False),
                                ("open boxed.qgz", missing, True), ("open boxed too.qgz", WORK, True)):
        opens(first)
        of_first, written = app.project_uuid, []
        slot = writes_aside(folder / "aside.qgz", written, boxed)
        project.projectSaved.connect(slot)
        saved = save_as(WORK / name)
        settle(800)
        project.projectSaved.disconnect(slot)
        how = ("written" if folder == WORK else "refused") + (", in a box" if boxed else "")
        check(f"FilterMate open, {name} saved and a file aside {how}: it is bound, with what the first one has",
              saved and written == [folder == WORK] and app.project_uuid != of_first
              and known_in(app, WORK / name) == [app.project_uuid] and held_by(plugin, quarters) == before,
              (saved, written, app.project_uuid == of_first, known_in(app, WORK / name), held_by(plugin, quarters)))
        check("and the file aside is no project of its own", known_in(app, folder / "aside.qgz") == [],
              known_in(app, folder / "aside.qgz"))


def steps(plugin, dock, layers, shot):
    from unittest import mock
    from qgis.PyQt.QtWidgets import QFileDialog
    native, project, parts, app = dock._fm_native, QgsProject.instance(), dock.widgets["EXPORTING"], plugin.app
    quarters, places, favorites = layers[0].id(), layers[1].id(), app.favorites_manager
    buffer, distance = dock.pushButton_checkable_filtering_buffer_value, dock.mQgsDoubleSpinBox_filtering_buffer_value

    def ticked():
        return ticked_in(dock)

    def tick(name, path=None):
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=str(path or "")), \
                mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(path or ""), "")):
            native.exporting.lines["exporting." + name].box.click()
            settle(300)

    def show(section, sign):
        if not sign.isVisible():
            dock._fm_sections.open_section(section)
        settle(500)

    def set_distance(metres):
        show("filtering", distance)
        if not buffer.isChecked():
            buffer.click()
        distance.setFocus()
        distance.lineEdit().selectAll()
        QTest.keyClicks(distance.lineEdit(), str(metres))
        QTest.keyClick(distance.lineEdit(), Qt.Key.Key_Return)
        settle(700)

    def held():
        return held_by(plugin, quarters)

    def add_favorite(name):
        return favorites.add_favorite(name, '"id" > 1', layer_name="Lieux", layer_id=places)

    def known(path):
        return known_in(app, path)

    def saves(path=None):
        done = project.write(str(path)) if path else project.write()
        settle(500)
        return done

    def asked():
        question = getattr(app, "_layer_settings_question", None)
        return question is not None and question._dialog is not None

    def opens(path):
        require(f"{Path(str(path)).name[-24:]} opens", project.read(str(path)), project.error())
        until(lambda: dock.current_layer is not None and idle(), 60)
        settle(2500)
        qgis.utils.iface.setActiveLayer(project.mapLayer(quarters))
        settle(800)
        check("nothing is asked about its settings", not asked())
        show("exporting", native.exporting.layers)

    # --- a project, saved for the first time ------------------------------------------------------------------------
    first, copy, folder = WORK / "town.qgz", WORK / "copy.qgz", WORK / "written"
    folder.mkdir()
    show("exporting", native.exporting.layers)
    tick("format")
    kinds = parts["DATATYPE_TO_EXPORT"]["WIDGET"]
    kinds.setCurrentIndex(next(row for row in range(kinds.count()) if kinds.itemText(row).lower() == "geojson"))
    require("saved for the first time", saves(first), project.error())
    check("its row has the name of the file", known(first) == [app.project_uuid], (known(first), app.project_uuid))
    check("the name and the folder Export offers are its own", (dock.output_name, dock.current_project_path)
          == ("export_town", str(WORK)), (dock.output_name, dock.current_project_path))
    require("two layers are chosen", pick(native.exported, "Lieux", "Arbres"))
    tick("folder", folder)
    set_distance(25)
    favorites.mark_favorite_used(add_favorite("of both"))
    dock.mFeaturePickerWidget_exploring_single_selection.setFeature(1)
    settle(800)
    require("a layer to filter", pick(native.filtering.field, "Arbres"))
    QTest.mouseClick(dock.pushButton_action_filter, Qt.MouseButton.LeftButton)
    require("filtered", until(lambda: project.mapLayersByName("Arbres")[0].subsetString() != "" and idle(), 60))
    settle(1200)
    show("exporting", native.exporting.layers)
    require("saved with that", saves(), project.error())
    before, of_first = held(), app.project_uuid
    check("the project to copy", before == {"lines": ["format", "folder"], "folder": str(folder),
                                            "layers": ["Arbres", "Lieux"], "distance": 25.0,
                                            "favorites": {"of both": 1}}, before)
    check("one project for this file", known(first) == [of_first], known(first))
    shot("01_first.png")

    # --- « Save as » ------------------------------------------------------------------------------------------------
    require("saved as another", saves(copy), project.error())
    of_copy = app.project_uuid
    check("the copy is bound, in a row of its own", of_copy != of_first and known(copy) == [of_copy]
          and favorites.favorites_manager._project_uuid == of_copy, (of_first, of_copy, known(copy)))
    check("it holds what the project held", held() == before, held())
    check("nothing to save", not project.isDirty())
    check("Export offers the name of the copy", dock.output_name == "export_copy", dock.output_name)
    show("filtering", native.filtering.field)
    dock._unfilter_menu._unfilter([layer.id() for layer in layers], None, whole=True)
    check("the filter set before is taken off after", until(
        lambda: not any(layer.subsetString() for layer in project.mapLayers().values()) and idle(), 60),
        [layer.subsetString() for layer in project.mapLayers().values()])
    settle(800)
    show("exporting", native.exporting.layers)
    tick("styles")
    set_distance(40)
    add_favorite("of the copy")
    show("exporting", native.exporting.layers)
    after = held()
    check("more is set in the copy", after == dict(before, lines=["styles", "format", "folder"], distance=40.0,
                                                   favorites={"of both": 1, "of the copy": 0}), after)
    require("the copy is saved", saves(), project.error())
    shot("02_copy.png")

    opens(first)
    check("the first file opens as it was left", held() == before and app.project_uuid == of_first,
          (held(), app.project_uuid == of_first))
    check("its filter too", project.mapLayersByName("Arbres")[0].subsetString() != "")
    shot("03_first_again.png")
    opens(copy)
    check("the copy opens with what was set in it", held() == after and app.project_uuid == of_copy,
          (held(), app.project_uuid == of_copy))
    check("nothing to save there", not project.isDirty())
    shot("04_copy_again.png")

    # --- closed at once, with no turn of the event loop --------------------------------------------------------------
    quick = WORK / "quick.qgz"
    tick("styles")
    require("saved as a third", project.write(str(quick)), project.error())
    project.clear()
    settle(800)
    opens(quick)
    third = dict(after, lines=["format", "folder"])
    check("closed at once, it has all the same what the project held", held() == third, held())
    check("not saved since, it opens without a change to save", not project.isDirty())
    tick("projection")
    opens(copy)
    check("the copy keeps its own", ticked() == ["format", "folder"], ticked())

    # --- the layers reloaded (F5) at once, then twice ----------------------------------------------------------------
    again = WORK / "again.qgz"
    require("saved, the layers reloaded at once", project.write(str(again)), project.error())
    app.force_reload_layers()
    until(idle, 60)
    settle(2500)
    of_again = app.project_uuid
    check("the copy is bound, with what the project held", of_again != of_copy and known(again) == [of_again]
          and held() == third, (of_again == of_copy, known(again), held()))
    app.force_reload_layers()
    until(idle, 60)
    settle(2500)
    check("reloaded again, nothing moves", app.project_uuid == of_again and held() == third, held())
    opens(copy)
    check("nor in the project it was made from", held() == third and app.project_uuid == of_copy, held())

    # --- written over a project known --------------------------------------------------------------------------------
    opens(first)
    require("saved over the copy", saves(copy), project.error())
    check("one row for the file written over", len(known(copy)) == 1 and known(copy) != [of_copy], known(copy))
    opens(copy)
    check("it opens as the project written there", held() == before, held())

    # --- a file QGIS cannot write ------------------------------------------------------------------------------------
    bound = app.project_uuid
    check("QGIS cannot write there", saves(WORK / "no such folder" / "lost.qgz") is False)
    check("the project stays where it was", app.project_uuid == bound and not known(WORK / "no such folder/lost.qgz"))
    tick("styles")
    require("saved elsewhere then", saves(WORK / "found.qgz"), project.error())
    opens(WORK / "found.qgz")
    check("with what was set since", ticked() == ["styles", "format", "folder"], ticked())

    # --- a file that is there, and that QGIS cannot write over -------------------------------------------------------
    locked = WORK / "locked"
    locked.mkdir()
    old, here = locked / "old.qgz", app.project_uuid
    require("a project in a folder", saves(old), project.error())
    of_old = app.project_uuid
    tick("projection")
    there = held()
    opens(WORK / "found.qgz")
    old.chmod(0o444)
    locked.chmod(0o555)
    # Asked by another user when QGIS runs as root, who writes anywhere: the profile is open to that one meanwhile
    profile = Path(QgsApplication.qgisSettingsDirPath())
    within = [place for place in profile.parents if place.is_relative_to(WORK)]
    modes = {place: place.stat().st_mode for place in (*within, profile, *profile.rglob("*"))
             if place.is_dir() or place.is_file()}
    for place in modes:
        place.chmod(0o777)
    root = os.geteuid() == 0
    if root:
        os.seteuid(65534)
    try:
        written = project.write(str(old))
    finally:
        if root:
            os.seteuid(0)
        for place, mode in modes.items():
            place.chmod(mode)
        locked.chmod(0o755)
    settle(800)
    check("QGIS cannot write over a file locked", written is False)
    check("the project stays where it was, and the other keeps its row", app.project_uuid == here
          and known(old) == [of_old], (app.project_uuid == here, known(old), of_old))
    opens(old)
    check("the project that was not written over opens as it was left", held() == there and app.project_uuid == of_old,
          (held(), there))
    opens(WORK / "found.qgz")

    # --- stored in a GeoPackage, under two names, and back -----------------------------------------------------------
    stored, village = (f"geopackage:{WORK / 'Quartiers.gpkg'}?projectName={name}" for name in ("town", "village"))
    favorites_of = held()["favorites"]
    require("stored in a GeoPackage", saves(stored), project.error())
    in_database = app.project_uuid
    check("a row of its own", in_database != here and held()["lines"] == ["styles", "format", "folder"], held())
    check("Export offers its name there", dock.output_name == "export_town", dock.output_name)
    check("nothing to save there either", not project.isDirty())
    tick("styles")  # kept at the click, and not saved again
    require("under another name", saves(village), project.error())
    in_village = app.project_uuid
    tick("projection")
    require("and as a file", saves(WORK / "back.qgz"), project.error())
    tick("folder")
    opens(stored)
    check("stored in a GeoPackage, it opens with its lines", held()["lines"] == ["format", "folder"]
          and held()["favorites"] == favorites_of and app.project_uuid == in_database,
          (held(), app.project_uuid == in_database))
    opens(village)
    check("the other one too", ticked() == ["projection", "format", "folder"] and app.project_uuid == in_village,
          (ticked(), app.project_uuid == in_village))
    opens(WORK / "back.qgz")
    check("and the file made from it with its own", ticked() == ["projection", "format"], ticked())
    shot("05_back.png")

    # --- the backup QGIS keeps beside a .qgs, opened by hand ----------------------------------------------------------
    plain, backup = WORK / "plain.qgs", WORK / "plain.qgs~"
    opens(first)
    require("saved as a .qgs, twice", saves(plain) and saves() and backup.exists(), project.error())
    of_plain = app.project_uuid
    tick("projection")
    add_favorite("made since")
    kept = held()
    check("set since, and not saved", kept == dict(before, lines=["projection", "format", "folder"],
                                                   favorites={"of both": 1, "made since": 0}), kept)
    opens(backup)
    of_backup = app.project_uuid
    check("its backup, opened by hand, starts with what is kept of it", held() == kept and of_backup != of_plain
          and known(backup) == [of_backup] and known(plain) == [of_plain], (held(), kept))
    check("under its name", dock.output_name == "export_plain", dock.output_name)
    require("it is put back", saves(plain), project.error())
    check("the file still has what was kept of it", held() == kept and known(plain) == [app.project_uuid], held())
    opens(plain)
    check("opened again too", held() == kept, held())
    shot("05_put_back.png")
    opens(copy)  # it has the same layers
    tick("zip", WORK / "town.zip")
    other = held()
    check("another project with its layers", other != kept and "zip" in other["lines"], other)
    require("it is saved over by mistake", saves(plain), project.error())
    check("the file has what the other one has", held() == other, held())
    opens(backup)
    check("its backup still has what was kept of it", held() == kept, (held(), kept))
    require("it is put back then", saves(plain), project.error())
    check("and so has the file", held() == kept and len(known(plain)) == len(known(backup)) == 1, held())
    opens(backup)
    check("the other one is in the backup, with its own", held() == other, (held(), other))
    unseen = WORK / "unseen.qgs"
    shutil.copy(plain, unseen)  # from another computer
    opens(copy)
    require("saved over a project never seen here", saves(unseen), project.error())
    check("it has its own there", held() == other, (held(), other))
    opens(Path(f"{unseen}~"))
    check("the backup of the one never seen has nothing of it", held()["lines"] == [] and known(Path(f"{unseen}~")) == [
        app.project_uuid], held())
    opens(plain)
    set_distance(60)  # in the settings of a layer, which the project carries too: that of its backup is of before
    held_then = int(backup.stat().st_mtime), backup.stat().st_size

    def loaded(path):
        """Read, and every layer registered: a third project read before that leaves the second half loaded."""
        require(f"{path.name} opens", project.read(str(path)), project.error())
        until(lambda: dock.current_layer is not None and idle(), 60)
        settle(2500)

    loaded(backup)
    require("the backup of before is saved", saves())
    require("the file opens after it", project.read(str(plain)), project.error())
    aside = Path(f"{backup}~")  # what tells that the user saved the backup itself (DatabaseManager._kept_of)
    check("QGIS keeps a backup of the backup saved, with its time and its size", aside.exists() and (
        int(aside.stat().st_mtime), aside.stat().st_size) == held_then, held_then)
    until(lambda: dock.current_layer is not None and idle(), 60)
    settle(2500)
    check("a file older than what is kept asks which to take", asked())
    app._layer_settings_question._dialog.reject()  # « Keep mine »
    settle(1500)
    check("kept", held()["distance"] == 60.0, held())
    return first, before, of_first, quarters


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

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    done = steps(plugin, dock, layers, shot)
    saved_before_opening(*done)
    written_over_before_opening(*done)
    limits_before_opening(done[0], done[1], done[3])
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
    check("watchdog", False, "The recipe exceeded seven minutes")
    os._exit(2)


QTimer.singleShot(7 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
