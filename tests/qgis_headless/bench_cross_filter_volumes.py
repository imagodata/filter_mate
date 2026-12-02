"""Cross-filter correctness and the custom-tab volume gate, in a real headless QGIS.

Use an isolated PostGIS container, with no host port and no access to existing databases:
    docker run --rm -d --name fm_modules_pg --network none -e POSTGRES_PASSWORD=fm postgis/postgis:16-3.4
    docker run --rm --network container:fm_modules_pg -v "$PWD:/src:ro" \
        -e FM_PG="host=127.0.0.1 port=5432 dbname=postgres user=postgres password=fm" \
        qgis/qgis:ltr python3 /src/tests/qgis_headless/bench_cross_filter_volumes.py

Creates a uniquely named scratch schema, then removes it. No user tables are read or changed.
Each provider has 200,000 points; three explicit source polygons retain 10k, 50k, 100k.
The render is a fresh sequential 1000x1000 job of every retained feature, at the same extent,
with a plain 2 mm point symbol and no labels. Counts are verified after both timed operations.
Exit 0: checks and volume gate pass; 1: a correctness/setup error; 2: the PostGIS 50k gate fails.
--checks-only runs the geometry/selection contract without PostGIS; --json saves the measurements.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_cross_volumes_"))
for name in ("profile", "auth"):
    (WORK / name).mkdir()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
(WORK / "filter_mate").symlink_to(Path(__file__).resolve().parents[2], target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsGeometry, QgsMapRendererSequentialJob,
    QgsMapSettings, QgsMarkerSymbol, QgsProject, QgsProviderRegistry, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSize  # noqa: E402

KEPT = (10_000, 50_000, 100_000)
FILTER_LIMIT, REDRAW_LIMIT = 5.0, 2.0
ROWS, COLUMNS = 500, 400


def check(label, condition):
    print(f"{'PASS' if condition else 'FAIL'} {label}", flush=True)
    if not condition:
        raise AssertionError(label)


def memory_layer(geometry_type, name, wkts):
    layer = QgsVectorLayer(f"{geometry_type}?crs=EPSG:2154&field=id:integer", name, "memory")
    features = []
    for number, wkt in enumerate(wkts, 1):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([number])
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(feature)
    ok, _ = layer.dataProvider().addFeatures(features)
    check(f"{name} fixture", layer.isValid() and ok)
    QgsProject.instance().addMapLayer(layer)
    return layer


def check_inputs(operations, service_class):
    """An intersecting edge is excluded when its target's point is outside; source selection is untouched."""
    project = QgsProject.instance()
    source = memory_layer("Polygon", "Zones", ["POLYGON((0 0,10 0,10 10,0 10,0 0))",
                                                "POLYGON((20 20,30 20,30 30,20 30,20 20))"])
    features = sorted(source.getFeatures(), key=lambda feature: feature["id"])
    source.selectByIds([features[1].id()])
    selected = source.selectedFeatureIds()
    targets = [
        memory_layer("LineString", "Cables", ["LINESTRING(9 5,17 5,25 5)", "LINESTRING(1 1,2 2,3 3)",
                                               "LINESTRING(-1 5,2 5,5 5)", "LINESTRING(21 21,22 22)"]),
        memory_layer("Polygon", "Structures", ["POLYGON((9 1,25 1,25 3,9 3,9 1))",
                                                 "POLYGON((1 1,3 1,3 3,1 3,1 1))",
                                                 "POLYGON((-1 5,5 5,5 7,-1 7,-1 5))",
                                                 "POLYGON((21 21,22 21,22 22,21 22,21 21))"]),
    ]
    service = service_class()
    for target in targets:
        report = operations.cross_filter(source, [target], source_features=[features[0]], service=service)
        check(f"{target.name()}: given feature overrides the selected zone", report.ok and target.featureCount() == 3)
        report = operations.cross_filter(source, [target], source_features=[features[0].geometry()],
                                         centroid_targets=[target.id()], service=service)
        check(f"{target.name()}: only target points inside the zone are retained",
              report.ok and {feature["id"] for feature in target.getFeatures()} == {2, 3})
        check(f"{target.name()}: source selection unchanged", source.selectedFeatureIds() == selected)
    point = memory_layer("Point", "Points", ["POINT(2 2)", "POINT(21 21)"])
    report = operations.cross_filter(source, [point], source_features=[features[0]], centroid_targets=[point.name()], service=service)
    check("point targets use their own geometry", report.ok and point.featureCount() == 1)
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    api = FilterMatePublicAPI(None)
    answer = api.cross_filter(source.id(), [targets[0].id()], source_features=[features[0].geometry()],
                              centroid_targets=[targets[0].id()], service=service)
    check("public Python API forwards features, centroid targets and the shared service",
          answer["ok"] and {feature["id"] for feature in targets[0].getFeatures()} == {2, 3})
    subset = point.subsetString()
    report = operations.cross_filter(source, [point], source_features=[], service=service)
    check("empty explicit source does not filter or read the whole source",
          report.error == "'Zones' has no feature to use" and point.subsetString() == subset)
    report = operations.cross_filter(source, [point], source_features=[features[0]], centroid_targets=[targets[0]], service=service)
    check("a centroid target must be among the targets", report.error == "centroid target not among the targets: Cables"
          and point.subsetString() == subset)
    check("no option changes source features or selection", source.featureCount() == 2 and source.selectedFeatureIds() == selected)
    project.removeAllMapLayers()


