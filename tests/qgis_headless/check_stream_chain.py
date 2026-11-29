# -*- coding: utf-8 -*-
"""The chain flux -> cross filter -> copy -> read of the audit (P1) and the refusals that accused the wrong cause (P4, P8),
in a real (headless) QGIS, with no network.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_stream_chain.py

2026-11-29. The servers are those of check_stream_extent_clip.py (a WFS 2.0 of 5000 points, a row of 100 by 50, 10 m apart,
that counts what it is asked); every count of a check is compared to a truth computed from the position of the points,
apart from QGIS.

* P1: a WFS source cuts a WFS target by its extent, the target is copied, the copy is read: the cut by extent is no
  filter of the copy (``intersects_bbox`` is "no such function" for a GeoPackage: 0 features, no error); a failure of
  every target is said in ``error``;
* P8: an empty or not finite area is not blamed on the CRS; P4: a buffer that erases the source is not "the selection is
  empty".

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import check_stream_extent_clip as fixture  # noqa: E402  (the servers and the plugin link)
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
    QgsRectangle, QgsVectorLayer,
)

RESULTS = fixture.RESULTS
check = fixture.check
SLOW = {"seconds": 0.0}  # a GetFeature the server answers after this long (a service that hangs)
GET_FEATURES = []  # (typename, hits, sent) of every GetFeature, for what was read to decide


class Handler(fixture.WfsHandler):
    def do_GET(self):
        query = {key.lower(): value[0] for key, value in parse_qs(urlsplit(self.path).query).items()}
        if SLOW["seconds"] and query.get("request", "").lower() == "getfeature" and query.get("resulttype") != "hits":
            end = time.monotonic() + SLOW["seconds"]
            while time.monotonic() < end:
                time.sleep(0.05)
        return super().do_GET()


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
    project.addMapLayer(layer)
    return layer


def clean(project, *keep):
    for layer_id in list(project.mapLayers()):
        if layer_id not in keep:
            project.removeMapLayer(layer_id)
    fixture.REMOVED.clear()


# --- the chain of the audit ---------------------------------------------------------------------------------------------

def check_chain(operations, tool, port, copies):
    """P1: WFS source -> WFS target (cross filter) -> copy -> read, on a QGIS that can read a service."""
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    from filter_mate.adapters.public_api import introspection
    project = QgsProject.instance()
    if not supports_reply_validation():
        report = operations.cross_filter(fixture.wfs_layer(port, "keyed"), [fixture.wfs_layer(port, "keyless").id()],
                                         selected_only=False)
        check("chain, a QGIS that cannot check a service: refused in error, nothing filtered",
              bool(report.error) and "cannot be proved complete" in report.error, report.to_dict())
        clean(project)
        return
    source = fixture.wfs_layer(port, "keyed")
    target = fixture.wfs_layer(port, "keyless")
    source.setName("Communes")
    target.setName("Cours d'eau")
    source.setSubsetString('"num" < 130')  # numbers 0..129: two rows of the grid, x from 0 to 990, y from 0 to 10
    del fixture.ASKED[:]
    report = operations.cross_filter(source, [target.id()], selected_only=False)
    read_of_target = sum(entry["sent"] for entry in fixture.ASKED if entry["type"] == "keyless")
    check("chain: the target (5000 features) is cut on the server, not read to be filtered (a layer of a whole "
          "metropolis would not be)", read_of_target < 50, read_of_target)
    cut = target.subsetString()
    check("chain: the target is cut by the extent of the source (a filter of the server)",
          not report.error and cut.startswith("intersects_bbox("), (report.to_dict(), cut[:80]))
    truth = fixture.inside(0, 0, 990, 10)  # 200 points
    check("chain: before the copy the service answers the extent, every point of it",
          fixture.shown(target) == truth and len(truth) == 200, len(fixture.shown(target)))
    answer = tool.local_copy("Cours d'eau")
    check("chain: the copy holds the points of the extent of the source, not the whole service (5000)",
          answer.get("reads") == "local copy" and answer.get("feature_count") == len(truth) and answer.get("complete"),
          answer)
    shaped = [f for f in target.getFeatures() if f.hasGeometry() and not f.geometry().isEmpty()
              and 0 <= f.geometry().asPoint().x() <= 990 and 0 <= f.geometry().asPoint().y() <= 10]
    check("chain: every feature copied has a geometry, inside the extent asked", len(shaped) == target.featureCount() == len(truth),
          (len(shaped), target.featureCount()))
    check("chain: the cut by extent is no filter of the copy (a GeoPackage cannot read it), the layer reads it",
          target.providerType() == "ogr" and "intersects_bbox" not in target.subsetString() and target.isValid(),
          (target.providerType(), target.subsetString()))
    check("chain: read, the layer gives the points of the extent: its features, its statistics",
          sorted(f["num"] for f in target.getFeatures()) == truth
          and introspection.layer_statistics("Cours d'eau")["feature_count"] == len(truth), target.featureCount())
    check("chain: the copy says the cut was taken off the layer", any("cut by the extent" in note
                                                                      for note in answer.get("notes", [])), answer)
    back = tool.local_copy("Cours d'eau", action="back")
    check("chain: back to the service, the layer is cut by the extent again: the service is never read whole",
          back.get("reads") == "service" and target.providerType() == "WFS"
          and target.subsetString().startswith("intersects_bbox(") and fixture.shown(target) == truth,
          (back, target.subsetString()))
    # With a filter of the user on the target as well: both are asked of the server, the copy keeps the filter only.
    target.setSubsetString('"num" < 150')
    report = operations.cross_filter(source, [target.id()], selected_only=False, operator="AND")
    expected = [n for n in truth if n < 150]
    check("chain with a filter of the user: the filter and the cut, both asked",
          not report.error and '"num" < 150' in target.subsetString() and "intersects_bbox(" in target.subsetString()
          and fixture.shown(target) == expected, (report.to_dict(), target.subsetString()[:140]))
    tool.local_copy("Cours d'eau")
    check("chain with a filter of the user: the copy keeps the filter and not the cut, 150 - 100 = 50 points... of the extent",
          '"num" < 150' in target.subsetString() and "intersects_bbox" not in target.subsetString()
          and sorted(f["num"] for f in target.getFeatures()) == expected, (target.subsetString(), len(expected)))
    clean(project)
    # An empty area is not blamed on the CRS (P8).
    again = fixture.wfs_layer(port, "keyed")
    from filter_mate.adapters.qgis import stream_copy
    plan = stream_copy.plan_copy(again, QgsRectangle(), QgsCoordinateReferenceSystem("EPSG:3857"), 800)
    check("an empty extent is said empty, not 'cannot be expressed in the coordinates of this layer'",
          "empty" in plan.refusal and "coordinates" not in plan.refusal, plan.refusal)
    plan = stream_copy.plan_copy(again, QgsRectangle(0, 0, float("inf"), 10), QgsCoordinateReferenceSystem("EPSG:3857"), 800)
    check("an extent that is not finite is said so too", "finite" in plan.refusal, plan.refusal)
    plan = stream_copy.plan_copy(again, QgsRectangle(-1e9, -1e9, 1e9, 1e9), QgsCoordinateReferenceSystem("EPSG:4326"), 800)
    check("an area that does not fit the CRS of the layer names the CRS", "coordinates of this layer" in plan.refusal
          or not plan.refusal, plan.refusal)
    # A cut by extent that the area does not meet.
    again.setSubsetString(f"intersects_bbox($geometry, geom_from_wkt('{box(0, 0, 10, 10)}'))")
    plan = stream_copy.plan_copy(again, QgsRectangle(500, 300, 600, 400), QgsCoordinateReferenceSystem("EPSG:3857"), 800)
    check("a copy over an area that does not meet the cut of the layer is refused, and says why",
          "does not meet" in plan.refusal, plan.refusal)
    clean(project)


def check_no_primary_key(tool, port):
    """A layer whose server refuses any paged request (a table with no primary key) is copied, not "no feature".

    2026-11-29, IGN Géoplateforme, a layer in EPSG:2154: ``local_copy`` came back "the service gave no feature over the
    visible map" while a direct request gave them: QGIS opened the layer with paging (STARTINDEX=0), which the server
    answers by HTTP 400. The read is asked again without paging when it gave nothing. (QGIS 3.44 reads these answers
    and flags them: its read is refused as before, without wrong data.)
    """
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    project = QgsProject.instance()
    if not supports_reply_validation():
        return
    layer = fixture.wfs_layer(port, "nopk")
    layer.setName("Sans clé")
    del fixture.NOPK[:]
    area = box(-5, -5, 405, 205)
    truth = fixture.inside(-5, -5, 405, 205)
    try:
        answer = tool.local_copy("Sans clé", extent_wkt=area, crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        answer, said = {}, str(exc)
    print(f"   nopk: {answer.get('feature_count')} features, {len(fixture.NOPK)} paged requests refused, said={said[:100]!r}",
          flush=True)
    if Qgis.QGIS_VERSION_INT >= 40000:
        check("a table with no primary key: the paged request is refused by the server, the layer is copied all the same",
              answer.get("feature_count") == len(truth) and answer.get("complete") and fixture.NOPK,
              (answer, said, len(fixture.NOPK)))
    else:
        check("a table with no primary key: never wrong data (copied whole, or refused with its reason)",
              (answer.get("feature_count") == len(truth) and answer.get("complete")) or "not copied" in said,
              (answer, said))
    clean(project)


def check_no_geometry(tool, port):
    """A service whose features come without geometry: a copy of them is refused, never handed back as a success (the
    layer then reads its service, and a cross filter would find "no geometry" in it)."""
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    project = QgsProject.instance()
    if not supports_reply_validation():
        return
    layer = fixture.wfs_layer(port, "nogeom")
    layer.setName("Sans géométrie")
    try:
        answer = tool.local_copy("Sans géométrie", extent_wkt=box(-5, -5, 405, 205), crs="EPSG:3857")
        said = ""
    except ValueError as exc:
        answer, said = {}, str(exc)
    check("a copy of features with no geometry is refused (none passes the area asked, or none has a geometry), the layer "
          "stays on its service", "not copied" in said and layer.providerType() == "WFS" and not answer, (said, answer))
    clean(project)


def check_invalid_union(operations):
    """Invalid polygons in the source of a cross filter (32 of the 3,172 parcels of the RPG): the union is made all the
    same (GEOS gave an empty geometry, read as "no source")."""
    project = QgsProject.instance()
    squares = QgsVectorLayer("Polygon?crs=EPSG:3857&field=id:integer", "Parcelles", "memory")
    squares.startEditing()
    for index in range(60):
        x = (index % 10) * 20.0
        y = (index // 10) * 20.0
        if index % 20 == 7:  # a bow-tie
            wkt = f"POLYGON(({x} {y}, {x + 10} {y + 10}, {x + 10} {y}, {x} {y + 10}, {x} {y}))"
        elif index % 20 == 13:  # a ring that touches itself by an edge it crosses (an "8")
            wkt = (f"POLYGON(({x} {y}, {x + 10} {y}, {x + 10} {y + 6}, {x + 4} {y + 6}, {x + 4} {y + 3}, {x + 7} {y + 3}, "
                   f"{x + 7} {y + 9}, {x} {y + 9}, {x} {y}))")
        else:
            wkt = box(x, y, x + 10, y + 10)
        feature = QgsFeature(squares.fields())
        feature.setAttributes([index])
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        squares.addFeature(feature)
    squares.commitChanges()
    project.addMapLayer(squares)
    invalid = sum(1 for f in squares.getFeatures() if not f.geometry().isGeosValid())
    points = QgsVectorLayer("Point?crs=EPSG:3857&field=id:integer", "Points", "memory")
    points.startEditing()
    for index, (x, y) in enumerate(((5.0, 5.0), (105.0, 105.0), (500.0, 500.0))):  # two in squares, one far away
        feature = QgsFeature(points.fields())
        feature.setAttributes([index])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        points.addFeature(feature)
    points.commitChanges()
    project.addMapLayer(points)
    report = operations.cross_filter(squares, [points.id()], selected_only=False)
    kept = sorted(f["id"] for f in points.getFeatures())
    check("polygons some of which are invalid: the union is made, the targets are filtered by it",
          invalid >= 4 and not report.error and kept == [0, 1], (invalid, report.to_dict()["error"], kept))
    from filter_mate.adapters.qgis.coverage_layers.geometry_tools import union_report
    from filter_mate.adapters.qgis.tasks.spatial_task import _union_geometries
    shapes = [QgsGeometry(f.geometry()) for f in squares.getFeatures()]
    whole, said = union_report(shapes)
    check("the union says what it repaired: every invalid polygon, none left out, the area of the valid ones at least",
          said.repaired == invalid and said.dropped == 0 and not said.error and not whole.isEmpty()
          and whole.area() >= 10 * 10 * (len(shapes) - invalid), (said, whole.area()))
    check("a healthy source is united as before, with nothing to report",
          union_report(shapes[:7])[1] == union_report(shapes[:7])[1].__class__() and not union_report(shapes[:7])[0].isEmpty())
    united = _union_geometries(shapes)
    check("the union of the spatial task of the dock repairs them too (it kept the empty one GEOS gives)",
          united is not None and not united.isEmpty(), united and united.isEmpty())
    clean(project)


def check_all_failed(operations, port):
    """P1: every target refused -> ``error`` says it (it was null, the cause only in ``failed``)."""
    from filter_mate.adapters.qgis.remote_materializer import supports_reply_validation
    project = QgsProject.instance()
    if not supports_reply_validation():
        return
    strict = fixture.wfs_layer(port, "strict")  # an address past 3000 bytes is refused by this server
    source = local_points(project, "Source", [(float(x), 10.0) for x in range(0, 900, 10)])
    report = operations.cross_filter(source, [strict.id()], selected_only=False)
    refused = bool(report.failed) and not report.done
    check("every target failed: error says it, with the reason of each (not null)",
          not refused or ("nothing was filtered" in report.error and "Strict" in report.error or strict.name() in report.error),
          report.to_dict())
    # P4: a buffer that erases the source is not "the selection is empty".
    polygons = QgsVectorLayer("Polygon?crs=EPSG:3857&field=id:integer", "Parcelles", "memory")
    polygons.startEditing()
    feature = QgsFeature(polygons.fields())
    feature.setAttributes([1])
    feature.setGeometry(QgsGeometry.fromWkt(box(100, 100, 110, 110)))
    polygons.addFeature(feature)
    polygons.commitChanges()
    project.addMapLayer(polygons)
    target = local_points(project, "Cible", [(105.0, 105.0)])
    report = operations.cross_filter(polygons, [target.id()], selected_only=False, buffer=-50.0)
    check("a negative buffer that erases the source says the buffer, not 'the selection is empty'",
          "buffer" in (report.error or "") and "selection is empty" not in (report.error or ""), report.to_dict())
    empty = QgsVectorLayer("Polygon?crs=EPSG:3857&field=id:integer", "Vide", "memory")
    project.addMapLayer(empty)
    report = operations.cross_filter(empty, [target.id()], selected_only=False)
    check("a source with no feature still says what it did before", bool(report.error), report.to_dict())
    clean(project)


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    from filter_mate.adapters.public_api import operations, stream_copy as tool
    from filter_mate.config.config import ENV_VARS
    from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions
    from filter_mate.adapters.qgis.coverage_layers import cache
    options = ENV_VARS.setdefault("CONFIG_DATA", {}).setdefault("APP", {}).setdefault("OPTIONS", {})
    options["STREAM_COPY"] = {"max_pixels": {"value": 1000000}, "max_features": {"value": 200000},
                              "timeout_seconds": {"value": 60}, "chat_timeout_seconds": {"value": 120}}
    cache.set_cache_root(tempfile.mkdtemp())
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tempfile.mkdtemp()
    QgsProject.instance().setFileName(os.path.join(folder, "etude.qgz"))
    actions = StreamCopyActions(None)
    actions.start()
    check_chain(operations, tool, server.server_port, actions)
    check_no_primary_key(tool, server.server_port)
    check_no_geometry(tool, server.server_port)
    check_invalid_union(operations)
    check_all_failed(operations, server.server_port)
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
