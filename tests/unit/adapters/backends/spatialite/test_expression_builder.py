# -*- coding: utf-8 -*-
"""
Unit tests for Spatialite Expression Builder.

Tests the SpatialiteExpressionBuilder class for:
- Layer support detection (spatialite, geopackage)
- Expression building with predicates
- GeoPackage GeomFromGPB conversion
- Dynamic buffer fallback to OGR
- GeometryCollection fallback to OGR
- Source geometry SQL construction
- Geometric filter detection
- Empty/invalid inputs handling

All QGIS dependencies are mocked.

2026-10-28: the SQL generation lives in
filtermate_core.sql.spatialite.expression_builder (SpatialiteSqlBuilder, with
the real GeometricFilterPort); the module loaded here is the QGIS subclass.
Loaded under a stub ``filter_mate`` package, its core import falls back to the
top-level ``filtermate_core``: patches of the R-tree helpers target ``_core``.
The layer fixtures answer what a QGIS layer answers (provider geometry
column, URI, CRS authid).
"""
import sys
import types
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# Mock setup
# ---------------------------------------------------------------------------

def _ensure_spatialite_mocks():
    ROOT = "filter_mate"
    if ROOT not in sys.modules:
        fm = types.ModuleType(ROOT)
        fm.__path__ = []
        fm.__package__ = ROOT
        sys.modules[ROOT] = fm

    mocks = {
        f"{ROOT}.core": MagicMock(),
        f"{ROOT}.core.ports": MagicMock(),
        f"{ROOT}.infrastructure": MagicMock(),
        f"{ROOT}.infrastructure.database": MagicMock(),
        f"{ROOT}.infrastructure.database.sql_utils": MagicMock(),
        f"{ROOT}.adapters": MagicMock(),
        f"{ROOT}.adapters.backends": MagicMock(),
        f"{ROOT}.adapters.backends.spatialite": MagicMock(),
        f"{ROOT}.adapters.backends.spatialite.filter_executor": MagicMock(),
    }
    mocks[f"{ROOT}.infrastructure.database.sql_utils"].safe_set_subset_string = MagicMock(return_value=True)

    # Always overwrite -- other test files may have already registered other
    # objects for these module paths.
    for name, mock_obj in mocks.items():
        sys.modules[name] = mock_obj


_ensure_spatialite_mocks()

import importlib.util
import os

_builder_path = os.path.normpath(os.path.join(
    os.path.dirname(__file__),
    "..", "..", "..", "..", "..",
    "adapters", "backends", "spatialite", "expression_builder.py"
))

# Force-reload to pick up the freshly installed module stubs.
_mod_name = "filter_mate.adapters.backends.spatialite.expression_builder"
if _mod_name in sys.modules:
    del sys.modules[_mod_name]

_spec = importlib.util.spec_from_file_location(_mod_name, _builder_path)
_mod = importlib.util.module_from_spec(_spec)
_mod.__package__ = "filter_mate.adapters.backends.spatialite"
sys.modules[_mod_name] = _mod
_spec.loader.exec_module(_mod)

SpatialiteExpressionBuilder = _mod.SpatialiteExpressionBuilder
USE_OGR_FALLBACK = _mod.USE_OGR_FALLBACK
# The core module the builder really imported: ``filtermate_core`` from the repository root, or
# ``filter_mate.filtermate_core`` when the checkout itself is named ``filter_mate`` (CI), where the
# relative import succeeds. Patching the other copy would leave the builder unpatched.
_core = sys.modules[_mod.SpatialiteSqlBuilder.__module__]


# ===========================================================================
# Fixtures
# ===========================================================================

@pytest.fixture
def builder():
    return SpatialiteExpressionBuilder(task_params={
        "buffer_endcap_style": "round",
        # the source layer's CRS, as initialization_handler fills it
        "infos": {"layer_crs_authid": "EPSG:2154"},
    })


