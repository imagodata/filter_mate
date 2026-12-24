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
