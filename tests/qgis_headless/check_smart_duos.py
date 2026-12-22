"""The duos of « + » for an extract of OpenStreetMap, run by QGIS with --code (asked on 18/12/2026).

Same harness as check_ready_duos.py (a disposable --profiles-path, FM_LAYOUT_GUI_WORK, FM_LAYOUT_GUI_SOURCE). Layers as
GDAL writes them from OpenStreetMap, without any link: amenities and places of tourism in EPSG:4326, buildings and roads
in Lambert 93, one parking of one point. Each has ``fid`` and ``osm_id`` (unique), ``osm_type`` (node, way, relation),
``other_tags`` (keys and values), most an address on Google Maps; a photo for 2 % of the places, the others "" or NULL.

What it holds:

- no field worth nothing in a widget: neither the identifiers, nor ``osm_type``, nor the photo almost empty, nor the
  tags; the address of Google Maps only in the card, as a short link with the address under the mouse;
- no duo for the parking of one point;
- the amenities, the active layer, offered alone: the layers they count are no source of another offer (the review of
  18/12/2026); above the bars of their type, their names and the card of the one chosen, no « All (272) »; below the
  three richest other layers within 150 m (twice the distance between the amenities, rounded), and their counts;
- a bar clicked then Filter: the amenities of that type, and in the other layers exactly the features within 150 m of
  them (counted here from the shapes, in metres), the roads within the filter another panel set (AND); another bar,
  Filter again: around the new ones; Unfilter of the duo gives the roads their filter back;
- the same from the buildings, a layer in metres, around its churches;
- the extent of a layer in Web Mercator or in kilometres is measured in true metres;
- the agent is refused a chart of osm_type, makes the one of the photo it asks for and is told it is empty, makes the
  card of a filtered layer, and reads the marks of describe_layer.
"""
import faulthandler
import json
import math
import os
from pathlib import Path
import random
import sys
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY,
    QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer,
)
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
    report = {"qgis": Qgis.QGIS_VERSION, "scope": "the duos « + » offers for an extract of OpenStreetMap",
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


def tr(context, text):
    return QCoreApplication.translate(context, text)


# --- the data, in Lambert 93 ----------------------------------------------------------------------------------------

X0, Y0, WIDTH, HEIGHT = 942000.0, 6225000.0, 1150.0, 1060.0
METRES = 150  # the distance the duos filter at: twice the distance between the features of each source, rounded up
BAND = (140.0, 160.0)  # no target this far from a source chosen: a buffer drawn with segments is not quite a circle
AMENITIES = (("bar", 45), ("fast_food", 40), ("place_of_worship", 35), ("restaurant", 30), ("toilets", 30),
             ("cafe", 25), ("ice_cream", 25), ("pub", 17), ("bank", 15), ("pharmacy", 10))  # 272
TOURISM = ("attraction", "artwork", "viewpoint", "museum", "hotel", "information")
BUILDINGS = ("house", "apartments", "retail", "industrial", "school")
HIGHWAYS = ("residential", "service", "footway", "tertiary", "secondary", "path")
STREETS = ("du Port", "des Écoles", "de la Gare", "Jean Jaurès", "des Lilas", "du Marché", "Victor Hugo", "des Pins")
dice = random.Random(18)


def spot(margin=0.0):
    return X0 + margin + dice.uniform(0, WIDTH - 2 * margin), Y0 + margin + dice.uniform(0, HEIGHT - 2 * margin)


def square(x, y, side):
    return QgsGeometry.fromRect(QgsRectangle(x, y, x + side, y + side))


def nearest(geometry, sources):
    return min(geometry.distance(source) for source in sources) if sources else math.inf


def clear_of(geometry, *groups):
    """Whether ``geometry`` is not about the distance of the duos from any feature of ``groups``."""
    return not any(BAND[0] <= nearest(geometry, group) <= BAND[1] for group in groups)


def made(count, draw, *groups, tries=200):
    found = []
    while len(found) < count:
        for _attempt in range(tries):
            geometry, row = draw(len(found))
            if clear_of(geometry, *groups):
                found.append(dict(row, geometry=geometry))
                break
        else:
            raise RuntimeError(f"no room for a feature clear of the distance: {len(found)} of {count}")
    return found


def maps(geometry):
    point = TO_DEGREES.transform(geometry.centroid().asPoint())
    return f"https://www.google.com/maps/search/?api=1&query={point.y():.6f},{point.x():.6f}"


def tags(kind):
    return f'"opening_hours"=>"Mo-Su 09:00-{dice.randint(18, 23)}:00","{kind}:note"=>"{dice.randint(1, 99)}"'


def photo(rank, filled):
    if rank < filled:
        return f"https://upload.example.org/photos/{rank}.jpg"
    return "" if rank % 2 else None


LAMBERT, DEGREES = QgsCoordinateReferenceSystem("EPSG:2154"), QgsCoordinateReferenceSystem("EPSG:4326")
TO_DEGREES = QgsCoordinateTransform(LAMBERT, DEGREES, QgsProject.instance())


def the_data():
    # The churches first: the buildings are filtered around them, the amenities and the rest are kept clear of them.
    churches = [dict(building="church", geometry=square(*spot(30), 18)) for _ in range(6)]
    church_shapes = [item["geometry"] for item in churches]
    kinds = [kind for kind, count in AMENITIES for _ in range(count)]
    dice.shuffle(kinds)

    def amenity(rank):
        x, y = spot()
        kind = kinds[rank]
        return QgsGeometry.fromPointXY(QgsPointXY(x, y)), dict(
            osm_id=f"n{100000 + rank}", osm_type=dice.choices(("node", "way", "relation"), (80, 18, 2))[0],
            name=None if rank % 20 == 7 else f"{kind.replace('_', ' ').title()} {rank}", amenity=kind,
            photo=photo(rank, 5), other_tags=None if rank % 10 == 3 else tags(kind))
    amenities = made(len(kinds), amenity, church_shapes)
    restaurants = [item["geometry"] for item in amenities if item["amenity"] == "restaurant"]
    cafes = [item["geometry"] for item in amenities if item["amenity"] == "cafe"]

    def place(rank):
        x, y = spot()
        kind = TOURISM[rank % len(TOURISM)]
        return QgsGeometry.fromPointXY(QgsPointXY(x, y)), dict(
            osm_id=f"n{200000 + rank}", osm_type=dice.choice(("node", "way")), name=f"{kind.title()} {rank}",
            tourism=kind, photo=photo(rank, 7), other_tags=tags(kind))
    tourism = made(236, place, restaurants, cafes, church_shapes)

    def building(rank):
        return square(*spot(), dice.uniform(8, 20)), dict(building=BUILDINGS[rank % len(BUILDINGS)])
    buildings = churches + made(294, building, restaurants, cafes)
    for rank, item in enumerate(buildings):
        item.update(osm_id=f"w{300000 + rank}", osm_type="relation" if rank % 25 == 0 else "way",
                    other_tags=tags(item["building"]))

    def road(rank):
        x, y = spot(150)
        points = [QgsPointXY(x, y)]
        for _ in range(dice.randint(1, 3)):
            angle = dice.uniform(0, 2 * math.pi)
            x, y = x + 60 * math.cos(angle), y + 60 * math.sin(angle)
            points.append(QgsPointXY(x, y))
        return QgsGeometry.fromPolylineXY(points), dict(
            osm_id=f"w{400000 + rank}", osm_type="way" if rank % 30 else "relation",
            name=f"Rue {dice.choice(STREETS)}", highway=HIGHWAYS[rank % len(HIGHWAYS)], other_tags=tags("highway"))
    roads = made(120, road, restaurants, cafes, church_shapes)

    def parking(_rank):
        x, y = spot(200)
        return QgsGeometry.fromPointXY(QgsPointXY(x, y)), dict(osm_id="n500000", osm_type="node",
                                                               name="Parking du Port", parking="surface")
    parkings = made(1, parking, restaurants, cafes, church_shapes)
    for group in (amenities, tourism, buildings, roads, parkings):
        for item in group:
            item["google_search"] = maps(item["geometry"])
    return dict(amenities=amenities, tourism=tourism, buildings=buildings, roads=roads, parkings=parkings,
                restaurants=restaurants, cafes=cafes, churches=church_shapes)


DATA = the_data()


def stored(name, fields, rows, geometry, degrees):
    """A GeoPackage of ``rows``, their shapes in Lambert 93 written in EPSG:4326 when ``degrees``."""
    crs = "EPSG:4326" if degrees else "EPSG:2154"
    memory = QgsVectorLayer(f"{geometry}?crs={crs}&" + "&".join(f"field={field}" for field in fields), name, "memory")
    features = []
    for row in rows:
        item = QgsFeature(memory.fields())
        item.setAttributes([row.get(field.split(":")[0]) for field in fields])
        shape = QgsGeometry(row["geometry"])
        if degrees:
            shape.transform(TO_DEGREES)
        item.setGeometry(shape)
        features.append(item)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "GPKG", "UTF-8"
    path = str(WORK / f"{name.split(' ')[0]}.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    layer = QgsVectorLayer(path, name, "ogr")
    assert layer.isValid(), layer.error().message()
    return layer


OSM = ("osm_id:string(20)", "osm_type:string(10)")
TAIL = ("other_tags:string(254)", "google_search:string(254)")
FLAWED = {"fid", "osm_id", "osm_type", "other_tags", "photo", "google_search"}


def within(rows, sources):
    """The features of ``rows`` within METRES of one of ``sources``, measured here from their shapes."""
    return sum(nearest(row["geometry"], sources) <= METRES for row in rows)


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
    amenities = stored("Aménités", (*OSM, "name:string(60)", "amenity:string(30)", "photo:string(100)", *TAIL),
                       DATA["amenities"], "Point", True)
    tourism = stored("Tourisme et monuments", (*OSM, "name:string(60)", "tourism:string(30)", "photo:string(100)",
                                               *TAIL), DATA["tourism"], "Point", True)
    buildings = stored("Bâtiments", (*OSM, "building:string(30)", *TAIL), DATA["buildings"], "Polygon", False)
    roads = stored("Routes", (*OSM, "name:string(60)", "highway:string(30)", *TAIL), DATA["roads"], "LineString",
                   False)
    parkings = stored("Parkings (points)", (*OSM, "name:string(60)", "parking:string(30)", *TAIL), DATA["parkings"],
                      "Point", True)
    for layer, names in ((amenities, dict(amenity="Type", google_search="Lien Google Maps", photo="Photo")),
                         (tourism, dict(tourism="Type touristique", photo="Photo de couverture",
                                        google_search="Lien Google Maps"))):
        for name, alias in names.items():
            layer.setFieldAlias(layer.fields().lookupField(name), alias)
    everything = (amenities, tourism, buildings, roads, parkings)
    project.addMapLayers(list(everything))
    qgis.utils.updateAvailablePlugins()
    require("complete plugin loads", qgis.utils.loadPlugin("filter_mate") and qgis.utils.startPlugin("filter_mate"))
    plugin = qgis.utils.plugins["filter_mate"]
    plugin.run()
    require("complete dock initializes", until(lambda: plugin.app is not None and plugin.app.dockwidget is not None
                                                 and plugin.app.dockwidget.widgets_initialized and idle()))
    dock = plugin.app.dockwidget
    QTest.qWait(2500)
    modules, sections = dock._fm_modules, dock._fm_sections
    from filter_mate.adapters.modules import project_profile, rows as row_maker, store
    from filter_mate.adapters.modules import ready_duos as adapter
    from filter_mate.adapters.public_api import introspection
    from filter_mate.core.modules import model
    from filter_mate.core.modules.errors import WidgetError
    view, iface = sections.view, qgis.utils.iface
    iface.mainWindow().resize(1580, 960)
    iface.mainWindow().resizeDocks([dock], [380], Qt.Orientation.Horizontal)
    iface.setActiveLayer(amenities)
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
        QTest.mouseClick(getattr(dock, f"pushButton_action_{name}"), Qt.MouseButton.LeftButton)
        settle(200)
        until(lambda: idle() and not modules._duos.running, 60)
        settle(900)

    def left():
        return {layer.name(): layer.featureCount() for layer in everything}

    def rows_of(module_id):
        return next(module for module in store.read_modules(project) if module["id"] == module_id)["rows"]

    def control(module_id, kind):
        row = next(row for row in rows_of(module_id) if row["kind"] == kind)
        return modules.tab(module_id).control(row["id"])

    def click_bar(module_id, value):
        chart = control(module_id, "chart").chart
        index = next(index for index, item in enumerate(chart.bars) if item["value"] == value)
        QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[index].center().toPoint())
        settle(900)

    # --- the extent in true metres, whatever the units of the CRS
    def tick(module_id, row_id, layers):
        """What the user does in the row of the spatial filter: opens its list « Layers to filter », ticks these
        layers one after the other, closes it."""
        listing = modules.tab(module_id).control(row_id).targets
        listed = listing.model()
        shown = [listed.item(n).text() for n in range(listed.rowCount())]
        listing.showPopup()
        settle(500)
        for each in layers:
            box = listing.view().visualRect(listed.index(shown.index(each.name()), 0))
            QTest.mouseClick(listing.view().viewport(), Qt.MouseButton.LeftButton,
                             pos=QPoint(box.left() + 8, box.center().y()))
            settle(200)
        listing.hidePopup()
        settle(900)

    def copied(name, crs):
        layer = QgsVectorLayer("Point", name, "memory")
        layer.setCrs(crs)
        to = QgsCoordinateTransform(LAMBERT, crs, project)
        features = []
        for row in DATA["amenities"]:
            item, shape = QgsFeature(layer.fields()), QgsGeometry(row["geometry"])
            shape.transform(to)
            item.setGeometry(shape)
            features.append(item)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        return layer
    # Measured as the same features in degrees (the amenities), in the UTM zone of their place. They lie on 6° E, where
    # two zones meet: the grids of 31 and 32 turn 4° apart there, and so does the box of the extent (3 %). Web
    # Mercator as it is says 37 % more at 43° N, and kilometres a thousandth
    mercator = copied("Mercator", QgsCoordinateReferenceSystem("EPSG:3857"))
    spans = {name: project_profile.layer_span(layer, project) for name, layer in (
        ("degrees", amenities), ("mercator", mercator), ("lambert", copied("Lambert", LAMBERT)),
        ("km", copied("Kilometres", QgsCoordinateReferenceSystem.fromProj(
            "+proj=utm +zone=31 +datum=WGS84 +units=km +no_defs"))))}
    note(f"spans: {spans}, Web Mercator as it is: {mercator.extent().width():.0f} x {mercator.extent().height():.0f}")
    check("the extent in Web Mercator or in kilometres is told in true metres, as in degrees", all(
        spans[name] and abs(spans[name][0] / spans["degrees"][0] - 1) < 0.05
        and abs(spans[name][1] / spans["degrees"][1] - 1) < 0.05 for name in ("mercator", "km")), spans)

    # --- what a field is worth, read in QGIS
    flaws = project_profile.layer_flaws(amenities)
    check("the fields of the amenities worth nothing are told, as GDAL wrote them", flaws == {
        "fid": "technical", "osm_id": "technical", "osm_type": "technical", "other_tags": "technical",
        "photo": "empty", "google_search": "url"}, flaws)
    described = {row["name"]: row.get("avoid", "") for row in introspection.describe_layer(tourism.id())["fields"]}
    check("describe_layer marks them for the agent", described == {
        "fid": "technical", "osm_id": "technical", "osm_type": "technical", "name": "", "tourism": "",
        "photo": "empty", "other_tags": "technical", "google_search": "url"}, described)
    panel = [model.make_module([], "Agent")]
    try:
        row_maker.create_row(panel, panel[0]["id"], "chart", layer=tourism.id(), field="osm_type", worth=True)
        refused = ""
    except WidgetError as exc:
        refused = str(exc)
    check("the agent is refused a chart of osm_type, and told the fields worth one",
          "technical" in refused and "name, tourism" in refused, refused)
    asked = row_maker.create_row(panel, panel[0]["id"], "chart", layer=tourism.id(), field="photo", worth=True)
    told = project_profile.field_note(tourism, "chart", "photo")
    check("the chart of the photo the agent asks for is made, and it is told the photo is empty",
          asked["field"] == "photo" and "empty" in told, told)
    tourism.setSubsetString("\"tourism\" = 'museum'")
    try:
        card = row_maker.create_row(panel, panel[0]["id"], "record", layer=tourism.id(), field="name",
                                    key="fid", fields=["tourism"], worth=True)
        refused = ""
    except WidgetError as exc:
        card, refused = None, str(exc)
    filtered = project_profile.layer_flaws(tourism)
    check("on a filtered layer, a field of one value is no flaw: the card of the museums is made",
          card is not None and "tourism" not in filtered and "name" not in filtered, (refused, filtered))
    tourism.setSubsetString("")
    made_by_hand = row_maker.create_row(panel, panel[0]["id"], "chart", layer=tourism.id(), field="osm_type")
    check("the user still charts the field they choose", made_by_hand["field"] == "osm_type", made_by_hand)

    # --- the offers
    every = left()
    expected = METRES == next(step for step in (50, 100, 150, 200, 300) if step >= 2 * math.sqrt(
        WIDTH * HEIGHT / len(DATA["amenities"])))
    require("the data are those of 150 m", expected and every["Aménités"] == 272, every)
    engine = adapter.offers(current=amenities.id(), limit=8, modules=[])
    note(f"offers of the engine: {[(offer.kind, offer.named()) for offer in engine]}")
    check("no duo for the parking of one point", engine and not any(
        parkings.id() in {widget["layer"] for duo in offer.duos for widget in duo.above}
        or offer.named().startswith("Parkings") for offer in engine), [offer.named() for offer in engine])
    spoiled = [(offer.named(), widget["kind"], widget.get("field"), widget.get("fields"))
               for offer in engine for duo in offer.duos for widget in duo.above + duo.below
               if widget.get("field") in FLAWED or set(widget.get("fields") or ()) & (FLAWED - {"google_search"})]
    check("no identifier, empty field, osm_type, tags nor address in a widget", not spoiled, spoiled)
    links = [(widget["kind"], widget.get("fields")) for offer in engine for duo in offer.duos
             for widget in duo.above if "google_search" in (widget.get("fields") or ())]
    check("the address of Google Maps is only a field of a card", links and all(kind == "record" for kind, _ in links),
          links)
    page = plus()
    for card in page.cards:
        note(f"offer: {said(card)}")
    shot("01_plus.png")
    names = [said(card)[:2] for card in page.cards]
    require("one offer: the layers the amenities count are no source of another one", len(page.cards) == 1, names)
    check("the amenities and the layers around them, the layers left to tick", names[0][0] == tr(
        "ReadyDuos", "{} and the layers around").format("Aménités") and names[0][1] == tr(
        "ReadyDuos", "Tick the layers to filter"), names[0])
    check("no offer for the parking", not any(name[0].startswith("Parkings") for name in names), names)

    # --- the duo of the amenities
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    # Since 20/12/2026 an offer around a layer comes as one panel above FILTERING: the duo of two panels, which this
    # recipe reads, is the form asked for here, and it stays the one chosen for the offers that follow
    forms = {str(radio.property("fm_form")): radio for radio in page.forms}
    check("an offer around a layer comes above FILTERING", page.form() == "above", page.form())
    # « Panel added · Undo » (C5 of the audit of 21/12/2026): above FILTERING, Add sets FILTERING for the amenities;
    # Undo takes the panel back and puts FILTERING as it was
    kept_keys = ("layers_to_filter", "has_layers_to_filter", "geometric_predicates", "has_geometric_predicates",
                 "buffer_value", "has_buffer_value")

    def filtering_now():
        found = ((dock.PROJECT_LAYERS or {}).get(amenities.id()) or {}).get("filtering") or {}
        return {key: found.get(key) for key in kept_keys}
    before = filtering_now()
    note(f"FILTERING of the amenities before Add: {before}")
    check("Add says it makes one panel above FILTERING", page.add.text() == tr("ReadyDuos", "Add the panel"),
          page.add.text())
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    made = store.read_modules(project)
    check("one panel, above FILTERING", len(made) == 1 and made[0].get("duo") == "filtering",
          [(m["title"], m["place"], m.get("duo")) for m in made])
    check("FILTERING is set for the amenities: 150 m", filtering_now()["buffer_value"] == METRES
          and filtering_now()["has_buffer_value"], filtering_now())
    from filter_mate.ui.widgets.undo_line import shown_line
    line = shown_line(modules.tab(made[0]["id"])) if made and modules.tab(made[0]["id"]) is not None else None
    check("« Panel added · Undo » over it", line is not None and line.isVisible()
          and line.text() == tr("ReadyDuos", "Panel added"), line.text() if line is not None else None)
    shot("01b_above_added.png")
    if line is not None:
        QTest.mouseClick(line.button, Qt.MouseButton.LeftButton)
        settle(1200)
    check("Undo takes the panel back", not store.read_modules(project),
          [m["title"] for m in store.read_modules(project)])
    check("and FILTERING as it was for the amenities", filtering_now() == before,
          dict(before=before, now=filtering_now()))
    shot("01c_undone.png")
    page = plus()
    require("the offer is back once the panel is undone", len(page.cards) == 1, [said(card)[0] for card in page.cards])
    QTest.mouseClick(page.cards[0], Qt.MouseButton.LeftButton)
    QTest.mouseClick(forms["duo"], Qt.MouseButton.LeftButton, pos=QPoint(8, forms["duo"].height() // 2))
    require("the duo of two panels is asked for", page.form() == "duo", page.form())
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    made = store.read_modules(project)
    duos = model.duos(made)
    require("one duo made", len(made) == 2 and len(duos) == 1, [(m["title"], m["place"]) for m in made])
    upper, lower = next(iter(duos.items()))
    above, below = rows_of(upper), rows_of(lower)
    note(f"above: {[(row['kind'], row['title'], row.get('field')) for row in above]}")
    note(f"below: {[(row['kind'], row['title'], row.get('layer_name')) for row in below]}")
    check("above, the bars of the type, the names, the card; no list « All (272) »",
          [row["kind"] for row in above] == ["chart", "results", "record"] and above[0]["field"] == "amenity"
          and above[0].get("shape", "bars") in ("", "bars") and above[1]["field"] == "name",
          [(row["kind"], row.get("field")) for row in above])
    check("the card tells the type and the address, nothing worth nothing", above[2]["fields"] == [
        "amenity", "google_search"], above[2]["fields"])
    spatial = below[0]
    check("below, the layers ticked within 150 m of the amenities kept: none ticked for the user",
          spatial["kind"] == "spatial"
          and spatial["layer_id"] == amenities.id() and spatial["settings"]["buffer_value"] == METRES
          and spatial["settings"]["geometric_predicates"] == ["Intersect"] and not spatial["filter_source"]
          and spatial["targets"] == []
          and spatial["settings"]["other_layers_combine_operator"] == "AND"
          and spatial["title"] == tr("ReadyDuos", "Within {} m").format(METRES), spatial)
    check("and nothing counted of layers it does not filter", below[1:] == [], below[1:])
    check("the duo is open", view.row._current == "module_" + upper, view.row._current)
    waiting = modules.tab(lower).control(spatial["id"])
    check("its row lists the layers to filter and says to tick them", waiting.error.isVisible() and bool(
        waiting.error.text()) and not waiting.targets.checkedItems(), waiting.error.text())
    shot("02_duo.png")
    # Decided on 20/12/2026 (« Celles que je coche »): the user ticks the layers around
    tick(lower, spatial["id"], [tourism, buildings, roads])
    spatial = rows_of(lower)[0]
    check("the layers ticked in the row are those it filters", {target["layer_id"] for target in spatial["targets"]} == {
        tourism.id(), buildings.id(), roads.id()} and not modules.tab(lower).control(spatial["id"]).error.isVisible(),
        spatial["targets"])
    shot("02b_ticked.png")

    # The roads have a filter another panel set: the duo filters within it (AND), and gives it back
    REST = "\"highway\" <> 'path'"
    roads.setSubsetString(REST)
    settle(300)
    every = left()
    targets = dict(tourism=tourism, buildings=buildings, roads=roads)
    rest = dict(DATA, roads=[row for row in DATA["roads"] if row["highway"] != "path"])

    def around(sources):
        return {targets[name].name(): within(rest[name], sources) for name in targets}

    for kind, sources, shots in (("restaurant", DATA["restaurants"], "03"), ("cafe", DATA["cafes"], "04")):
        click_bar(upper, kind)
        press("filter")
        wanted = around(sources)
        kept = {name: count for name, count in left().items() if name in wanted}
        check(f"{kind}: the amenities of that type only", amenities.featureCount() == len(sources), left())
        check(f"{kind}: exactly the features of the other layers within 150 m of them, the roads within their "
              "filter", kept == wanted and roads.subsetString().count(REST) == 1,
              dict(kept=kept, wanted=wanted, roads=roads.subsetString()))
        shot(f"{shots}_filtered_{kind}.png")
    # A line of the results clicked: the card of that café (a choice of the panel above too, taken back after)
    results = control(upper, "results")
    results.table.line_clicked.emit(0)
    settle(1200)
    card = control(upper, "record")
    from qgis.PyQt.QtWidgets import QLabel
    values = [label for label in card.findChildren(QLabel, "label_record_value") if not label.isHidden()]
    fields = [label.text() for label in card.findChildren(QLabel, "label_record_field") if not label.isHidden()]
    link = next((label for label in values if label.textFormat() == Qt.TextFormat.RichText), None)
    check("the card shows the address as a short link, the address under the mouse", link is not None
          and tr("AgentWidgets", "Open the link") in link.text() and "google.com" not in link.text().split(
              ">", 1)[-1] and link.toolTip().startswith("https://www.google.com/maps/search/")
          and link.openExternalLinks(), [(label.text(), label.toolTip()) for label in values])
    check("and no line of identifiers, tags or photo", not {"osm_type", "osm_id", "other_tags", "photo",
                                                             "Photo"} & set(fields), fields)
    shot("05_card.png")
    card.grab().save(str(SHOTS / "05b_card_alone.png"))  # below the fold of the dock
    results.table.line_clicked.emit(0)  # clicked again: no feature chosen
    settle(900)
    kept = left()
    press("unfilter")
    check("Unfilter of the bar takes the active layer alone", left() == dict(kept, **{amenities.name(): 272}),
          dict(before=kept, after=left()))
    modules.act(modules.active_id(), "unfilter")
    settle(200)
    until(lambda: idle() and not modules._duos.running, 60)
    settle(900)
    check("Unfilter of the duo gives every layer back, the roads with the filter they had", left() == every
          and roads.subsetString() == REST, dict(left=left(), every=every, roads=roads.subsetString()))

    # --- around the churches, from a layer in metres: the layer the user works on is offered first
    iface.setActiveLayer(buildings)
    settle(600)
    page = plus()
    names = [said(card)[0] for card in page.cards]
    rank = next((index for index, name in enumerate(names) if name.startswith("Bâtiments")), -1)
    require("the buildings are offered", rank >= 0, names)
    QTest.mouseClick(page.cards[rank], Qt.MouseButton.LeftButton)
    require("the form asked for is kept", page.form() == "duo", page.form())
    QTest.mouseClick(page.add, Qt.MouseButton.LeftButton)
    until(lambda: not page.isVisible(), 10)
    settle(1500)
    upper = next(name for name in model.duos(store.read_modules(project)) if name not in duos)
    below = rows_of(model.duos(store.read_modules(project))[upper])
    check("the buildings filter the others within 150 m too", below[0]["kind"] == "spatial"
          and below[0]["settings"]["buffer_value"] == METRES, below[0])
    shot("07_buildings.png")
    targets = dict(amenities=amenities, tourism=tourism, roads=roads)
    lower = model.duos(store.read_modules(project))[upper]
    tick(lower, below[0]["id"], list(targets.values()))
    ticked = {target["layer_id"] for target in rows_of(lower)[0]["targets"]}
    check("no layer ticked for the user there either; those ticked are filtered", below[0]["targets"] == []
          and ticked == {amenities.id(), tourism.id(), roads.id()}, (below[0]["targets"], ticked))
    click_bar(upper, "church")
    press("filter")
    wanted = around(DATA["churches"])
    kept = {name: count for name, count in left().items() if name in wanted}
    check("church: the churches only", buildings.featureCount() == len(DATA["churches"]), left())
    check("church: exactly the features of the other layers within 150 m of them, in degrees too", kept == wanted,
          dict(kept=kept, wanted=wanted))
    shot("08_filtered_church.png")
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