def _qgis_like(layer, source, authid="EPSG:2154"):
    """What a QGIS layer answers to the builder: provider column, URI, CRS."""
    layer.dataProvider.return_value.geometryColumn.return_value = ""
    layer.dataProvider.return_value.dataSourceUri.return_value = source
    layer.crs.return_value.isValid.return_value = True
    layer.crs.return_value.authid.return_value = authid
    return layer


@pytest.fixture
def mock_spatialite_layer():
    layer = MagicMock()
    layer.providerType.return_value = "spatialite"
    layer.source.return_value = "/tmp/test.sqlite"
    layer.isValid.return_value = True
    return _qgis_like(layer, "dbname='/tmp/test.sqlite' table=\"buildings\" (geom)")


@pytest.fixture
def mock_gpkg_layer():
    layer = MagicMock()
    layer.providerType.return_value = "ogr"
    layer.source.return_value = "/tmp/data.gpkg|layername=buildings"
    layer.isValid.return_value = True
    return _qgis_like(layer, "/tmp/data.gpkg|layername=buildings")


# ===========================================================================
# Tests -- supports_layer
# ===========================================================================

class TestSupportsLayer:
    def test_supports_spatialite(self, builder, mock_spatialite_layer):
        assert builder.supports_layer(mock_spatialite_layer) is True

    def test_supports_geopackage(self, builder, mock_gpkg_layer):
        assert builder.supports_layer(mock_gpkg_layer) is True

    def test_rejects_postgres(self, builder):
        layer = MagicMock()
        layer.providerType.return_value = "postgres"
        assert builder.supports_layer(layer) is False

    def test_rejects_none(self, builder):
        assert builder.supports_layer(None) is False

    def test_rejects_ogr_non_gpkg(self, builder):
        layer = MagicMock()
        layer.providerType.return_value = "ogr"
        layer.source.return_value = "/tmp/data.shp"
        assert builder.supports_layer(layer) is False


# ===========================================================================
# Tests -- get_backend_name
# ===========================================================================

class TestGetBackendName:
    def test_returns_spatialite(self, builder):
        assert builder.get_backend_name() == "Spatialite"


# ===========================================================================
# Tests -- build_expression
# ===========================================================================

class TestBuildExpression:
    def test_basic_intersects(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))",
        )
        assert "Intersects" in expr
        assert "GeomFromText" in expr
        assert "MakeValid" in expr

    def test_multiple_predicates_combined_with_or(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True, "within": True},
            source_geom="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))",
        )
        assert " OR " in expr

    def test_no_predicates_returns_no_results(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test"},
            predicates={},
            source_geom="POINT(0 0)",
        )
        assert expr == "1 = 0"

    def test_false_predicates_skipped(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": False, "within": False},
            source_geom="POINT(0 0)",
        )
        assert expr == "1 = 0"

    def test_dynamic_buffer_returns_ogr_fallback(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test"},
            predicates={"intersects": True},
            source_geom="POINT(0 0)",
            buffer_expression="if(homecount > 100, 50, 1)",
        )
        assert expr == USE_OGR_FALLBACK

    def test_geometry_collection_returns_ogr_fallback(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom="GEOMETRYCOLLECTION(POINT(0 0), LINESTRING(0 0, 1 1))",
        )
        assert expr == USE_OGR_FALLBACK

    def test_no_source_geom_returns_no_results(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test"},
            predicates={"intersects": True},
            source_geom=None,
        )
        assert expr == "1 = 0"

    def test_non_string_source_geom_returns_no_results(self, builder):
        expr = builder.build_expression(
            layer_props={"layer_name": "test"},
            predicates={"intersects": True},
            source_geom=12345,
        )
        assert expr == "1 = 0"

    def test_source_srid_kwarg_overrides_task_params(self, builder):
        # builder fixture has task_params["source_srid"] = 2154, but no
        # "layer" in layer_props means target_srid falls back to 4326.
        # Passing source_srid=4326 via kwargs must win over the stale
        # task_params-derived value, so no ST_Transform should be emitted.
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom="POINT(0 0)",
            source_srid=4326,
        )
        assert "ST_Transform" not in expr
        assert "4326" in expr

    def test_source_srid_falls_back_when_kwarg_missing(self, builder):
        # Without the kwarg, _get_source_srid() (task_params["source_srid"]
        # = 2154) must still be used, differing from the 4326 target and
        # triggering a transform.
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom="POINT(0 0)",
        )
        assert "ST_Transform" in expr
        assert "2154" in expr


