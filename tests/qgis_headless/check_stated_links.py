"""The links a project says without a relation, in the complete plugin, run by QGIS with --code: the form of a field
(« Value relation ») and the joins (asked on 28/12/2026). Neither proves a link: they are proposed first, their values
read, and the panels follow one once the user adds it.

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts
and their places, in GeoPackages, in as many projects:

- a form alone, then a join alone: nothing is followed; « + » offers the duo with the link to add; once added there it is
  a relation of the project, and a district chosen, then Filter, keeps its places, counted one by one; Undo gives them
  back; the card of a district and the map of the relations take it;
- a district joined to its three readings, of which QGIS takes the first: the link offered is the other way round, and
  the map of the relations adds it;
- a key that repeats, numbers written « 00001 »: nothing is offered, by « + » nor by the map;
- a key being edited, the edit not saved: QGIS gives its values as if none repeated; nothing is offered nor confirmed
  until it is saved or undone, and « + » left open writes no link its values no longer tell (review of 29/12/2026);
  once it is saved, the map reads it again by itself;
- a reading of the map the time cut: the map comes back to it, and to nothing once a panel is taken away; the layers read
  anew by QGIS (Refresh): the map keeps its links, and reads none of them again;
- 50 towns and 120 000 plots in Shapefiles: « + » offers their link, guessed then said by a form, as a click reads it;
- a whole number kept as a real: offered, and followed once added, as the same number; a join of one row for one where
  some are missing: offered, the layer that has them all the parent;
- a relation and the same form: one link, that of the project;
- a project of before, two panels that are no duo and a filter saved with it: with a form or without, each keeps the
  same features and says the same figures, before it is closed and once it is open again;
- the agent is told of each, with what is followed: ``describe_layer`` from both sides, and the state of the project sent
  with a request, which says it again only once it changed. No database is asked for it.

Then what a form or a join says no link by, on real layers; a foreign key of a GeoPackage; the field a form names the
features of a layer by; and the time it takes on 30 layers of 40 fields.
"""
import faulthandler
import json
import os
from pathlib import Path
import random
import sqlite3
import statistics
import sys
import time
import traceback

from osgeo import gdal
from qgis.core import (
    Qgis, QgsApplication, QgsEditorWidgetSetup, QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
    QgsRelation, QgsRelationManager, QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerJoinInfo,
)
from qgis.gui import QgsGui
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QWidget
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the links the forms and the joins of a project say, proposed",
              "results": RESULTS, "exceptions": ERRORS, "elapsed_seconds": round(time.monotonic() - START, 2)}
    (WORK / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def note(text):
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"NOTE {text}\n")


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


DISTRICTS = [dict(id=key, nom=name) for key, name in enumerate(
    ("Bastide", "Centre", "Gare", "Jardins", "Lac", "Marché", "Port", "Remparts"), 1)]
TYPES = ("Café", "Bar", "Restaurant", "Commerce", "Pharmacie", "École")


MOST_BETWEEN, MOST_TOLD = 0.1, 6  # milliseconds, four times what they take (0.02 and 1.4 on 28/12/2026)


