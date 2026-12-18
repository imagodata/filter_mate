"""A walk through the duos of a project in the complete plugin, run by QGIS with --code: filter, go to another one,
undo, compare (asked on 17/12/2026: « qu'on passe facilement d'un panel à un autre, qu'on puisse filtrer et revenir en
arrière, gérer l'historique, comparer »).

Same harness as check_panel_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts,
their places, the visits of each place, linked by the relations of the project; three duos: « Lieux », « Qualité »,
« Visites ».

What it holds:

- Undo and Redo take the last filter whichever duo is open, and from EXPLORING and FILTERING; a filter of FILTERING
  is undone from a duo, in its turn;
- their tooltips and the history name the panel and what it filtered by;
- Compare shows the map before the last filter from any of them, and goes on from one to another;
- Unfilter is a step Undo takes back, and its tooltip does not say that nothing is filtered.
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a walk through the duos of a project",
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

    def duo(title, above, below):
        low = modules.create(title, place="bottom", widget=below[0])
        for widget in below[1:]:
            modules.save_widget(low, widget)
        up = modules.create(title, place="top", mate=low, widget=above[0])
        for widget in above[1:]:
            modules.save_widget(up, widget)
        settle(900)
        return up

    def note(label, value):
        with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
            stream.write(f"NOTE {label}: {value}\n")

    from qgis.PyQt.QtWidgets import QLabel, QAbstractButton

    def band():
        if view.band.isHidden():
            return "(no band)"
        return " | ".join(w.text() for w in view.band.findChildren(QLabel) if not w.isHidden() and w.text()) + " || " + \
            " ; ".join(w.text() for w in view.band._chips if not w.isHidden())

    def row():
        shown = [(k, c.text(), c.count()) for k, c in view.row._chips.items() if c.isVisible()]
        return shown

    def state(label):
        layer = getattr(dock, "current_layer", None)
        active = qgis.utils.iface.activeLayer()
        note(label, dict(band=band(), tabs=row(), shown={l.name(): l.featureCount() for l in (districts, places, visits)},
             selected={l.name(): l.selectedFeatureCount() for l in (districts, places, visits)},
             active=active.name() if active else None, current=layer.name() if layer else None,
             buttons={n: b.isEnabled() for n, b in bar.items()}, tips={n: b.toolTip()[:160] for n, b in bar.items()}))

    bar["redo"] = dock.pushButton_action_redo_filter
    bar["compare"] = dock.findChild(QAbstractButton, "pushButton_action_compare")

    def click_tab(key):
        chip = view.row.chip(key)
        start = time.monotonic()
        if chip is not None and chip.isVisible():
            QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
            how = "tab"
        else:
            view.choose(key)
            how = "list (tab not in view)"
        QCoreApplication.processEvents()
        took = (time.monotonic() - start) * 1000
        settle(700)
        note(f"open {key}", f"{how}, {took:.0f} ms")

    todo = ["À faire", "À refaire"]
    linked = dict(layer=visits.id(), fields=["jour", "statut"], field="statut", among=todo)
    count = dict(kind="stat", aggregate="count")
    first = duo("Lieux", [
        dict(kind="pick", layer=districts.id(), field="nom", title="Quartier", card="Choisir"),
        dict(kind="pick", layer=places.id(), field="nom", title="Lieu", card="Choisir"),
        dict(count, layer=places.id(), title="Lieux", card="En chiffres"),
        dict(count, layer=visits.id(), title="Visites", card="En chiffres"),
    ], [dict(kind="chart", layer=places.id(), field="type", shape="bars", title="Type"),
        dict(kind="values", layer=places.id(), field="ouvert", title="Ouvert")])
    second = duo("Qualité", [
        dict(kind="stat", layer=places.id(), aggregate="mean", field="note", title="Note moyenne", look="compare",
             card="Comparer à la ville"),
        dict(kind="stat", layer=visits.id(), aggregate="per", per=places.id(), title="Visites par lieu",
             look="compare", card="Comparer à la ville"),
    ], [dict(kind="range", layer=places.id(), field="note", title="Note"),
        dict(kind="period", layer=places.id(), field="maj", title="Mise à jour")])
    third = duo("Visites", [
        dict(kind="record", layer=places.id(), field="nom", subtitle="type", fields=["note", "etat", "ouvert", "maj"],
             related=linked, title="Fiche"),
    ], [dict(kind="chart", layer=visits.id(), field="statut", shape="bars", title="Statut des visites"),
        dict(kind="results", layer=places.id(), field="nom", fields=["note"], related=linked, title="Résultats")])
    keys = [("module_" + k if not k.startswith("module_") else k) for k in (first, second, third)]
    A, B, C = keys
    for width in (330, 420, 520):
        dock.resize(width, dock.height())
        qgis.utils.iface.mainWindow().resizeDocks([dock], [width], Qt.Orientation.Horizontal)
        settle(500)
        note(f"dock {dock.width()} px, tabs in view", row())
    qgis.utils.iface.mainWindow().resizeDocks([dock], [340], Qt.Orientation.Horizontal)
    settle(500)
    every = {"Quartiers": len(DISTRICTS), "Lieux": len(PLACES), "Visites": len(VISITS)}
    district = next(row["id"] for row in DISTRICTS if row["nom"] == "Port")
    chosen = {row["id"] for row in PLACES if row["quartier_id"] == district and row["type"] == "Café"}
    theirs = [row for row in VISITS if row["lieu_id"] in chosen]
    first_kept = {"Quartiers": 1, "Lieux": len(chosen), "Visites": len(theirs)}
    done_kept = {"Quartiers": 1, "Lieux": len({row["lieu_id"] for row in theirs if row["statut"] == "Faite"}),
                 "Visites": sum(row["statut"] == "Faite" for row in theirs)}

    def left():
        return {layer.name(): layer.featureCount() for layer in (districts, places, visits)}

    def lit():
        return bar["undo"].isEnabled(), bar["redo"].isEnabled()

    def tip(name):
        return bar[name].toolTip().split("\n")

    click_tab(A); shot("01_lieux.png"); state("nothing chosen")
    control("Quartier").list.setCurrentIndex(7)
    control("Quartier").list.activated.emit(7)
    settle(1200)

    def bar_click(title, value):
        chart = control(title).chart
        index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(1200)

    bar_click("Type", "Café")
    state("chosen, not filtered"); shot("02_chosen.png")
    click_tab(B); state("another duo, the choice waiting"); shot("03_other_duo.png")
    click_tab("exploring"); state("EXPLORING, the choice waiting"); shot("03b_native.png")
    check("nothing to undo yet, from EXPLORING", lit() == (False, False), (lit(), tip("undo")))
    click_tab(A)
    press("filter"); state("filtered in Lieux"); shot("05_filtered.png")
    check("the first duo filters, the linked layers follow", left() == first_kept, (left(), first_kept))
    check("Undo says the panel and what it filtered by", tip("undo")[0].endswith("Lieux: Port, Café"), tip("undo"))
    click_tab(C); state("Visites after the filter of Lieux"); shot("06_visits.png")
    check("the filter of Lieux can be undone from Visites", lit() == (True, False) and "Lieux: Port, Café" in
          tip("undo")[0], (lit(), tip("undo")))
    check("and compared", bar["compare"].isEnabled())
    bar_click("Statut des visites", "Faite"); shot("07_todo.png")
    press("filter"); state("filtered in Visites too"); shot("08_chained.png")
    check("the second duo filters what the first one left", left() == done_kept, (left(), done_kept))

    # --- one history, whichever duo is open
    click_tab(B); state("Qualité: what can Undo take?"); shot("13_quality.png")
    check("from a duo that filtered nothing, Undo takes the last filter", lit() == (True, False)
          and "Visites: Faite" in tip("undo")[0], (lit(), tip("undo")))
    press("undo")
    check("undone there", left() == first_kept, (left(), first_kept))
    check("then the one before", "Lieux: Port, Café" in tip("undo")[0] and "Visites: Faite" in tip("redo")[0]
          and lit() == (True, True), (tip("undo"), tip("redo")))
    shot("14_undone.png")
    press("undo")
    check("everything is back", left() == every and lit() == (False, True), (left(), lit()))
    press("redo")
    check("Redo takes the first one undone", left() == first_kept, left())
    press("redo")
    check("then the next one", left() == done_kept and lit() == (True, False), (left(), lit()))

    click_tab("exploring"); state("EXPLORING: what can Undo take?"); shot("15_native.png")
    check("from EXPLORING and FILTERING too", lit() == (True, False) and "Visites: Faite" in tip("undo")[0],
          (lit(), tip("undo")))
    press("undo"); state("Undo from EXPLORING")
    check("undone from there", left() == first_kept, left())
    press("redo")
    check("and done again", left() == done_kept, (left(), lit(), tip("redo")))
    press("undo")

    # --- a filter of FILTERING among them
    iface = qgis.utils.iface
    iface.setActiveLayer(places)
    settle(900)
    places.removeSelection()
    dock.pushButton_checkable_filtering_geometric_predicates.setChecked(False)
    dock.pushButton_checkable_filtering_layers_to_filter.setChecked(False)
    from filter_mate.adapters.public_api import operations
    one = sorted(chosen)[0]
    places.selectByIds([feature.id() for feature in places.getFeatures() if feature["id"] == one])
    settle(1200)
    features, _expression = dock.get_current_features()
    check("EXPLORING holds one place", [feature["id"] for feature in features] == [one], len(features))
    press("filter"); state("filtered in FILTERING"); shot("16_filtering.png")
    check("FILTERING keeps it alone", places.featureCount() == 1, (places.featureCount(), places.subsetString()[:200]))
    click_tab(B)
    check("a filter of FILTERING is undone from a duo", lit()[0] and "Lieux: Port" not in tip("undo")[0], tip("undo"))
    press("undo"); state("Undo of FILTERING from Qualité")
    check("the places of the duo are back", places.featureCount() == len(chosen), (left(), tip("undo"), tip("redo")))
    check("then comes the filter of the duo", "Lieux: Port, Café" in tip("undo")[0], tip("undo"))
    press("undo")
    check("and everything is back again", left() == every, (left(), lit(), tip("undo")))
    press("redo")
    check("Redo takes the filter of the duo first", left() == first_kept, (left(), tip("redo")))

    # --- the history panel
    history = dock._controller_integration.history_controller
    panel = history.open()
    settle(800)
    panel.grab().save(str(SHOTS / "17_history.png"))
    labels = [item.label for item in history.read()]
    check("the history names the panels and their choices", {"Lieux: Port", "Lieux: Café", "Visites: Faite"}
          <= set(labels), labels)
    history.close_panel()

    # --- Compare, from one duo to another
    click_tab(C)
    QTest.mouseClick(bar["compare"], Qt.MouseButton.LeftButton)
    settle(1500)
    check("Compare shows the map before the filter of another duo", bar["compare"].isChecked())
    iface.mainWindow().grab().save(str(SHOTS / "18_compare.png"))
    for key in (B, "exploring", A):
        click_tab(key)
        check(f"it goes on in {key}", bar["compare"].isChecked(), tip("compare"))
    QTest.mouseClick(bar["compare"], Qt.MouseButton.LeftButton)
    settle(400)

    # --- Unfilter
    click_tab(B)
    check("the tooltip of Unfilter does not say that nothing is filtered", tip("unfilter")[0] != "Aucun filtre actif"
          and tip("unfilter")[0] != "No active filter", tip("unfilter"))
    iface.setActiveLayer(places)
    settle(600)
    press("unfilter"); state("Unfilter clicked in Qualité"); shot("19_unfilter.png")
    unfiltered = places.featureCount()
    check("Unfilter gives the places back", unfiltered == len(PLACES), left())
    press("undo"); state("Unfilter undone")
    check("and Undo takes it back", places.featureCount() == len(chosen), (left(), tip("undo")))

    # --- what Redo lost: a step undone before another one was made, wherever it was made (2026-12-18) --------------
    check("the click on Unfilter waits to be done again",
          lit()[1] and any(word in tip("redo")[0] for word in ("Défiltrer", "Unfilter")), tip("redo"))
    click_tab(C)
    other = next(item["value"] for item in control("Statut des visites").chart.bars if item["value"] != "Faite")
    bar_click("Statut des visites", other)
    press("filter"); state("a filter in Visites, the click on Unfilter undone before it")
    made = left()
    check("a filter made since takes Redo from the click on Unfilter", lit() == (True, False), (lit(), tip("redo")))
    click_tab("exploring")
    check("with EXPLORING and FILTERING open too", lit() == (True, False), (lit(), tip("redo")))
    press("undo"); state("that filter undone")
    check("undone in its turn, it is the one Redo puts back", lit()[1] and "Visites" in tip("redo")[0]
          and not any(word in tip("redo")[0] for word in ("Défiltrer", "Unfilter")), (lit(), tip("redo")))
    press("redo")
    check("and it is", left() == made, (left(), made))

    # --- one click, one step of Undo, whatever it did (2026-12-18) -------------------------------------------------
    def wait():
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(900)

    click_tab(C)
    held = view.band.criteria()
    check("filtered, the band offers Unfilter", not view.band.isHidden() and view.band._clear.isVisible()
          and view.band._clear.isEnabled() and view.band.filtered and bool(held), band())
    QTest.mouseClick(view.band._clear, Qt.MouseButton.LeftButton)
    wait(); state("Unfilter of the band clicked"); shot("20_unfiltered.png")
    check("it takes the filters of every duo, of the layer the choice is made on too",
          left() == every and not view.band.filtered, (left(), band()))
    kept = view.band.criteria()
    check("what a list chose stays, selected on the map again; the bars clicked went with their filter",
          [text for _key, _row, text in kept] == ["Port"] and len(kept) < len(held)
          and districts.selectedFeatureCount() == 1, (kept, held, districts.selectedFeatureCount()))
    press("undo"); state("Unfilter of the band undone")
    check("one Undo gives them all back", left() == made and view.band.criteria() == held,
          (left(), made, band(), tip("undo")))
    press("redo")
    check("one Redo takes them all again", left() == every, (left(), tip("redo")))
    wait()
    check("unfiltered, the band offers Clear", view.band._clear.isVisible() and view.band._clear.isEnabled()
          and not view.band.filtered and view.band.criteria() == kept, band())
    QTest.mouseClick(view.band._clear, Qt.MouseButton.LeftButton)
    wait(); state("Clear clicked"); shot("20_cleared.png")
    check("Clear takes back the choices of every duo", left() == every and not view.band.criteria(), (left(), band()))
    press("undo"); state("Clear undone")
    check("one Undo gives them all back", left() == every and view.band.criteria() == kept,
          (left(), band(), tip("undo")))
    press("undo")
    check("and one more, their filters", left() == made, (left(), made))

    # The menu of Unfilter, every layer: two the panels hold, one that no panel filters
    held = '"id" < 4'
    extra = stored("Autres", ("id:integer", "nom:string(30)"), DISTRICTS)
    project.addMapLayer(extra)
    until(idle, 30)
    settle(1500)
    extra.setSubsetString(held)
    wait()
    check("the panels kept their filters when a layer came", left() == made, (left(), made))
    chooser = dock._unfilter_menu
    rows = chooser._rows()
    check("the layers of the panels and the other one are filtered", {"Lieux", "Visites", "Autres"}
          <= {found.name for found in rows}, [found.name for found in rows])
    menu = chooser._build_menu(rows, [], parent=bar["unfilter"])
    whole = next(action for action in menu.actions() if not action.isSeparator())
    note("entry of the menu", whole.text())
    whole.trigger()
    wait(); state("every filtered layer unfiltered from the menu"); shot("21_unfilter_menu.png")
    menu.deleteLater()
    check("the menu of Unfilter leaves no layer filtered", left() == every and not extra.subsetString(),
          (left(), extra.subsetString()))
    whole_click = ("Lieux", "Visites", "Autres")
    check("the tooltip of Undo says the whole click", all(word in tip("undo")[0] for word in whole_click), tip("undo"))
    press("undo"); state("the click of the menu undone")
    check("one Undo gives back what the panels held and what the button cleared",
          left() == made and extra.subsetString() == held, (left(), made, extra.subsetString(), tip("undo")))
    check("and the one of Redo too", all(word in tip("redo")[0] for word in whole_click), tip("redo"))
    press("redo"); state("the click of the menu done again")
    check("one Redo takes them all again", left() == every and not extra.subsetString(),
          (left(), extra.subsetString(), tip("redo")))
    click_tab("exploring")
    press("undo")
    check("and from EXPLORING, one Undo", left() == made and extra.subsetString() == held,
          (left(), made, extra.subsetString(), tip("undo")))
    click_tab(B)
    times = []
    for _ in range(4):
        for key in (A, B, C, "exploring"):
            start = time.monotonic()
            view.choose(key)
            QCoreApplication.processEvents()
            times.append((key, round((time.monotonic() - start) * 1000)))
            settle(250)
    note("tab times ms", times)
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