# ===========================================================================
# Tests -- large source WKT (2026-10-16)
# ===========================================================================

def _long_linestring(min_chars):
    """A valid-looking MULTILINESTRING WKT of at least ``min_chars`` characters (and at most 30 more)."""
    pair = 26  # len("560000.500 6280000.250, ") + 2
    count = max(2, (min_chars - 19) // pair + 1)
    coords = ", ".join(f"{560000 + i * 0.5:.3f} {6280000 + (i % 7) * 0.25:.3f}" for i in range(count))
    wkt = f"MULTILINESTRING(({coords}))"
    while len(wkt) < min_chars:
        count += 1
        coords += f", {560000 + count * 0.5:.3f} 6280000.000"
        wkt = f"MULTILINESTRING(({coords}))"
    return wkt


class TestLargeSourceWkt:
    """The builder never generalizes the source; too large → OGR backend (exact)."""

    @pytest.fixture(autouse=True)
    def _json1(self, monkeypatch):
        # The OGR backend's long key lists need JSON1 in GDAL's SQLite.
        monkeypatch.setattr(_mod, "json1_available", lambda: True)

    def test_thresholds_are_consistent(self):
        assert _mod.SPATIALITE_WKT_STATIC_INLINE_LIMIT == 100_000
        assert _mod.SPATIALITE_WKT_INLINE_MAX_LENGTH == 1_000_000
        # A subset is evaluated by every count, extent and full-extent render.
        assert _mod.SPATIALITE_INLINE_BUDGET_SECONDS == 1.0
        assert not hasattr(SpatialiteExpressionBuilder, "_simplify_wkt")

    @pytest.mark.parametrize("predicate", ["crosses", "touches", "intersects"])
    def test_source_up_to_the_limit_is_inlined_untouched(self, builder, predicate):
        # No candidate count (no GeoPackage R-tree): the static 100 KB limit.
        wkt = _long_linestring(_mod.SPATIALITE_WKT_STATIC_INLINE_LIMIT - 1_000)
        assert len(wkt) <= _mod.SPATIALITE_WKT_STATIC_INLINE_LIMIT
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={predicate: True},
            source_geom=wkt,
        )
        assert expr != USE_OGR_FALLBACK
        assert f"ST_GeomFromText('{wkt}'" in expr

    @pytest.mark.parametrize("predicate", ["crosses", "intersects"])
    def test_source_above_static_limit_without_count_goes_to_ogr(self, builder, predicate):
        # The 236 KB Toulouse river network, target without an R-tree count.
        wkt = _long_linestring(236_398)
        assert len(wkt) > _mod.SPATIALITE_WKT_STATIC_INLINE_LIMIT
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={predicate: True},
            source_geom=wkt,
        )
        assert expr == USE_OGR_FALLBACK

    # 33.1 s: the Toulouse rivers; 16.7 s: the 87 KB Toulouse Metropole polygon on troncon_de_route.
    @pytest.mark.parametrize("cost, inlined", [(0.4, True), (0.99, True), (1.01, False), (16.7, False), (33.1, False)])
    def test_inline_decided_by_the_estimated_statement_cost(self, builder, monkeypatch, cost, inlined):
        monkeypatch.setattr(builder, "_inline_cost_seconds", lambda *args: cost)
        wkt = _long_linestring(236_398)
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"crosses": True},
            source_geom=wkt,
        )
        assert (expr != USE_OGR_FALLBACK) is inlined
        if inlined:
            assert f"ST_GeomFromText('{wkt}'" in expr

    def test_never_inlined_above_the_absolute_cap(self, builder, monkeypatch):
        monkeypatch.setattr(builder, "_inline_cost_seconds", lambda *args: 0.0)
        wkt = _long_linestring(_mod.SPATIALITE_WKT_INLINE_MAX_LENGTH + 10)
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom=wkt,
        )
        assert expr == USE_OGR_FALLBACK

    @pytest.mark.parametrize("predicates, windowed", [({"crosses": True}, True), ({"disjoint": True}, False)])
    def test_inline_cost_counts_the_rtree_candidates(self, builder, mock_gpkg_layer, monkeypatch, predicates, windowed):
        seen = []

        def _count(path, table, geom_column, bbox=None):
            seen.append((path, table, geom_column, bbox))
            return 100_000

        monkeypatch.setattr(_core, "gpkg_rtree_count", _count)
        monkeypatch.setattr(builder, "_source_bbox", lambda *args: (0.0, 0.0, 1.0, 1.0))
        wkt = _long_linestring(236_398)
        cost = builder._inline_cost_seconds(mock_gpkg_layer, "geom", wkt, 2154, 2154, None, predicates)
        assert seen == [("/tmp/data.gpkg", "buildings", "geom", (0.0, 0.0, 1.0, 1.0) if windowed else None)]
        # 100,000 candidates x 236 KB x 1.4 µs: about 33 s per statement.
        assert cost == pytest.approx(100_000 * len(wkt) / 1000 * _mod.SPATIALITE_INLINE_COST_US_PER_ROW_KB / 1e6)
        assert cost > _mod.SPATIALITE_INLINE_BUDGET_SECONDS

    def test_inline_cost_unknown_without_geopackage(self, builder, mock_spatialite_layer):
        assert builder._inline_cost_seconds(mock_spatialite_layer, "geom", "POINT(0 0)", 2154, 2154, None, {"crosses": True}) is None

    def test_gpkg_rtree_count(self, tmp_path):
        import sqlite3
        path = tmp_path / "t.gpkg"
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE gpkg_extensions (table_name, column_name, extension_name)")
        con.execute("INSERT INTO gpkg_extensions VALUES ('roads', 'geom', 'gpkg_rtree_index')")
        con.execute("CREATE VIRTUAL TABLE rtree_roads_geom USING rtree(id, minx, maxx, miny, maxy)")
        con.executemany("INSERT INTO rtree_roads_geom VALUES (?, ?, ?, ?, ?)",
                        [(i, i, i + 0.5, 0, 0.5) for i in range(100)])
        con.commit()
        con.close()
        _mod.clear_rtree_cache()
        assert _mod.gpkg_rtree_count(str(path), "roads", "geom") == 100
        assert _mod.gpkg_rtree_count(str(path), "roads", "geom", (10.0, 0.0, 19.9, 1.0)) == 10
        assert _mod.gpkg_rtree_count(str(path), "other", "geom") is None

    def test_gpkg_geometry_column(self, tmp_path):
        """2026-12-28: the column a GeoPackage names, an error when it cannot be read, never a guess."""
        import sqlite3
        path = tmp_path / "l'eau 50%.GPKG"
        con = sqlite3.connect(path, isolation_level=None)
        con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
        con.execute("INSERT INTO gpkg_geometry_columns VALUES ('roads', 'shape'), ('a=b', 'the_geom')")
        read = _core.gpkg_geometry_column
        assert read(f"{path}|layername=roads") == read(str(path)) == "shape"
        assert read(f"{path}|layername=a=b") == read(f"{path}|layername=roads", "a=b") == "the_geom"
        assert read(f"{path}|layername=other") == read(None) == read("/no/such.gpkg") == read(f"{tmp_path}/a.shp") == ""
        con.execute("BEGIN EXCLUSIVE")
        with pytest.raises(sqlite3.Error):
            read(str(path))
        con.close()

    @pytest.mark.parametrize("cost", [None, 16.7])
    def test_without_json1_the_source_stays_inline(self, builder, monkeypatch, cost):
        # 2026-10-17: the OGR backend could not write the key list (a plain
        # list that long freezes QGIS): slow but exact inline subset.
        monkeypatch.setattr(_mod, "json1_available", lambda: False)
        monkeypatch.setattr(builder, "_inline_cost_seconds", lambda *args: cost)
        warnings = []
        monkeypatch.setattr(builder, "log_warning", warnings.append)
        wkt = _long_linestring(236_398)
        expr = builder.build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"crosses": True},
            source_geom=wkt,
        )
        assert expr != USE_OGR_FALLBACK
        assert any("no JSON1" in w for w in warnings)

    def test_sql_buffer_doubles_the_estimate(self, builder, mock_gpkg_layer, monkeypatch):
        monkeypatch.setattr(_core, "gpkg_rtree_count", lambda *args: 100_000)
        monkeypatch.setattr(builder, "_source_bbox", lambda *args: (0.0, 0.0, 1.0, 1.0))
        wkt = _long_linestring(10_000)
        plain = builder._inline_cost_seconds(mock_gpkg_layer, "geom", wkt, 2154, 2154, None, {"intersects": True})
        buffered = builder._inline_cost_seconds(mock_gpkg_layer, "geom", wkt, 2154, 2154, 20.0, {"intersects": True})
        assert buffered == pytest.approx(plain * _mod.SPATIALITE_INLINE_SQL_BUFFER_FACTOR)

    def test_rtree_count_cache_is_bounded(self, tmp_path, monkeypatch):
        import sqlite3
        path = tmp_path / "t.gpkg"
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE gpkg_extensions (table_name, column_name, extension_name)")
        con.execute("INSERT INTO gpkg_extensions VALUES ('roads', 'geom', 'gpkg_rtree_index')")
        con.execute("CREATE VIRTUAL TABLE rtree_roads_geom USING rtree(id, minx, maxx, miny, maxy)")
        con.commit()
        con.close()
        _mod.clear_rtree_cache()
        for index in range(_mod.RTREE_COUNT_CACHE_MAX + 10):
            _mod.gpkg_rtree_count(str(path), "roads", "geom", (index, 0.0, index + 1.0, 1.0))
        assert len(_core._RTREE_COUNT_CACHE) <= _mod.RTREE_COUNT_CACHE_MAX

    def test_source_bbox_parsed_once_per_task(self, monkeypatch):
        # Builders are created per target layer but share the task (2026-10-17:
        # the memo hangs on the task, not on task_params = PROJECT_LAYERS).
        task = types.SimpleNamespace()
        task_params = {"buffer_endcap_style": "round", "source_srid": 2154, "_parent_task": task,
                       "_spatialite_source_bbox_cache": {"stale": 1}}
        calls = []

        def _compute(self, *args):
            calls.append(args)
            return (0.0, 0.0, 1.0, 1.0)

        monkeypatch.setattr(SpatialiteExpressionBuilder, "_compute_source_bbox", _compute)
        wkt = _long_linestring(50_000)
        for _target in range(17):
            bbox = SpatialiteExpressionBuilder(task_params)._source_bbox(wkt, 2154, 2154, None)
            assert bbox == (0.0, 0.0, 1.0, 1.0)
        assert len(calls) == 1
        # Another source (or buffer) is computed again and replaces it.
        SpatialiteExpressionBuilder(task_params)._source_bbox(wkt, 2154, 2154, 10.0)
        assert len(calls) == 2
        assert len(task._filtermate_task_caches["spatialite_source_bbox"]) == 1
        assert "_spatialite_source_bbox_cache" not in task_params