def rows_of():
    """The places, always the same ones: 240, one in ten of no district. ``ref`` is a number no district has: nothing
    in its name nor its values tells a link."""
    dice, found = random.Random(11), []
    for key in range(1, 241):
        district = None if key % 10 == 0 else dice.randint(1, 8)
        square = district or 1
        found.append(dict(id=key, zone=district, nom=f"Lieu {key}", type=dice.choice(TYPES), ref=1000 + key % 7,
                          at=(650000 + 400 * ((square - 1) % 4) + dice.randint(5, 395),
                              6860000 + 400 * ((square - 1) // 4) + dice.randint(5, 395))))
    return found


PLACES = rows_of()
READINGS = [dict(id=8 * year + key, zone=key, annee=2024 + year, valeur=key * 10 + year)
            for year in range(3) for key in range(1, 9)]


def memory(name, fields, rows=(), geometry="None"):
    layer = QgsVectorLayer(geometry + ("?" if geometry == "None" else "?crs=EPSG:2154&")
                           + "&".join(f"field={field}" for field in fields), name, "memory")
    features = []
    for row in rows:
        item = QgsFeature(layer.fields())
        item.setAttributes([row[field.split(":")[0]] for field in fields])
        if geometry == "Point":
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*row["at"])))
        elif geometry == "Polygon":
            x, y = 650000 + 400 * ((row["id"] - 1) % 4), 6860000 + 400 * ((row["id"] - 1) // 4)
            item.setGeometry(QgsGeometry.fromRect(QgsRectangle(x, y, x + 400, y + 400)))
        features.append(item)
    layer.dataProvider().addFeatures(features)
    return layer


def stored(file, name, fields, rows, geometry, driver="GPKG"):
    """A GeoPackage of ``rows``, or a Shapefile."""
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(WORK / f"{file}.{'gpkg' if driver == 'GPKG' else 'shp'}")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        memory(name, fields, rows, geometry), path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


def shows(layer, field, parent, key, value, **config):
    """The form of ``field`` as the properties of the layer write it: « Value relation » on ``parent``."""
    index, holder = layer.fields().lookupField(field), QWidget()
    page = QgsGui.editorWidgetRegistry().createConfigWidget("ValueRelation", layer, index, holder)
    page.setConfig(dict({"Layer": parent.id(), "Key": key, "Value": value}, **config))
    written = page.config()
    layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("ValueRelation", written))
    return written


def joins(layer, field, parent, key):
    join = QgsVectorLayerJoinInfo()
    join.setJoinLayer(parent)
    join.setJoinFieldName(key)
    join.setTargetFieldName(field)
    join.setUsingMemoryCache(True)
    assert layer.addJoin(join)


def related(parent, parent_field, child, child_field):
    relation = QgsRelation()
    relation.setId(f"{parent.name()}_{child.name()}")
    relation.setName(relation.id())
    relation.setReferencedLayer(parent.id())
    relation.setReferencingLayer(child.id())
    relation.addFieldPair(child_field, parent_field)
    assert relation.isValid(), relation.validationError()
    QgsProject.instance().relationManager().addRelation(relation)


def says_none():
    """What a form or a join says no link by: no filter could follow it."""
    from filter_mate.adapters.modules import links
    project = QgsProject.instance()
    names = ("code:string(5)", "liste:string(10)", "nom:string(20)", "depuis:date")
    lists = memory("Listes", names, [dict(code=code, liste=kind, nom=f"{kind} {code}", depuis="2026-01-01")
                                     for kind in ("état", "matériau") for code in ("1", "2")])
    cables = memory("Câbles", ("id:integer", "etat:string(5)", "jour:date", "listes:string(20)"), [
        dict(id=key, etat=str(1 + key % 2), jour="2026-01-01", listes="{1,2}") for key in range(1, 5)])
    project.addMapLayers([lists, cables])

    def said():
        return list(links.stated([lists, cables], project).values())
    config = shows(cables, "etat", lists, "code", "nom")
    check("said: the names QGIS gives to the parts of the form are those read", {
        "Layer", "LayerName", "Key", "Value", "AllowMulti"} <= set(config) and config["Layer"] == lists.id()
          and config["LayerName"] == "Listes" and config["Key"] == "code" and config["Value"] == "nom"
          and not config["AllowMulti"], config)
    note(f"the form QGIS {Qgis.QGIS_VERSION} writes: {config}")
    check("said: this form says a link, and none is followed", said() == ["form"]
          and links.origins([lists, cables], project) == {}, said())
    # Taken away and added again: the form keeps the id of the first one, and QGIS finds the layer by its name
    cables.setEditorWidgetSetup(1, QgsEditorWidgetSetup("ValueRelation", dict(config, Layer="Listes_d_hier")))
    check("said: a layer added again is found by its name", said() == ["form"], said())
    twin = memory("Listes", names)
    project.addMapLayer(twin)
    check("said: but not when two bear it", links.stated([lists, cables, twin], project) == {}, said())
    project.removeMapLayer(twin.id())
    config = shows(cables, "listes", lists, "code", "nom", AllowMulti=True)
    cables.setEditorWidgetSetup(1, QgsEditorWidgetSetup("TextEdit", {}))
    check("said: not by a field that holds several keys", config["AllowMulti"] and said() == [], (config, said()))
    cables.setEditorWidgetSetup(3, QgsEditorWidgetSetup("TextEdit", {}))
    for label, field, key in (("an expression", "etat", 'upper("code")'), ("the alias of another field", "etat", "Code"),
                              ("a date", "jour", "depuis"), ("a field that is gone", "etat", "parti")):
        lists.setFieldAlias(lists.fields().lookupField("nom"), "Code")
        index = cables.fields().lookupField(field)
        cables.setEditorWidgetSetup(index, QgsEditorWidgetSetup("ValueRelation", {
            "Layer": lists.id(), "Key": key, "Value": "nom"}))
        check(f"said: not by {label} as the key", said() == [], said())
        cables.setEditorWidgetSetup(index, QgsEditorWidgetSetup("TextEdit", {}))
    cables.addExpressionField('"etat"', QgsField("calcul", cables.fields().at(1).type()))
    shows(cables, "calcul", lists, "code", "nom")
    check("said: not by the form of a virtual field, which no filter can name", said() == [], said())
    joins(cables, "calcul", lists, "code")
    check("said: nor by a join on it", said() == [] and len(cables.vectorJoins()) == 1, said())
    joined = next(name for name in cables.fields().names() if name.endswith("_nom"))
    shows(cables, joined, lists, "nom", "code")
    check("said: nor by the form of a joined field", said() == [], said())
    cables.removeJoin(lists.id())
    try:
        moved = project.auxiliaryStorage().createAuxiliaryLayer(cables.fields().at(0), cables)
        cables.setAuxiliaryLayer(moved)
        check("said: the labels moved by hand are a join of no layer of the project",
              len(cables.vectorJoins()) == 1 and said() == [], (cables.vectorJoins(), said()))
    finally:
        cables.setAuxiliaryLayer(None)
    joins(cables, "etat", lists, "code")
    check("said: a join on its own field says a link, and none is followed", said() == ["join"]
          and links.origins([lists, cables], project) == {}, said())
    project.removeMapLayers([lists.id(), cables.id()])


# What each image reads of the foreign keys of a GeoPackage: ``{QGIS: (GDAL, the keys it finds)}``. One line each, never
# worked out from the answer: another GDAL in an image fails here, and its line is written again by hand
KEYS_FOUND = {"3.28": ("3.4.1", 0), "3.44": ("3.12.2", 1), "4.4": ("3.10.3", 1)}


def of_the_database(chat):
    """A foreign key of a GeoPackage is a link its database says. The agent is told of it once a panel, « + » or the map
    has read it: it asks no catalogue by itself."""
    from filter_mate.adapters.modules import links
    from filter_mate.adapters.public_api.introspection import describe_layer
    path = str(WORK / "foreign_key.gpkg")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "types"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory("types", ("code:integer", "nom:string(20)"), [
        dict(code=1, nom="Café"), dict(code=2, nom="Bar")]), path, QgsProject.instance().transformContext(), options)
    base = sqlite3.connect(path)
    base.executescript("""
        CREATE TABLE visites (fid INTEGER PRIMARY KEY, type INTEGER REFERENCES types(fid), autre INTEGER);
        INSERT INTO visites (type, autre) VALUES (1, 2), (2, 1), (1, 1);
        INSERT INTO gpkg_contents (table_name, data_type, identifier) VALUES ('visites', 'attributes', 'visites');""")
    base.close()
    types, visits = (QgsVectorLayer(f"{path}|layername={name}", name, "ogr") for name in ("types", "visites"))
    require("the tables of a GeoPackage open", types.isValid() and visits.isValid())
    project = QgsProject.instance()
    project.addMapLayers([types, visits])
    shows(visits, "autre", types, "fid", "nom")
    qgis_version, gdal_version = ".".join(Qgis.QGIS_VERSION.split(".")[:2]), gdal.VersionInfo("RELEASE_NAME")
    read = len(QgsRelationManager.discoverRelations([], [types, visits]))
    note(f"QGIS {qgis_version}, GDAL {gdal_version}: {read} foreign key read in a GeoPackage")
    check("QGIS reads the keys of a GeoPackage this image is known to read",
          (gdal_version, read) == KEYS_FOUND.get(qgis_version), (qgis_version, gdal_version, read))
    by_key, by_form = (links.Link(types.id(), "fid", visits.id(), field) for field in ("type", "autre"))
    asked = []

    class Counted:
        @staticmethod
        def discoverRelations(existing, layers):  # noqa: N802 - QGIS name
            asked.append(len(layers))
            return QgsRelationManager.discoverRelations(existing, layers)

    def agent():
        """What the state and ``describe_layer`` say; the state read again, as when an answer ends."""
        state = chat._project_context(full=True)
        chat._remember_project()
        return ([line for line in state.splitlines() if line.startswith("- types.")], [
            (row["origin"], row["followed"], row["fields"][0]["field"]) for row in describe_layer(visits.id())["relations"]])
    try:
        links.QgsRelationManager = Counted
        links.forget()
        del asked[:]
        first = agent()
        check("the agent, before a panel reads the links: what the form says", first == (
            ["- types.fid ← visites.autre (form)"], [("form", False, "autre")]), first)
        more = memory("Résultat", ("id:integer",), [dict(id=1)])
        project.addMapLayer(more)
        added = agent()
        project.removeMapLayer(more.id())
        check("and with a layer added, then taken away, without a request to a database", first == added == agent()
              and asked == [], (added, asked))
        found = links.origins([types, visits], project)
        check("the panels follow the key of the database where QGIS reads it, never the form",
              found == ({by_key: links.DATABASE} if KEYS_FOUND[qgis_version][1] else {}) and asked == [2], (found, asked))
        said = agent()
        check("the agent is then told of it, in place of the form between the same two tables", said == (
            (["- types.fid ← visites.type (database)"], [("database", True, "type")]) if KEYS_FOUND[qgis_version][1]
            else first) and asked == [2] and by_form in links.stated([types, visits], project), (said, asked))
    finally:
        links.QgsRelationManager = QgsRelationManager
    project.removeMapLayers([types.id(), visits.id()])


