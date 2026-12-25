"""Two panels whose layers are linked by a key, in the complete plugin, run by QGIS with --code.

Same harness as check_panel_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Districts,
the places of each, the visits of each place, with the relations of the project between them.

What it holds:

- a district chosen above: the figures, the lists and the bars count its places and their visits, the map selects them,
  the band names the places and the visits;
- each widget counts what the other ones leave, not what it chooses itself;
- Filter filters the three layers in one step, and no figure moves; one Undo takes it back; the filter a layer had stays;
- a visit chosen below keeps the places that have one, and leaves the list of districts whole;
- the map of the relations draws the duo, its three layers and their keys, and says what a choice leads to.
"""
import faulthandler
import json
import os
from pathlib import Path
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "two panels whose layers are linked by a key",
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


TYPES, STATUS = ("bar", "cafe", "hotel", "pub"), ("again", "done", "todo")
DISTRICTS = [dict(id=key, name=f"D{key}") for key in range(1, 6)]
PLACES = [dict(id=key, district=None if key == 60 else 1 + key % 5, type=TYPES[key % 4], stars=key % 11)
          for key in range(1, 61)]
VISITS = [dict(id=key, place=1 + (key * 7) % 60, status=STATUS[key % 3]) for key in range(1, 151)]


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
    districts = stored("districts", ("id:integer", "name:string(20)"), DISTRICTS)
    places = stored("places", ("id:integer", "district:integer", "type:string(20)", "stars:integer"), PLACES)
    visits = stored("visits", ("id:integer", "place:integer", "status:string(20)"), VISITS, geometry="None?")
    project.addMapLayers([districts, places, visits])
    related(districts, "id", places, "district")
    related(places, "id", visits, "place")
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
    view, driver = sections.view, modules._driver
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

    def tick(title, *names):
        """The list ``title``, ``names`` alone ticked; every value without a name."""
        listed = control(title)
        if hasattr(listed, "choices"):  # two or three values side by side: a click chooses one, « All » every one
            wanted = [str(index) for index, value in enumerate(listed.widget["values"]) if value in names] or ["all"]
            assert len(wanted) == 1, names
            QTest.mouseClick(listed.choices.button(wanted[0]), Qt.MouseButton.LeftButton)
            listed.flush()
            settle(900)
            return
        for index in range(listed.values.count()):
            item = listed.values.item(index)
            name = item.text().rsplit(" (", 1)[0]
            item.setCheckState(Qt.CheckState.Checked if name in names or not names else Qt.CheckState.Unchecked)
        listed.flush()
        settle(900)

    def click_bar(title, value):
        chart = control(title).chart
        index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(900)

    def shot(name):
        settle(300)
        dock.grab().save(str(SHOTS / name))

    def listed(title):
        shown = control(title)
        if hasattr(shown, "choices"):  # « done · 12 · Status »
            words = [shown.choices.button(str(index)).accessibleName() for index in range(len(shown.widget["values"]))]
            return [f"{name} ({count})" for name, count in (word.split(" · ")[:2] for word in words)]
        return [shown.values.item(index).text() for index in range(shown.values.count())]

    def bars(title):
        return {item["value"]: item["count"] for item in control(title).chart.bars}

    def figures():
        """All that the widgets say."""
        return dict(districts=listed("District"), count=control("Places").value.text(),
                    stars=control("Average stars").value.text(), types=bars("Types"), status=listed("Status"))

    def expected(chosen=None, kinds=None, status=None):
        """The same, from the rows themselves: (what the widgets say, the places kept, the visits kept)."""
        names = {row["id"]: row["name"] for row in DISTRICTS}

        def kept(place, but=""):
            return ((but == "chosen" or not chosen or names.get(place["district"]) in chosen)
                    and (but == "kinds" or not kinds or place["type"] in kinds)
                    and (but == "status" or not status or any(
                        visit["place"] == place["id"] and visit["status"] in status for visit in VISITS)))
        left = [place for place in PLACES if kept(place)]
        places_of = {place["id"] for place in left}
        shown = [visit for visit in VISITS if visit["place"] in places_of and (not status or visit["status"] in status)]
        every = {place["id"] for place in PLACES if kept(place, "status")}
        count = f"{len(left)}" if len(left) == len(PLACES) else f"{len(left)} of {len(PLACES)}"
        return dict(count=count, types={kind: sum(place["type"] == kind for place in PLACES if kept(place, "kinds"))
                                        for kind in TYPES},
                    status=[f"{name} ({sum(visit['place'] in every and visit['status'] == name for visit in VISITS)})"
                            for name in STATUS]), len(left), len(shown)

    def says(label, **choices):
        wanted, left, shown = expected(**choices)
        said = figures()
        check(f"{label}: each widget counts what the others leave", {key: said[key] for key in wanted} == wanted,
              (said, wanted))
        return left, shown

    # --- the two panels ---------------------------------------------------------------------------------------------
    below = modules.create("Types and visits", place="bottom", widget=dict(
        kind="chart", layer=places.id(), field="type", shape="bars", title="Types"))
    modules.save_widget(below, dict(kind="values", layer=visits.id(), field="status", title="Status"))
    above = modules.create("Districts", place="top", mate=below, widget=dict(
        kind="values", layer=districts.id(), field="name", title="District"))
    modules.save_widget(above, dict(kind="stat", layer=places.id(), aggregate="count", title="Places"))
    modules.save_widget(above, dict(kind="stat", layer=places.id(), aggregate="mean", field="stars",
                                    title="Average stars"))
    settle(1200)
    says("nothing chosen")
    check("the list of districts counts them", listed("District") == [f"D{key} (1)" for key in range(1, 6)],
          listed("District"))
    average = control("Average stars").value.text()
    check("an average of the whole layer stands alone", "all" not in average, average)
    shot("01_nothing.png")

    places.setSubsetString("\"stars\" >= 0")  # a filter of the user, there before the choices
    settle(900)

    # --- a district -------------------------------------------------------------------------------------------------
    tick("District", "D2")
    left, shown = says("a district", chosen=("D2",))
    check("the map selects its places and their visits", (districts.selectedFeatureCount(), places.selectedFeatureCount(),
                                                          visits.selectedFeatureCount()) == (1, left, shown),
          (districts.selectedFeatureCount(), places.selectedFeatureCount(), visits.selectedFeatureCount(), left, shown))
    said = view.band.figures.toolTip()  # every layer: the band writes the first one, the others behind a link
    check("the band names the places and the visits, each of how many",
          f"{left} of {len(PLACES)} places" in said and f"{shown} of {len(VISITS)} visits" in said
          and "chosen" in said and "district" not in said, said)
    check("the average stands beside that of every place", "all: " + average in control("Average stars").value.text(),
          control("Average stars").value.text())
    shot("02_district.png")

    # --- a type in the panel below ----------------------------------------------------------------------------------
    click_bar("Types", "cafe")
    left, shown = says("a district and a type", chosen=("D2",), kinds=("cafe",))
    check("both choices select together", places.selectedFeatureCount() == left
          and visits.selectedFeatureCount() == shown, (places.selectedFeatureCount(), visits.selectedFeatureCount()))
    shot("03_type.png")
    before = figures()
    press("filter")
    check("Filter filters the three layers", (districts.featureCount(), places.featureCount(), visits.featureCount())
          == (1, left, shown), (districts.subsetString(), places.subsetString(), visits.subsetString()))
    check("and no figure moves", figures() == before, (figures(), before))
    said = view.band.figures.toolTip()  # every layer: the band writes the first one, the others behind a link
    check("the band says what is kept", f"{left} of {len(PLACES)} places" in said
          and f"{shown} of {len(VISITS)} visits" in said and "kept" in said and view.band.filtered, said)
    shot("04_filtered.png")

    # --- another choice over the filter -----------------------------------------------------------------------------
    tick("District", "D2", "D3")
    left_now, _shown = says("a district more, over the filter", chosen=("D2", "D3"), kinds=("cafe",))
    check("the layers still show what Filter left", places.featureCount() == left, places.featureCount())
    press("filter")
    check("Filter widens them", places.featureCount() == left_now, (places.featureCount(), places.subsetString()))
    press("undo")
    check("one Undo: the filter before", places.featureCount() == left and visits.featureCount() == shown
          and districts.featureCount() == 1, (places.featureCount(), visits.featureCount(), districts.featureCount()))
    qgis.utils.iface.setActiveLayer(places)
    press("unfilter")
    check("Unfilter takes the active layer alone", places.subsetString() == "\"stars\" >= 0"
          and visits.subsetString() != "" and districts.subsetString() != "",
          (districts.subsetString(), places.subsetString(), visits.subsetString()))
    modules.act(modules.active_id(), "unfilter")
    settle(1200)
    check("Unfilter leaves the filter of the user", places.subsetString() == "\"stars\" >= 0"
          and visits.subsetString() == districts.subsetString() == "",
          (districts.subsetString(), places.subsetString(), visits.subsetString()))
    places.setSubsetString("")
    settle(900)

    # --- from the visits --------------------------------------------------------------------------------------------
    tick("District")
    if control("Types").picked is not None:
        click_bar("Types", "cafe")
    tick("Status", "todo")
    left, shown = says("a status", status=("todo",))
    check("the places that have such a visit", places.selectedFeatureCount() == left
          and visits.selectedFeatureCount() == shown, (places.selectedFeatureCount(), visits.selectedFeatureCount(),
                                                       left, shown))
    check("every district is still offered", listed("District") == [f"D{key} (1)" for key in range(1, 6)],
          listed("District"))
    shot("05_status.png")
    press("filter")
    check("Filter keeps them", (places.featureCount(), visits.featureCount(), districts.subsetString())
          == (left, shown, ""), (places.subsetString(), visits.subsetString(), districts.subsetString()))
    press("undo")
    check("and one Undo gives all back", (places.subsetString(), visits.subsetString()) == ("", ""),
          (places.subsetString(), visits.subsetString()))
    relation_checks(modules, view, store, project, (districts, places), below, shot)
    relations_checks(dock, project, (districts, places, visits), above, below)
    for module in store.read_modules(project):
        modules.delete(module["id"])
    until(lambda: idle() and not store.read_modules(project), 30)
    settle(600)
    check("no exception", not ERRORS, ERRORS[:2])


