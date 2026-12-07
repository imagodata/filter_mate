# -*- coding: utf-8 -*-
"""The work area of the agent, the copy or the stream by size, and the tools on a layer left on its service, in a real
(headless) QGIS, with no network.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_stream_zone.py

2026-11-29. The servers are those of check_stream_extent_clip.py (a WFS 2.0 of 5000 points, a row of 100 by 50, 10 m apart,
that counts what it is asked); every count of a check is compared to a truth computed from the position of the points,
apart from QGIS.

* the cascade of the work area: a layer named, then the data of the project, then the map (said, never guessed);
* add_service_layer over an area: the server is asked how many features it holds there (resultType=hits): few -> a copy in
  the temporary files, many -> the layer on its service cut to the area, never read whole;
* field_values, preview_filter, layer_statistics, sample_features on a layer left on its service: they answer in the area,
  bounded, or refuse with what to do;
* a filter at the add of a WFS layer: asked of the server, counted and copied under it, refused when it is not plain;
* a filter at the add of a WFS layer is validated over the area, and asked a second time when the delay was spent;
* the tools that bring data in (elevation, population, OpenStreetMap, imagery) take ``area`` like the others: a WKT in
  degrees with no CRS on a projected map is that extent read in EPSG:4326, not the data of the project (2026-11-30);
* the answers of the tools on a layer left on its service fit the types the accessor builds (``LayerStatistics`` had no
  ``area``: "Unexpected error in QGIS", 2026-11-30);
* a table with no primary key, added with paging, still draws;
* a text file compressed whole (``.json.gz``) is read through /vsigzip/, and a bomb is refused.

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import gzip
import json
import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import check_stream_extent_clip as fixture  # noqa: E402  (the servers and the plugin link)
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer,
)

RESULTS = fixture.RESULTS
check = fixture.check


def wait_for(condition, seconds=60.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QgsApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def box(x1, y1, x2, y2):
    return f"POLYGON(({x1} {y1}, {x2} {y1}, {x2} {y2}, {x1} {y2}, {x1} {y1}))"


def local_points(project, name="Données locales", points=((0.0, 0.0), (400.0, 200.0))):
    """A layer of points here, in the CRS of the service (EPSG:3857): the data of the project."""
    layer = QgsVectorLayer("Point?crs=EPSG:3857&field=id:integer", name, "memory")
    layer.startEditing()
    for index, (x, y) in enumerate(points):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([index])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        layer.addFeature(feature)
    layer.commitChanges()
    project.addMapLayer(layer)  # no updateExtents(): the layer is read as a layer made a moment ago is
    return layer


def setup_catalog(port):
    """add_service_layer on the local server: its platform, and the catalog it would read from the capabilities."""
    from filter_mate.adapters.public_api import project_control, wfs_catalog
    from filter_mate.core.agent.open_data import KIND_WFS
    base = f"http://127.0.0.1:{port}/wfs"
    project_control.resolve_platform = lambda platform, extra='': (KIND_WFS, base)
    wfs_catalog.catalog = lambda url: [
        {"name": f"fm:{name}", "title": name, "abstract": "", "crs": "EPSG:3857"} for name in ("keyed", "keyless")]
    wfs_catalog.drawn_from = lambda url, typename: None
    return project_control


def clean(project, *keep):
    for layer_id in list(project.mapLayers()):
        if layer_id not in keep:
            project.removeMapLayer(layer_id)
    fixture.REMOVED.clear()


def check_no_primary_key_added(control, port):
    """add_service_layer of a table whose server refuses any paged request: the layer still draws (paging off)."""
    project = QgsProject.instance()
    if Qgis.QGIS_VERSION_INT < 32600:
        return  # QGIS 3.22 tells nothing of what the server refused: the layer is opened as it always was
    from filter_mate.adapters.public_api import wfs_catalog
    wfs_catalog.catalog = lambda url: [
        {"name": f"fm:{name}", "title": name, "abstract": "", "crs": "EPSG:3857"} for name in ("keyed", "keyless", "nopk")]
    answer = control.add_service_layer("ign_wfs", "fm:nopk", name="Sans clé")
    layer = project.mapLayer(answer["layer_id"])
    shown = len(fixture.shown(layer)) if layer is not None else -1
    check("a table with no primary key: added with paging off, it draws its features (the server cuts a request at 1000)",
          shown > 0 and "pagingEnabled='disabled'" in layer.source() and "pagingEnabled='true'" not in layer.source(), (shown, len(fixture.NOPK), layer.source()[:200] if layer else answer))
    clean(project)


# --- add_service_layer over an area ------------------------------------------------------------------------------------

def check_add_service(control, port):
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.config.config import ENV_VARS
    project = QgsProject.instance()
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]
    options["STREAM_COPY"]["auto_features"] = {"value": 1000}
    small = box(-5, -5, 405, 205)  # 41 x 21 = 861 points
    large = box(-5, -5, 1000, 500)  # 5000 points
    few, many = fixture.inside(-5, -5, 405, 205), fixture.inside(-5, -5, 1000, 500)
    if not supports_reply_validation():
        answer = control.add_service_layer("ign_wfs", "fm:keyed", area=f"SRID=3857;{small}")
        layer = project.mapLayer(answer["layer_id"])
        check("a QGIS that cannot count a service: the layer is added, on its service, and says it was not counted",
              answer.get("mode") == "unknown" and layer.providerType() == "WFS" and "not counted" in answer.get("note", ""),
              answer)
        clean(project)
        return
    del fixture.ASKED[:]
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Parcelles", area=f"SRID=3857;{small}")
    layer = project.mapLayer(answer["layer_id"])
    counted = [entry for entry in fixture.ASKED if entry["hits"]]
    check("a commune: the server counts the features of the area (resultType=hits, in a BBOX filter)",
          counted and all("<fes:BBOX>" in entry["filter"] for entry in counted)
          and counted[0]["matched"] == len(few) == 861, (counted[:2], len(few)))
    check("a commune: under the threshold the layer is a copy, every feature of the area, said so",
          answer["mode"] == "copy" and answer["feature_count"] == len(few) and layer.providerType() == "ogr"
          and sorted(f["num"] for f in layer.getFeatures()) == few and "temporary files" in answer["note"]
          and "area" in answer and "area given" in answer["area"], answer)
    check("a commune: no filter of the server is left on the copy", layer.subsetString() == "", layer.subsetString())
    from filter_mate.adapters.public_api import stream_copy as copy_tool
    back = copy_tool.local_copy(layer.id(), action="back")
    check("a commune: back to the service, the layer is cut to its area again (never the whole service)",
          back["reads"] == "service" and layer.providerType() == "WFS" and layer.subsetString().startswith("intersects_bbox(")
          and fixture.shown(layer) == few, (back, layer.subsetString()[:60]))
    clean(project)
    del fixture.ASKED[:]
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Régions", area=f"SRID=3857;{large}")
    layer = project.mapLayer(answer["layer_id"])
    sent = sum(entry["sent"] for entry in fixture.ASKED)
    check("a region: over the threshold the layer stays on its service, cut to the area, with the count",
          answer["mode"] == "stream" and answer["feature_count"] == len(many) == 5000 and layer.providerType() == "WFS"
          and layer.subsetString().startswith("intersects_bbox("), (answer, layer.subsetString()[:60]))
    check("a region: it was counted, never read (a few features at most reached the client)", sent < 100, sent)
    check("a region: the note says why and what to do", "stays on its service" in answer["note"]
          and "5 000" in answer["note"], answer["note"])
    check("a region: the layer gives the features of the area when read there", fixture.shown(layer) == many)
    clean(project)
    # The area bounds the request: a smaller one over the same layer counts less.
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Quartier", area=f"SRID=3857;{box(95, 95, 135, 125)}")
    check("the count follows the area (4 x 3 points)", answer["feature_count"] == len(fixture.inside(95, 95, 135, 125)) == 12
          and answer["mode"] == "copy", answer)
    clean(project)
    # A filter at the add: asked of the server, counted under it, and what a copy reads.
    del fixture.ASKED[:]
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Filtrées", area=f"SRID=3857;{large}",
                                       filter='"num" < 800')
    layer = project.mapLayer(answer["layer_id"])
    under = [n for n in many if n < 800]
    check("a filter at the add: the count is the one under the filter in the area", answer["feature_count"] == len(under)
          == 800 and answer["mode"] == "copy", answer)
    check("a filter at the add: the copy holds what the filter keeps, and the answer says it",
          sorted(f["num"] for f in layer.getFeatures()) == under and answer.get("filter") == '"num" < 800'
          and "only what the filter keeps" in answer["note"], (answer.get("filter"), answer.get("note")))
    asked = [entry for entry in fixture.ASKED if not entry["hits"]]
    check("a filter at the add: the copy read only what the filter keeps (the server never sent the whole area)",
          asked and sum(entry["sent"] for entry in asked) < 1000, [entry["sent"] for entry in fixture.ASKED])
    hits = [entry for entry in fixture.ASKED if entry["hits"]]
    check("a filter at the add: the area was counted once (not again by the copy)", len(hits) == 1, len(hits))
    from filter_mate.adapters.qgis import stream_copy as copies
    from filter_mate.adapters.public_api import stream_copy as copy_tool
    record = copies.record_of(layer)
    check("a filter at the add: the copy says it holds only what the filter kept", record is not None and record.server_filter
          and any("only what the filter" in note for note in record.notes), record and (record.server_filter, record.notes))
    again_answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Encore", area=f"SRID=3857;{large}",
                                             filter='"num" < 900')
    check("asking again: the note says the copy holds only what its filter kept, and how to read the rest",
          again_answer.get("existing") and "only what its filter kept" in again_answer["note"]
          and "action back" in again_answer["note"] and "local_copy with action back first" in again_answer["note"],
          again_answer.get("note"))
    del fixture.ASKED[:]
    recopied = copy_tool.local_copy(layer.id(), action="again")
    check("copy again: under the same filter, 800 features, not the whole area",
          recopied.get("feature_count") == 800 and sum(entry["sent"] for entry in fixture.ASKED if not entry["hits"]) < 1000,
          (recopied.get("feature_count"), [entry["sent"] for entry in fixture.ASKED]))
    clean(project)
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Filtrées en flux", area=f"SRID=3857;{large}",
                                       filter='"num" < 3000')
    layer = project.mapLayer(answer["layer_id"])
    under = [n for n in many if n < 3000]
    check("a filter at the add on a big area: on the service, the filter and the area both applied by the server",
          answer["mode"] == "stream" and answer["feature_count"] == len(under) == 3000 and '"num" < 3000' in layer.subsetString()
          and "intersects_bbox(" in layer.subsetString() and fixture.shown(layer) == under, (answer, layer.subsetString()))
    clean(project)
    count = len(project.mapLayers())
    try:
        control.add_service_layer("ign_wfs", "fm:keyed", area=f"SRID=3857;{small}", filter='"num" < 5; DROP TABLE x')
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("a filter that is not a plain one: the layer is not added, and the message says so",
          refused and len(project.mapLayers()) == count, refused)
    try:
        control.add_service_layer("ign_wfs", "fm:keyed", area=f"SRID=3857;{small}", filter='length("nom") > 3')
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("a filter the server cannot apply entirely: the layer is not added",
          refused and len(project.mapLayers()) == count and "not added" in refused, (refused, len(project.mapLayers())))
    held = control.add_service_layer("ign_wfs", "fm:keyed", name="Déjà", area=f"SRID=3857;{small}")
    again = control.add_service_layer("ign_wfs", "fm:keyed", name="Encore", area=f"SRID=3857;{small}", filter='"num" < 3')
    check("a filter asked for a layer the project holds: that layer, the filter not applied, apply_filter named",
          again.get("existing") and again["layer_id"] == held["layer_id"] and "apply_filter" in again["note"], again)
    clean(project)
    try:
        control.add_service_layer("ign_wfs", "fm:keyed", area="Pas une couche")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("an area that names no layer: refused with the way to give a place", "find_place" in refused and "no layer" in refused,
          refused)
    clean(project)


def check_empty_area(control, introspection, port):
    """An area with no feature is 0, not an error about a service that cannot be checked."""
    project = QgsProject.instance()
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    if not supports_reply_validation():
        return
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Vide", area=f"SRID=3857;{box(5000, 5000, 6000, 6000)}")
    layer = project.mapLayer(answer["layer_id"])
    check("an area where the server holds nothing: counted 0, the layer stays on its service cut to it",
          answer.get("feature_count") in (0, -1) and layer is not None, answer)
    values = introspection.field_values(layer.name(), "num")
    check("field_values of an area with no feature: no value, no error", values["values"] == [] and values.get("complete") is not False,
          values)
    stats = introspection.layer_statistics(layer.name())
    check("layer_statistics of an area with no feature: 0", stats["feature_count"] == 0, stats)
    clean(project)


def check_cascade(control, port):
    """The order: a layer named, then the data of the project, then the map (no map here: said, not guessed)."""
    from filter_mate.adapters.public_api import work_area
    from filter_mate.core.agent import work_area as rules
    project = QgsProject.instance()
    try:
        work_area.resolve()
        empty = ""
    except ValueError as exc:
        empty = str(exc)
    check("no data, no map: nothing to take, said (the cascade ends at the map)", "map" in empty, empty)
    wfs = fixture.wfs_layer(port, "keyed")  # the world a service covers is not the work area
    check("a web service layer is not the data of the project", work_area.project_extent() is None, wfs.name())
    local_points(project, "Données", [(0.0, 0.0), (400.0, 200.0)])
    found = work_area.resolve()
    check("the data of the project, when no area is named", found.kind == rules.PROJECT
          and abs(found.rect.xMaximum() - 400.0) < 1e-6 and "1 layer" in found.words, (found.kind, found.words))
    local_points(project, "Autre", [(5000.0, 5000.0), (6000.0, 6000.0)])
    named = work_area.resolve(area="Autre")
    check("a layer named wins over the data of the project", named.kind == rules.GIVEN
          and abs(named.rect.xMinimum() - 5000.0) < 1e-6 and "'Autre'" in named.words, (named.kind, named.words))
    given = work_area.resolve(area=[1.0, 43.0, 2.0, 44.0])
    check("a box in degrees wins too, and is read in degrees", given.kind == rules.GIVEN
          and given.crs.authid() == "EPSG:4326", (given.kind, given.crs.authid()))
    wkt = work_area.resolve(extent_wkt=box(0, 0, 10, 10), crs="EPSG:3857")
    check("the older extent_wkt + crs is accepted", wkt.kind == rules.GIVEN and wkt.crs.authid() == "EPSG:3857")
    ewkt = work_area.resolve(area=f"SRID=3857;{box(0, 0, 10, 10)}")
    check("a WKT with its SRID needs no crs", ewkt.crs.authid() == "EPSG:3857")
    # The extent of find_place is a WKT in degrees with no SRID (audit of 2026-11-30: read in the metres of the map,
    # the copy was empty). On a projected map its numbers say what it is; the view of map_context is far out of them.
    from qgis.core import QgsCoordinateReferenceSystem
    before = project.crs()
    place = box(1.35, 43.53, 1.52, 43.67)  # Toulouse, as find_place gives it
    for authid in ("EPSG:2154", "EPSG:3857"):
        project.setCrs(QgsCoordinateReferenceSystem(authid))
        found = work_area.resolve(area=place)
        check(f"the extent of a place given as area on a map in {authid} is read in degrees, and said",
              found.crs.authid() == "EPSG:4326" and "degrees" in found.words, (found.crs.authid(), found.words))
        older = work_area.resolve(extent_wkt=place)
        check(f"the same through the older extent_wkt with no crs ({authid})", older.crs.authid() == "EPSG:4326",
              older.crs.authid())
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    lambert = work_area.resolve(area=box(570000, 6270000, 580000, 6285000))
    check("a WKT in the metres of the map stays in the CRS of the map", lambert.crs.authid() == "EPSG:2154"
          and "degrees" not in lambert.words, (lambert.crs.authid(), lambert.words))
    west, south, east, north = work_area.resolve(area=place).degrees()
    check("the tools of the globe get the place, not a few metres near the origin of the map",
          abs(west - 1.35) < 1e-6 and abs(north - 43.67) < 1e-6, (west, south, east, north))
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:4171"))
    geographic = work_area.resolve(area=place)
    check("on a map in degrees, a WKT with no CRS is in the CRS of the map, as before",
          geographic.crs.authid() == "EPSG:4171" and "degrees" not in geographic.words, geographic.crs.authid())
    project.setCrs(before)
    degrees = work_area.resolve(area=[1.0, 43.0, 2.0, 44.0]).degrees()
    check("the same area in degrees for the tools of the globe", degrees == [1.0, 43.0, 2.0, 44.0], degrees)
    both = work_area.resolve(area="project")
    check("the word project forces the data of the project", both.kind == rules.PROJECT and both.rect.xMaximum() >= 6000.0,
          both.words)
    try:
        work_area.resolve(area="view")
        forced = ""
    except ValueError as exc:
        forced = str(exc)
    check("the word view forces the map: here there is none", "map" in forced, forced)
    # A layer cut to an area counts as data of the project: it is the area the user works in.
    clean(project)
    stream = fixture.wfs_layer(port, "keyed")
    stream.setSubsetString(f"intersects_bbox($geometry, geom_from_wkt('{box(100, 100, 300, 200)}'))")
    found = work_area.project_extent()
    check("a service layer cut to an area is that area for the project", found is not None
          and abs(found[0].xMinimum() - 100.0) < 1e-6 and abs(found[0].yMaximum() - 200.0) < 1e-6, found)
    clean(project)


# --- the tools on a layer left on its service -------------------------------------------------------------------------

def check_tools_on_stream(introspection, port):
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.config.config import ENV_VARS
    project = QgsProject.instance()
    if not supports_reply_validation():
        layer = fixture.wfs_layer(port, "keyed")
        try:
            introspection.field_values("keyed", "nom")
            refused = ""
        except ValueError as exc:
            refused = str(exc)
        check("a QGIS that cannot read a service: the refusal says what to do", "local_copy" in refused, refused)
        clean(project)
        return
    options = ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]
    layer = fixture.wfs_layer(port, "keyed")
    layer.setName("Parcelles")
    zone = (95, 95, 235, 215)  # 15 x 13 = 195 points: under the 200 values a tool lists
    layer.setSubsetString(f"intersects_bbox($geometry, geom_from_wkt('{box(*zone)}'))")
    truth = fixture.inside(*zone)
    del fixture.ASKED[:]
    stats = introspection.layer_statistics("Parcelles")
    check("layer_statistics on a layer left on its service: the features of its area, counted",
          stats["feature_count"] == len(truth) and "area this layer is cut to" in stats["area"], stats)
    group = introspection.layer_statistics("Parcelles", field_name="num")
    check("layer_statistics of a field: the sum and the extremes of the area",
          group["statistics"]["minimum"] == min(truth) and group["statistics"]["maximum"] == max(truth)
          and group["statistics"]["sum"] == sum(truth), group)
    values = introspection.field_values("Parcelles", "num", limit=200)
    check("field_values on a layer left on its service: the values of its area, no more", values["values"] == sorted(truth)
          and values["area"] and not values.get("complete") is False, {k: v for k, v in values.items() if k != "values"})
    found = introspection.field_values("Parcelles", "nom", search="p10")
    check("field_values with a search", all("p10" in v for v in found["values"]) and found["values"]
          and set(found["values"]) == {f"p{n}" for n in truth if "p10" in f"p{n}"}, found)
    from filter_mate.filtermate_api.accessors import FieldValues, FilterPreview, LayerStatistics
    try:
        built = LayerStatistics(**stats)
        built_values = FieldValues(**values)
        built_preview = FilterPreview(**introspection.preview_filter("Parcelles", '"num" > 1000'))
        constructed = ""
    except TypeError as exc:
        built = built_values = built_preview = None
        constructed = str(exc)
    check("the answers on a layer left on its service fit the types the accessor builds (statistics, values, preview)",
          not constructed and built.area and built_values.area and built_preview.area
          and built.feature_count == len(truth) and built_values.features_read == len(truth), constructed)
    preview = introspection.preview_filter("Parcelles", '"num" > 1000')
    check("preview_filter on a layer left on its service: what it keeps in its area",
          preview["valid"] and preview["feature_count"] == len([n for n in truth if n > 1000]) and "complete" not in preview,
          preview)
    bad = introspection.preview_filter("Parcelles", '"nope" > 1')
    check("preview_filter names an unknown field", bad["valid"] is False and "nope" in bad["error"], bad)
    sample = introspection.sample_features("Parcelles", limit=3, expression='"num" > 1000', fields=["num"])
    check("sample_features with an expression on a layer left on its service", len(sample["features"]) == 3
          and all(row["attributes"]["num"] > 1000 for row in sample["features"]) and sample["truncated"], sample)
    # The cap: an area that holds more than a tool reads is refused for statistics, partial for the values.
    options.setdefault("REMOTE_MATERIALIZATION", {})["max_features"] = {"value": 100}
    layer.setSubsetString(f"intersects_bbox($geometry, geom_from_wkt('{box(-5, -5, 1000, 500)}'))")
    try:
        introspection.layer_statistics("Parcelles")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("statistics of an area that holds more than the tool reads: refused, with the way out (area, filter, local_copy)",
          "more than 100" in refused and "local_copy" in refused and "apply_filter" in refused, refused)
    partial = introspection.field_values("Parcelles", "num", limit=10)
    check("field_values of such an area: the first features only, and it says the area holds more",
          partial.get("complete") is False and "other values may exist" in partial.get("note", ""), partial)
    count = introspection.preview_filter("Parcelles", '"num" >= 0')
    check("preview_filter of such an area: at least, said", count.get("complete") is False and count["feature_count"] <= 100
          and "at least" in count.get("note", ""), count)
    options["REMOTE_MATERIALIZATION"]["max_features"] = {"value": 20000}
    # Still refused: what is not a vector service (a style needs the copy), with the way to make it.
    from filter_mate.adapters.public_api.introspection import _refuse_web_service
    try:
        _refuse_web_service(layer)
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("what still needs a copy says exactly what to do", "local_copy" in refused and "area" in refused, refused)
    clean(project)


# --- a filter at the add of a WFS layer: over the area, and asked again after a delay (2026-11-30) -----------------------

def check_filter_at_the_add(control, port):
    from filter_mate.adapters.qgis import server_subset_job
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    project = QgsProject.instance()
    if not supports_reply_validation():
        return
    clean(project)
    zone = f"SRID=3857;{box(95, 95, 235, 215)}"
    # The validation of the filter is asked with the cut by extent set at the same time: not over the whole service.
    seen = []
    original = server_subset_job.ServerSubsetJob.__init__

    def noting(self, layer, expression, *args, **kwargs):
        original(self, layer, expression, *args, **kwargs)
        seen.append(self.subset)
    server_subset_job.ServerSubsetJob.__init__ = noting
    try:
        answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Quartier filtré", area=zone, filter='"num" < 3000')
    finally:
        server_subset_job.ServerSubsetJob.__init__ = original
    check("a filter at the add: the first request of the filter holds the cut by extent of the area",
          seen and "intersects_bbox(" in seen[0] and '"num" < 3000' in seen[0], seen)
    check("a filter at the add: the layer holds both once added", answer.get("filter") == '"num" < 3000'
          and project.mapLayer(answer["layer_id"]) is not None, answer)
    clean(project)
    # The delay spent once (the first request of a service that wakes up): asked a second time, the layer is added.
    delays = []
    first = server_subset_job.configured_timeout_ms

    def short_then_long(layer):
        delays.append(1)
        return 1 if len(delays) == 1 else 60000  # 1 ms: the preparation cannot be over
    server_subset_job.configured_timeout_ms = short_then_long
    try:
        answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Après un délai", area=zone, filter='"num" < 3000')
        refused = ""
    except ValueError as exc:
        answer, refused = {}, str(exc)
    finally:
        server_subset_job.configured_timeout_ms = first
    check("a filter at the add: a delay spent once is asked a second time, and the layer is added",
          not refused and answer.get("filter") == '"num" < 3000' and len(delays) >= 2, (refused, delays, answer))
    clean(project)
    # The delay spent twice: refused, nothing added, and never more than two requests (not four delays).
    inits = []
    server_subset_job.ServerSubsetJob.__init__ = lambda self, *args, **kwargs: (inits.append(1), original(self, *args, **kwargs))[1]
    server_subset_job.configured_timeout_ms = lambda layer: 1
    count = len(project.mapLayers())
    try:
        control.add_service_layer("ign_wfs", "fm:keyed", name="Jamais", area=zone, filter='"num" < 3000')
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    finally:
        server_subset_job.configured_timeout_ms = first
        server_subset_job.ServerSubsetJob.__init__ = original
    check("a filter at the add: a delay spent twice refuses the add, nothing is added, two requests at most",
          "not added" in refused and len(project.mapLayers()) == count and len(inits) == 2 and "too slow" in refused,
          (refused, len(project.mapLayers()), len(inits)))
    clean(project)
    # The delay of the network of QGIS (the same 60 s as the filter's) spent first: a delay, not a refusal (F9).
    from qgis.core import QgsNetworkAccessManager
    manager = QgsNetworkAccessManager.instance()
    if hasattr(manager, "setTimeout"):
        raised, previous = [], manager.timeout() if hasattr(manager, "timeout") else 60000
        wait = server_subset_job.apply_server_subset_wait

        def noting_wait(*args, **kwargs):
            try:
                return wait(*args, **kwargs)
            except Exception as exc:
                raised.append(type(exc).__name__)
                raise
        import filter_mate.adapters.qgis.server_subset_job as job_module
        job_module.apply_server_subset_wait = noting_wait
        server_subset_job.configured_timeout_ms = lambda layer: 60000
        manager.setTimeout(1000)
        del fixture.SLOW_GETFEATURE[:]
        fixture.SLOW_GETFEATURE.append(4.0)  # (a filter never asked before: QGIS keeps answers in its cache) the first GetFeature of the validation outlasts the 1 s of the network of QGIS
        started = time.monotonic()
        try:
            answer = control.add_service_layer("ign_wfs", "fm:keyed", name="Réseau lent", area=zone, filter='"num" < 2901')
            refused = ""
        except ValueError as exc:
            answer, refused = {}, str(exc)
        finally:
            manager.setTimeout(previous)
            job_module.apply_server_subset_wait = wait
            server_subset_job.configured_timeout_ms = first
            leftover = list(fixture.SLOW_GETFEATURE)
            del fixture.SLOW_GETFEATURE[:]
        check("a request that outlasts the network timeout of QGIS is read as a delay (asked again), not as a refusal",
              raised[:1] == ["ServerFilterTimeout"] and not refused and answer.get("filter") == '"num" < 2901',
              (raised, refused, round(time.monotonic() - started, 1), leftover, answer))
        clean(project)
    # Stop ends the wait of the filter at once, and nothing is asked after it (F7).
    from filter_mate.adapters.agent import bounded_http
    from qgis.PyQt.QtCore import QTimer
    inits = []
    server_subset_job.ServerSubsetJob.__init__ = lambda self, *args, **kwargs: (inits.append(1), original(self, *args, **kwargs))[1]
    server_subset_job.configured_timeout_ms = lambda layer: 60000
    del fixture.SLOW_GETFEATURE[:]
    fixture.SLOW_GETFEATURE.append(8.0)
    QTimer.singleShot(1500, bounded_http.abort_active)
    started = time.monotonic()
    try:
        control.add_service_layer("ign_wfs", "fm:keyed", name="Arrêtée", area=zone, filter='"num" < 2902')
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    finally:
        server_subset_job.configured_timeout_ms = first
        server_subset_job.ServerSubsetJob.__init__ = original
        del fixture.SLOW_GETFEATURE[:]
    elapsed = time.monotonic() - started
    check("Stop ends the wait of a filter at the add at once: stopped, one request, nothing added",
          "stopped by the user" in refused and elapsed < 6.0 and len(inits) == 1 and not [
              layer for layer in project.mapLayers().values() if layer.name() == "Arrêtée"],
          (refused, round(elapsed, 1), len(inits)))
# --- the tools that bring data in take the area like the others (2026-11-30) ---------------------------------------------

CHATEAUNEUF = ("POLYGON((5.892664 44.038867, 5.992664 44.038867, 5.992664 44.138867, 5.892664 44.138867, "
               "5.892664 44.038867))")  # the extent find_place answers: degrees, no CRS said


def check_area_on_data_tools():
    """``add_elevation {"area": <find_place extent>}`` took the data of the project (258 km) in the take of 2026-11-30."""
    import inspect
    from filter_mate.adapters.public_api import osm_features, population, project_control, terrain
    project = QgsProject.instance()
    clean(project)
    wide = local_points(project, "Une couche très large", points=((-5000000.0, 3000000.0), (5000000.0, 8000000.0)))
    del wide
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    for module, name in ((terrain, "add_elevation"), (population, "add_population"), (osm_features, "add_osm_features"),
                         (project_control, "search_imagery")):
        check(f"{name} takes an area", "area" in inspect.signature(getattr(module, name)).parameters, name)
    box_wanted = [5.892664, 44.038867, 5.992664, 44.138867]
    for label, call in (("by area", lambda: terrain._area_in_degrees("", "", CHATEAUNEUF)),
                        ("by extent_wkt with no CRS", lambda: terrain._area_in_degrees(CHATEAUNEUF, "")),
                        ("by extent_wkt and its CRS", lambda: terrain._area_in_degrees(CHATEAUNEUF, "EPSG:4326")),
                        ("by area and a box", lambda: terrain._area_in_degrees("", "", [5.892664, 44.038867, 5.992664,
                                                                                          44.138867]))):
        found = call()
        check(f"the area of the elevation, {label}: that extent, not the data of the project on a map in Lambert 93",
              all(abs(a - b) < 1e-5 for a, b in zip(found, box_wanted)), list(found))
    # crs is the CRS of extent_wkt and of nothing else: with an area it does not move the extent (F12 of the review).
    from filter_mate.adapters.public_api import work_area
    both = work_area.resolve(area=CHATEAUNEUF, crs="EPSG:2154")
    check("an area (a WKT with no SRID) is not read in the crs of the call: degrees stay degrees on a map in Lambert 93",
          both.crs.authid() == "EPSG:4326" and abs(both.rect.xMinimum() - 5.892664) < 1e-6, (both.crs.authid(), both.rect.toString()))
    wrong = work_area.resolve(extent_wkt="POLYGON((100000 6500000, 110000 6500000, 110000 6510000, 100000 6510000, 100000 6500000))",
                              crs="EPSG:2154")
    check("extent_wkt still takes the crs of the call", wrong.crs.authid() == "EPSG:2154" and wrong.rect.xMinimum() == 100000.0,
          wrong.crs.authid())
    ignored = terrain._area_in_degrees(CHATEAUNEUF, "EPSG:4326", CHATEAUNEUF)
    check("area and extent_wkt together: the area is taken and the answer says extent_wkt was ignored",
          "extent_wkt was ignored" in ignored.words and "area wins" in ignored.words, ignored.words)
    alone = terrain._area_in_degrees(CHATEAUNEUF, "EPSG:4326")
    check("extent_wkt alone says nothing of the kind", "ignored" not in alone.words, alone.words)
    said = terrain._area_in_degrees("", "", CHATEAUNEUF).words
    check("the answer says the numbers were read in degrees", "degrees" in said and "EPSG:4326" in said, said)
    kept = terrain._area_in_degrees("", "")
    check("with no area at all the data of the project is still the default", kept.words and (kept[2] - kept[0]) > 5.0, (list(kept), kept.words))
    clean(project)


# --- a text file compressed whole ---------------------------------------------------------------------------------------

def check_gzip():
    from filter_mate.adapters.public_api import project_control
    folder = tempfile.mkdtemp()
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": n}, "geometry": {"type": "Point", "coordinates": [n * 0.001, 43.0]}}
        for n in range(37)]}
    path = os.path.join(folder, "cadastre-31555-parcelles.json.gz")
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        json.dump(collection, stream)
    source = project_control._local_source(path, "vector")
    layer = QgsVectorLayer(source, "parcelles", "ogr")
    check("a .json.gz is read in place through /vsigzip/: every feature of the file", source.startswith("/vsigzip/")
          and layer.isValid() and layer.featureCount() == 37, (source, layer.isValid(), layer.featureCount()))
    bomb = os.path.join(folder, "bomb.json.gz")
    with gzip.open(bomb, "wb") as stream:
        for _ in range(40):
            stream.write(b"0" * 1_000_000)  # 40 MB of one character: a few kilobytes of file
    kept = project_control.MAX_UNZIPPED
    project_control.MAX_UNZIPPED = 10_000_000
    try:
        project_control._local_source(bomb, "vector")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    finally:
        project_control.MAX_UNZIPPED = kept
    check("a gzip that unpacks to more than allowed is refused while it is counted, before GDAL reads it",
          "unpack to more than" in refused, refused)
    liar = os.path.join(folder, "liar.json.gz")
    data = bytearray(open(path, "rb").read())
    data[-4:] = (0).to_bytes(4, "little")  # a trailer that says it unpacks to nothing: not believed, not read
    open(liar, "wb").write(bytes(data))
    try:
        project_control._local_source(liar, "vector")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("a gzip whose trailer lies is refused, never read", "not a gzip" in refused, refused)
    two = os.path.join(folder, "two.json.gz")
    first = gzip.compress(json.dumps({"type": "FeatureCollection", "features": []}).encode())
    open(two, "wb").write(first + gzip.compress(b"0" * 40_000_000))  # a harmless member, then a bomb
    project_control.MAX_UNZIPPED = 10_000_000
    try:
        project_control._local_source(two, "vector")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    finally:
        project_control.MAX_UNZIPPED = kept
    check("a bomb after a first member is counted too", "unpack to more than" in refused, refused)
    # Stop during the count (2026-11-30): it runs in a worker while the event loop turns, Stop ends it.
    from qgis.PyQt.QtCore import QTimer
    from filter_mate.adapters.agent import bounded_http
    big = os.path.join(folder, "big.json.gz")
    with gzip.open(big, "wb", compresslevel=1) as stream:
        for _ in range(1500):
            stream.write(b"0" * 1_000_000)  # 1.5 GB of one character, counted in some seconds
    QTimer.singleShot(150, bounded_http.abort_active)
    started = time.monotonic()
    project_control.MAX_UNZIPPED = 10 ** 12  # Stop ends it, not the bound
    try:
        project_control._local_source(big, "vector")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    finally:
        project_control.MAX_UNZIPPED = kept
    took = time.monotonic() - started
    check("Stop ends the count of a large gzip at once (it runs while the event loop turns)",
          "stopped" in refused and took < 1.5, (refused, round(took, 2)))
    cut = os.path.join(folder, "cut.json.gz")
    open(cut, "wb").write(open(path, "rb").read()[:200])
    try:
        project_control._local_source(cut, "vector")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("a gzip that stops before its end is refused", "stops before its end" in refused, refused)
    flat = os.path.join(folder, "flat.json.gz")
    open(flat, "w").write(json.dumps(collection))  # a server that unpacked it on the way (Content-Encoding: gzip)
    source = project_control._local_source(flat, "vector")
    layer = QgsVectorLayer(source, "parcelles", "ogr")
    check("a file already unpacked under a .gz name is read as it is", source.endswith("flat.json") and layer.isValid()
          and layer.featureCount() == 37, (source, layer.isValid()))
    binary = os.path.join(folder, "binary.json.gz")
    open(binary, "wb").write(b"\x00\x01\x02 not gzip, not text")
    try:
        project_control._local_source(binary, "vector")
        refused = ""
    except ValueError as exc:
        refused = str(exc)
    check("a file that is neither gzip nor text is refused", "not a gzip" in refused, refused)


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    from filter_mate.adapters.public_api import introspection
    from filter_mate.config.config import ENV_VARS
    from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions
    from filter_mate.adapters.qgis.coverage_layers import cache
    options = ENV_VARS.setdefault("CONFIG_DATA", {}).setdefault("APP", {}).setdefault("OPTIONS", {})
    options["STREAM_COPY"] = {"max_pixels": {"value": 1000000}, "max_features": {"value": 200000},
                              "timeout_seconds": {"value": 60}, "auto_features": {"value": 1000},
                              "chat_timeout_seconds": {"value": 120}}
    cache.set_cache_root(tempfile.mkdtemp())
    server = ThreadingHTTPServer(("127.0.0.1", 0), fixture.WfsHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    QgsProject.instance().setFileName(os.path.join(tempfile.mkdtemp(), "etude.qgz"))
    actions = StreamCopyActions(None)
    actions.start()
    control = setup_catalog(server.server_port)
    check_add_service(control, server.server_port)
    check_cascade(control, server.server_port)
    check_empty_area(control, introspection, server.server_port)
    check_tools_on_stream(introspection, server.server_port)
    check_filter_at_the_add(control, server.server_port)
    check_area_on_data_tools()
    check_no_primary_key_added(control, server.server_port)
    check_gzip()
    check("the server refused no request", not fixture.REFUSED, fixture.REFUSED)
    actions.stop()


if __name__ == "__main__":
    import logging
    logging.raiseExceptions = False
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    fixture._link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
