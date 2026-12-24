# -*- coding: utf-8 -*-
"""BBOX in the native engine: the box of the target meets the box of ONE source element.

PostgreSQL writes it row by row with the index operator (``target && __source.geom`` inside EXISTS): never against
one geometry holding several elements (a WKT literal, a union), whose box also covers what lies between them.
SpatiaLite and GeoPackage inline one dissolved WKT of the source: they hand BBOX to the OGR backend, which reads
the source element by element (tests/unit/adapters/backends/ogr/test_source_union_semantics.py).
"""
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from filtermate_core.domain.filter_options import BBOX, native_predicate_names
from filtermate_core.sql.postgresql.expression_builder import PostgreSQLSqlBuilder
from filtermate_core.sql.postgresql.filter_chain_optimizer import FilterChainContext, FilterChainOptimizer
from filtermate_core.sql.spatialite.expression_builder import SpatialiteSqlBuilder, USE_OGR_FALLBACK

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]


# ---------------------------------------------------------------------------
# The tables of the task
# ---------------------------------------------------------------------------

def test_the_native_names_come_from_the_catalog():
    names = native_predicate_names()
    assert names["BBOX"] == "BBOX" and names["bbox"] == "BBOX"
    assert names["Are within"] == "ST_Within" and names["within"] == "ST_Within"
    assert names["Intersect"] == "ST_Intersects" and names["covers"] == "ST_Covers"


def test_the_filter_task_reads_the_catalog():
    source = (ROOT / "core" / "tasks" / "filter_task.py").read_text(encoding="utf-8")
    assert "self.predicates = native_predicate_names()" in source
    assert '"Intersect": "ST_Intersects"' not in source


def test_bbox_reaches_the_sql_backends_and_has_no_processing_code(monkeypatch):
    from core.tasks.initialization_handler import InitializationHandler
    # The handler logs to the QGIS message log: its own mocks, whatever an earlier test module left in qgis.core.
    for name in ("QgsMessageLog", "Qgis"):
        monkeypatch.setattr(sys.modules["qgis.core"], name, MagicMock(), raising=False)
    result = InitializationHandler().initialize_current_predicates(
        task_parameters={"filtering": {"geometric_predicates": ["BBOX", "Are within"]}},
        predicates_map=native_predicate_names(),
    )
    assert result["current_predicates"] == {"BBOX": "BBOX", "ST_Within": "ST_Within"}
    assert result["numeric_predicates"] == {6: "ST_Within"}  # native:selectbylocation has no test of the boxes


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------

_URI = ("dbname='gis' host=nowhere.invalid port=1 key='fid' srid=2154 type=MultiPolygon "
        "table=\"public\".\"roads\" (geom) sql=")


class _Crs:
    def __init__(self, srid):
        self._srid = srid

    def postgisSrid(self):
        return self._srid


class _Provider:
    def __init__(self, uri, srid):
        self._uri, self._crs = uri, _Crs(srid)

    def dataSourceUri(self):
        return self._uri

    def crs(self):
        return self._crs

    def geometryColumn(self):
        return ''


class _PgLayer:
    def __init__(self, uri=_URI, srid=2154):
        self._provider = _Provider(uri, srid)

    def dataProvider(self):
        return self._provider

    def crs(self):
        return self._provider.crs()

    def name(self):
        return 'target'


class _PgBuilder(PostgreSQLSqlBuilder):
    def supports_layer(self, layer):
        return True

    def apply_filter(self, layer, expression, old_subset=None, combine_operator=None):
        return True


TABLE_SOURCE = {'source_geom': '"ref"."src"."geom"', 'source_filter': '"fid" IN (1, 2)', 'source_table_name': 'src',
                'source_feature_count': 2}
WKT_SOURCE = {'source_wkt': 'POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))', 'source_srid': 2154}