# ===========================================================================
# Tests -- GeoPackage detection
# ===========================================================================

class TestGeoPackageDetection:
    """2026-04-29: previously this class verified the spatialite builder
    wrapped the geometry column in ``GeomFromGPB("geom")`` for GeoPackage
    layers. The wrap was a silent no-op trap — QGIS's OGR provider already
    decodes GPKG blobs to real geometries by the time SQLite sees the
    WHERE clause, so re-decoding via ``GeomFromGPB`` returned NULL and the
    cascade silently dropped every distant feature. The expression now
    references the column directly and uses ``ST_*``-prefixed predicates
    so SQLite without an explicit SpatiaLite extension still parses it.
    """

    def test_geopackage_does_not_wrap_in_geomfromgpb(self, builder, mock_gpkg_layer):
        expr = builder.build_expression(
            layer_props={
                "layer_name": "test",
                "layer_geometry_field": "geom",
                "layer": mock_gpkg_layer,
            },
            predicates={"intersects": True},
            source_geom="POINT(0 0)",
        )
        assert "GeomFromGPB" not in expr
        # Bare column reference is the correct shape for both pure
        # SpatiaLite and GPKG-via-OGR — GDAL has already decoded the blob
        # by the time SQLite evaluates the predicate.
        assert '"geom"' in expr or 'ST_PointOnSurface("geom")' in expr

    def test_geopackage_uses_st_prefixed_predicate(self, builder, mock_gpkg_layer):
        expr = builder.build_expression(
            layer_props={
                "layer_name": "test",
                "layer_geometry_field": "geom",
                "layer": mock_gpkg_layer,
            },
            predicates={"intersects": True},
            source_geom="POINT(0 0)",
        )
        # ST_ prefix is required for GPKG via OGR when SpatiaLite extension
        # isn't loaded (which is the default GDAL configuration).
        assert "ST_Intersects" in expr


