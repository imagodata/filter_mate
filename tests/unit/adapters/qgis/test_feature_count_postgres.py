# -*- coding: utf-8 -*-
"""A filtered PostgreSQL layer with estimated metadata is counted, not estimated (``adapters/qgis/feature_count.py``).

2026-12-22, « Projet wyre » of the user (QGIS 4, PostgreSQL layers opened with ``estimatedmetadata=true``): the
figure « Zones POP » of a panel said 1 while the layer, filtered by Filter, showed 8 zones. With estimated metadata
and a filter, ``featureCount()`` of the PostgreSQL provider of QGIS is the « Plan Rows » of an ``EXPLAIN`` of the
filtered query, not a ``COUNT(*)``: the planner guessed 1 row for a spatial filter. Such a layer is now counted by
reading the ids of its features, as QGIS reads them, within the same budget as a GeoPackage.
"""
import importlib.util
import pathlib
import re
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "feature_count.py"

_URI = ("dbname='wyre' host=db port=5432 sslmode=require key='id' {estimated}checkPrimaryKeyUnicity='0' "
        "table=\"wyre\".\"zone_pop\" (geom)")


@pytest.fixture
def counts(monkeypatch):
    spec = importlib.util.spec_from_file_location("fm_feature_count_pg_test", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_ids_only", lambda: "ids only")  # no QGIS in the unit tests
    return module


class _Layer:
    """A PostgreSQL layer whose provider says ``estimate`` and which holds ``features`` under its filter."""

    def __init__(self, subset="", estimated=True, estimate=1, features=8, provider="postgres", modified=False):
        self._subset, self._estimated, self._estimate = subset, estimated, estimate
        self._features, self._provider, self._modified = features, provider, modified
        self.requests = []

    def providerType(self):
        return self._provider

    def source(self):
        uri = _URI.format(estimated="estimatedmetadata=true " if self._estimated else "")
        return uri + (f" sql={self._subset}" if self._subset else "")

    def subsetString(self):
        return self._subset

    def isModified(self):
        return self._modified

    def featureCount(self):
        return self._estimate

    def getFeatures(self, request):
        self.requests.append(request)
        return iter(range(self._features))


_SPATIAL = '"zone_pop"."geom" && (SELECT ST_Extent(geom) FROM "wyre"."zone_mro" WHERE "id" IN (\'46dce42b\'))'


def test_a_filtered_layer_with_estimated_metadata_is_counted(counts):
    layer = _Layer(_SPATIAL)
    assert counts.exact_feature_count(layer) == 8
    assert layer.requests == ["ids only"]  # the ids alone, no geometry nor attribute


@pytest.mark.parametrize("layer", [
    _Layer("", estimated=True, estimate=195),  # no filter: the count of the whole table, as QGIS gives it
    _Layer(_SPATIAL, estimated=False, estimate=8),  # without estimated metadata QGIS runs a COUNT(*)
], ids=["no filter", "exact metadata"])
def test_what_qgis_counts_itself_keeps_its_count(counts, layer):
    assert counts.exact_feature_count(layer) == layer._estimate
    assert layer.requests == []


def test_what_postgresql_estimates_of_a_whole_table_is_marked_so(counts):
    """« ≈ » wherever it is written (23/12/2026): the ``reltuples`` of a table without a filter is an ``Estimate``; what
    a filter keeps, read, and the ``count(*)`` of a table without estimated metadata or of a query, are not."""
    whole = counts.exact_feature_count(_Layer("", estimate=195))
    assert whole == 195 and isinstance(whole, counts.Estimate) and counts.Estimate(195) + 5 == 200
    assert type(counts.exact_feature_count(_Layer("", estimated=False, estimate=195))) is int
    assert type(counts.exact_feature_count(_Layer(_SPATIAL))) is int
    query = _Layer("", estimate=200)
    query.source = lambda: "dbname='wyre' key='id' estimatedmetadata=true table=\"(SELECT * FROM wyre.zone_pop)\" (geom)"
    assert type(counts.exact_feature_count(query)) is int


@pytest.mark.parametrize("estimate, modified, provider, said", [
    (0, False, None, None),  # reltuples 0: a table never analysed (PostgreSQL 13 and before)
    (2, True, -1, None),  # 3 features added to reltuples -1 (PostgreSQL 14 and after): the layer says 2
    (3, True, 0, None),  # 3 added to reltuples 0
    (198, True, 195, 198),  # 3 added to 195: still an estimate
], ids=["never analysed", "-1 edited", "0 edited", "edited"])
def test_what_postgresql_cannot_estimate_is_no_number(counts, estimate, modified, provider, said):
    layer = _Layer("", estimate=estimate, modified=modified)
    layer.dataProvider = lambda: types.SimpleNamespace(featureCount=lambda: provider)
    found = counts.exact_feature_count(layer)
    assert found == said and (found is None or isinstance(found, counts.Estimate))


def test_the_guess_of_the_planner_read_for_a_limit_is_marked_an_estimate(counts):
    """``features_to_read`` falls back on ``featureCount()`` when the filter is not read in time: for a table with
    estimated metadata, the guess of the planner, said « ≈ » in the messages of the charts (23/12/2026)."""
    found = counts.features_to_read(_Layer(_SPATIAL, estimate=40), 0)
    assert found == 40 and isinstance(found, counts.Estimate)
    assert type(counts.features_to_read(_Layer(_SPATIAL, estimated=False, estimate=40), 0)) is int


class _Limited:
    """The request of the ids, which stops at its limit."""

    def setLimit(self, limit):
        self.limit = limit
        return self


def _reads(layer, monkeypatch, counts):
    """``layer`` giving no more features than the request asks; how many it gave each time."""
    given = []

    def features(request):
        given.append(min(layer._features, getattr(request, "limit", layer._features)))
        return iter(range(given[-1]))
    layer.getFeatures = features
    monkeypatch.setattr(counts, "_ids_only", _Limited)
    return given


@pytest.mark.parametrize("features, guess, said", [
    (168_099, 125, 501),  # a guess too low let them all through: read as far as the limit, and one more
    (8, 1_000_000, 8),  # one too high refused the 8 features a filter keeps
    (500, 1, 500), (501, 1, 501), (0, 40, 0)])
@pytest.mark.parametrize("subset, name", [(_SPATIAL, "zone_pop"), (_SPATIAL, "zones_near"), ("", "zones_near")],
                         ids=["a filter", "a filtered view", "a view"])
def test_a_limit_does_not_trust_the_guess_of_the_planner(counts, server, monkeypatch, features, guess, said, subset,
                                                         name):
    """``count_up_to``: 125 told for a view of 168 099 features, and what the count alone kept under a limit was read
    whole on the main thread (graduated classes, a source kept in memory, the copy of a choice)."""
    layer = _of(name, subset=subset, features=features, estimate=guess)
    given = _reads(layer, monkeypatch, counts)
    assert counts.count_up_to(layer, 500) == said and given == [said]


def test_a_limit_takes_the_reltuples_over_it_and_reads_a_table_told_smaller(counts, server, monkeypatch):
    large = _of("zone_pop", features=2_000_000, estimate=1_900_000)
    given = _reads(large, monkeypatch, counts)
    told = counts.count_up_to(large, 500)
    assert told == 1_900_000 and isinstance(told, counts.Estimate) and given == [], "said « ≈ », nothing read"
    for estimate in (300, 0, -1):  # grown since it was analysed; never analysed (PostgreSQL 13 and before, 14)
        layer = _of("zone_pop", features=9000, estimate=estimate)
        given = _reads(layer, monkeypatch, counts)
        assert counts.count_up_to(layer, 500) == 501 and given == [501], estimate


def test_a_limit_keeps_the_count_of_what_qgis_counts(counts, monkeypatch):
    for layer in (_Layer(_SPATIAL, estimated=False, estimate=40), _Layer("", provider="memory", estimate=40)):
        given = _reads(layer, monkeypatch, counts)
        assert counts.count_up_to(layer, 10) == 40 and given == []
    gone = _Layer(_SPATIAL)

    def deleted(_request):
        raise RuntimeError("wrapped C/C++ object has been deleted")
    gone.getFeatures = deleted
    assert counts.count_up_to(gone, 10) == -1


def test_a_count_said_without_reading_is_no_guess(counts, server):
    """``told_count``, for the tooltip of the badge and the history: nothing is read for them."""
    table = _of("zone_pop", estimate=195)
    told = counts.told_count(table)
    assert told == 195 and isinstance(told, counts.Estimate)
    layers = [_of("zone_pop", subset=_SPATIAL, estimate=1), _of("zones_near", estimate=125)]
    assert [counts.told_count(layer) for layer in layers] == [None, None], "a filter, a view: the planner guesses"
    exact = _Layer(_SPATIAL, estimated=False, estimate=40)
    assert counts.told_count(exact) == 40 and type(counts.told_count(exact)) is int
    assert not any(layer.requests for layer in (table, exact, *layers))


def test_estimatedmetadata_is_read_whatever_its_case_and_quotes(counts):
    assert counts._estimated_postgres(_Layer(_SPATIAL))
    for written in ("estimatedmetadata='true'", "EstimatedMetadata=TRUE", "estimatedmetadata='1'"):
        layer = _Layer(_SPATIAL, estimated=False)
        layer.source = lambda written=written: _URI.format(estimated=written + " ")
        assert counts._estimated_postgres(layer), written
    layer = _Layer(_SPATIAL, estimated=False)
    layer.source = lambda: _URI.format(estimated="estimatedmetadata=false ")
    assert not counts._estimated_postgres(layer)
    assert not counts._estimated_postgres(_Layer(_SPATIAL, provider="ogr"))


def test_the_count_of_a_table_with_estimated_metadata_is_an_estimate_but_that_of_a_query(counts):
    """``reltuples`` without a filter, « Plan Rows » with one: what the panels say « ≈ » (23/12/2026). A layer of a SQL
    query is counted by ``count(*)`` (QgsPostgresProvider::featureCount), estimated metadata or not."""
    assert counts.estimated_count(_Layer("")) and counts.estimated_count(_Layer(_SPATIAL))
    assert not counts.estimated_count(_Layer("", estimated=False))
    assert not counts.estimated_count(_Layer("", provider="ogr"))
    for table in ('"(SELECT * FROM wyre.zone_pop)"', "(SELECT * FROM wyre.zone_pop)"):
        query = _Layer("")
        query.source = lambda table=table: f"dbname='wyre' key='id' estimatedmetadata=true table={table} (geom)"
        assert not counts.estimated_count(query), table
    broken = _Layer("")
    broken.source = lambda: (_ for _ in ()).throw(RuntimeError("deleted"))
    assert not counts.estimated_count(broken)


def test_the_table_of_the_source_and_what_is_before_it_tell_an_estimate(counts):
    """The filter (`` sql=``, written last) and a query may hold any text: a table filtered on ``x.table=(1)`` is no
    query, a text ``'estimatedmetadata=true'`` in a filter gives no estimated metadata, a query that says `` sql=`` is
    a query. QGIS takes a query only without a schema, between parentheses: ``"(odd)"."zones"`` and ``"(x"`` are
    tables."""
    assert counts.estimated_count(_Layer('"id" IN (SELECT id FROM x WHERE x.table=(1))'))
    assert not counts.estimated_count(_Layer("\"name\" = 'estimatedmetadata=true'", estimated=False))
    odd = _Layer("")
    odd.source = lambda: "dbname='wyre' key='id' estimatedmetadata=true table=\"(odd)\".\"zones\" (geom)"
    assert counts.estimated_count(odd)
    escaped = _Layer("")
    escaped.source = lambda: ("dbname='wyre' key='id' estimatedmetadata=true "
                              "table=\"(SELECT \\\"id\\\", geom FROM \\\"zones\\\")\" (geom)")
    assert not counts.estimated_count(escaped), escaped.source()
    for table, query in (("\"(SELECT * FROM logs WHERE msg LIKE '% sql=%')\"", True), ('"(x"', False)):
        layer = _Layer("")
        layer.source = lambda table=table: f"dbname='wyre' key='id' estimatedmetadata=true table={table} (geom)"
        assert counts.estimated_count(layer) is not query, table


class _Clock:
    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def test_past_the_budget_there_is_no_number_rather_than_the_estimate(counts, monkeypatch):
    monkeypatch.setattr(counts, "_clock", _Clock(0.3))  # past the budget of 1 s at the fourth look
    assert counts.exact_feature_count(_Layer(_SPATIAL, features=10_000)) is None
    assert counts.exact_feature_count(_Layer(_SPATIAL), budget=0) is None


def test_the_edits_not_saved_are_counted_as_the_layer_shows_them(counts):
    # The features of the layer, read through QGIS, hold its edit buffer: the count is that of the map
    assert counts.exact_feature_count(_Layer(_SPATIAL, modified=True, features=9)) == 9


def test_a_reading_that_fails_has_no_number(counts):
    layer = _Layer(_SPATIAL)

    def broken(_request):
        raise RuntimeError("the layer went away")
    layer.getFeatures = broken
    assert counts.exact_feature_count(layer) is None


class _Server:
    """The provider connection of QGIS to a server whose ``pg_class`` holds ``kinds``: {(schema, name): relkind}; None as
    the schema: those of the search path."""

    def __init__(self, **kinds):
        self.kinds, self.asked, self.down = {("wyre", name): kind for name, kind in kinds.items()}, [], False
        self.during = lambda: None  # what runs while it is asked

    def createConnection(self, _uri, _configuration):
        self.asked.append("")
        self.during()
        if self.down:
            raise RuntimeError("could not connect to server")
        return self

    def executeSql(self, statement):
        self.asked[-1] = statement
        name, schema = re.search(r"c\.relname = ('(?:[^']|'')*') AND (?:n\.nspname = ('(?:[^']|'')*')$|"
                                 r"pg_catalog\.pg_table_is_visible\(c\.oid\)$)", statement).groups()
        kind = self.kinds.get(tuple(part and part[1:-1].replace("''", "'") for part in (schema, name)))
        return [] if kind is None else [[kind]]


@pytest.fixture
def server(monkeypatch):
    found = _Server(zone_pop="r", zones_near="v", zones_kept="m")
    core = types.ModuleType("qgis.core")
    core.QgsProviderRegistry = types.SimpleNamespace(
        instance=lambda: types.SimpleNamespace(providerMetadata=lambda _key: found))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    return found


@pytest.fixture
def clock(counts, monkeypatch):
    found = types.SimpleNamespace(now=1000.0)
    monkeypatch.setattr(counts, "_clock", lambda: found.now)
    return found


def _of(name, schema="wyre", database="wyre", valid=True, **given):
    """A layer of the relation ``name`` of the server."""
    layer = _Layer(**given)
    source = layer.source
    layer.source = lambda: source().replace('"wyre"."zone_pop" (geom)', f'"{schema}"."{name}" (geom)')
    uri = types.SimpleNamespace(connectionInfo=lambda _expand: f"host=db dbname='{database}'", schema=lambda: schema,
                                table=lambda: name, uri=lambda _expand: layer.source())
    layer.dataProvider = lambda: types.SimpleNamespace(uri=lambda: uri, featureCount=lambda: layer._estimate)
    layer.isValid = lambda: valid
    return layer


def test_a_view_without_a_filter_says_no_number(counts, server):
    """2026-12-25: PostgreSQL keeps no number of rows for a view, QGIS says the « Plan Rows » of an ``EXPLAIN`` for it,
    filtered or not: 125 for the 168 099 features of a view with a spatial EXISTS. A « ≈ » does not excuse that."""
    view = _of("zones_near", estimate=125)
    assert counts.may_be_view(view) and counts.exact_feature_count(view) is None
    assert view.requests == [], "its features are not read: the wait for the first one has no bound"
    for name in ("zone_pop", "zones_kept"):  # a table, a materialized view: their reltuples
        layer = _of(name, estimate=195)
        assert not counts.may_be_view(layer), name
        found = counts.exact_feature_count(layer)
        assert found == 195 and isinstance(found, counts.Estimate), name


def test_a_view_with_a_filter_is_read_as_a_table_is(counts, server):
    view = _of("zones_near", subset=_SPATIAL)
    assert not counts.may_be_view(view) and counts.exact_feature_count(view) == 8
    assert server.asked == [], "read within its budget whatever it is"


def test_what_qgis_counts_by_count_is_not_asked_what_it_is(counts, server):
    query = _of("zones_near", estimate=200)
    query.source = lambda: "dbname='wyre' key='id' estimatedmetadata=true table=\"(SELECT * FROM wyre.a)\" (geom)"
    for layer in (_of("zones_near", estimated=False, estimate=200), query, _of("zones_near", provider="ogr")):
        assert not counts.may_be_view(layer)
    assert server.asked == []


def test_a_layer_that_is_not_valid_asks_nothing(counts, server):
    """A project opened with its server out of reach: a connection is not tried again on the thread of the interface,
    with its wait and its password window, for a layer QGIS gave up."""
    layer = _of("zones_near", estimate=0, valid=False)
    assert not counts.may_be_view(layer) and counts.exact_feature_count(layer) is None and server.asked == []


def test_the_server_is_asked_once_what_a_relation_is(counts, server):
    for _turn in range(3):
        assert counts.may_be_view(_of("zones_near")) and not counts.may_be_view(_of("zone_pop"))
    assert len(server.asked) == 2


def test_a_relation_is_told_by_its_database_and_its_schema(counts, server):
    server.kinds.update({(None, "zone_pop"): "v", ("city", "zones_near"): "r"})
    assert counts.may_be_view(_of("zones_near"))
    assert not counts.may_be_view(_of("zones_near", schema="city"))
    assert not counts.may_be_view(_of("zone_pop"))
    assert counts.may_be_view(_of("zone_pop", schema="")), "found by the search path of the connection"
    server.kinds["wyre", "zones_near"] = "r"
    assert not counts.may_be_view(_of("zones_near", database="other")), "another database"
    assert counts.may_be_view(_of("zones_near")) and len(server.asked) == 5


def test_a_server_that_does_not_answer_leaves_no_guess(counts, server, clock):
    """The panels ask twice a second: a server out of reach is tried once a minute, whatever the layers it holds. No
    number meanwhile, for the guess of the planner would be kept by who asked."""
    server.down = True
    view, table = _of("zones_near", estimate=125), _of("zone_pop", estimate=195)
    for _turn in range(3):
        assert counts.exact_feature_count(view) is None and counts.exact_feature_count(table) is None
    assert len(server.asked) == 1
    assert counts.exact_feature_count(_of("zone_pop", database="other")) is None and len(server.asked) == 2, \
        "another connection is tried for itself"
    server.down, clock.now = False, 1000.0 + counts.RETRY_AFTER
    assert counts.exact_feature_count(view) is None and counts.exact_feature_count(table) == 195
    server.down, clock.now = True, 1e9
    assert counts.exact_feature_count(view) is None and counts.exact_feature_count(table) == 195, "known by then"


def test_the_wait_for_a_server_out_of_reach_is_not_followed_by_another(counts, server, clock):
    server.down = True

    def wait():
        clock.now += 30.0
    server.during = wait
    assert counts.may_be_view(_of("zones_near")) and clock.now == 1030.0
    clock.now += counts.RETRY_AFTER - 1.0
    assert counts.may_be_view(_of("zones_near")) and len(server.asked) == 1, "a minute after its wait, not its start"
    assert counts.table_seconds() == 30.0, "not taken from the budget of the layers listed after it"


def test_the_server_is_not_asked_while_it_is_being_asked(counts, server, clock):
    """A password window runs the event loop, and the timer of the band with it, for as long as it stands open."""
    seen = []

    def window():
        clock.now += 5 * counts.RETRY_AFTER
        seen.append(counts.may_be_view(_of("zone_pop")))
    server.during = window
    assert not counts.may_be_view(_of("zone_pop")) and seen == [True] and len(server.asked) == 1


def test_a_relation_that_is_gone_does_not_silence_the_others(counts, server):
    assert not counts.may_be_view(_of("dropped", estimate=3))
    assert counts.may_be_view(_of("zones_near")) and not counts.may_be_view(_of("dropped")) and len(server.asked) == 2


def test_the_name_of_a_relation_is_quoted(counts, server):
    server.kinds = {("l'an", "it's \"new\""): "v"}
    assert counts.may_be_view(_of("it's \"new\"", schema="l'an"))
    assert "'it''s \"new\"'" in server.asked[0] and "'l''an'" in server.asked[0], server.asked[0]


def test_the_relations_kept_are_bounded(counts, server, monkeypatch):
    monkeypatch.setattr(counts, "VIEWS_KEPT", 5)
    for number in range(9):
        assert not counts.may_be_view(_of(f"t{number}"))
    assert len(counts._VIEWS) == 5


def test_the_guess_of_the_planner_for_a_view_still_limits_a_reading(counts, server):
    """A limit on the reads of the main thread needs a number: that of the planner, said « ≈ »."""
    found = counts.features_to_read(_of("zones_near", estimate=300_000))
    assert found == 300_000 and isinstance(found, counts.Estimate)