def _pg(predicates, buffer_value=None, use_centroids=False, endcap='round', **source):
    builder = _PgBuilder({
        'buffer_endcap_style': endcap, 'buffer_segments': 5, 'centroid_mode': 'point_on_surface',
        'infos': {'layer_crs_authid': 'EPSG:2154'}, 'task': {'session_id': 'sess01'},
    })
    props = {'layer': _PgLayer(), 'layer_name': 'target', 'layer_schema': 'public',
             'layer_table_name': 'fallback_t', 'layer_geometry_field': 'fallback_g'}
    source = dict(source or TABLE_SOURCE)
    return builder.build_expression(
        layer_props=props, predicates=predicates, source_geom=source.pop('source_geom', None),
        buffer_value=buffer_value, buffer_expression=None, source_filter=source.pop('source_filter', None),
        use_centroids=use_centroids, **source)


class TestPostgis:
    def test_bbox_is_the_index_operator_row_by_row(self):
        sql = _pg({BBOX: BBOX})
        assert 'EXISTS (SELECT 1 FROM "ref"."src" AS __source WHERE ("roads"."geom" && __source."geom")' in sql
        assert '("fid" IN (1, 2))' in sql
        assert 'BBOX(' not in sql and 'ST_Intersects' not in sql

    def test_bbox_never_merges_the_source(self):
        for buffer_value in (None, 20.0, -5.0):
            assert not re.search(r'ST_Union\(', _pg({BBOX: BBOX}, buffer_value=buffer_value), re.IGNORECASE)

    def test_a_round_buffer_grows_the_box_of_the_element(self):
        sql = _pg({BBOX: BBOX}, buffer_value=20.0)
        assert '("roads"."geom" && ST_Expand(__source."geom", 20.0))' in sql
        assert 'ST_Buffer' not in sql

    def test_a_flat_buffer_is_computed_for_its_box(self):
        sql = _pg({BBOX: BBOX}, buffer_value=20.0, endcap='flat')
        assert '''("roads"."geom" && ST_Buffer(__source."geom", 20.0, 'quad_segs=5 endcap=flat'))''' in sql

    def test_an_erosion_is_computed_for_its_box_element_by_element(self):
        sql = _pg({BBOX: BBOX}, buffer_value=-5.0)
        assert 'EXISTS (SELECT 1 FROM "ref"."src" AS __source WHERE ("roads"."geom" && ' in sql
        assert '''ST_Buffer(__source."geom", -5.0, 'quad_segs=5')''' in sql

    def test_centroids_test_the_point_and_keep_the_index(self):
        sql = _pg({BBOX: BBOX}, use_centroids=True)
        assert ('("roads"."geom" && __source."geom" AND '
                '(ST_PointOnSurface("roads"."geom") && __source."geom"))') in sql

    def test_bbox_or_another_predicate(self):
        sql = _pg({BBOX: BBOX, 'ST_Touches': 'ST_Touches'})
        assert sql.startswith('(') and ' OR ' in sql
        assert '("roads"."geom" && __source."geom")' in sql and 'ST_Touches("roads"."geom", ' in sql

    def test_a_small_source_is_not_inlined_as_one_wkt_for_bbox(self):
        """The WKT of several elements has the box of their union: Intersect inlines it, BBOX reads the rows."""
        both = dict(TABLE_SOURCE, **WKT_SOURCE)
        assert 'ST_GeomFromText' in _pg({'ST_Intersects': 'ST_Intersects'}, **both)
        sql = _pg({BBOX: BBOX}, **both)
        assert 'ST_GeomFromText' not in sql and '("roads"."geom" && __source."geom")' in sql

    def test_a_source_that_is_only_a_wkt_goes_to_the_ogr_backend(self):
        only_wkt = dict(WKT_SOURCE, source_feature_count=3)
        assert 'ST_GeomFromText' in _pg({'ST_Intersects': 'ST_Intersects'}, **only_wkt)
        assert _pg({BBOX: BBOX}, **only_wkt) is None

    def test_a_bbox_subset_reads_as_a_geometric_filter(self):
        builder = _PgBuilder({})
        assert builder._is_geometric_filter(_pg({BBOX: BBOX}))

    def test_the_chain_of_exists_writes_bbox_with_the_operator(self):
        context = FilterChainContext(
            source_schema='ref', source_table='src', source_geom_column='geom',
            spatial_filters=[{'table': 'zone', 'schema': 'ref', 'geom_column': 'geom', 'buffer': 5.0}])
        sql = FilterChainOptimizer(None, 'sess01')._build_exists_chain(context, 'ducts', 'geom', BBOX)
        assert '''("ducts"."geom" && ST_Buffer(__source."geom", 5.0, 'quad_segs=8'))''' in sql

    def test_the_chain_of_exists_draws_its_buffers_with_the_segments_of_the_panel(self):
        """These queries wrote « quad_segs=5 » whatever the panel said (audit of 23/12/2026, B3)."""
        filters = [{'table': 'zone', 'schema': 'ref', 'geom_column': 'geom', 'buffer': 5.0}]
        said = FilterChainContext(source_schema='ref', source_table='src', source_geom_column='geom',
                                  spatial_filters=filters, buffer_segments=12)
        optimizer = FilterChainOptimizer(None, 'sess01')
        assert "'quad_segs=12'" in optimizer._build_exists_chain(said, 'ducts', 'geom', BBOX)
        unsaid = FilterChainContext(source_schema='ref', source_table='src', source_geom_column='geom',
                                    spatial_filters=filters, buffer_segments=0)
        assert "'quad_segs=8'" in optimizer._build_exists_chain(unsaid, 'ducts', 'geom', BBOX)
        # another geometry, another view: the hash that names it tells them apart
        other = FilterChainContext(source_schema='ref', source_table='src', source_geom_column='geom',
                                   spatial_filters=filters)
        assert optimizer._hash_filter_chain(said) != optimizer._hash_filter_chain(other)


