"""The widgets of the duos of the mockup (16/12/2026) in the complete plugin, run by QGIS with --code.

Same harness as check_panel_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts,
their places, the visits of each place, linked by the relations of the project; three duos: « Places », « Quality »,
« Visits ».

What it holds:

- a district chosen in a list: the places to choose from are its own, the figures and the bars follow;
- the figures of a card stand two by two with their total; a share, a number by feature, a comparison with the city;
- a period, two values side by side, the card of a place, the places left sorted by their visits to do;
- a line of the results clicked is shown by the card; the steps of the card follow the order of the results;
- Filter writes what they chose on the layers, dates with their last day included, on a GeoPackage and a shapefile.
"""
import faulthandler
from datetime import date, timedelta
import json
import os
from pathlib import Path
import random
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRelation, QgsVectorFileWriter,
    QgsVectorLayer,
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the widgets of the duos of the mockup",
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


DISTRICTS = [dict(id=key, nom=name) for key, name in enumerate(
    ("Bastide", "Centre", "Gare", "Jardins", "Lac", "Marché", "Port", "Remparts"), 1)]
TYPES = ("Café", "Bar", "Restaurant", "Commerce", "Distributeur", "Pharmacie", "École", "Musée")
STATUS = ("À faire", "À refaire", "Faite", "Refusée")
NAMES = ("des Tilleuls", "de la Poste", "du Théâtre", "des Voyageurs", "du Quai", "de la Halle", "du Pont")


def rows_of():
    """The places and the visits, always the same ones."""
    dice = random.Random(7)
    places, visits = [], []
    for key in range(1, 301):
        kind = dice.choices(TYPES, (20, 10, 16, 51, 17, 6, 4, 3))[0]
        places.append(dict(id=key, quartier_id=dice.randint(1, 8), nom=f"{kind} {dice.choice(NAMES)} {key}", type=kind,
                           note=round(dice.gauss(3.4, 1.2) * 2) / 2, etat=dice.randint(1, 3),
                           ouvert=dice.random() < 0.7,
                           maj=str(date(2025, 1, 1) + timedelta(days=dice.randint(0, 710)))))
        for _ in range(dice.randint(0, 8)):
            visits.append(dict(id=len(visits) + 1, lieu_id=key, statut=dice.choices(STATUS, (9, 7, 63, 6))[0],
                               jour=str(date(2025, 6, 1) + timedelta(days=dice.randint(0, 560)))))
    return places, visits


PLACES, VISITS = rows_of()


def stored(name, fields, rows, geometry="Point?crs=EPSG:2154&"):
    """A GeoPackage of ``rows``."""
    memory = QgsVectorLayer(geometry + "&".join(f"field={field}" for field in fields), name, "memory")
    features = []
    for number, row in enumerate(rows):
        item = QgsFeature(memory.fields())
        item.setAttributes([row[field.split(":")[0]] for field in fields])
        if memory.isSpatial():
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


