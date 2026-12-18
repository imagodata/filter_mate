"""A link only guessed on the map of the relations, in the complete plugin, run by QGIS with --code (the mockup of
16/12/2026, tab « Relations » of the window of panels: a dotted link, its key « field ? », a click confirms it).

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts
and stops that bear the name of their district: a link their values tell, that the project does not declare. A duo
chooses a district above and counts the stops below.

What it holds:

- the map draws the two layers and the guessed link, dotted, its key « quartier ? » a button; the legend names it;
- a district chosen does not reach the stops: no panel follows a guess;
- a click on its key writes the relation in the project, marks the project modified, and the map draws it as a link
  of the project, its key « key quartier »: a district chosen now reaches the stops;
- while the window is open, a click on that key takes the relation back: the link is guessed again;
- once the window has closed, the relation is the project's: its key is a label again, it takes nothing back.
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
        else:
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
    QTest.mouseClick(holder.tab_buttons["relations"], Qt.MouseButton.LeftButton)
    page = holder.relations
    drawn = page.map
    guess = Link(districts.id(), "nom", stops.id(), "quartier")
    start = time.monotonic()
    require("the map draws the guessed link", until(lambda: drawn.drawn.guessed == (guess,), 20),
            (drawn.drawn.guessed, drawn.drawn.links, list(drawn.cards)))
    note(f"the map with its guess: {round((time.monotonic() - start) * 1000)} ms")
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

    # --- once the window has closed, it is the project's ------------------------------------------------------------
    QTest.mouseClick(key, Qt.MouseButton.LeftButton)
    require("confirmed again", until(lambda: drawn.drawn.links == (guess,), 10), drawn.drawn.links)
    holder.hide()
    settle(600)
    holder.show()
    settle(1200)
    until(lambda: isinstance(key_of(guess), QLabel), 5)
    key = key_of(guess)
    check("its key is a label of the project, it takes nothing back", isinstance(key, QLabel)
          and key.objectName() == "label_relations_key" and key.text() == words
          and len(project.relationManager().relations()) == 1, key and (type(key).__name__, key.objectName()))
    shot("04_kept.png")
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
