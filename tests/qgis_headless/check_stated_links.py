"""The links a project says without a relation, in the complete plugin, run by QGIS with --code: the form of a field
(« Value relation ») and the joins (asked on 28/12/2026: the panels after the relations of the layers of the project).

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts
and their places, in GeoPackages, in three projects: a form alone says the link, a join alone, a relation and the same
form.

What it holds, for each:

- the link is read once, with what says it; the names QGIS gives to the parts of the form are those read;
- « + » offers the duo that follows it, with nothing to confirm; a district chosen there, then Filter, keeps the places
  of that district, counted one by one, and Undo gives them back;
- the card of a district takes its linked places, and counts them;
- the map of the relations draws it as a link the panels follow;
- the agent is told of it: ``describe_layer`` from both sides, and the state of the project sent with a request, which
  says it again only once it changed.

Then what is no proof of a link, on real layers (several keys in a field, one table for several lists, an expression, an
alias, a virtual field, a date, the labels moved by hand); a foreign key of a GeoPackage; the field a form names the
features of a layer by; and the time ``links.between`` takes on 30 layers of 40 fields.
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the links the forms and the joins of a project say",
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


def stored(file, name, fields, rows, geometry):
    """A GeoPackage of ``rows``."""
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{file}.gpkg")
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


def no_proof():
    """What a form or a join does not prove says no link."""
    from filter_mate.adapters.modules import links
    project = QgsProject.instance()
    names = ("code:string(5)", "liste:string(10)", "nom:string(20)", "depuis:date")
    lists = memory("Listes", names, [dict(code=code, liste=kind, nom=f"{kind} {code}", depuis="2026-01-01")
                                     for kind in ("état", "matériau") for code in ("1", "2")])
    cables = memory("Câbles", ("id:integer", "etat:string(5)", "jour:date", "listes:string(20)"), [
        dict(id=key, etat=str(1 + key % 2), jour="2026-01-01", listes="{1,2}") for key in range(1, 5)])
    project.addMapLayers([lists, cables])

    def said():
        links.forget()
        return list(links.origins([lists, cables], project).values())
    config = shows(cables, "etat", lists, "code", "nom")
    check("no proof: the names QGIS gives to the parts of the form are those read", {
        "Layer", "Key", "Value", "AllowMulti", "FilterExpression"} <= set(config) and config["Layer"] == lists.id()
          and config["Key"] == "code" and config["Value"] == "nom" and not config["AllowMulti"]
          and not config["FilterExpression"], config)
    note(f"the form QGIS {Qgis.QGIS_VERSION} writes: {config}")
    check("no proof: this form alone is a link", said() == ["form"], said())
    config = shows(cables, "etat", lists, "code", "nom", FilterExpression="\"liste\" = 'état'")
    check("no proof: one table for several lists, told apart by the filter of the form",
          config["FilterExpression"] and said() == [], (config, said()))
    config = shows(cables, "listes", lists, "code", "nom", AllowMulti=True)
    cables.setEditorWidgetSetup(1, QgsEditorWidgetSetup("TextEdit", {}))
    check("no proof: a field that holds several keys", config["AllowMulti"] and said() == [], (config, said()))
    cables.setEditorWidgetSetup(3, QgsEditorWidgetSetup("TextEdit", {}))
    for label, field, key in (("an expression", "etat", 'upper("code")'), ("the alias of another field", "etat", "Code"),
                              ("a date", "jour", "depuis"), ("a field that is gone", "etat", "parti")):
        lists.setFieldAlias(lists.fields().lookupField("nom"), "Code")
        index = cables.fields().lookupField(field)
        cables.setEditorWidgetSetup(index, QgsEditorWidgetSetup("ValueRelation", {
            "Layer": lists.id(), "Key": key, "Value": "nom"}))
        check(f"no proof: {label} as the key", said() == [], said())
        cables.setEditorWidgetSetup(index, QgsEditorWidgetSetup("TextEdit", {}))
    cables.addExpressionField('"etat"', QgsField("calcul", cables.fields().at(1).type()))
    shows(cables, "calcul", lists, "code", "nom")
    check("no proof: the form of a virtual field, which no filter can name", said() == [], said())
    joins(cables, "calcul", lists, "code")
    check("no proof: nor a join on it", said() == [] and len(cables.vectorJoins()) == 1, said())
    joined = next(name for name in cables.fields().names() if name.endswith("_nom"))
    shows(cables, joined, lists, "nom", "code")
    check("no proof: nor the form of a joined field", said() == [], said())
    cables.removeJoin(lists.id())
    try:
        moved = project.auxiliaryStorage().createAuxiliaryLayer(cables.fields().at(0), cables)
        cables.setAuxiliaryLayer(moved)
        check("no proof: the labels moved by hand are a join of no layer of the project",
              len(cables.vectorJoins()) == 1 and said() == [], (cables.vectorJoins(), said()))
    finally:
        cables.setAuxiliaryLayer(None)
    joins(cables, "etat", lists, "code")
    check("no proof: a join on its own field is a link", said() == ["join"], said())
    project.removeMapLayers([lists.id(), cables.id()])


def of_the_database():
    """A foreign key of a GeoPackage is a link its database says, before what a form says of the same two tables."""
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
    links.forget()
    # Without the relations of GDAL 3.6, QGIS finds no key in a GeoPackage (3.28 here): the form is all that says a link
    read = len(QgsRelationManager.discoverRelations([], [types, visits]))
    note(f"foreign keys QGIS finds in a GeoPackage: {read} (GDAL {gdal.VersionInfo('RELEASE_NAME')})")
    check("QGIS finds the key where GDAL reads it", read == (int(gdal.VersionInfo()) >= 3060000), read)
    field, says = ("type", "database") if read else ("autre", "form")
    found = {(link.child_field, link.parent_field): origin for link, origin in links.origins([types, visits], project).items()}
    check(f"of a foreign key and the form of another field, one link: the {says}", found == {(field, "fid"): says}, found)
    relations = describe_layer(visits.id())["relations"]
    check("and describe_layer says so", relations == [dict(role="child", layer="types", origin=says, fields=[
        dict(field=field, other_field="fid")])], relations)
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
    """``links.between`` on 30 layers of 40 fields, a form in each of 29, 10 fields with a form of another kind."""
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

    def took(asked):
        spent = []
        for _ in range(40):
            start = time.perf_counter()
            links.between(asked, project)
            spent.append((time.perf_counter() - start) * 1000)
        return round(statistics.median(spent), 2)
    links.between(layers, project)
    found = links.between(layers, project)
    every, two = took(layers), took(layers[:2])
    note(f"links.between: {every} ms for 30 layers of 40 fields, {two} ms for 2")
    check("30 layers of 40 fields: every form is read", len(found) == 29, len(found))
    check("and at each click it costs a few milliseconds", every < 40, every)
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

    def layers_of(tag):
        """The two layers of a scene, in the project: the active one is that of the places."""
        districts = stored(f"{tag}_quartiers", "Quartiers", ("id:integer", "nom:string(30)"), DISTRICTS, "Polygon")
        places = stored(f"{tag}_lieux", "Lieux", ("id:integer", "zone:integer", "nom:string(60)", "type:string(20)",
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
    from filter_mate.core.agent import project_summary
    from filter_mate.core.modules import model
    from filter_mate.core.modules.ready_duos import KEYS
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

    def told_to_the_agent(tag, origin):
        said = dict(name="Quartiers_Lieux") if origin == links.RELATION else dict(origin=origin)
        ways = [(places, dict(said, role="child", layer="Quartiers", fields=[dict(field="zone", other_field="id")])),
                (districts, dict(said, role="parent", layer="Lieux", fields=[dict(field="id", other_field="zone")]))]
        for layer, wanted in ways:
            relations = describe_layer(layer.id())["relations"]
            check(f"{tag}: describe_layer says it of {layer.name()}, once", relations == [wanted], relations)
        chat, line = dock._agent_chat, f"- Quartiers.id ← Lieux.zone ({origin})"
        state = chat._project_context(full=True)
        note(state)
        lines = state.splitlines()
        check(f"{tag}: the state of the project says it after the layers", line in lines
              and lines.index(line) == lines.index(project_summary.LINKS_HEADER) + 1 > 2 + lines.index(
                  project_summary.LAYERS_HEADER) and state.count("←") == 2, state)
        chat._remember_project()  # the answer ends
        chat._context_memory.sent()
        again = chat._project_context(full=False)
        check(f"{tag}: and not again while it stays the same", project_summary.UNCHANGED in again and "←" not in again,
              again)

    def scene(tag, origin):
        """A project whose link is said by ``origin``: read, offered, followed, drawn."""
        link = Link(districts.id(), "id", places.id(), "zone")
        found = links.origins([districts, places], project)
        check(f"{tag}: the link is read once, and says where from", found == {link: origin}, found)
        told_to_the_agent(tag, origin)
        relations = len(project.relationManager().relations())
        offers = ready_duos.offers(project, places.id(), modules=[])
        first = offers[0] if offers else None
        check(f"{tag}: the linked duo is offered first, with nothing to confirm", first is not None
              and first.kind == KEYS and "zone" in str(first.why) and not first.links, offers and (first.kind, first.why))
        page = plus()
        texts = [[label.text() for label in card.findChildren(QLabel)] for card in page.cards]
        require(f"{tag}: « + » shows it", page.cards and any("zone" in text for text in texts[0]), texts)
        shot(f"{tag}_1_plus.png")
        QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
        QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
        until(lambda: not page.isVisible(), 10)
        settle(1500)
        made = store.read_modules(project)
        check(f"{tag}: Add makes its panels, and writes no relation", made and model.duos(made)
              and len(project.relationManager().relations()) == relations, [module["title"] for module in made])
        listed = control("pick").list
        for name in ("Centre", "Gare"):
            listed.setCurrentIndex(listed.findText(name))
            listed.activated.emit(listed.currentIndex())
            settle(900)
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
        drawn = relations_view.read_project(dock)[0]
        check(f"{tag}: the map of the relations draws the link as one the panels follow, not as a guess",
              drawn.links == (link,) and drawn.guessed == (), (drawn.links, drawn.guessed))
        shot(f"{tag}_3_card.png")

    def another(tag):
        """Another project, the same two layers in other files."""
        nonlocal districts, places
        iface.newProject(False)
        settle(1500)
        until(idle, 20)
        districts, places = layers_of(tag)
        settle(300)

    # --- a form alone
    check("nothing said, nothing linked", links.between([districts, places], project) == [])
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

    # --- a relation, and the same link said by a form; another one a form says between the same two layers
    another("relation")
    shows(places, "zone", districts, "id", "nom")
    shows(places, "ref", districts, "id", "nom")
    check("two forms, two links", len(links.between([districts, places], project)) == 2)
    related(districts, "id", places, "zone")
    iface.setActiveLayer(places)
    settle(900)
    scene("relation", links.RELATION)

    iface.newProject(False)
    settle(900)
    no_proof()
    of_the_database()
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
    check("watchdog", False, "The recipe exceeded seven minutes")
    os._exit(2)


QTimer.singleShot(7 * 60 * 1000, watchdog)
QTimer.singleShot(0, run)