def named():
    """The field a form lists the features of a layer by names them, before the one QGIS guesses."""
    from filter_mate.adapters.modules import links, ready_duos
    from filter_mate.adapters.public_api.introspection import describe_layer
    project = QgsProject.instance()
    towns = stored("communes", "Communes", ("id:integer", "name_maire:string(20)", "libelle:string(20)"), [
        dict(id=key, name_maire=f"Maire {key}", libelle=f"Commune {key}") for key in range(1, 31)], "Polygon")
    plots = stored("parcelles", "Parcelles", ("id:integer", "commune:integer", "nature:string(10)"), [
        dict(id=key, commune=1 + key % 30, nature=("pré", "bois", "vigne")[key % 3], at=(650000 + key, 6860000))
        for key in range(1, 121)], "Point")
    project.addMapLayers([towns, plots])
    links.forget()

    def names():
        offers = ready_duos.offers(project, plots.id(), modules=[])
        return (towns.displayField(), describe_layer(towns.id())["widget_fields"]["name"],
                {widget["field"] for offer in offers for duo in offer.duos for widget in duo.above
                 if widget["kind"] == "pick" and widget["layer"] == towns.id()})
    before = names()
    check("without a form, a layer is named by the field QGIS shows", before[:2] == ("name_maire", "name_maire"), before)
    shows(plots, "commune", towns, "id", "libelle")
    after = names()
    check("with one, by the field the form lists its features by", after == ("name_maire", "libelle", {"libelle"}), after)
    project.removeMapLayers([towns.id(), plots.id()])