# ---------------------------------------------------------------------------
# SpatiaLite / GeoPackage
# ---------------------------------------------------------------------------

class _SlCrs:
    def isValid(self):
        return True

    def authid(self):
        return 'EPSG:2154'


class _SlProvider:
    def dataSourceUri(self):
        return "dbname='/tmp/x.sqlite' table=\"roads\" (geometry)"

    def geometryColumn(self):
        return ''


class _SlLayer:
    def providerType(self):
        return 'spatialite'

    def source(self):
        return "dbname='/tmp/x.sqlite' table=\"roads\" (geometry)"

    def dataProvider(self):
        return _SlProvider()

    def crs(self):
        return _SlCrs()

    def name(self):
        return 'target'


class _SlBuilder(SpatialiteSqlBuilder):
    def supports_layer(self, layer):
        return True

    def apply_filter(self, layer, expression, old_subset=None, combine_operator=None):
        return True

    def _json1_available(self):
        return True


def _spatialite(predicates):
    builder = _SlBuilder({'buffer_endcap_style': 'round', 'centroid_mode': 'point_on_surface',
                          'infos': {'layer_crs_authid': 'EPSG:2154', 'buffer_state': {'applied_in_wkt': False}}})
    return builder.build_expression(
        layer_props={'layer': _SlLayer(), 'layer_name': 'target', 'layer_geometry_field': 'geom'},
        predicates=predicates, source_geom='MULTIPOLYGON(((0 0,1 0,1 1,0 1,0 0)),((10 0,11 0,11 1,10 1,10 0)))',
        buffer_value=None, buffer_expression=None, use_centroids=False, source_srid=2154)


class TestSpatialite:
    def test_the_other_predicates_are_inlined(self):
        assert _spatialite({'ST_Intersects': True}).startswith('ST_Intersects(')

    @pytest.mark.parametrize('predicates', [
        {BBOX: True}, {'bbox': True}, {BBOX: True, 'ST_Intersects': True},
    ])
    def test_bbox_is_handed_to_the_ogr_backend(self, predicates):
        """The inlined source is one dissolved WKT: its box is the box of the union, which BBOX never uses."""
        assert _spatialite(predicates) == USE_OGR_FALLBACK

    def test_a_predicate_left_unchecked_changes_nothing(self):
        assert _spatialite({BBOX: False, 'ST_Intersects': True}).startswith('ST_Intersects(')


# ---------------------------------------------------------------------------
# Every SQL predicate is written by the catalog
# ---------------------------------------------------------------------------

def test_no_sql_predicate_is_written_outside_the_catalog():
    pattern = re.compile(r"\{(predicate|pred|predicate_func|spatial_predicate|postgis_predicate|test_func)\}\(")
    found = []
    for folder in ("adapters", "core", "filtermate_core"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line):
                    found.append(f"{path.relative_to(ROOT)}:{number}")
    assert found == []
