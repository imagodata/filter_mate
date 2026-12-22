# -*- coding: utf-8 -*-
"""A filtered PostgreSQL layer with ``estimatedmetadata=true`` is counted, not estimated (22/12/2026).

In the project of the user, a figure of a panel said 1 zone where Filter had kept 8: with estimated metadata and a
subset, ``featureCount()`` of the PostgreSQL provider is the « Plan Rows » of an EXPLAIN. This check makes 195 zones
and 12 bigger ones over them, filters the zones by a spatial subquery as Filter writes it, and compares:
``featureCount()`` with and without estimated metadata, and ``exact_feature_count`` with estimated metadata, against
the SQL count. Python of QGIS without its interface:

    docker network create fm_pg_net
    docker run -d --name fm_pg --network fm_pg_net -e POSTGRES_PASSWORD=fm postgis/postgis:16-3.4
    docker run --rm --network fm_pg_net -v "$PWD:/src:ro" \\
        -e FM_PG="host=fm_pg port=5432 dbname=postgres user=postgres password=fm" qgis/qgis:latest \\
        python3 /src/tests/qgis_headless/check_pg_estimated_count.py

Prints one line per check, ``PASS`` or ``FAIL``, then ``RESULT n/m``; exit 1 on a failure.
"""
import importlib.util
import os
import sys

sys.path.insert(0, "/src")

from qgis.core import QgsApplication, QgsDataSourceUri, QgsProviderRegistry, QgsVectorLayer  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

spec = importlib.util.spec_from_file_location("fm_feature_count", "/src/adapters/qgis/feature_count.py")
counts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(counts)

dsn = os.environ.get("FM_PG", "host=fm_pg port=5432 dbname=postgres user=postgres password=fm")
connection = QgsProviderRegistry.instance().providerMetadata("postgres").createConnection(dsn, {})
for statement in (
    "DROP TABLE IF EXISTS fm_zone_pop",
    "DROP TABLE IF EXISTS fm_zone_mro",
    "CREATE TABLE fm_zone_mro (id text PRIMARY KEY, geom geometry(Polygon, 31370))",
    "CREATE TABLE fm_zone_pop (id text PRIMARY KEY, geom geometry(Polygon, 31370))",
    # 12 MRO of 400 m x 300 m in 4 columns, 195 POP of 100 m squares over them (13 x 15), 5 m apart
    "INSERT INTO fm_zone_mro SELECT 'm' || (c * 3 + r), ST_MakeEnvelope(c * 400, r * 300, c * 400 + 400, r * 300 + 300,"
    " 31370) FROM generate_series(0, 3) c, generate_series(0, 2) r",
    "INSERT INTO fm_zone_pop SELECT 'p' || (c * 15 + r), ST_MakeEnvelope(c * 120 + 5, r * 60 + 5, c * 120 + 100,"
    " r * 60 + 50, 31370) FROM generate_series(0, 12) c, generate_series(0, 14) r",
    "CREATE INDEX ON fm_zone_pop USING gist (geom)",
    "ANALYZE fm_zone_mro",
    "ANALYZE fm_zone_pop",
):
    connection.executeSql(statement)

SUBSET = ('ST_Intersects("geom", (SELECT ST_Union(m.geom) FROM fm_zone_mro m WHERE m.id IN (\'m4\'))) AND '
          '"geom" && (SELECT ST_Extent(m.geom)::geometry FROM fm_zone_mro m WHERE m.id IN (\'m4\'))')
truth = int(connection.executeSql(f"SELECT count(*) FROM fm_zone_pop WHERE {SUBSET}")[0][0])


def layer(estimated):
    uri = QgsDataSourceUri(dsn)
    uri.setDataSource("public", "fm_zone_pop", "geom", SUBSET, "id")
    uri.setUseEstimatedMetadata(estimated)
    found = QgsVectorLayer(uri.uri(False), "Zones POP", "postgres")
    assert found.isValid(), found.error().summary()
    return found


results = []


def check(name, ok, detail):
    results.append(ok)
    print(("PASS" if ok else "FAIL"), name, detail, flush=True)


estimated, exact = layer(True), layer(False)
check("the subset keeps several zones", truth > 1, f"SQL count {truth}")
check("featureCount() without estimated metadata is the SQL count", exact.featureCount() == truth,
      f"{exact.featureCount()} for {truth}")
print("INFO featureCount() with estimated metadata (the guess of the planner):", estimated.featureCount(), flush=True)
check("exact_feature_count with estimated metadata is the SQL count", counts.exact_feature_count(estimated) == truth,
      f"{counts.exact_feature_count(estimated)} for {truth}")
check("a layer without estimated metadata keeps featureCount()", counts.exact_feature_count(exact) == truth,
      f"{counts.exact_feature_count(exact)} for {truth}")
whole = layer(True)
whole.setSubsetString("")
check("a layer without a subset keeps featureCount()", counts.exact_feature_count(whole) == whole.featureCount(),
      f"{counts.exact_feature_count(whole)} / {whole.featureCount()}")

print(f"RESULT {sum(results)}/{len(results)}", flush=True)
app.exitQgis()
sys.exit(0 if all(results) else 1)