# ===========================================================================
# Tests -- _build_source_geometry_sql
# ===========================================================================

class TestBuildSourceGeometrySql:
    def test_basic_geometry(self, builder):
        sql = builder._build_source_geometry_sql(
            "POINT(0 0)", 2154, 2154, None, None
        )
        assert "GeomFromText" in sql
        assert "MakeValid" in sql
        assert "2154" in sql

    def test_with_crs_transform(self, builder):
        sql = builder._build_source_geometry_sql(
            "POINT(0 0)", 4326, 2154, None, None
        )
        assert "Transform" in sql
        assert "2154" in sql

    def test_with_buffer(self, builder):
        sql = builder._build_source_geometry_sql(
            "POINT(0 0)", 2154, 2154, 100, None
        )
        assert "Buffer" in sql
        assert "100" in sql

    def test_negative_buffer_wrapped_in_makevalid(self, builder):
        sql = builder._build_source_geometry_sql(
            "POINT(0 0)", 2154, 2154, -50, None
        )
        assert "Buffer" in sql
        assert "MakeValid" in sql

    def test_escapes_single_quotes(self, builder):
        wkt = "POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))"
        sql = builder._build_source_geometry_sql(wkt, 2154, 2154, None, None)
        # No single quote issues
        assert "GeomFromText" in sql