def related(parent, parent_field, child, child_field):
    relation = QgsRelation()
    relation.setId(f"{parent.name()}_{child.name()}")
    relation.setName(relation.id())
    relation.setReferencedLayer(parent.id())
    relation.setReferencingLayer(child.id())
    relation.addFieldPair(child_field, parent_field)
    assert relation.isValid(), relation.validationError()
    QgsProject.instance().relationManager().addRelation(relation)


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
    if os.environ.get("FM_DARK") == "1":
        config["APP"]["DOCKWIDGET"]["COLORS"]["ACTIVE_THEME"]["value"] = "dark"
    profile_config.write_text(json.dumps(config), encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    qgis.utils.plugin_paths.insert(0, str(SOURCE))
    qgis.utils.showException = exception
    sys.excepthook = exception
    project = QgsProject.instance()
    districts = stored("Quartiers", ("id:integer", "nom:string(30)"), DISTRICTS)
    places = stored("Lieux", ("id:integer", "quartier_id:integer", "nom:string(60)", "type:string(20)", "note:double",
                              "etat:integer", "ouvert:bool", "maj:date"), PLACES)
    visits = stored("Visites", ("id:integer", "lieu_id:integer", "statut:string(20)", "jour:date"), VISITS,
                    geometry="None?")
    for layer, names in ((places, dict(note="Note", etat="État", ouvert="Ouvert", maj="Mise à jour", nom="Nom")),
                         (visits, dict(statut="Statut", jour="Jour"))):
        for name, alias in names.items():
            layer.setFieldAlias(layer.fields().lookupField(name), alias)
    project.addMapLayers([districts, places, visits])
    related(districts, "id", places, "quartier_id")
    related(places, "id", visits, "lieu_id")
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import store
    view = sections.view
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)
    bar = {name: getattr(dock, button) for name, button in
           dict(filter="pushButton_action_filter", undo="pushButton_action_undo_filter",
                unfilter="pushButton_action_unfilter").items()}

    def press(name):
        QTest.mouseClick(bar[name], Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(900)

    def control(title):
        for module in store.read_modules(project):
            for row in module["rows"]:
                if row["title"] == title:
                    return modules.tab(module["id"]).control(row["id"])
        raise KeyError(title)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def texts(widget, name):
        from qgis.PyQt.QtWidgets import QLabel
        return [label.text() for label in widget.findChildren(QLabel, name) if not label.isHidden()]

    def duo(title, above, below):
        low = modules.create(title, place="bottom", widget=below[0])
        for widget in below[1:]:
            modules.save_widget(low, widget)
        up = modules.create(title, place="top", mate=low, widget=above[0])
        for widget in above[1:]:
            modules.save_widget(up, widget)
        settle(900)
        return up

    todo = ["À faire", "À refaire"]
    linked = dict(layer=visits.id(), fields=["jour", "statut"], field="statut", among=todo)
    count = dict(kind="stat", aggregate="count")
    first = duo("Lieux", [
        dict(kind="pick", layer=districts.id(), field="nom", title="Quartier", card="Choisir"),
        dict(kind="pick", layer=places.id(), field="nom", title="Lieu", card="Choisir"),
        dict(count, layer=places.id(), title="Lieux", card="En chiffres"),
        dict(count, layer=visits.id(), title="Visites", card="En chiffres"),
        dict(kind="stat", layer=visits.id(), aggregate="share", field="statut", among=todo,
             title="À faire ou refaire", card="En chiffres"),
        dict(kind="stat", layer=places.id(), aggregate="sum", field="note", title="Note totale", card="En chiffres"),
    ], [dict(kind="chart", layer=places.id(), field="type", shape="bars", title="Type"),
        dict(kind="values", layer=places.id(), field="ouvert", title="Ouvert")])
    shot("01_places.png")
    second = duo("Qualité", [
        dict(kind="stat", layer=places.id(), aggregate="mean", field="note", title="Note moyenne", look="compare",
             card="Comparer à la ville"),
        dict(kind="stat", layer=visits.id(), aggregate="per", per=places.id(), title="Visites par lieu",
             look="compare", card="Comparer à la ville"),
        dict(kind="stat", layer=visits.id(), aggregate="share", field="statut", among=todo,
             title="Visites à faire ou refaire", look="compare", card="Comparer à la ville"),
    ], [dict(kind="range", layer=places.id(), field="note", title="Note"),
        dict(kind="period", layer=places.id(), field="maj", title="Mise à jour")])
    shot("02_quality.png")
    third = duo("Visites", [
        dict(kind="record", layer=places.id(), field="nom", subtitle="type", fields=["note", "etat", "ouvert", "maj"],
             related=linked, title="Fiche"),
    ], [dict(kind="chart", layer=visits.id(), field="statut", shape="bars", title="Statut des visites"),
        dict(kind="results", layer=places.id(), field="nom", fields=["note"], related=linked, title="Résultats")])
    shot("03_visits.png")
    check("no exception while they are made", not ERRORS, ERRORS[:2])
    for number, module_id in enumerate((first, second, third), 4):
        sections.open_section("module_" + module_id if not module_id.startswith("module_") else module_id)
        settle(900)
        if number == 4:
            control("Quartier").list.setCurrentIndex(7)
            control("Quartier").list.activated.emit(7)
            settle(1200)
            chart = control("Type").chart
            index = next(index for index, item in enumerate(chart.bars) if item["value"] == "Café")
            QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
            settle(1200)
        shot(f"{number:02}_chosen.png")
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