def relation_checks(modules, view, store, project, layers, below, shot):
    """The relation and the distance of the spatial filter of the duo on a line of its band, set there as in its
    editor; without one, proposed with a choice, made once checked (asked by the user on 18/12/2026: « la proposition
    de filtre intersect par défaut et buffer »)."""
    from filter_mate.core.modules import model
    from filter_mate.core.modules.ready_duos import near_metres
    from filter_mate.adapters.modules.project_profile import layer_span
    districts, places = layers
    band = view.band
    # As the ready duo « around »: twice the distance between the features of the layer above (50 m at least)
    near = float(near_metres(layer_span(districts, project), districts.featureCount()))

    def spatial_row():
        return next((row for module in store.read_modules(project) if module["id"] == below
                     for row in module["rows"] if row.get("kind") == "spatial"), None)
    check("no spatial filter in the duo, a choice: the band proposes Intersect, unchecked, at the distance between "
          "the points above", band.isVisible() and band._own.isVisible() and not band.holds_relation()
          and not band._use.isChecked() and band._predicate.currentData() == "Intersect"
          and band._distance.value() == near
          and places.name() in band._use.toolTip() and districts.name() in band._use.toolTip(),
          (band.isVisible(), band._own.isVisible(), band._use.isChecked(), band._predicate.currentData(),
           band._distance.value(), band._use.toolTip()))
    shot("06_proposed.png")
    band._distance.setValue(15.0)
    settle(900)
    check("proposed, nothing written while unchecked", spatial_row() is None, spatial_row())
    band._use.setChecked(True)
    settle(1500)
    row = spatial_row()
    check("checked, the spatial filter is made in the panel below: around what is kept above, first", row is not None
          and row["settings"]["geometric_predicates"] == ["Intersect"] and row["settings"]["buffer_value"] == 15.0
          and row["settings"].get("other_layers_combine_operator") == "AND"
          and row["layer_id"] == districts.id() and [t["layer_id"] for t in row["targets"]] == [places.id()]
          and row["mode"] == "custom_selection" and row["filter_source"] is False and row.get("on", True)
          and next(m for m in store.read_modules(project) if m["id"] == below)["rows"][0]["id"] == row["id"], row)
    check("the band holds it, checked, seen at rest too", band.holds_relation() and band._use.isChecked()
          and band._own.isVisible(), (band.holds_relation(), band._use.isChecked()))
    shot("06_relation.png")
    band._distance.setValue(40.0)
    settle(1200)  # written once the arrows are let go
    row = spatial_row()
    check("set in the band, written in the spatial filter of the panel below", row is not None
          and row["settings"]["buffer_value"] == 40.0 and row["settings"]["geometric_predicates"] == ["Intersect"],
          row and row["settings"])
    check("and the band shows what it holds", band._distance.value() == 40.0, band._distance.value())
    band._use.setChecked(False)
    settle(1200)
    row = spatial_row()
    check("unchecked, turned off, its relation and its distance kept, its line still there",
          row is not None and row.get("on") is False and row["settings"]["buffer_value"] == 40.0
          and not band._use.isChecked() and band.holds_relation() and band._own.isVisible(), row)
    modules.save(model.without_row(modules.modules(), row["id"]))
    settle(1200)
    check("the spatial filter gone, proposed again", spatial_row() is None and not band.holds_relation()
          and band._own.isVisible() and not band._use.isChecked() and band._distance.value() == near,
          (band.holds_relation(), band._distance.value()))