def polygon(kept):
    left, right = 650_000 - 0.5, 650_000 + kept // ROWS - 0.5
    bottom, top = 6_860_000 - 0.5, 6_860_000 + ROWS - 0.5
    return f"POLYGON(({left} {bottom},{right} {bottom},{right} {top},{left} {top},{left} {bottom}))"


def make_postgis(connection, dsn, schema):
    sql = connection.executeSql
    sql(f"CREATE SCHEMA {schema}")
    sql(f"CREATE TABLE {schema}.points AS SELECT (y*{COLUMNS}+x+1)::integer AS id, "
        "ST_SetSRID(ST_MakePoint(650000+x,6860000+y),2154)::geometry(Point,2154) AS geom "
        f"FROM generate_series(0,{COLUMNS - 1}) x, generate_series(0,{ROWS - 1}) y")
    sql(f"ALTER TABLE {schema}.points ADD PRIMARY KEY(id)")
    sql(f"CREATE INDEX ON {schema}.points USING gist(geom)")
    sql(f"ANALYZE {schema}.points")
    uri = QgsDataSourceUri(dsn)
    uri.setDataSource(schema, "points", "geom", "", "id")
    layer = QgsVectorLayer(uri.uri(False), "PostGIS points", "postgres")
    check("PostGIS fixture has 200000 points", layer.isValid() and layer.featureCount() == ROWS * COLUMNS)
    return layer


def make_geopackage(layer):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName, options.fileEncoding = "GPKG", "points", "UTF-8"
    path = str(WORK / "points.gpkg")
    result = QgsVectorFileWriter.writeAsVectorFormatV2(layer, path, QgsProject.instance().transformContext(), options)
    check("GeoPackage fixture written", result[0] == QgsVectorFileWriter.WriterError.NoError)
    local = QgsVectorLayer(path + "|layername=points", "GeoPackage points", "ogr")
    check("GeoPackage fixture has 200000 points", local.isValid() and local.featureCount() == ROWS * COLUMNS)
    return local