# ===========================================================================
# Tests -- PREDICATE_FUNCTIONS
# ===========================================================================

class TestPredicateFunctions:
    def test_all_standard_predicates(self, builder):
        expected = [
            "intersects", "contains", "within", "touches",
            "overlaps", "crosses", "disjoint", "equals",
        ]
        for pred in expected:
            assert pred in builder.PREDICATE_FUNCTIONS

    def test_spatialite_function_names(self, builder):
        # 2026-04-29: ST_-prefixed names are required for GPKG-via-OGR
        # compatibility (cf class docstring on PREDICATE_FUNCTIONS). The
        # OGC alias ``ST_*`` works on modern SpatiaLite (>= 4.0) and is
        # the only form GeoPackage's native SQL accepts.
        assert builder.PREDICATE_FUNCTIONS["intersects"] == "ST_Intersects"
        assert builder.PREDICATE_FUNCTIONS["contains"] == "ST_Contains"
        assert builder.PREDICATE_FUNCTIONS["within"] == "ST_Within"


# ===========================================================================
# Tests -- _is_geometric_filter
# ===========================================================================

class TestIsGeometricFilter:
    def test_detects_intersects(self, builder):
        assert builder._is_geometric_filter("Intersects(geom, ...)") is True

    def test_detects_geomfromtext(self, builder):
        assert builder._is_geometric_filter("GeomFromText('POINT(0 0)', 2154)") is True

    def test_detects_geomfromgpb(self, builder):
        assert builder._is_geometric_filter("GeomFromGPB(geom)") is True

    def test_detects_buffer(self, builder):
        assert builder._is_geometric_filter("Buffer(geom, 100)") is True

    def test_non_geometric(self, builder):
        assert builder._is_geometric_filter('"id" IN (1, 2, 3)') is False


