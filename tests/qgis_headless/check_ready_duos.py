"""« + » in the complete plugin, run by QGIS with --code: the duos read in the links of a project, offered and made (the
mockup of 16/12/2026, its page « Ajouter des duos »).

Same harness as check_panel_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts,
their places and the visits of each place, linked by the relations of the project; trees that nothing links; stops that
bear the name of their district, a link nobody wrote.

What it holds:

- « + » opens a page over the panels, under the tabs, and leaves the panels as they are; Escape, a tab, « + » put them
  back; nothing is created before Add;
- three offers, in this order: the family of the keys in three duos, what is around it by the distance, the guessed link;
- Add makes the duos, the first one opens, and they filter the layers they say;
- a guessed link is written in the project only with its box ticked;
- a duo already there is not offered again.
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
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsRelation, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the duos « + » offers for a project",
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
KINDS = ("Platane", "Tilleul", "Chêne", "Érable", "Frêne")
NAMES = ("des Tilleuls", "de la Poste", "du Théâtre", "des Voyageurs", "du Quai", "de la Halle", "du Pont")


def rows_of():
    """The places, their visits, the trees and the stops, always the same ones: a district is a square of 400 m."""
    dice = random.Random(7)

    def spot(district):
        return 650000 + 400 * ((district - 1) % 4) + dice.randint(5, 395), 6860000 + 400 * (
            (district - 1) // 4) + dice.randint(5, 395)

    places, visits, trees, stops = [], [], [], []
    for key in range(1, 301):
        kind, district = dice.choice(TYPES), dice.randint(1, 8)
        places.append(dict(id=key, quartier_id=district, nom=f"{kind} {dice.choice(NAMES)} {key}", type=kind,
                           note=round(dice.gauss(3.4, 1.2) * 2) / 2, ouvert=dice.random() < 0.7,
                           maj=str(date(2025, 1, 1) + timedelta(days=dice.randint(0, 710))), at=spot(district)))
        for _ in range(dice.randint(0, 8)):
            visits.append(dict(id=len(visits) + 1, lieu_id=key, statut=dice.choices(STATUS, (9, 7, 63, 6))[0],
                               jour=str(date(2025, 6, 1) + timedelta(days=dice.randint(0, 560)))))
    for key in range(1, 801):
        trees.append(dict(id=key, essence=dice.choice(KINDS), hauteur=round(dice.uniform(3, 25), 1),
                          at=spot(dice.randint(1, 8))))
    for key in range(1, 41):
        district = dice.randint(1, 8)
        stops.append(dict(id=key, nom=f"Arrêt {key}", ligne=dice.choice("ABCD"), at=spot(district),
                          quartier=DISTRICTS[district - 1]["nom"]))
    return places, visits, trees, stops


PLACES, VISITS, TREES, STOPS = rows_of()


def stored(name, fields, rows, geometry="Point"):
    """A GeoPackage of ``rows``."""
    memory = QgsVectorLayer(f"{geometry}?crs=EPSG:2154&" + "&".join(f"field={field}" for field in fields), name,
                            "memory")
    features = []
    for row in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes([row[field.split(":")[0]] for field in fields])
        if geometry == "Point":
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*row["at"])))
        elif geometry == "Polygon":
            x, y = 650000 + 400 * ((row["id"] - 1) % 4), 6860000 + 400 * ((row["id"] - 1) // 4)
            item.setGeometry(QgsGeometry.fromRect(QgsRectangle(x, y, x + 400, y + 400)))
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
    districts = stored("Quartiers", ("id:integer", "nom:string(30)"), DISTRICTS, "Polygon")
    places = stored("Lieux", ("id:integer", "quartier_id:integer", "nom:string(60)", "type:string(20)", "note:double",
                              "ouvert:bool", "maj:date"), PLACES)
    visits = stored("Visites", ("id:integer", "lieu_id:integer", "statut:string(20)", "jour:date"), VISITS, "None")
    trees = stored("Arbres", ("id:integer", "essence:string(20)", "hauteur:double"), TREES)
    stops = stored("Arrêts", ("id:integer", "nom:string(20)", "ligne:string(2)", "quartier:string(30)"), STOPS)
    for layer, names in ((places, dict(note="Note", ouvert="Ouvert", maj="Mise à jour", nom="Nom", type="Type")),
                         (visits, dict(statut="Statut", jour="Jour")), (trees, dict(essence="Essence", hauteur="Hauteur")),
                         (stops, dict(ligne="Ligne", quartier="Quartier"))):
        for name, alias in names.items():
            layer.setFieldAlias(layer.fields().lookupField(name), alias)
    project.addMapLayers([districts, places, visits, trees, stops])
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
    from filter_mate.core.modules import model
    view, iface = sections.view, qgis.utils.iface
    iface.mainWindow().resize(1580, 960)
    iface.mainWindow().resizeDocks([dock], [380], Qt.Orientation.Horizontal)
    iface.setActiveLayer(places)
    settle(900)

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

    def said(card):
        from qgis.PyQt.QtWidgets import QLabel
        return [label.text() for label in card.findChildren(QLabel)]

    def press(name):
        QTest.mouseClick(getattr(dock, f"pushButton_action_{'undo_filter' if name == 'undo' else name}"),
                         Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 30)
        settle(900)

    def left():
        return {layer.name(): layer.featureCount() for layer in (districts, places, visits, trees, stops)}

    def control(title):
        for module in store.read_modules(project):
            for row in module["rows"]:
                if row["title"] == title:
                    return modules.tab(module["id"]).control(row["id"])
        raise KeyError(title)

    every = left()
    start = time.monotonic()
    page = plus()
    took = round((time.monotonic() - start) * 1000)
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"NOTE the page with its offers: {took} ms\n")
        for card in page.cards:
            stream.write(f"NOTE offer: {said(card)}\n")
    shot("01_plus.png")
    check("« + » shows the page over the panels, under the tabs", page.isVisible() and page.y() >= view.row.height()
          and view.row.isVisible(), page.geometry())
    require("three offers", len(page.cards) == 3, [said(card)[0] for card in page.cards])
    names = [said(card)[:2] for card in page.cards]
    check("the family of the keys first, in three duos", "Lieux" in names[0][0] and "3" in names[0][0]
          and "quartier_id" in names[0][1] and "lieu_id" in names[0][1], names[0])
    check("then what is around it, by the distance", "Arbres" in names[1][0] and "Lieux" in names[1][0], names[1])
    check("then the guessed link", "Arrêts" in names[2][0] and "quartier" in names[2][1], names[2])
    check("the first one is chosen and says what its duos hold", page.cards[0].radio.isChecked()
          and page.cards[0].details.isVisible() and not page.cards[1].details.isVisible())
    check("nothing is created yet", not store.read_modules(project) and len(
        project.relationManager().relations()) == 2)
    # Named « Add panels » (22/12/2026); Add says how many panels it makes; no « Build one by hand » any more
    from qgis.PyQt.QtWidgets import QLabel, QPushButton
    title = page.findChild(QLabel, "label_ready_duos_title")
    check("the page is « Add panels »", title is not None and title.text() == "Add panels",
          title.text() if title is not None else None)
    check("Add says how many panels it makes: three duos, six panels", page.add.text() == "Add 6 panels",
          page.add.text())
    check("no « Build one by hand » on the page: the menu of « + » has « Empty panel… »",
          page.findChild(QPushButton, "pushButton_ready_duos_hand") is None and page.agent.isVisible()
          and page.other.isVisible())
    check("« + » is the button pressed, not the tab it covers", view.row._create.isChecked()
          and not view.row.chip("exploring").isChecked())
    QTest.keyClick(page, Qt.Key.Key_Escape)
    settle()
    check("Escape puts the panels back", not page.isVisible() and not view.row._create.isChecked()
          and view.row.chip("exploring").isChecked())
    plus()
    QTest.mouseClick(view.row._create, Qt.MouseButton.LeftButton)
    settle()
    check("« + » again too", not page.isVisible())
    plus()
    QTest.mouseClick(view.row.chip("exploring"), Qt.MouseButton.LeftButton)
    settle()
    check("and a tab", not page.isVisible())
    page = plus()
    QTest.mouseClick(page.cards[1], Qt.MouseButton.LeftButton)
    settle()
    shot("02_distance.png")
    QTest.mouseClick(page.cards[2], Qt.MouseButton.LeftButton)
    settle()
    shot("03_guessed.png")
    check("a guessed link stays unticked", page.cards[2].confirm.isVisible() and not page.cards[2].confirm.isChecked()
          and any("Arrêts.quartier → Quartiers.nom" in text for text in said(page.cards[2])), said(page.cards[2]))

    def listed(card):
        """What the card says « Add » makes: the lines of its duos in view."""
        return [labels[1].text() for labels, _with_link in card._lines if labels[1].isVisible()]

    without = listed(page.cards[2])
    check("unticked, the card lists the duo of the stops alone, and Add is on",
          len(without) == 1 and "Quartiers" not in without[0] and page.add.isEnabled(), without)
    page.cards[2].confirm.setChecked(True)
    settle()
    shot("03b_guessed_ticked.png")
    with_link = listed(page.cards[2])
    check("ticked, it lists the duo that follows the link: what Add makes is what is said",
          len(with_link) == 1 and with_link != without, (without, with_link))
    page.cards[2].confirm.setChecked(False)
    settle()
    check("unticked again, the first one is back", listed(page.cards[2]) == without, listed(page.cards[2]))

    # --- the family of the keys
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    shot("04_added.png")
    made = store.read_modules(project)
    check("six panels, three duos", len(made) == 6 and len(model.duos(made)) == 3, [m["title"] for m in made])
    uppers = [module for module in made if module["id"] in model.duos(made)]
    check("three duos around one layer, three icons on their tabs", len({module["icon"] for module in uppers}) == 3,
          [(module["title"], module["icon"]) for module in uppers])
    from filter_mate.ui.widgets.undo_line import shown_line
    first = next(iter(model.duos(made)), "")
    line = shown_line(modules.tab(first)) if modules.tab(first) is not None else None
    check("« 6 panels added · Undo » over the first panel", line is not None and line.isVisible()
          and line.text() == "6 panels added" and line.button.isVisible(),
          line.text() if line is not None else None)
    if line is not None:
        line.dismiss()  # this recipe goes on with them
    check("short ones", all(len(module["rows"]) <= 5 for module in made), [(m["title"], len(m["rows"])) for m in made])
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        for module in made:
            stream.write(f"NOTE {module['place']} {module['title']}: "
                         f"{[(row['kind'], row['title']) for row in module['rows']]}\n")
    check("the first one is open", view.row._current == "module_" + next(iter(model.duos(made))), view.row._current)
    keys = [tab.key for tab in view.listed() if tab.key.startswith("module_")]
    for rank, key in enumerate(keys):
        view.choose(key)
        settle(1200)
        shot(f"05_duo_{rank + 1}.png")
    view.choose(keys[0])
    settle(900)
    lists = control("Quartiers")
    lists.list.setCurrentIndex(lists.list.findText("Port"))
    lists.list.activated.emit(lists.list.currentIndex())
    settle(900)
    press("filter")
    kept = {row["id"] for row in PLACES if row["quartier_id"] == 7}
    check("it filters what it says, the linked layers follow", places.featureCount() == len(kept)
          and visits.featureCount() == sum(row["lieu_id"] in kept for row in VISITS), left())
    shot("06_filtered.png")

    # --- by the distance, around what is kept
    page = plus()
    names = [said(card)[0] for card in page.cards]
    # One district is left: nothing tells any more that the stops bear the names of the districts
    check("the duos already there are not offered again, nor their links from the other end", names and not any(
        name.startswith(("Lieux", "Quartiers", "Visites")) for name in names), names)
    shot("07_again.png")
    near = next((index for index, name in enumerate(names) if name.startswith("Arbres")), -1)
    require("the trees still are", near >= 0, names)
    QTest.mouseClick(page.cards[near], Qt.MouseButton.LeftButton)
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    shot("08_trees.png")
    press("filter")
    spots = [row["at"] for row in PLACES if row["id"] in kept]
    around = sum(any((x - row["at"][0]) ** 2 + (y - row["at"][1]) ** 2 <= 50 ** 2 for x, y in spots) for row in TREES)
    check("Filter keeps the trees within 50 m of the places kept", abs(trees.featureCount() - around) <= max(
        3, around // 25), (trees.featureCount(), around, left()))  # the buffer is a polygon, a little inside the circle
    check("and leaves the places as they are", places.featureCount() == len(kept), left())
    shot("09_trees_filtered.png")
    press("undo")
    check("Undo gives the trees back", trees.featureCount() == len(TREES), left())
    press("undo")
    check("and, from this duo, the filter of the first one", left() == every, left())

    # --- a link nobody wrote
    page = plus()
    names = [said(card)[0] for card in page.cards]
    guess = next((index for index, name in enumerate(names) if name.startswith("Arrêts")), -1)
    require("the stops are offered", guess >= 0, names)
    QTest.mouseClick(page.cards[guess], Qt.MouseButton.LeftButton)
    page.cards[guess].confirm.setChecked(True)
    settle()
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    shot("10_stops.png")
    relations = project.relationManager().relations()
    check("the link ticked is in the project", len(relations) == 3 and any(
        relation.referencingLayerId() == stops.id() and relation.referencedLayerId() == districts.id()
        for relation in relations.values()), list(relations))
    shown = [row["title"] for module in store.read_modules(project) if module["title"].startswith("Arrêts")
             for row in module["rows"]]
    check("and its duo chooses by the district", "Quartiers" in shown, shown)
    check("the district is not a category again under the list that chooses by it", not any(title.casefold() == "quartier" for title in shown), shown)
    row = view.row
    check("« + » is not pressed once its duo is made", not row._create.isChecked() and not modules.ready.showing())
    plus()
    dock._fm_sections.open_section("exploring")  # opened by the agent or a shortcut, not by a click on a tab
    settle()
    check("a section opened another way puts the panels back too", not modules.ready.showing()
          and not row._create.isChecked())
    check("the page says there is nothing more, or offers the rest", plus().isVisible())
    shot("11_rest.png")
    modules.ready.close()

    # --- what « Add » makes of a duo (18/12/2026): a duo, a panel above and one below, or a single panel
    def again():
        """The panels gone, their filters with them: the page with every offer back."""
        modules.ready.close()
        for module in store.read_modules(project):
            modules.delete(module["id"])
            settle(300)
        until(lambda: idle() and not store.read_modules(project), 20)
        settle(900)
        return plus()

    page = again()
    require("the offers are back once the panels are gone", bool(page.cards), [said(card)[0] for card in page.cards])
    forms = {str(radio.property("fm_form")): radio for radio in page.forms}
    # « Above FILTERING » (20/12/2026) is for an offer around a layer: greyed for the family of the keys, chosen here
    check("the page asks what Add makes, the duo first for keys followed",
          list(forms) == ["above", "duo", "apart", "single", "dashboard"] and not forms["above"].isEnabled()
          and forms["dashboard"].isEnabled()
          and forms["duo"].isChecked() and all(radio.isVisible() for radio in page.forms)
          and max(radio.geometry().bottom() for radio in page.forms) < page.add.geometry().top(),
          [(key, radio.text(), radio.isChecked()) for key, radio in forms.items()])
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    settle()
    pairs = len(listed(page.cards[0]))
    shot("12_forms.png")
    QTest.mouseClick(forms["single"], Qt.MouseButton.LeftButton, pos=QPoint(8, forms["single"].height() // 2))
    settle()
    check("a single panel is chosen", page.form() == "single", page.form())
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    made = store.read_modules(project)
    check("a single panel for each duo of the offer, at the bottom, none linked", pairs >= 2 and len(made) == pairs
          and not model.duos(made) and all(module["place"] == "bottom" for module in made),
          (pairs, [(m["title"], m["place"], len(m["rows"])) for m in made]))
    check("it holds what is chosen, then what filters", all(
        module["rows"][0]["kind"] in ("pick", "results", "stat", "record") and len(module["rows"]) >= 2
        for module in made),
        [[row["kind"] for row in module["rows"]] for module in made])
    check("the first one is open, alone", sections.bottom_key() == "module_" + made[0]["id"], sections.bottom_key())
    shot("13_single.png")
    # Undo of the line: the panels Add made go, nothing else (C5 of the audit of 21/12/2026)
    line = shown_line(modules.tab(made[0]["id"]))
    check("the line says the panels made", line is not None and line.text() == (
        f"{len(made)} panels added" if len(made) > 1 else "Panel added"), line.text() if line is not None else None)
    if line is not None:
        QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
        settle(900)
    check("Undo takes them back", not store.read_modules(project) and modules.tab(made[0]["id"]) is None,
          [module["title"] for module in store.read_modules(project)])
    shot("13b_undone.png")

    page = again()
    check("the form chosen is kept while the dock stays", page.form() == "single", page.form())
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    QTest.mouseClick(forms["apart"], Qt.MouseButton.LeftButton, pos=QPoint(8, forms["apart"].height() // 2))
    settle()
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    made = store.read_modules(project)
    check("a panel above and one below for each duo, none linked", len(made) == 2 * pairs and not model.duos(made)
          and [module["place"] for module in made[:2]] == ["bottom", "top"],
          [(m["title"], m["place"]) for m in made])
    check("the chain of the dock is open: each half has its tabs", view.apart and view.lower_row.isVisible(),
          (view.apart, view.unchained))
    top = next((key for key in sections.top_rail.sections() if sections._open_in_stack(key)), None)
    check("the two first ones are open, one above the other",
          (top, sections.bottom_key()) == ("module_" + made[1]["id"], "module_" + made[0]["id"]),
          (top, sections.bottom_key()))
    shot("14_apart.png")
    view.set_apart(False)
    settle(400)

    # --- « Dashboard » (A8 of 23/12/2026): the single panels, on the page of the panels window, shown there
    from filter_mate.ui.layout.panels_window import DASHBOARD
    panels_of = dock._fm_panels
    page = again()
    forms = {str(radio.property("fm_form")): radio for radio in page.forms}
    check("« Dashboard » is the fifth form, drawn as « Placement ▸ Dashboard », and free here",
          list(forms) == ["above", "duo", "apart", "single", "dashboard"] and forms["dashboard"].isEnabled()
          and not forms["dashboard"].icon().isNull() and not forms["dashboard"].toolTip(),
          [(key, radio.isEnabled()) for key, radio in forms.items()])
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    settle()
    QTest.mouseClick(forms["dashboard"], Qt.MouseButton.LeftButton, pos=QPoint(8, forms["dashboard"].height() // 2))
    settle()
    check("the dashboard is chosen, and Add says one panel for each duo", page.form() == "dashboard"
          and page.add.text() == f"Add {pairs} panels", (page.form(), page.add.text()))
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1800)
    made = store.read_modules(project)
    keys = ["module_" + module["id"] for module in made]
    window = panels_of._panels_window
    check("the same panels as « Single panel »: one for each duo, at the bottom, none linked",
          len(made) == pairs and not model.duos(made) and all(module["place"] == "bottom" for module in made)
          and all(len(module["rows"]) >= 2 for module in made), [(m["title"], m["place"]) for m in made])
    check("each is on the page of the panels window, none left in the dock", window is not None
          and all(panels_of.in_window(key) for key in keys) and list(panels_of.windowed()) == keys
          and not [key for key in keys if key in panels_of.in_dock()], (keys, panels_of.windowed()))
    # In view: the window shown on its Dashboard tab (not under the map of the relations), the first panel the one it
    # has open, its controls on the page of the grid (the board lends them) or its own column visible
    in_view = window is not None and window.isVisible() and window.tab() == DASHBOARD and window.pages.currentWidget() is (
        window.stack) and window.current() == keys[0] and (window.shows_board() or window.page(keys[0]).isVisible())
    check("the window is shown on its Dashboard tab, the first panel in view and open, not in edit mode",
          in_view and not window.board.editing and not dock._fm_layout_editor.editing,
          (window.isVisible(), window.tab(), window.current(), window.shows_board(), window.board.editing,
           dock._fm_layout_editor.editing))
    window.grab().save(str(SHOTS / "16_window.png"))
    shot("16_dashboard.png")
    # The page of the window (audit of 23/12/2026, B5, D3, D4): « Lieux » was the name of the panel, of a list and of a
    # figure; two figures took two wide tiles almost empty; « Ouvert » stood under the map, away from its panel
    from filter_mate.core.modules import window_grid
    size = window.size()
    window.resize(1600, 900)
    settle(1200)
    board, rows = window.board, made[0]["rows"]
    counts = [row["id"] for row in rows if row["kind"] == "stat" and row.get("aggregate") == "count"]
    titles = [row["title"] for row in rows]
    check("each count says it is one: no name twice in the panel, that of the panel is only its list",
          len(counts) == 2 and all(board.tile(name).title.full().endswith("(count)") for name in counts)
          and len(set(titles)) == len(titles), titles)
    tiles = [board.tile(name) for name in counts]
    check("the two figures of « In figures » are one low tile: side by side, no gap, their corners as one",
          board.active and [tile.property("fm_joined") for tile in tiles] == ["first", "last"]
          and tiles[0].geometry().right() + 1 == tiles[1].x() and tiles[0].height() == tiles[1].height(),
          [(tile.property("fm_joined"), tile.geometry()) for tile in tiles])
    window.grab().save(str(SHOTS / "16_window_1600.png"))
    if not window.map_shown:
        QTest.mouseClick(window.map_button, Qt.MouseButton.LeftButton)
        settle(1500)
    cells = board.shown_cells
    beside = [name for key in keys for name, _kind in dict(board._panels)[key]
              if name in cells and cells[name][1] < cells["map"][3]]
    check("beside the map, each widget is under the head of its panel",
          beside and all(any(cells[name][0] >= head[0] and cells[name][0] + cells[name][2] <= head[0] + head[2]
                             and head[1] < cells[name][1]
                             for head in (cells[window_grid.head_of(key)] for key in keys
                                          if name in [row for row, _kind in dict(board._panels)[key]]))
                         for name in beside), (beside, dict(cells)))
    window.grab().save(str(SHOTS / "16_window_map.png"))
    QTest.mouseClick(window.map_button, Qt.MouseButton.LeftButton)
    settle(800)
    window.resize(size)
    settle(800)
    line = shown_line(modules.tab(made[0]["id"]))
    check("the line says the panels made, over the first one in the window", line is not None and line.text() == (
        f"{len(made)} panels added" if len(made) > 1 else "Panel added"), line.text() if line is not None else None)
    if line is not None:
        QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
        settle(1200)
    check("Undo takes the creation back whole: no panel, none left in the window",
          not store.read_modules(project) and not panels_of.windowed() and modules.tab(made[0]["id"]) is None
          and not [key for key in keys if panels_of.in_window(key)],
          ([module["title"] for module in store.read_modules(project)], panels_of.windowed()))
    shot("16b_dashboard_undone.png")

    # --- « Empty panel… » of the menu of « + » (audit of 21/12/2026; « Build one by hand » of the page until 22/12) --
    # The panel opens, and its session at once: the handle placed for the panel as it opened, before the band of its
    # criteria and the bar of the session were there, was frozen by the session. 48 px were left to the panel, all
    # under the bar: neither its words nor « Add widget » showed before Done.
    from qgis.PyQt.QtWidgets import QApplication, QDialog
    page, editor = again(), dock._fm_layout_editor
    modules.ready.close()
    settle(300)
    QTest.mouseClick(view.row._create, Qt.MouseButton.LeftButton)
    settle(300)
    menu = modules.create_menu._menu
    menu.close()
    next(item for item in menu.actions() if item.objectName() == "action_create_empty").trigger()
    settle(600)
    dialog = next((item for item in dock.findChildren(QDialog, "dialog_module_editor") if item.isVisible()), None)
    require("« Empty panel… » opens the dialog of a panel", dialog is not None)
    from qgis.PyQt.QtWidgets import QFormLayout
    labels = [dialog.form.itemAt(row, QFormLayout.ItemRole.LabelRole) for row in range(dialog.form.rowCount())]
    labels = [item.widget().text() for item in labels if item is not None and item.widget() is not None]
    check("it asks no icon: its grid hidden, no row « Icon »", not dialog.icon.isVisible() and "Icon" not in labels,
          labels)
    dialog.title.setText("By hand")
    dialog.submitted.emit()
    settle(1200)
    made = store.read_modules(project)
    require("it makes one panel, edited at once", len(made) == 1 and editor.is_editing("module_" + made[0]["id"]),
            ([module["title"] for module in made], editor.editing_host))
    tab, key = modules.tab(made[0]["id"]), "module_" + made[0]["id"]

    def whole(widget):
        return widget.isVisible() and widget.visibleRegion().boundingRect().height() >= widget.height() - 1
    check("made by hand, the panel opens above FILTERING with its bar, its words and « Add widget » in view",
          (next((name for name in sections.top_rail.sections() if sections._open_in_stack(name)), None),
           sections.bottom_key()) == (key, "filtering")
          and all(whole(widget) for widget in (editor.toolbar, tab.empty, tab.add_widget)),
          (dock.splitter_main.sizes(), tab.parentWidget().height(), editor.toolbar.height(),
           [(widget.height(), widget.visibleRegion().boundingRect().height())
            for widget in (editor.toolbar, tab.empty, tab.add_widget)]))
    shot("15_by_hand.png")
    # Escape typed in a field of the form of a new widget ended the session, and the widget was added: a text field
    # lets the key through without using it, as everywhere else in the dock
    form = modules.edit_widget(made[0]["id"])
    settle(600)
    require("the form of a new widget opens in the panel", form is not None and form.isVisible())
    iface.mainWindow().activateWindow()  # the dialog of the panel had it
    form.title.setFocus()
    settle(200)
    require("its title has the keyboard", QApplication.focusWidget() is form.title, QApplication.focusWidget())
    QTest.keyClick(form.title, Qt.Key.Key_Escape)
    settle(200)
    kept = not sip.isdeleted(form) and form.isVisible()  # the session that ends takes its form with it
    check("Escape in the title of a new widget leaves the session and its form open", editor.is_editing(key)
          and kept and not store.read_modules(project)[0]["rows"],
          (editor.editing_host, kept, len(store.read_modules(project)[0]["rows"])))
    # Nor from a list of the form (its kind, its layer, its field): most of what a new widget asks
    from qgis.PyQt.QtWidgets import QComboBox
    lists = [box for box in form.findChildren(QComboBox) if box.isVisible() and box.isEnabled()] if kept else []
    require("the form of a new widget has a list", bool(lists), len(lists))
    lists[0].setFocus()
    settle(200)
    require("a list of the form has the keyboard", QApplication.focusWidget() is lists[0], QApplication.focusWidget())
    QTest.keyClick(lists[0], Qt.Key.Key_Escape)
    settle(200)
    kept = not sip.isdeleted(form) and form.isVisible()
    check("Escape on a list of the form leaves them open too", editor.is_editing(key) and kept
          and not store.read_modules(project)[0]["rows"],
          (editor.editing_host, kept, len(store.read_modules(project)[0]["rows"])))
    editor.finish_button.setFocus()
    QTest.keyClick(editor.finish_button, Qt.Key.Key_Escape)
    settle(600)
    check("from a button of its bar, Escape still ends the session", not editor.editing, editor.editing_host)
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
