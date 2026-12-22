"""A link only guessed on the map of the relations, in the complete plugin, run by QGIS with --code (the mockup of
16/12/2026, tab « Relations » of the window of panels: a dotted link, its key « field ? », a click confirms it).

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts
and stops that bear the name of their district: a link their values tell, that the project does not declare. A duo
chooses a district above and counts the stops below.

What it holds:

- the districts filtered when the tab opens, no link is guessed with them; unfiltered, it is;
- the map draws the two layers and the guessed link, dotted, its key « quartier ? » a button; the legend names it;
- a district chosen does not reach the stops: no panel follows a guess;
- a click on its key writes the relation in the project, marks the project modified, and the map draws it as a link
  of the project, its key « key quartier »: a district chosen now reaches the stops;
- while the window is open, a click on that key takes the relation back: the link is guessed again;
- once the window has closed, from the dashboard too, the relation is the project's: its key is a label again;
- a stop edited since the link was guessed: a click reads the values again, writes nothing and says why;
- a layer of 150 000 features is not read when the tab opens, one of 60 000 is, within the time of the tab (noted);
- another project: nothing the map added to the last one is taken back.
"""
import faulthandler
import json
import os
from pathlib import Path
import random
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter,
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "a link only guessed on the map of the relations",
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


def note(text):
    with (WORK / "checks.log").open("a", encoding="utf-8") as stream:
        stream.write(f"NOTE {text}\n")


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