# ===========================================================================
# Tests -- apply_filter
# ===========================================================================

class TestApplyFilter:
    def test_apply_empty_expression(self, builder, mock_spatialite_layer):
        result = builder.apply_filter(mock_spatialite_layer, "")
        assert result is False

    def test_apply_ogr_fallback_sentinel(self, builder, mock_spatialite_layer):
        result = builder.apply_filter(mock_spatialite_layer, USE_OGR_FALLBACK)
        assert result is False

    def test_apply_valid_expression(self, builder, mock_spatialite_layer):
        result = builder.apply_filter(
            mock_spatialite_layer,
            'Intersects("geom", GeomFromText(\'POINT(0 0)\', 2154))'
        )
        assert result is True

    def test_combine_with_existing_filter(self, builder, mock_spatialite_layer):
        result = builder.apply_filter(
            mock_spatialite_layer,
            'Intersects("geom", GeomFromText(\'POINT(0 0)\', 2154))',
            old_subset='"type" = \'highway\'',
            combine_operator="AND",
        )
        assert result is True


class TestApplyFilterQueueRouting:
    """2026-04-29 regression: spatialite cascade silently no-oped because
    `apply_filter` called `setSubsetString` straight from the QgsTask worker
    thread, which Qt rejects for layer subset changes (cf docstring of
    ``FilterEngineTask.queue_subset_request``).

    When the orchestrator wires a ``_subset_queue_callback`` into
    ``task_params``, ``apply_filter`` must use it instead of the synchronous
    path so the actual setSubsetString runs in `finished()` on the main
    thread. When no callback is wired (tests, public API direct use), the
    synchronous fallback stays.
    """

    def test_uses_queue_callback_when_present(self, mock_spatialite_layer):
        callback = MagicMock()
        builder = SpatialiteExpressionBuilder(task_params={
            "buffer_endcap_style": "round",
            "source_srid": 2154,
            "_subset_queue_callback": callback,
        })

        expr = "Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154))"
        result = builder.apply_filter(mock_spatialite_layer, expr)

        assert result is True
        callback.assert_called_once_with(mock_spatialite_layer, expr)

    def test_queue_callback_receives_combined_expression(self, mock_spatialite_layer):
        # When old_subset is present, the queued payload must be the COMBINED
        # final expression (so the main-thread apply preserves the user's
        # attribute filter), not the raw geometric clause.
        callback = MagicMock()
        builder = SpatialiteExpressionBuilder(task_params={
            "_subset_queue_callback": callback,
        })

        expr = "Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154))"
        result = builder.apply_filter(
            mock_spatialite_layer,
            expr,
            old_subset='"type" = \'highway\'',
            combine_operator="AND",
        )

        assert result is True
        # Combined shape: ({old}) AND ({new})
        called_layer, called_expr = callback.call_args.args
        assert called_layer is mock_spatialite_layer
        assert "Intersects" in called_expr
        assert '"type"' in called_expr
        assert " AND " in called_expr

    def test_falls_back_to_direct_when_callback_missing(self, builder, mock_spatialite_layer):
        # Existing behaviour: builder fixture has no _subset_queue_callback
        # in task_params, so apply_filter must keep using safe_set_subset_string
        # synchronously and return its result.
        result = builder.apply_filter(
            mock_spatialite_layer,
            "Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154))",
        )
        assert result is True  # safe_set_subset_string mock returns True

    def test_callback_not_invoked_for_empty_expression(self, mock_spatialite_layer):
        # The empty-expression early return must come first — never queue
        # an empty payload as that would be indistinguishable from a clear
        # operation in `task_completion_handler` and risk silent unfilters.
        callback = MagicMock()
        builder = SpatialiteExpressionBuilder(task_params={
            "_subset_queue_callback": callback,
        })

        result = builder.apply_filter(mock_spatialite_layer, "")

        assert result is False
        callback.assert_not_called()

    def test_callback_not_invoked_for_ogr_fallback_sentinel(self, mock_spatialite_layer):
        # The OGR-fallback sentinel must short-circuit before queueing —
        # the orchestrator inspects the False return to switch backends.
        callback = MagicMock()
        builder = SpatialiteExpressionBuilder(task_params={
            "_subset_queue_callback": callback,
        })

        result = builder.apply_filter(mock_spatialite_layer, USE_OGR_FALLBACK)

        assert result is False
        callback.assert_not_called()