def measure(operations, service_class, target, provider):
    project = QgsProject.instance()
    project.addMapLayer(target)
    target.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "circle", "size": "2",
                                                             "color": "40,120,180,255", "outline_style": "no"}))
    source = memory_layer("Polygon", f"{provider} zones", [polygon(kept) for kept in KEPT])
    features = sorted(source.getFeatures(), key=lambda feature: feature["id"])
    source.selectByIds([features[-1].id()])
    selected = source.selectedFeatureIds()
    settings = QgsMapSettings()
    settings.setLayers([target])
    settings.setDestinationCrs(target.crs())
    settings.setExtent(QgsRectangle(649_999, 6_859_999, 650_400, 6_860_500))
    settings.setOutputSize(QSize(1000, 1000))
    results = []
    for index, kept in enumerate(KEPT):
        check(f"{provider}: previous filter cleared", target.setSubsetString(""))
        service = service_class()  # independent history; old operations do not accumulate large key lists
        provided = features[index] if provider == "postgres" else features[index].geometry()
        started = time.perf_counter()
        report = operations.cross_filter(source, [target], source_features=[provided], service=service)
        filter_seconds = time.perf_counter() - started
        if not report.ok or not report.done:
            raise RuntimeError(f"{provider}: {report.error or report.failed}")
        started = time.perf_counter()
        render = QgsMapRendererSequentialJob(settings)
        render.start()
        render.waitForFinished()
        image = render.renderedImage()
        redraw_seconds = time.perf_counter() - started
        # OGR may return the unfiltered GeoPackage metadata count after a JSON key subset.
        # Iterate after both timings, so the exact check never warms the measured redraw.
        count = sum(1 for _ in target.getFeatures())
        check(f"{provider}: exactly {kept} retained points, complete render",
              count == kept and not image.isNull() and not render.errors())
        check(f"{provider}: explicit source selection unchanged", source.selectedFeatureIds() == selected)
        row = dict(provider=provider, kept=kept, filter=filter_seconds, redraw=redraw_seconds,
                   subset_bytes=len(target.subsetString().encode("utf-8")))
        results.append(row)
        print(f"VOLUME kept={kept} filter={filter_seconds:.6f} redraw={redraw_seconds:.6f} provider={provider}", flush=True)
    check(f"{provider}: final filter cleared", target.setSubsetString(""))
    project.removeMapLayer(source.id())
    return results


def main(args):
    from filter_mate.adapters.public_api import operations
    from filter_mate.core.services.cross_filter_service import CrossFilterService

    print(f"INFO qgis={Qgis.QGIS_VERSION} python={sys.version.split()[0]} points={ROWS * COLUMNS} "
          "symbol_mm=2 render=1000x1000 labels=off", flush=True)
    check_inputs(operations, CrossFilterService)
    if args.checks_only:
        return 0
    dsn = os.environ.get("FM_PG")
    if not dsn:
        raise ValueError("FM_PG must name an isolated benchmark PostGIS database (see the script docstring).")
    connection = QgsProviderRegistry.instance().providerMetadata("postgres").createConnection(dsn, {})
    schema = "fm_cross_volumes_" + uuid.uuid4().hex[:12]
    metrics = []
    try:
        postgres = make_postgis(connection, dsn, schema)
        local = make_geopackage(postgres)  # make the identical fixture before either provider is filtered
        for layer, provider in ((postgres, "postgres"), (local, "gpkg")):
            metrics.extend(measure(operations, CrossFilterService, layer, provider))
    finally:
        QgsProject.instance().removeAllMapLayers()
        connection.executeSql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    at_fifty = next(row for row in metrics if row["provider"] == "postgres" and row["kept"] == 50_000)
    passed = at_fifty["filter"] <= FILTER_LIMIT and at_fifty["redraw"] <= REDRAW_LIMIT
    # A universal warning threshold must be safe for both providers, and for every smaller measured size.
    slow_kept = 0
    for kept in KEPT:
        if all(row["filter"] <= FILTER_LIMIT and row["redraw"] <= REDRAW_LIMIT
               for row in metrics if row["kept"] <= kept):
            slow_kept = kept
        else:
            break
    print(f"GATE status={'pass' if passed else 'stop'} slow_kept={slow_kept} "
          f"filter_limit={FILTER_LIMIT} redraw_limit={REDRAW_LIMIT}", flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps({"qgis": Qgis.QGIS_VERSION, "metrics": metrics,
                                             "gate_passed": passed, "slow_kept": slow_kept}, indent=2) + "\n")
    return 0 if passed else 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checks-only", action="store_true")
    parser.add_argument("--json", help="Write measurements to this file")
    args = parser.parse_args()
    app = QgsApplication([], False)
    app.initQgis()
    try:
        code = main(args)
    except Exception:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # same lifecycle as the other standalone QGIS benches; avoids interpreter teardown races