def speed():
    """30 layers of 40 fields, a form in each of 29, 10 fields with a form of another kind: what the panels ask at each
    click (``links.between``), and what each request of the agent does (``links.told``)."""
    from filter_mate.adapters.modules import links
    project = QgsProject.instance()
    names = [f"f{index}:string(10)" for index in range(40)]
    layers = [memory(f"couche{number}", names) for number in range(30)]
    project.addMapLayers(layers)
    for one in layers[1:]:
        one.setEditorWidgetSetup(3, QgsEditorWidgetSetup("ValueRelation", {
            "Layer": layers[0].id(), "Key": "f0", "Value": "f1"}))
        for index in range(5, 15):
            one.setEditorWidgetSetup(index, QgsEditorWidgetSetup("TextEdit", {"IsMultiline": False}))
    links.forget()

    def took(read):
        spent = []
        for _ in range(40):
            start = time.perf_counter()
            read(layers, project)
            spent.append((time.perf_counter() - start) * 1000)
        return round(statistics.median(spent), 3)
    links.between(layers, project)
    followed, told = took(links.between), took(links.told)
    note(f"30 layers of 40 fields: links.between {followed} ms, links.told {told} ms")
    check("30 layers of 40 fields: every form is read, none is followed", len(links.told(layers, project)) == 29
          and links.between(layers, project) == [], len(links.told(layers, project)))
    check("the panels wait no longer for it", followed < MOST_BETWEEN, followed)
    check("and a request of the agent a few milliseconds", told < MOST_TOLD, told)
    project.removeMapLayers([one.id() for one in layers])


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
    project, iface = QgsProject.instance(), qgis.utils.iface

    def layers_of(tag, zone="integer"):
        """The two layers of a scene, in the project: the active one is that of the places."""
        districts = stored(f"{tag}_quartiers", "Quartiers", ("id:integer", "nom:string(30)"), DISTRICTS, "Polygon")
        places = stored(f"{tag}_lieux", "Lieux", ("id:integer", f"zone:{zone}", "nom:string(60)", "type:string(20)",
                                                  "ref:integer"), PLACES, "Point")
        project.addMapLayers([districts, places])
        return districts, places

    districts, places = layers_of("form")
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import links, ready_duos, store
    from filter_mate.adapters.public_api.introspection import describe_layer
    from filter_mate.adapters.qgis.source_capability_probe import data_turns
    from filter_mate.core.agent import project_summary
    from filter_mate.core.modules import model
    from filter_mate.core.modules.ready_duos import GUESSED, KEYS, WHY_STATED
    from filter_mate.ui.controllers.ready_duos import words
    from filter_mate.ui.layout import relations_view
    Link, view = links.Link, sections.view
    iface.mainWindow().resize(1580, 960)
    iface.mainWindow().resizeDocks([dock], [380], Qt.Orientation.Horizontal)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def plus():
        QTest.mouseClick(view.row._create, Qt.MouseButton.LeftButton)  # « + »: its menu, then the proposed panels
        settle(300)
        menu = modules.create_menu._menu
        menu.close()
        next(item for item in menu.actions() if item.objectName() == "action_create_proposed").trigger()
        until(lambda: modules.ready.page is not None and (modules.ready.page.cards or not modules.ready.showing()), 10)
        settle(400)
        return modules.ready.page

    def press(name):
        QTest.mouseClick(getattr(dock, f"pushButton_action_{'undo_filter' if name == 'undo' else name}"),
                         Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(900)

    def control(kind):
        return next(modules.tab(module["id"]).control(row["id"]) for module in store.read_modules(project)
                    for row in module["rows"] if row["kind"] == kind and row["layer_id"] == districts.id())

    def values_of(widget):
        return next(modules.tab(module["id"]).control(row["id"]) for module in store.read_modules(project)
                    for row in module["rows"] if row["title"] == widget)

    def choose(name):
        listed = control("pick").list
        listed.setCurrentIndex(listed.findText(name))
        listed.activated.emit(listed.currentIndex())
        settle(900)

    def tick(widget, *names):
        listed = values_of(widget)
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            item.setCheckState(Qt.CheckState.Checked if item.text().rsplit(" (", 1)[0] in names
                               else Qt.CheckState.Unchecked)
        listed.flush()
        settle(900)

    def linked_cards(page):
        """The offers of « + » that wait for a link to be added."""
        return [card for card in page.cards if card.confirm.isVisibleTo(card.details)]

    def drawn():
        return relations_view.read_project(dock)[0]

    def told_to_the_agent(tag, origin):
        """``describe_layer`` from both sides, then the state of a request: what says the link, and if it is followed."""
        followed, join = origin in links.FOLLOWED, origin == links.JOIN  # of a join, no side is said to be the parent
        said = dict(dict(name="") if origin == links.RELATION else dict(origin=origin), followed=followed)
        ways = [(places, dict(said, role="unknown" if join else "child", layer="Quartiers",
                              fields=[dict(field="zone", other_field="id")])),
                (districts, dict(said, role="unknown" if join else "parent", layer="Lieux",
                                 fields=[dict(field="id", other_field="zone")]))]
        for layer, wanted in ways:
            relations = [dict(row, name="") if "name" in row else row for row in describe_layer(layer.id())["relations"]]
            check(f"{tag}: describe_layer says it of {layer.name()}, once, {'followed' if followed else 'not followed'}",
                  relations == [wanted], relations)
        note(f"describe_layer: {json.dumps(describe_layer(places.id())['relations'], ensure_ascii=False)}")
        chat = dock._agent_chat
        line = "- Quartiers.id = Lieux.zone (join, parent unknown)" if join else f"- Quartiers.id ← Lieux.zone ({origin})"
        header = project_summary.LINKS_HEADER + ("" if followed else project_summary.LIKELY) + ":"
        state = chat._project_context(full=True)
        note(state)
        lines = state.splitlines()
        check(f"{tag}: the state of the project says it after the layers, and what the panels follow", line in lines
              and lines.index(line) == lines.index(header) + 1 > 2 + lines.index(project_summary.LAYERS_HEADER)
              and state.count("Quartiers.id ") == 1, state)
        chat._remember_project()  # the answer ends
        chat._context_memory.sent()
        again = chat._project_context(full=False)
        check(f"{tag}: and not again while it stays the same", project_summary.UNCHANGED in again
              and "Quartiers.id" not in again, again)

    def follows(tag):
        """The project follows the link of the places and their district: a district chosen, Filter, the card, the map."""
        link = Link(districts.id(), "id", places.id(), "zone")
        for name in ("Centre", "Gare"):
            choose(name)
            wanted = {row["id"] for row in PLACES if row["zone"] == next(
                item["id"] for item in DISTRICTS if item["nom"] == name)}
            if not places.subsetString():  # once filtered, those of another district are out of the map until Filter
                chosen = {feature["id"] for feature in places.selectedFeatures()}
                check(f"{tag}: {name} chosen selects its {len(wanted)} places, no other", chosen == wanted, len(chosen))
            press("filter")
            kept = {feature["id"] for feature in places.getFeatures()}
            check(f"{tag}: Filter keeps the {len(wanted)} places of {name}, no other", kept == wanted
                  and districts.featureCount() == 1, (len(kept), len(wanted), places.subsetString()))
        shot(f"{tag}_2_filtered.png")
        press("undo")
        press("undo")
        check(f"{tag}: Undo gives them all back", places.featureCount() == len(PLACES)
              and districts.featureCount() == len(DISTRICTS), (places.subsetString(), districts.subsetString()))
        # --- the card of a district and its linked places
        for module in store.read_modules(project):
            modules.delete(module["id"])
            settle(300)
        name = modules.create("Fiche", place="bottom", widget=dict(
            kind="record", layer=districts.id(), field="nom", key="id", title="Fiche",
            related=dict(layer=places.id(), fields=["nom"])))
        settle(1500)
        row = store.read_modules(project)[0]["rows"][0]
        reading = modules._driver.facets.of(model.section_key(name))
        record = reading.record(name, row) if reading is not None else None
        count = sum(item["zone"] == record.key for item in PLACES) if record is not None else -1
        check(f"{tag}: the card of a district takes its places, and counts them", row["related"]["layer_id"] == places.id()
              and record is not None and record.linked_count == count > 0, record)
        check(f"{tag}: the map of the relations draws the link as one the panels follow, not as a guess",
              drawn().links == (link,) and drawn().guessed == (), (drawn().links, drawn().guessed))
        shot(f"{tag}_3_card.png")

    def scene(tag, origin):
        """A project whose link only a form or a join says: offered by « + », followed once added there."""
        link = Link(districts.id(), "id", places.id(), "zone")
        found = links.stated([districts, places], project)
        check(f"{tag}: the link is said once, and the panels follow none", found == {link: origin}
              and links.origins([districts, places], project) == {}, found)
        told_to_the_agent(tag, origin)
        offers = ready_duos.offers(project, places.id(), modules=[])
        first = offers[0] if offers else None
        check(f"{tag}: its duo is offered first, the link to add", first is not None and first.kind == GUESSED
              and first.links == (link,) and first.why == (WHY_STATED[origin], "zone"), offers and (
                  first.kind, first.why, first.links))
        page = plus()
        texts = [[label.text() for label in card.findChildren(QLabel)] for card in page.cards]
        note(f"{tag}: the cards of « + »: {texts}")
        require(f"{tag}: « + » says what says it, and leaves its box unticked", page.cards
                and words(WHY_STATED[origin]).format("zone") in texts[0] and linked_cards(page)[:1] == page.cards[:1]
                and not page.cards[0].confirm.isChecked()
                and any("Lieux.zone → Quartiers.id" in text for text in texts[0]), texts)
        shot(f"{tag}_1_plus.png")
        QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
        page.cards[0].confirm.setChecked(True)
        QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
        until(lambda: not page.isVisible(), 10)
        settle(1500)
        made, relations = store.read_modules(project), project.relationManager().relations()
        require(f"{tag}: Add makes its panels and the relation of the project", made and model.duos(made)
                and len(relations) == 1 and links.origins([districts, places], project) == {link: links.RELATION},
                ([module["title"] for module in made], list(relations)))
        told_to_the_agent(f"{tag}, once added", links.RELATION)
        follows(tag)

    def another(tag, **fields):
        """Another project, the same two layers in other files."""
        nonlocal districts, places
        iface.newProject(False)
        settle(1500)
        until(idle, 20)
        districts, places = layers_of(tag, **fields)
        settle(300)

    def readings():
        """The district is joined to its readings, three each: the join takes the first, and the link is the other way."""
        another("readings")
        counts = stored("releves", "Relevés", ("id:integer", "zone:integer", "annee:integer", "valeur:integer"),
                        READINGS, "None")
        project.addMapLayer(counts)
        joins(districts, "id", counts, "zone")
        right, asked = Link(districts.id(), "id", counts.id(), "zone"), [districts, counts]
        check("several rows each: the join says the other way round, and nothing is followed",
              links.stated(asked, project) == {links.reverse(right): links.JOIN} and links.between(asked, project) == [])
        check("several rows each: the link offered is the one the values tell",
              ready_duos.guesses(project, [districts.id(), counts.id()]) == [right],
              ready_duos.guesses(project, [districts.id(), counts.id()]))
        below = modules.create("Relevés", place="bottom", widget=dict(
            kind="stat", layer=counts.id(), aggregate="count", title="Compte"))
        modules.create("Quartiers", place="top", mate=below, widget=dict(
            kind="pick", layer=districts.id(), field="nom", key="id", title="Quartier"))
        settle(1200)
        require("the panels open in their window", bool(dock._fm_panels.all_to_window()) and until(
            lambda: dock._fm_panels._panels_window is not None and dock._fm_panels._panels_window.isVisible(), 15))
        holder = dock._fm_panels._panels_window
        QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
        chart = holder.relations.map
        require("the map of the relations draws it, to add", until(lambda: chart.drawn.guessed == (right,), 20)
                and chart.drawn.links == (), (chart.drawn.guessed, chart.drawn.links))
        settle(600)
        holder.grab().save(str(SHOTS / "readings_1_map.png"))
        QTest.mouseClick(next(pill for pill, bond in zip(chart.pills, chart.plan.bonds) if bond.link == right),
                         Qt.MouseButton.LeftButton)
        check("a click adds it", until(lambda: chart.drawn.links == (right,), 10) and links.origins(asked, project) == {
            right: links.RELATION}, (chart.drawn.links, links.origins(asked, project)))
        QTest.mouseClick(holder.tab_buttons["dashboard"], Qt.MouseButton.LeftButton)
        settle(900)
        choose("Gare")
        chosen = {feature["id"] for feature in counts.selectedFeatures()}
        check("a district chosen selects its three readings", chosen == {3, 11, 19}, chosen)
        holder.close()
        settle(900)

    def unproven():
        """A code of two lists, numbers written as texts: said by a form, by a join, and offered nowhere."""
        another("unproven")
        codes = stored("codes", "Codes", ("id:integer", "code:integer", "liste:string(10)", "nom:string(20)"), [
            dict(id=10 * rank + code, code=1000 + code, liste=kind, nom=f"{kind} {code}")
            for rank, kind in enumerate(("état", "matériau")) for code in range(7)], "None")
        padded = stored("insee", "Communes", ("cle:string(5)", "nom:string(20)"), [
            dict(cle=f"{row['id']:05}", nom=f"Commune {row['nom']}") for row in DISTRICTS], "None")
        project.addMapLayers([codes, padded])
        every = [districts, places, codes, padded]
        modules.create("Lieux", place="bottom", widget=dict(kind="stat", layer=places.id(), aggregate="count", title="N"))
        for layer in (codes, padded):
            modules.create(layer.name(), place="bottom", widget=dict(
                kind="stat", layer=layer.id(), aggregate="count", title=layer.name()))
        settle(900)

        def offered(label, says):
            page = plus()
            check(f"{label}: said, neither followed nor offered", list(links.stated(every, project).values()) == says
                  and links.between(every, project) == [] and ready_duos.guesses(project) == []
                  and page.cards and not linked_cards(page) and drawn().guessed == drawn().links == (),
                  (links.stated(every, project), ready_duos.guesses(project), drawn().guessed, len(page.cards)))
            page.close_page()
            settle(300)
        shows(places, "ref", codes, "code", "nom", FilterExpression="\"liste\" = 'état'")
        offered("a code of two lists, by the filter of a form", ["form"])
        places.setEditorWidgetSetup(places.fields().lookupField("ref"), QgsEditorWidgetSetup("TextEdit", {}))
        joins(places, "ref", codes, "code")
        offered("a code of two lists, by a join", ["join"])
        places.removeJoin(codes.id())
        shows(places, "zone", padded, "cle", "nom")
        offered("« 00001 » and 1, by a form", ["form"])
        places.setEditorWidgetSetup(places.fields().lookupField("zone"), QgsEditorWidgetSetup("TextEdit", {}))
        joins(places, "zone", padded, "cle")
        offered("« 00001 » and 1, by a join", ["join"])

    def edited():
        """The key of the districts made to repeat: not saved, then saved while « + » is open, then repaired."""
        another("edited")
        shows(places, "zone", districts, "id", "nom")
        iface.setActiveLayer(places)
        settle(900)
        link, index = Link(districts.id(), "id", places.id(), "zone"), districts.fields().lookupField("id")
        second = next(feature.id() for feature in districts.getFeatures() if feature["id"] == 2)

        def offered():
            """By « + », by the map, once more at the click."""
            return (ready_duos.guesses(project) == [link], ready_duos.guessed_between([districts, places], project) == (
                link,), ready_duos.still_holds(link, project))

        def writes(value, layer=None, feature=None, field=None):
            layer = layer or districts
            assert layer.isEditable() or layer.startEditing()
            assert layer.changeAttributeValue(feature or second, index if field is None else field, value)
            settle(300)
        check("edited: the link is offered while nothing is", offered() == (True,) * 3, offered())
        writes(1)
        check("edited: two districts of one key, and QGIS gives as many values as districts",
              len(districts.uniqueValues(index)) == districts.featureCount() == len(DISTRICTS)
              and sorted(feature["id"] for feature in districts.getFeatures())[:2] == [1, 1], districts.uniqueValues(index))
        check("edited: a key that repeats, not saved, proves nothing", offered() == (False,) * 3, offered())
        assert districts.rollBack()
        settle(300)
        check("edited: the edit undone, it is offered again", offered() == (True,) * 3, offered())
        zone, first = places.fields().lookupField("zone"), next(places.getFeatures())
        writes(3, places, first.id(), zone)
        check("edited: nor do the places being edited", offered() == (False,) * 3, offered())
        assert places.rollBack()
        settle(300)

        # --- « + » open while the key is made to repeat, and saved
        page = plus()
        require("a link gone meanwhile: « + » offers it", linked_cards(page)[:1] == page.cards[:1] != [])
        QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
        page.cards[0].confirm.setChecked(True)
        writes(1)
        assert districts.commitChanges()
        settle(300)
        require("a link gone meanwhile: its card is still there", page.isVisible() and page.add.isEnabled()
                and page.cards[0].confirm.isChecked())
        QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
        settle(900)
        told, written = page.notice.text(), (list(project.relationManager().relations()), store.read_modules(project))
        note(told)
        check("a link gone meanwhile: Add writes neither the link nor its panels, and says why", page.isVisible()
              and "Lieux.zone → Quartiers.id: " in told and written == ([], []), (page.isVisible(), told, written))
        shot("edited_1_refused.png")
        page.close_page()
        settle(300)
        check("a link gone meanwhile: it is offered no more", offered() == (False,) * 3, offered())
        writes(2)
        assert districts.commitChanges()
        settle(300)
        check("the key repaired and saved, it is offered again at once", offered() == (True,) * 3, offered())
        for value, left in ((1, ()), (2, (link,))):  # no click between: nothing else tells the map to read again
            writes(value)
            assert districts.commitChanges()
            settle(300)
            told = ready_duos.guessed_between([districts, places], project)
            check(f"the key {'repaired' if left else 'made to repeat'} and saved, the map says so by itself", told == left,
                  told)

    def waiting():
        """The map of the relations when the time cuts its reading, then once one layer is left to draw."""
        another("waiting")
        shows(places, "zone", districts, "id", "nom")
        link = Link(districts.id(), "id", places.id(), "zone")
        modules.create("Quartiers", place="top", widget=dict(kind="values", layer=districts.id(), field="nom",
                                                             title="Quartier"))
        below = modules.create("Lieux", place="bottom", widget=dict(kind="stat", layer=places.id(), aggregate="count",
                                                                    title="Compte"))
        settle(900)
        page, read, kept = relations_view.RelationsPage(), [], (ready_duos.OPENED, ready_duos.RETRY)
        page.source = lambda: read.append(1) or relations_view.read_project(dock)
        try:
            ready_duos._GUESSED.clear()
            ready_duos._PROVED.clear()
            ready_duos.OPENED, ready_duos.RETRY = -1.0, 1.0  # the time is up before the first value
            page.show()
            page.refresh()
            check("a reading cut: the map is drawn without the link, and waits", page.map.drawn.guessed == ()
                  and len(page.map.drawn.cards) == 2 and 0 < ready_duos.next_retry() <= 1, ready_duos.next_retry())
            ready_duos.OPENED = kept[0]
            check("a reading cut: the map comes back to it by itself", until(lambda: page.map.drawn.guessed == (link,), 5),
                  page.map.drawn.guessed)
            ready_duos._GUESSED.clear()
            ready_duos._PROVED.clear()
            ready_duos.OPENED = -1.0
            page.refresh()
            require("a reading cut again", ready_duos.next_retry() is not None)
            modules.delete(below)
            settle(300)
            page.refresh()
            read.clear()
            QTest.qWait(3000)
            check("one layer left: the map waits for nothing, and reads nothing more", len(page.map.drawn.cards) == 1
                  and read == [] and ready_duos.next_retry() is None, (len(read), ready_duos.next_retry()))
        finally:
            ready_duos.OPENED, ready_duos.RETRY = kept
            page.hide()
            page.deleteLater()
            settle(300)

    def refreshed():
        """The map of the relations open while QGIS reads every layer anew: Refresh, or an Undo of FilterMate."""
        another("refreshed")
        shows(places, "zone", districts, "id", "nom")
        link = Link(districts.id(), "id", places.id(), "zone")
        for layer, name in ((districts, "Quartiers"), (places, "Lieux")):
            modules.create(name, place="bottom", widget=dict(kind="stat", layer=layer.id(), aggregate="count", title="N"))
        settle(900)
        page, read, guessing, turns = relations_view.RelationsPage(), [], ready_duos._guessing, []
        page.source, page.watched = lambda: turns.append(1) or relations_view.read_project(dock), lambda: project
        ready_duos._guessing = lambda *args, **more: read.append(1) or guessing(*args, **more)
        try:
            ready_duos._GUESSED.clear()
            page.show()
            page.refresh()
            require("refreshed: the map draws the link, its layers read once", page.map.drawn.guessed == (link,)
                    and len(read) == 1, (page.map.drawn.guessed, len(read)))
            settle(1500)
            before, drawn_links = [data_turns(layer.id()) for layer in (districts, places)], []
            turns.clear()
            for _time in range(3):
                iface.mapCanvas().refreshAllLayers()  # as adapters/undo_redo_handler.py
                settle(1500)
                drawn_links.append(page.map.drawn.guessed)
            after = [data_turns(layer.id()) for layer in (districts, places)]
            check("refreshed: QGIS says that the data of each layer changed, and the map turns", turns and all(
                now > then for then, now in zip(before, after)), (before, after, len(turns)))
            check("refreshed: the map keeps its link and reads no layer again", drawn_links == [(link,)] * 3
                  and len(read) == 1 and ready_duos.next_retry() is None, (drawn_links, len(read)))
        finally:
            ready_duos._guessing = guessing
            page.hide()
            page.deleteLater()
            settle(300)

    def big():
        """More plots than the map reads (100 000), in a file whose filter takes « ab » for « AB »."""
        iface.newProject(False)
        settle(1500)
        until(idle, 20)
        names = [f"Commune {number:02}" for number in range(50)]
        towns = stored("communes", "Communes", ("code:integer", "nom:string(20)"), [
            dict(code=number, nom=name, at=(650000 + number, 6860000)) for number, name in enumerate(names)], "Point",
            "ESRI Shapefile")
        plots = stored("parcelles", "Parcelles", ("insee:integer", "commune:string(20)"), [
            dict(insee=number % 50, commune=names[number % 50], at=(650000 + number % 400, 6860000 + number // 400))
            for number in range(120000)], "Point", "ESRI Shapefile")
        project.addMapLayers([towns, plots])
        settle(900)

        def offered(link, how):
            start = time.perf_counter()
            found = ready_duos.guesses(project)
            read = time.perf_counter() - start
            start = time.perf_counter()
            holds = ready_duos.still_holds(link, project)
            note(f"120 000 plots, {how}: « + » reads them in {read:.2f} s, a click in {time.perf_counter() - start:.2f} s")
            check(f"120 000 plots, {how}: the link is offered, and a click would add it", found == [link] and holds,
                  (found, holds))
        offered(Link(towns.id(), "nom", plots.id(), "commune"), "guessed by their names")
        shows(plots, "insee", towns, "code", "nom")
        offered(Link(towns.id(), "code", plots.id(), "insee"), "said by a form")
        check("120 000 plots: the map does not read them", ready_duos.guessed_between([towns, plots], project) == ())

    def orphan():
        """A note for each district, and one of a district that is gone: each has one row, and the notes have them all.
        Decided on 29/12/2026: the layer that has them all is offered as the parent, whichever is joined."""
        another("orphan")
        rows = [dict(id=key, quartier=key, note=f"Note {key}") for key in range(1, 10)]  # the ninth has no district
        notes = stored("notes", "Notes", ("id:integer", "quartier:integer", "note:string(20)"), rows, "None")
        whole = stored("notes_justes", "Notes justes", ("id:integer", "quartier:integer", "note:string(20)"), rows[:8],
                       "None")
        some = stored("notes_en_partie", "Notes en partie", ("id:integer", "quartier:integer", "note:string(20)"), rows[:6],
                      "None")  # two districts have none
        project.addMapLayers([notes, whole, some])
        for layer in (notes, whole):
            joins(layer, "quartier", districts, "id")
        wanted = [Link(districts.id(), "id", layer.id(), "quartier") for layer in (notes, whole)]
        said = links.stated([districts, notes, whole], project)
        check("one value of no district: the joins are said", said == dict.fromkeys(wanted, links.JOIN), said)
        found = [ready_duos.guesses(project, [districts.id(), layer.id()]) for layer in (notes, whole)]
        check("one value of no district: the notes have them all, they are the parent; the join that holds stays as it is said",
              found == [[links.reverse(wanted[0])], wanted[1:]], found)
        joins(districts, "id", some, "quartier")
        link = Link(districts.id(), "id", some.id(), "quartier")
        said = links.stated([districts, some], project)
        found = ready_duos.guesses(project, [districts.id(), some.id()])
        check("districts joined to notes where two are missing: offered, the districts the parent, and followed by nothing",
              said == {links.reverse(link): links.JOIN} and found == [link] and ready_duos.still_holds(link, project)
              and links.between([districts, some], project) == [], (said, found))

    def of_before(says):
        """What the two panels of a project keep and say, at each step: they are no duo. ``says``: what makes the link."""
        nonlocal districts, places
        another("before")
        says()
        iface.setActiveLayer(places)
        below = modules.create("Lieux", place="bottom", widget=dict(
            kind="values", layer=places.id(), field="type", title="Type"))
        modules.save_widget(below, dict(kind="stat", layer=places.id(), aggregate="count", title="Compte"))
        above = modules.create("Quartiers", place="top", widget=dict(
            kind="pick", layer=districts.id(), field="nom", key="id", title="Quartier"))
        settle(1200)
        require("two panels, no duo", len(store.read_modules(project)) == 2
                and not model.duos(store.read_modules(project)), store.read_modules(project))
        steps = []

        def filters(panel):
            modules.act(panel, "filter")
            settle(200)
            until(lambda: idle() and not modules._duos.running, 30)
            settle(900)

        def seen(step):
            values, order = values_of("Type").values, lambda layer: sorted(item["id"] for item in layer.getFeatures())
            steps.append((step, dict(
                filters=(districts.subsetString(), places.subsetString()), kept=(order(districts), order(places)),
                selected=[sorted(item["id"] for item in layer.selectedFeatures()) for layer in (districts, places)],
                figure=values_of("Compte").value.text(), types=[values.item(index).text()
                                                                for index in range(values.count())])))
        seen("open")
        choose("Centre")
        seen("a district chosen")
        filters(above)
        seen("Filter of the districts")
        tick("Type", "Bar", "Café")
        seen("two types ticked")
        filters(above)
        seen("Filter of the districts again")
        filters(below)
        seen("Filter of the places")
        path = str(WORK / "before.qgz")
        require("the project is saved", project.write(path))
        iface.newProject(False)
        settle(1200)
        require("and opens again", iface.addProject(path))
        settle(2500)
        until(idle, 20)
        districts, places = (project.mapLayersByName(name)[0] for name in ("Quartiers", "Lieux"))
        for panel in (above, below):  # a panel reads its layers once it is in view
            view.choose(model.section_key(panel))
            settle(900)
        seen("opened again")
        choose("Gare")
        filters(above)
        seen("another district, its Filter")
        return steps

    # --- a form alone
    check("nothing said, nothing linked", links.between([districts, places], project) == []
          and links.stated([districts, places], project) == {} == links.told([districts, places], project))
    chat = dock._agent_chat
    state = chat._project_context(full=True)
    check("and nothing told to the agent", project_summary.LAYERS_HEADER in state and "←" not in state
          and describe_layer(places.id())["relations"] == [], state)
    chat._remember_project()
    chat._context_memory.sent()
    shows(places, "zone", districts, "id", "nom")
    iface.setActiveLayer(places)
    settle(900)
    state = chat._project_context(full=False)
    note(state)
    check("a form said since the last answer is told", state.count("- Quartiers.id ← Lieux.zone (form)") == 1
          and "- Lieux" not in state, state)
    scene("form", links.FORM)

    # --- a join alone
    another("join")
    joins(places, "zone", districts, "id")
    iface.setActiveLayer(places)
    settle(900)
    scene("join", links.JOIN)
    readings()
    unproven()
    edited()
    waiting()
    refreshed()
    orphan()
    big()

    # --- a form between a whole number and the same one kept as a real
    another("real", zone="double")
    shows(places, "zone", districts, "id", "nom")
    iface.setActiveLayer(places)
    settle(900)
    types = [layer.fields().field(name).typeName() for layer, name in ((districts, "id"), (places, "zone"))]
    check("a real: the two fields are of two types", types == ["Integer", "Real"], types)
    scene("real", links.FORM)

    # --- a relation, and the same link said by a form; another one a form says between the same two layers
    another("relation")
    shows(places, "zone", districts, "id", "nom")
    shows(places, "ref", districts, "id", "nom")
    check("two forms, two links said", len(links.stated([districts, places], project)) == 2)
    related(districts, "id", places, "zone")
    iface.setActiveLayer(places)
    settle(900)
    link = Link(districts.id(), "id", places.id(), "zone")
    check("relation: one link, that of the project", links.origins([districts, places], project) == links.told(
        [districts, places], project) == {link: links.RELATION}, links.told([districts, places], project))
    told_to_the_agent("relation", links.RELATION)
    offers = ready_duos.offers(project, places.id(), modules=[])
    check("relation: its duo comes first, with nothing to confirm", offers[0].kind == KEYS
          and not any(offer.links for offer in offers), [(offer.kind, offer.why) for offer in offers])
    page = plus()
    require("relation: « + » shows it", page.cards and not linked_cards(page))
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    check("relation: Add writes no other", len(project.relationManager().relations()) == 1)
    follows("relation")

    # --- a project of before
    plain = of_before(lambda: None)
    for label, says in (("a form", lambda: shows(places, "zone", districts, "id", "nom")),
                        ("a join", lambda: joins(places, "zone", districts, "id"))):
        steps = of_before(says)
        check(f"a project of before, with {label}: as the same one without it, once open again too",
              steps == plain, [pair for pair in zip(plain, steps) if pair[0] != pair[1]])
        check(f"with {label}: it is still only said", links.between([districts, places], project) == []
              and len(links.stated([districts, places], project)) == 1)
    typed = [row["id"] for row in PLACES if row["type"] in ("Bar", "Café")]
    kept = {name: step["kept"] for name, step in plain}
    note(f"a project of before: {[(name, step['filters'], step['figure']) for name, step in plain]}")
    check("once open again, its panels say the same, and filter", plain[-2][1] == plain[-3][1]
          and kept[plain[-1][0]][0] == [3], [plain[index][1]["figure"] for index in (-3, -2, -1)] + [kept[plain[-1][0]][0]])
    check("its places are filtered by their type alone, never by the district", [
        [len(kept[name][0]), len(kept[name][1])] for name in ("Filter of the districts", "Filter of the districts again")]
        == [[1, len(PLACES)]] * 2 and kept["Filter of the places"][1] == kept["opened again"][1] == plain[-1][1][
            "kept"][1] == typed and all("zone" not in step["filters"][1] for _name, step in plain),
          [(name, step["filters"]) for name, step in plain])
    steps = of_before(lambda: related(districts, "id", places, "zone"))
    check("(the same with a relation keeps other places: the comparison tells a difference)",
          steps[-1][1]["kept"] != plain[-1][1]["kept"])

    iface.newProject(False)
    settle(900)
    says_none()
    of_the_database(chat)
    named()
    speed()
    check("no unexpected exception", not ERRORS, ERRORS[-1][-700:] if ERRORS else "")


def run():
    try:
        main()
    except Exception:
        check("no error", False, traceback.format_exc()[-1500:])
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if RESULTS and all(item["passed"] for item in RESULTS) and not ERRORS else 1)


def watchdog():
    check("watchdog", False, "The recipe exceeded nine minutes")
    os._exit(2)


QTimer.singleShot(9 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