def relations_checks(dock, project, layers, above, below):
    """The map of the relations (the second tab of the window of panels) reads the duo, its layers and their keys."""
    from filter_mate.adapters.modules import store
    from filter_mate.core.modules import relations_map
    from filter_mate.ui.layout.relations_view import RelationsPage, read_project, told
    from filter_mate.ui.widgets.row_controls import number_text
    districts, places, visits = (layer.id() for layer in layers)
    rows = {row["title"]: (module["id"], row["id"]) for module in store.read_modules(project) for row in module["rows"]}
    drawn, names, figures = read_project(dock)
    check("the map draws the duo as one band, its upper panel first",
          [(top and top.panel, low and low.panel) for top, low in drawn.duos] == [(above, below)], drawn.duos)
    check("the three layers from the top, with the keys of the project",
          [card.layer for card in drawn.cards] == [districts, places, visits] and [tuple(link) for link in drawn.links]
          == [(districts, "id", places, "district"), (places, "id", visits, "place")], (drawn.cards, drawn.links))
    check("each layer with the fields its widgets and its links read",
          [[(field.name, field.key) for field in card.fields] for card in drawn.cards] == [
              [("id", True), ("name", False)], [("district", True), ("id", True), ("type", False), ("stars", False)],
              [("place", True), ("status", False)]], [card.fields for card in drawn.cards])
    check("the duo is about the places", dict(drawn.subjects) == {above: places, below: places}, drawn.subjects)
    check("each layer says its features", figures == {layer.id(): number_text(layer.featureCount())
                                                      for layer in layers}, figures)
    node = drawn.node(*rows["District"])
    check("a district chosen leads to the places and to their visits",
          relations_map.touched(drawn, node) == [districts, places, visits]
          and told(drawn, node, names) == ("District chooses in districts", "Follow: places, visits."),
          told(drawn, node, names))
    node = drawn.node(*rows["Status"])
    check("a status chosen leads up to the places, and no higher",
          relations_map.touched(drawn, node) == [visits, places]
          and told(drawn, node, names) == ("Status chooses in visits", "Follow: places."), told(drawn, node, names))
    node = drawn.node(*rows["Average stars"])
    check("an average only shows", told(drawn, node, names) == (
        "Average stars shows", "It reads places and changes nothing."), told(drawn, node, names))
    page = RelationsPage()
    page.source = lambda: read_project(dock)
    page.resize(1200, 760)
    page.show()
    settle(600)
    shown = page.map
    check("drawn: the layers in a column between the two panels, a key on each link",
          list(shown.cards) == [districts, places, visits] and [pill.text() for pill in shown.pills]
          == ["key district", "key place"] and len(shown.plan.wires) == 5
          and shown.band_labels[above].x() < shown.cards[places].x() < shown.band_labels[below].x()
          and shown.cards[districts].y() < shown.cards[places].y() < shown.cards[visits].y(),
          ([pill.text() for pill in shown.pills], len(shown.plan.wires)))
    QTest.mouseClick(shown.node_buttons[rows["District"]], Qt.MouseButton.LeftButton)
    settle(300)
    check("a widget clicked: its layers stay, its links are those its choice goes down",
          page.title.text() == "District chooses in districts" and all(shown.follows(bond.link)
                                                                       for bond in shown.plan.bonds)
          and all(card.graphicsEffect() is None for card in shown.cards.values())
          and shown.node_buttons[rows["Status"]].graphicsEffect() is not None, page.title.text())
    page.grab().save(str(SHOTS / "relations.png"))
    page.hide()
    page.deleteLater()
    settle(300)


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