class TestAndNotAfterASpatialFilter:
    """2026-11-12 (user decision): under AND and OR the previous spatial filter is combined, not replaced.

    2026-12-17: under AND NOT too: the new selection is taken out of what the layer shows (the builder wrote
    NOT (new), and before 2026-11-12 the new selection itself)."""

    @pytest.mark.parametrize("operator, expected", [
        ("AND NOT", "(NOT ( Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154)) )) "
                    "AND NOT (ST_Intersects(\"geom\", X))"),
        ("AND", "(NOT ( Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154)) )) AND (ST_Intersects(\"geom\", X))"),
        ("OR", "(NOT ( Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154)) )) OR (ST_Intersects(\"geom\", X))"),
    ])
    def test_combined_spatial_filter(self, mock_spatialite_layer, operator, expected):
        callback = MagicMock()
        builder = SpatialiteExpressionBuilder(task_params={"_subset_queue_callback": callback})
        old = "NOT ( Intersects(\"geom\", GeomFromText('POINT(0 0)', 2154)) )"
        assert builder.apply_filter(mock_spatialite_layer, 'ST_Intersects("geom", X)', old, operator) is True
        assert callback.call_args.args[1] == expected


# ===========================================================================
# 2026-09-13: buffer already applied to the source WKT by the executor
# ===========================================================================

class TestBufferAppliedInWkt:
    def _builder(self, applied):
        return SpatialiteExpressionBuilder(task_params={
            "buffer_endcap_style": "round",
            "source_srid": 2154,
            "infos": {"buffer_state": {"has_buffer": True, "buffer_value": 20.0, "applied_in_wkt": applied}},
        })

    def test_no_st_buffer_when_wkt_is_pre_buffered(self):
        expr = self._builder(True).build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))",
            buffer_value=20.0,
        )
        assert "Intersects" in expr
        assert "ST_Buffer" not in expr

    def test_st_buffer_kept_when_wkt_is_raw(self):
        expr = self._builder(False).build_expression(
            layer_props={"layer_name": "test", "layer_geometry_field": "geom"},
            predicates={"intersects": True},
            source_geom="POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))",
            buffer_value=20.0,
        )
        assert "ST_Buffer(" in expr
        assert "20.0" in expr
