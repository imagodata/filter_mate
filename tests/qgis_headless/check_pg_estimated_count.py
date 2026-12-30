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
import copy
import importlib.util
import os
import sys
import tempfile
import time

sys.path.insert(0, "/src")

from qgis.core import (  # noqa: E402
    QgsApplication, QgsDataSourceUri, QgsProject, QgsProviderRegistry, QgsVectorLayer,
)

app = QgsApplication([], False)
app.initQgis()

spec = importlib.util.spec_from_file_location("fm_feature_count", "/src/adapters/qgis/feature_count.py")
counts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(counts)

dsn = os.environ.get("FM_PG", "host=fm_pg port=5432 dbname=postgres user=postgres password=fm")
connection = QgsProviderRegistry.instance().providerMetadata("postgres").createConnection(dsn, {})
for statement in (
    "DROP VIEW IF EXISTS fm_zone_near",
    "DROP TABLE IF EXISTS fm_zone_gone",
    "DROP MATERIALIZED VIEW IF EXISTS \"fm zone's \"\"kept\"\"\"",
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
    # 5 zones far from the MRO after ANALYZE: reltuples says 195, count(*) 200 (too few for autovacuum)
    "INSERT INTO fm_zone_pop SELECT 'q' || i, ST_MakeEnvelope(9000 + i * 20, 9000, 9010 + i * 20, 9010, 31370)"
    " FROM generate_series(1, 5) i",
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

# What the panels say « ≈ » (23/12/2026): the count of a table with estimated metadata, never that of a SQL query,
# which QGIS counts by count(*) whatever its metadata (QgsPostgresProvider::featureCount)
rows = int(connection.executeSql("SELECT count(*) FROM fm_zone_pop")[0][0])
check("the count of a table with estimated metadata is reltuples, not its rows",
      whole.featureCount() == 195 and rows == 200, f"{whole.featureCount()} for {rows} rows")
check("the count of a table with estimated metadata is an estimate, filtered or not",
      counts.estimated_count(whole) and counts.estimated_count(estimated), whole.source())
check("the count of a table without estimated metadata is none", not counts.estimated_count(exact), exact.source())
query_uri = QgsDataSourceUri(dsn)
query_uri.setDataSource("", "(SELECT * FROM fm_zone_pop)", "geom", "", "id")
query_uri.setUseEstimatedMetadata(True)
query = QgsVectorLayer(query_uri.uri(False), "Query", "postgres")
check("a SQL query with estimated metadata is counted by count(*): no estimate",
      query.isValid() and query.featureCount() == rows and counts._estimated_postgres(query)
      and not counts.estimated_count(query), f"{query.isValid()} {query.featureCount()} {query.source()}")

# « ≈ » wherever it is written (23/12/2026): exact_feature_count marks what PostgreSQL estimates, an Estimate, and
# nothing else (the layers to filter of FILTERING, the list of the layers to export, the message after a filter)
check("exact_feature_count marks the reltuples of a whole table as an Estimate, and nothing read or counted",
      isinstance(counts.exact_feature_count(whole), counts.Estimate)
      and not isinstance(counts.exact_feature_count(estimated), counts.Estimate)
      and not isinstance(counts.exact_feature_count(exact), counts.Estimate)
      and not isinstance(counts.exact_feature_count(query), counts.Estimate),
      f"{type(counts.exact_feature_count(whole)).__name__} {type(counts.exact_feature_count(estimated)).__name__}")

# Left by the reviews of #163 (23/12/2026): a filtered query is counted by count(*) too, exact; a table never analysed
# says -1 from PostgreSQL 14, and QGIS does not keep it: the same layer asks pg_class again (the panels then wait
# SHOWN_LIFE seconds before asking again, ui/controllers/panel_criteria.py ``_provider_count``)
query.setSubsetString(SUBSET)
check("a filtered SQL query with estimated metadata is counted by count(*): exact, no estimate",
      query.featureCount() == truth and not counts.estimated_count(query), f"{query.featureCount()} for {truth}")
for statement in (
    "DROP TABLE IF EXISTS fm_zone_new",
    "CREATE TABLE fm_zone_new (id text PRIMARY KEY, geom geometry(Polygon, 31370))",
    # 20 rows, under the threshold of autovacuum: never analysed by it meanwhile
    "INSERT INTO fm_zone_new SELECT 'n' || i, ST_MakeEnvelope(i * 20, 0, i * 20 + 10, 10, 31370)"
    " FROM generate_series(1, 20) i",
):
    connection.executeSql(statement)
version = int(connection.executeSql("SHOW server_version_num")[0][0])
reltuples = float(connection.executeSql("SELECT reltuples FROM pg_class WHERE oid = 'fm_zone_new'::regclass")[0][0])
fresh_uri = QgsDataSourceUri(dsn)
fresh_uri.setDataSource("public", "fm_zone_new", "geom", "", "id")
fresh_uri.setUseEstimatedMetadata(True)
fresh = QgsVectorLayer(fresh_uri.uri(False), "New zones", "postgres")
before = [fresh.featureCount() for _call in range(2)]
connection.executeSql("ANALYZE fm_zone_new")
after = fresh.featureCount()
if version >= 140000:
    check("a table never analysed says -1 from PostgreSQL 14, and QGIS asks again: 20 once analysed",
          fresh.isValid() and reltuples == -1 and before == [-1, -1] and after == 20,
          f"PostgreSQL {version}, reltuples {reltuples}, {before} then {after}")
else:
    print(f"INFO PostgreSQL {version}: reltuples {reltuples} for a table never analysed, {before} then {after}",
          flush=True)
connection.executeSql("DROP TABLE IF EXISTS fm_zone_new")

# A view (25/12/2026): PostgreSQL keeps no number of rows for it, featureCount() is the guess of the planner without a
# filter too. No number is said then; a materialized view has its reltuples, and a filtered view is read
near = "SELECT p.* FROM fm_zone_pop p WHERE EXISTS (SELECT 1 FROM fm_zone_mro m WHERE ST_Intersects(p.geom, m.geom))"
for statement in (f"CREATE VIEW fm_zone_near AS {near}",
                  f"CREATE MATERIALIZED VIEW \"fm zone's \"\"kept\"\"\" AS {near}",
                  "ANALYZE \"fm zone's \"\"kept\"\"\""):
    connection.executeSql(statement)


def related(name, subset=""):
    uri = QgsDataSourceUri(dsn)
    uri.setDataSource("public", name, "geom", subset, "id")
    uri.setUseEstimatedMetadata(True)
    found = QgsVectorLayer(uri.uri(False), name, "postgres")
    assert found.isValid(), (name, found.error().summary())
    return found


view, stored = related("fm_zone_near"), related("fm zone's \"kept\"")
held = int(connection.executeSql("SELECT count(*) FROM fm_zone_near")[0][0])
start = time.monotonic()
told = counts.exact_feature_count(view)
took = time.monotonic() - start
check("a view without a filter says no number: its featureCount() is the guess of the planner",
      told is None and counts.may_be_view(view) and view.featureCount() != held,
      f"{told}, featureCount() {view.featureCount()} for {held}, asked in {took * 1000:.0f} ms")
told = counts.exact_feature_count(stored)
kinds = {key[2]: known for key, known in counts._VIEWS.items()}  # what the server said, by the name of the relation
check("a materialized view keeps its reltuples, an Estimate, whatever its name",
      told == held and isinstance(told, counts.Estimate) and kinds.get("fm zone's \"kept\"") is False
      and kinds.get("fm_zone_near") is True, f"{told} for {held}, {kinds}")
check("a table without a filter is no view", kinds.get("fm_zone_pop") is False, kinds)
connection.executeSql("CREATE TABLE fm_zone_gone AS SELECT * FROM fm_zone_pop LIMIT 3")
gone = related("fm_zone_gone")
connection.executeSql("DROP TABLE fm_zone_gone")
check("a table dropped since is told so, not taken for a server that does not answer",
      not counts.may_be_view(gone) and not counts._SILENT, counts._SILENT)
path = QgsDataSourceUri(dsn)
path.setDataSource("", "fm_zone_near", "geom", "", "id")
path.setUseEstimatedMetadata(True)
unnamed = QgsVectorLayer(path.uri(False), "no schema", "postgres")
check("a view without its schema is found by the search path", unnamed.isValid() and counts.may_be_view(unnamed)
      and any(known and not key[1] for key, known in counts._VIEWS.items()), unnamed.source())
del unnamed
view.setSubsetString(SUBSET)
check("a filtered view is read as a table is", counts.exact_feature_count(view) == truth,
      f"{counts.exact_feature_count(view)} for {truth}, featureCount() {view.featureCount()}")
del view, stored
for statement in ("DROP VIEW fm_zone_near", "DROP MATERIALIZED VIEW \"fm zone's \"\"kept\"\"\""):
    connection.executeSql(statement)

# The figure of a panel (25/12/2026) reads that count through the plugin itself, and wrote it as an exact number
package = tempfile.mkdtemp(prefix="fm_pg_")
os.symlink("/src", os.path.join(package, "filter_mate"))
sys.path.insert(0, package)
sys.dont_write_bytecode = True
from filter_mate.adapters.agent import agent_widgets  # noqa: E402
from filter_mate.ui.widgets.row_controls import number_text  # noqa: E402

QgsProject.instance().addMapLayers([whole, exact], False)
exact.setSubsetString("")


def figure(layer, per=None):
    widget = {"kind": "stat", "layer_id": layer.id(), "aggregate": "per" if per else "count"}
    if per:
        widget["per"] = {"layer_id": per.id()}
    return number_text(copy.deepcopy(agent_widgets.stat_value(widget)))  # kept between two looks (widgets_driver)


said = [figure(whole), figure(exact), figure(whole, exact), figure(exact, exact)]
check("the figure of a panel says « ≈ » of an estimate, and of a ratio made of one",
      said == ["≈\u00a0195", "200", "≈\u00a00.975", "1"], said)
whole.setSubsetString(SUBSET)
check("the figure of a filtered table is what is read of it", figure(whole) == str(truth), figure(whole))

# A limit on what the main thread reads (25/12/2026): the guess of the planner for a view let its features through.
# ``LIMIT`` stands between that guess and what the view holds
from types import SimpleNamespace  # noqa: E402

from filter_mate.adapters.public_api import drawn_objects, introspection, layer_style, operations  # noqa: E402
from filter_mate.adapters.qgis import feature_count as plugin_counts  # noqa: E402
from filter_mate.infrastructure import feedback  # noqa: E402
from filter_mate.ui.controllers import panel_actions  # noqa: E402
from filter_mate.ui.widgets import spatial_row  # noqa: E402

for statement in ("DROP VIEW IF EXISTS fm_zone_many", "DROP TABLE IF EXISTS fm_zone_many_of",
                  "CREATE TABLE fm_zone_many_of AS SELECT i::int AS id, i % 7 AS size, 'n' || (i % 50) AS name, "
                  "ST_SetSRID(ST_MakePoint(i, i), 31370)::geometry(Point, 31370) AS geom FROM generate_series(1, 3000) i",
                  "ANALYZE fm_zone_many_of",
                  # What the planner cannot tell: it takes a function of a column for one row in 200
                  "CREATE VIEW fm_zone_many AS SELECT * FROM fm_zone_many_of WHERE abs(id) + size = size + id"):
    connection.executeSql(statement)
many = related("fm_zone_many")
guess, held, LIMIT = many.featureCount(), 3000, 500
check("the planner guesses fewer features than the limit for a view that holds more", 0 < guess < LIMIT < held,
      f"{guess} for {held}")
said = [plugin_counts.count_up_to(many, most) for most in (LIMIT, held - 1, held, 10_000)]
check("a view is counted as far as the limit", said == [LIMIT + 1, held, held, held], said)
filtered = related("fm_zone_many", '"size" < 3')
kept = int(connection.executeSql('SELECT count(*) FROM fm_zone_many WHERE "size" < 3')[0][0])
said = [plugin_counts.count_up_to(filtered, most) for most in (LIMIT, 10_000)]
check("so is a filtered one", said == [LIMIT + 1, kept], (said, kept, filtered.featureCount()))
check("a table told over the limit is not read, and stays an estimate",
      isinstance(plugin_counts.count_up_to(related("fm_zone_many_of"), LIMIT), plugin_counts.Estimate),
      plugin_counts.count_up_to(related("fm_zone_many_of"), LIMIT))
told = [plugin_counts.told_count(found) for found in (many, filtered, related("fm_zone_many_of"))]
check("a number said without reading: none for a view nor for a filter, the reltuples of a table",
      told == [None, None, held] and isinstance(told[2], plugin_counts.Estimate), told)

QgsProject.instance().addMapLayers([many, filtered], False)
introspection.MAX_STAT_FEATURES = operations.MAX_SOURCE_FEATURES = panel_actions.MOST_WRITTEN = LIMIT


def refused(call):
    try:
        call()
    except ValueError as exc:
        return str(exc)
    return ""


text = refused(lambda: layer_style._read_values_guard(many, all_values=True))
check("graduated classes refuse the view", "more than 500 features" in text, text)
report = operations.OperationReport()
job = operations._source_job(many, operations.LayerKind.VECTOR, report, False, None, None, None, False, None, None)
check("a source kept in memory refuses it", job is None and "more than 500 features" in report.error, report.error)
check("the guide of segment_objects is counted as far as its limit",
      [drawn_objects._guide_count(many, False, most) for most in (200, 5000)] == [201, held], guess)
ids, names = spatial_row.ordered_features(many, '"name"', LIMIT)
check("the features by name of a spatial filter are read as far as the limit", len(ids) == len(names) == LIMIT + 1,
      len(ids))
warned, added = [], []
feedback.show_warning = feedback.show_success = lambda message, *_more: warned.append(message)


def written(source):
    asked = SimpleNamespace(_pixels=lambda _id: [], pictures=lambda _id: [], layers=lambda _id: [source],
                            _written=lambda _id, layers: layers, _add=lambda made, _source: added.append(made))
    return panel_actions.PanelActions.write(asked, "m1")


check("the copy of a choice refuses it, and says no guess",
      written(many) == [] and not added and ">\u00a0500 features are too many" in warned[-1], warned)
introspection.MAX_STAT_FEATURES = operations.MAX_SOURCE_FEATURES = panel_actions.MOST_WRITTEN = held
report = operations.OperationReport()
job = operations._source_job(many, operations.LayerKind.VECTOR, report, False, None, None, None, False, None, None)
(copied,) = written(many) or [None]
check("at the limit itself all three go through",
      refused(lambda: layer_style._read_values_guard(many, all_values=True)) == "" and job is not None
      and not report.error and copied is not None and copied.featureCount() == held, (report.error, warned[-1]))
QgsProject.instance().removeAllMapLayers()
del many, filtered, job, copied
added.clear()
for statement in ("DROP VIEW fm_zone_many", "DROP TABLE fm_zone_many_of"):
    connection.executeSql(statement)

print(f"RESULT {sum(results)}/{len(results)}", flush=True)
app.exitQgis()
sys.exit(0 if all(results) else 1)