def stops_of():
    """Forty stops, always the same ones, each in the square of 400 m of its district, bearing its name."""
    dice = random.Random(7)
    stops = []
    for key in range(1, 41):
        district = dice.randint(1, 8)
        at = (650000 + 400 * ((district - 1) % 4) + dice.randint(5, 395),
              6860000 + 400 * ((district - 1) // 4) + dice.randint(5, 395))
        stops.append(dict(id=key, nom=f"Arrêt {key}", ligne=dice.choice("ABCD"), at=at,
                          quartier=DISTRICTS[district - 1]["nom"]))
    return stops


STOPS = stops_of()


def stored(name, fields, rows, geometry="Point", driver="GPKG"):
    """A GeoPackage of ``rows``, or a shapefile (no key of its own: read to be proved)."""
    memory = QgsVectorLayer(f"{geometry}?crs=EPSG:2154&" + "&".join(f"field={field}" for field in fields), name,
                            "memory")
    features = []
    for row in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes([row[field.split(":")[0]] for field in fields])
        if geometry == "Point":
            item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*row["at"])))
        else:
            x, y = 650000 + 400 * ((row["id"] - 1) % 4), 6860000 + 400 * ((row["id"] - 1) // 4)
            item.setGeometry(QgsGeometry.fromRect(QgsRectangle(x, y, x + 400, y + 400)))
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(WORK / (f"{name}.gpkg" if driver == "GPKG" else f"{name}.shp"))
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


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
    stops = stored("Arrêts", ("id:integer", "nom:string(20)", "ligne:string(2)", "quartier:string(30)"), STOPS)
    project.addMapLayers([districts, stops])
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, panels = dock._fm_modules, dock._fm_panels
    from qgis.PyQt.QtWidgets import QLabel, QPushButton
    from filter_mate.core.modules import relations_map
    from filter_mate.core.modules.facets import Link
    from filter_mate.ui.layout import relations_view
    qgis.utils.iface.mainWindow().resize(1580, 960)
    settle(600)

    # --- a duo: a district chosen above, the stops counted below ------------------------------------------------------
    below = modules.create("Arrêts", place="bottom", widget=dict(
        kind="values", layer=stops.id(), field="ligne", title="Ligne"))
    modules.save_widget(below, dict(kind="stat", layer=stops.id(), aggregate="count", title="Arrêts"))
    modules.create("Quartiers", place="top", mate=below, widget=dict(
        kind="values", layer=districts.id(), field="nom", title="Quartier"))
    settle(1200)
    check("nothing declares the link", not project.relationManager().relations(),
          list(project.relationManager().relations()))
    require("the panels open in their window", bool(panels.all_to_window()) and until(
        lambda: panels._panels_window is not None and panels._panels_window.isVisible(), 15))
    holder = panels._panels_window
    holder.resize(1400, 820)
    settle(600)
    # --- a layer filtered (as a panel filters it) when the tab opens: its values are those of the filter -------------
    districts.setSubsetString('"id" <= 4')
    QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
    page = holder.relations
    drawn = page.map
    guess = Link(districts.id(), "nom", stops.id(), "quartier")
    check("a filtered layer: the map draws its layers, no link guessed with it", until(
        lambda: districts.id() in drawn.cards and stops.id() in drawn.cards, 10) and drawn.drawn.guessed == (),
        (list(drawn.cards), drawn.drawn.guessed))
    districts.setSubsetString("")
    start = time.monotonic()
    require("unfiltered, the map draws the guessed link", until(lambda: drawn.drawn.guessed == (guess,), 20),
            (drawn.drawn.guessed, drawn.drawn.links, list(drawn.cards)))
    note(f"the map with its guess, once unfiltered: {round((time.monotonic() - start) * 1000)} ms")
    settle(600)

    def shot(name):
        settle(400)
        holder.grab().save(str(SHOTS / name))

    def key_of(link):
        return next((pill for pill, bond in zip(drawn.pills, drawn.plan.bonds) if bond.link == link), None)

    def district_chosen():
        """The layers a district chosen leads to."""
        node = next(node for band in drawn.drawn.bands() for node in band.nodes if node.layer == districts.id())
        return relations_map.followed(drawn.drawn, node)

    key = key_of(guess)
    check("the two layers, no link of the project", sorted(drawn.cards) == sorted([districts.id(), stops.id()])
          and drawn.drawn.links == (), (list(drawn.cards), drawn.drawn.links))
    asked = relations_view._tr("{field} ?").format(field="quartier")
    check("its key is a button « quartier ? »", isinstance(key, QPushButton)
          and key.objectName() == "button_relations_guess" and key.text() == asked and key.isVisible(),
          key and (type(key).__name__, key.objectName(), key.text()))
    bond = next(bond for bond in drawn.plan.bonds if bond.link == guess)
    check("on its line, which is dotted", bond.guessed and tuple(key.geometry().getRect()) == bond.label
          and key.geometry().left() < bond.path[0][0] < key.geometry().right(), (bond, key.geometry()))
    tip = relations_view._tr("Guessed link: every value of {child_field} in {child} is a value of {parent_field} in "
                             "{parent}. Click to add it to the relations of the project.").format(
        child="Arrêts", child_field="quartier", parent="Quartiers", parent_field="nom")
    check("its tooltip says what it is and what a click does", key.toolTip() == tip == key.accessibleName(),
          key.toolTip())
    sample = holder.legend.findChild(QLabel, "label_relations_legend_guess")
    check("the legend names it", sample is not None and sample.isVisible(), sample)
    check("a district chosen does not reach the stops", district_chosen() == [], district_chosen())
    shot("01_guessed.png")

    # --- confirmed ---------------------------------------------------------------------------------------------------
    project.setDirty(False)
    QTest.mouseClick(key, Qt.MouseButton.LeftButton)
    require("one click writes it in the project", until(lambda: len(project.relationManager().relations()) == 1, 10),
            list(project.relationManager().relations()))
    relation = next(iter(project.relationManager().relations().values()))
    check("the relation the guess said", (relation.referencedLayerId(), relation.referencingLayerId(),
                                          dict(relation.fieldPairs())) == (districts.id(), stops.id(),
                                                                           {"quartier": "nom"}),
          (relation.referencedLayerId(), relation.referencingLayerId(), relation.fieldPairs()))
    check("the project is marked modified", project.isDirty())
    check("the map draws it as a link of the project", until(lambda: drawn.drawn.links == (guess,)
                                                             and drawn.drawn.guessed == (), 10),
          (drawn.drawn.links, drawn.drawn.guessed))
    settle(600)
    key = key_of(guess)
    words = relations_view._tr("key {field}").format(field="quartier")
    check("its key says it is one: « key quartier »", key is not None and key.text() == words
          and key.objectName() == "button_relations_added" and not any(bond.guessed for bond in drawn.plan.bonds),
          key and (key.objectName(), key.text()))
    check("a district chosen now reaches the stops", district_chosen() == [stops.id()], district_chosen())
    shot("02_confirmed.png")

    # --- taken back while the window is open --------------------------------------------------------------------------
    QTest.mouseClick(key, Qt.MouseButton.LeftButton)
    check("a click on its key takes it back", until(lambda: not project.relationManager().relations(), 10),
          list(project.relationManager().relations()))
    check("guessed again", until(lambda: drawn.drawn.guessed == (guess,) and drawn.drawn.links == (), 10),
          (drawn.drawn.links, drawn.drawn.guessed))
    settle(600)
    key = key_of(guess)
    check("its key « quartier ? » again", key is not None and key.objectName() == "button_relations_guess",
          key and key.objectName())
    shot("03_taken_back.png")

    # --- once the window has closed, from the other tab too, it is the project's ----------------------------------
    QTest.mouseClick(key, Qt.MouseButton.LeftButton)
    require("confirmed again", until(lambda: drawn.drawn.links == (guess,), 10), drawn.drawn.links)
    settle(600)
    QTest.mouseClick(holder.tab_buttons["dashboard"], Qt.MouseButton.LeftButton)
    settle(600)
    holder.hide()  # closed from the dashboard: the map was not shown
    settle(600)
    holder.show()
    settle(600)
    QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
    settle(1200)
    until(lambda: isinstance(key_of(guess), QLabel), 5)
    key = key_of(guess)
    check("closed from the dashboard: its key is a label of the project, it takes nothing back",
          isinstance(key, QLabel) and key.objectName() == "label_relations_key" and key.text() == words
          and not drawn.added and len(project.relationManager().relations()) == 1,
          key and (type(key).__name__, key.objectName(), dict(drawn.added)))
    shot("04_kept.png")

    # --- a value edited since the link was guessed: read again before it is written -----------------------------------
    project.relationManager().removeRelation(relation.id())  # the user takes it out of the project
    check("taken out of the project, the link is guessed again at once", until(
        lambda: drawn.drawn.guessed == (guess,), 10), (drawn.drawn.links, drawn.drawn.guessed))
    edited = next(stops.getFeatures())
    stops.dataProvider().changeAttributeValues({edited.id(): {stops.fields().lookupField("quartier"): "Nulle part"}})
    page.refresh()  # read again: the same filter, fields and features (no signal says such an edit), the guess stays
    settle(300)
    check("a value edited that changes no count: the guess stays drawn", drawn.drawn.guessed == (guess,),
          drawn.drawn.guessed)
    project.setDirty(False)
    QTest.mouseClick(key_of(guess), Qt.MouseButton.LeftButton)
    check("its values no longer tell it: nothing is written", until(lambda: drawn.drawn.guessed == (), 10)
          and not project.relationManager().relations() and not project.isDirty(),
          (drawn.drawn.guessed, list(project.relationManager().relations()), project.isDirty()))
    settle(600)
    check("and it is said under the map", (page.title.text(), page.words.text()) == (
        relations_view._tr("This link was not added"),
        relations_view._tr("The values of its two layers no longer tell it.")), (page.title.text(), page.words.text()))
    shot("05_no_longer.png")

    # --- dragged (6g-2): the other fields of a layer, a field dropped on a panel, a widget reordered, refusals ---------
    page.refresh()
    settle(300)
    card = next((item for item in drawn.drawn.cards if item.layer == stops.id()), None)
    others = page._others_of(stops.id(), card) if card is not None else ()
    read_names = {field.name for field in card.fields} if card is not None else set()
    check("the other fields of a layer: those no widget reads, not its key", card is not None and "fid" not in others
          and "nom" in others and not read_names & set(others), (others, sorted(read_names)))
    drawn.fold(stops.id())
    settle(300)
    frame = drawn.cards.get(stops.id())
    check("unfolded, each one with its « + »", frame is not None and frame.unfolded and "nom" in frame.adds
          and "nom" in frame.lines, sorted(frame.adds) if frame is not None else None)
    shot("06_other_fields.png")
    editor = dock._fm_layout_editor
    check("a field dropped on a panel that takes it", page.can_drop(("field", stops.id(), "nom"), ("panel", below, 0)))
    page.drop(("field", stops.id(), "nom"), ("panel", below, 0))
    settle(600)
    made = [row for module in modules.modules() if module["id"] == below for row in module["rows"]
            if row.get("field") == "nom"]
    check("gets the widget its « + » makes, a step of the session of the page",
          len(made) == 1 and made[0]["kind"] == "values" and editor.edits_window(), (made, editor.editing_host))
    shown = page._band_rows(below)
    check("a widget of a panel of the window makes no panel on a free place of the map",
          bool(shown) and not page.can_drop(("widget", below, shown[0]), ("new", "", 0)), shown)
    check("dropped at the end of its own panel", len(shown) > 1 and page.can_drop(
        ("widget", below, shown[0]), ("panel", below, len(shown))), shown)
    page.drop(("widget", below, shown[0]), ("panel", below, len(shown)))
    settle(600)
    check("it is drawn there", page._band_rows(below) == shown[1:] + shown[:1], (shown, page._band_rows(below)))
    shot("07_dropped.png")
    editor.finish()
    settle(600)

    # --- what the tab costs the main thread: a layer too big to be read, one read --------------------------------------
    from filter_mate.adapters.modules import ready_duos
    dice = random.Random(3)

    def places(count):
        return [dict(id=key, quartier_id=dice.randint(1, 8), kind=dice.choice("ABCDEFGH"),
                     at=(650000 + dice.randint(0, 1599), 6860000 + dice.randint(0, 799))) for key in range(1, count + 1)]
    fields = ("id:integer", "quartier_id:integer", "kind:string(2)")
    big = stored("Lieux", fields, places(150000), driver="ESRI Shapefile")
    read = stored("Lieux2", fields, places(60000), driver="ESRI Shapefile")
    project.addMapLayers([big, read])
    for layer in (big, read):
        modules.save_widget(below, dict(kind="stat", layer=layer.id(), aggregate="count", title=layer.name()))
    require("the map draws the two places", until(lambda: big.id() in drawn.cards and read.id() in drawn.cards, 20),
            list(drawn.cards))
    settle(1200)
    page._soon.stop()  # nothing read meanwhile: the reads timed are those below
    timings = []
    for _turn in range(2):
        ready_duos.forget()  # nothing kept: every layer read again
        start = time.monotonic()
        page.refresh()
        timings.append(round((time.monotonic() - start) * 1000))
    start = time.monotonic()
    page.refresh()
    kept = round((time.monotonic() - start) * 1000)
    note(f"the tab with {big.featureCount()} and {read.featureCount()} features, nothing kept: {timings} ms; kept: "
         f"{kept} ms; guessed: {drawn.drawn.guessed}")
    check("a layer of more than 100 000 features is not read when the tab opens",
          not any(big.id() in (link.parent, link.child) for link in drawn.drawn.guessed), drawn.drawn.guessed)
    check("the tab opens within its time, its layers read", max(timings) < 2500 and kept < 200, (timings, kept))

    # --- another project: nothing the map added to the last one is taken back --------------------------------------
    target = next((link for link in drawn.drawn.guessed if read.id() in (link.parent, link.child)), None)
    note(f"guessed with the places read: {target}")
    if target is not None:
        QTest.mouseClick(key_of(target), Qt.MouseButton.LeftButton)
        until(lambda: bool(drawn.added), 10)
    added = dict(drawn.added)
    project.clear()
    settle(1500)
    note(f"after the project is cleared: window shown {holder.isVisible()}, added before {added}")
    check("another project: nothing the map added is taken back from it", not drawn.added, dict(drawn.added))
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
