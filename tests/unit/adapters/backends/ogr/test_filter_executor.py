# -*- coding: utf-8 -*-
"""
Unit tests for OGR Filter Executor.

Tests the pure functions in ogr/filter_executor.py:
- format_ogr_pk_values(): PK value formatting for SQL
- normalize_column_names_for_ogr(): Case normalization
- build_ogr_simple_filter(): IN clause construction
- combine_ogr_filters(): Filter combination with AND/OR/NOT
- register_temp_layer() / cleanup_ogr_temp_layers(): Registry
- build_ogr_filter_from_selection(): Selection-based filter
- apply_ogr_subset(): Thread-safe subset application
- execute_reset_action_ogr(): Reset to no filter
- execute_unfilter_action_ogr(): Restore previous filter

All QGIS dependencies are mocked.
"""
import sys
import types
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# Mock setup
# ---------------------------------------------------------------------------

def _ensure_ogr_mocks():
    ROOT = "filter_mate"
    if ROOT not in sys.modules:
        fm = types.ModuleType(ROOT)
        fm.__path__ = []
        fm.__package__ = ROOT
        sys.modules[ROOT] = fm

    mocks = {
        f"{ROOT}.core": MagicMock(),
        f"{ROOT}.core.geometry": MagicMock(),
        f"{ROOT}.core.geometry.geometry_safety": MagicMock(),
        f"{ROOT}.infrastructure": MagicMock(),
        f"{ROOT}.infrastructure.database": MagicMock(),
        f"{ROOT}.infrastructure.database.sql_utils": MagicMock(),
        f"{ROOT}.adapters": MagicMock(),
        f"{ROOT}.adapters.backends": MagicMock(),
        f"{ROOT}.adapters.backends.ogr": MagicMock(),
    }
    mocks[f"{ROOT}.infrastructure.database.sql_utils"].safe_set_subset_string = MagicMock(return_value=True)

    for name, mock_obj in mocks.items():
        if name not in sys.modules:
            sys.modules[name] = mock_obj


_ensure_ogr_mocks()

import importlib.util
import os

_executor_path = os.path.normpath(os.path.join(
    os.path.dirname(__file__),
    "..", "..", "..", "..", "..",
    "adapters", "backends", "ogr", "filter_executor.py"
))

_spec = importlib.util.spec_from_file_location(
    "filter_mate.adapters.backends.ogr.filter_executor",
    _executor_path,
)
_mod = importlib.util.module_from_spec(_spec)
_mod.__package__ = "filter_mate.adapters.backends.ogr"
sys.modules[_mod.__name__] = _mod
_spec.loader.exec_module(_mod)

format_ogr_pk_values = _mod.format_ogr_pk_values
normalize_column_names_for_ogr = _mod.normalize_column_names_for_ogr
build_ogr_simple_filter = _mod.build_ogr_simple_filter
combine_ogr_filters = _mod.combine_ogr_filters
register_temp_layer = _mod.register_temp_layer
apply_ogr_subset = _mod.apply_ogr_subset
execute_reset_action_ogr = _mod.execute_reset_action_ogr
execute_unfilter_action_ogr = _mod.execute_unfilter_action_ogr
OGRSourceContext = _mod.OGRSourceContext
validate_task_features = _mod.validate_task_features
determine_source_mode = _mod.determine_source_mode

# Reset the temp layer registry between test runs
_temp_registry = _mod._temp_layer_registry


# ===========================================================================
# Fixtures
# ===========================================================================

@pytest.fixture(autouse=True)
def clear_temp_registry():
    """Clear the temp layer registry before each test."""
    _mod._temp_layer_registry.clear()
    yield
    _mod._temp_layer_registry.clear()


# ===========================================================================
# Tests -- format_ogr_pk_values
# ===========================================================================

class TestFormatOgrPkValues:
    def test_numeric_values(self):
        result = format_ogr_pk_values([1, 2, 3], is_numeric=True)
        assert result == "1, 2, 3"

    def test_string_values(self):
        result = format_ogr_pk_values(["a", "b", "c"], is_numeric=False)
        assert result == "'a', 'b', 'c'"

    def test_string_values_with_quotes(self):
        result = format_ogr_pk_values(["it's", "John's"], is_numeric=False)
        assert "'it''s'" in result
        assert "'John''s'" in result

    def test_empty_values(self):
        assert format_ogr_pk_values([], is_numeric=True) == ""
        assert format_ogr_pk_values([], is_numeric=False) == ""

    def test_single_value(self):
        assert format_ogr_pk_values([42], is_numeric=True) == "42"
        assert format_ogr_pk_values(["x"], is_numeric=False) == "'x'"


# ===========================================================================
# Tests -- normalize_column_names_for_ogr
# ===========================================================================

class TestNormalizeColumnNames:
    def test_fixes_case_mismatch(self):
        expr = '"NAME" = \'foo\''
        result = normalize_column_names_for_ogr(expr, ["name", "id"])
        assert '"name"' in result

    def test_preserves_correct_case(self):
        expr = '"name" = \'foo\''
        result = normalize_column_names_for_ogr(expr, ["name", "id"])
        assert '"name"' in result

    def test_no_change_for_unknown_column(self):
        expr = '"unknown_col" = 1'
        result = normalize_column_names_for_ogr(expr, ["name", "id"])
        assert '"unknown_col"' in result

    def test_empty_expression(self):
        assert normalize_column_names_for_ogr("", ["name"]) == ""

    def test_empty_field_names(self):
        expr = '"name" = 1'
        assert normalize_column_names_for_ogr(expr, []) == expr

    def test_multiple_columns_fixed(self):
        expr = '"NAME" = \'foo\' AND "ID" > 10'
        result = normalize_column_names_for_ogr(expr, ["name", "id"])
        assert '"name"' in result
        assert '"id"' in result


# ===========================================================================
# Tests -- build_ogr_simple_filter
# ===========================================================================

class TestBuildOgrSimpleFilter:
    def test_numeric_filter(self):
        result = build_ogr_simple_filter("id", [1, 2, 3], is_numeric=True)
        assert result == '"id" IN (1, 2, 3)'

    def test_string_filter(self):
        result = build_ogr_simple_filter("code", ["A", "B"], is_numeric=False)
        assert result == '"code" IN (\'A\', \'B\')'

    def test_empty_ids(self):
        assert build_ogr_simple_filter("id", [], is_numeric=True) == ""

    def test_single_id(self):
        assert build_ogr_simple_filter('a"b', [42], is_numeric=True) == '"a""b" IN (42)'  # 2026-12-28
        result = build_ogr_simple_filter("fid", [42], is_numeric=True)
        assert result == '"fid" IN (42)'


# ===========================================================================
# Tests -- combine_ogr_filters
# ===========================================================================

class TestCombineOgrFilters:
    def test_and_combination(self):
        result = combine_ogr_filters('"a" = 1', '"b" = 2', "AND")
        assert result == '("a" = 1) AND ("b" = 2)'

    def test_or_combination(self):
        result = combine_ogr_filters('"a" = 1', '"b" = 2', "OR")
        assert result == '("a" = 1) OR ("b" = 2)'

    def test_not_combination(self):
        result = combine_ogr_filters('"a" = 1', '"b" = 2', "NOT")
        assert result == '("a" = 1) AND NOT ("b" = 2)'

    def test_empty_existing_filter(self):
        result = combine_ogr_filters("", '"b" = 2', "AND")
        assert result == '"b" = 2'

    def test_empty_new_filter(self):
        result = combine_ogr_filters('"a" = 1', "", "AND")
        assert result == '"a" = 1'

    def test_case_insensitive_operator(self):
        result = combine_ogr_filters('"a" = 1', '"b" = 2', "and")
        assert "AND" in result


# ===========================================================================
# Tests -- register_temp_layer
# ===========================================================================

class TestRegisterTempLayer:
    def test_registers_layer_id(self):
        register_temp_layer("layer_123")
        assert "layer_123" in _mod._temp_layer_registry

    def test_no_duplicate_registration(self):
        register_temp_layer("layer_123")
        register_temp_layer("layer_123")
        assert _mod._temp_layer_registry.count("layer_123") == 1

    def test_multiple_layers(self):
        register_temp_layer("layer_1")
        register_temp_layer("layer_2")
        assert len(_mod._temp_layer_registry) == 2


# ===========================================================================
# Tests -- apply_ogr_subset
# ===========================================================================

class TestApplyOgrSubset:
    def test_direct_application(self):
        layer = MagicMock()
        layer.setSubsetString.return_value = True
        result = apply_ogr_subset(layer, '"id" > 10')
        assert result is True
        layer.setSubsetString.assert_called_once_with('"id" > 10')

    def test_queued_application(self):
        layer = MagicMock()
        queue_func = MagicMock()
        result = apply_ogr_subset(layer, '"id" > 10', queue_subset_func=queue_func)
        assert result is True
        queue_func.assert_called_once_with(layer, '"id" > 10')

    def test_direct_application_error(self):
        layer = MagicMock()
        layer.setSubsetString.side_effect = Exception("OGR error")
        result = apply_ogr_subset(layer, '"id" > 10')
        assert result is False


# ===========================================================================
# Tests -- execute_reset_action_ogr
# ===========================================================================

class TestExecuteResetActionOgr:
    def test_resets_direct(self):
        layer = MagicMock()
        layer.name.return_value = "test"
        result = execute_reset_action_ogr(layer, cleanup_temp_layers=False)
        assert result is True
        layer.setSubsetString.assert_called_once_with("")

    def test_resets_queued(self):
        layer = MagicMock()
        layer.name.return_value = "test"
        queue_func = MagicMock()
        result = execute_reset_action_ogr(layer, queue_subset_func=queue_func, cleanup_temp_layers=False)
        assert result is True
        queue_func.assert_called_once_with(layer, "")

    def test_returns_false_on_error(self):
        layer = MagicMock()
        layer.name.side_effect = Exception("error")
        layer.setSubsetString.side_effect = Exception("error")
        result = execute_reset_action_ogr(layer, cleanup_temp_layers=False)
        assert result is False


# ===========================================================================
# Tests -- execute_unfilter_action_ogr
# ===========================================================================

class TestExecuteUnfilterActionOgr:
    def test_restores_previous_subset(self):
        layer = MagicMock()
        layer.name.return_value = "test"
        result = execute_unfilter_action_ogr(layer, previous_subset='"id" > 5')
        assert result is True
        layer.setSubsetString.assert_called_once_with('"id" > 5')

    def test_clears_when_no_previous(self):
        layer = MagicMock()
        layer.name.return_value = "test"
        result = execute_unfilter_action_ogr(layer, previous_subset=None)
        assert result is True
        layer.setSubsetString.assert_called_once_with("")

    def test_queued_mode(self):
        layer = MagicMock()
        layer.name.return_value = "test"
        queue_func = MagicMock()
        result = execute_unfilter_action_ogr(
            layer, previous_subset='"x" = 1', queue_subset_func=queue_func
        )
        assert result is True
        queue_func.assert_called_once_with(layer, '"x" = 1')


# ===========================================================================
# Tests -- OGRSourceContext
# ===========================================================================

class TestOGRSourceContext:
    def test_default_values(self):
        ctx = OGRSourceContext()
        assert ctx.source_layer is None
        assert ctx.has_to_reproject_source_layer is False
        assert ctx.param_use_centroids_source_layer is False
        assert ctx.task_parameters == {}

    def test_custom_values(self):
        layer = MagicMock()
        ctx = OGRSourceContext(
            source_layer=layer,
            has_to_reproject_source_layer=True,
            param_use_centroids_source_layer=True,
        )
        assert ctx.source_layer is layer
        assert ctx.has_to_reproject_source_layer is True


# ===========================================================================
# Tests -- validate_task_features
# ===========================================================================

class TestValidateTaskFeatures:
    def test_filters_none_and_empty(self):
        features = [None, "", MagicMock(hasGeometry=MagicMock(return_value=False))]
        valid, invalid, recovered = validate_task_features(features)
        assert len(valid) == 0
        assert invalid >= 1

    def test_valid_features_pass(self):
        feat = MagicMock()
        feat.hasGeometry.return_value = True
        geom = MagicMock()
        geom.isEmpty.return_value = False
        feat.geometry.return_value = geom
        valid, invalid, _ = validate_task_features([feat])
        assert len(valid) == 1
        assert invalid == 0

    def test_cancel_check(self):
        """Test that cancellation stops processing.

        The implementation checks at i > 0 and i % 100 == 0, so with 300
        features: first check at i=100 (returns False), second at i=200
        (returns True -> break).  We expect ~200 valid features, well
        below 300.
        """
        features = [MagicMock() for _ in range(300)]
        for f in features:
            f.hasGeometry.return_value = True
            g = MagicMock()
            g.isEmpty.return_value = False
            f.geometry.return_value = g

        cancel_called = [0]

        def cancel_check():
            cancel_called[0] += 1
            return cancel_called[0] > 1  # Cancel after second check (i=200)

        valid, _, _ = validate_task_features(features, cancel_check=cancel_check)
        # Should have stopped at i=200, well before processing all 300
        assert len(valid) < 300


# ===========================================================================
# Tests -- determine_source_mode
# ===========================================================================

class TestDetermineSourceMode:
    def test_invalid_when_no_layer(self):
        ctx = OGRSourceContext(source_layer=None)
        mode, data = determine_source_mode(ctx)
        assert mode == "INVALID"

    def test_direct_mode_default(self):
        layer = MagicMock()
        layer.subsetString.return_value = ""
        layer.selectedFeatureCount.return_value = 0
        ctx = OGRSourceContext(
            source_layer=layer,
            task_parameters={},
        )
        mode, data = determine_source_mode(ctx)
        assert mode == "DIRECT"

    def test_selection_mode(self):
        layer = MagicMock()
        layer.subsetString.return_value = ""
        layer.selectedFeatureCount.return_value = 5
        ctx = OGRSourceContext(
            source_layer=layer,
            task_parameters={},
        )
        mode, data = determine_source_mode(ctx)
        assert mode == "SELECTION"

    def test_subset_mode(self):
        layer = MagicMock()
        layer.subsetString.return_value = '"id" > 10'
        layer.selectedFeatureCount.return_value = 0
        ctx = OGRSourceContext(
            source_layer=layer,
            task_parameters={},
        )
        mode, data = determine_source_mode(ctx)
        assert mode == "SUBSET"

    def test_field_based_mode_wins_over_stale_selection(self):
        """Custom Selection with an always-true expression ('1') must use
        ALL current features of the source layer (FIELD_BASED), even when
        the layer happens to have an unrelated leftover selection active.
        Regression test mirroring the same fix applied to
        adapters/backends/spatialite/filter_executor.py.
        """
        layer = MagicMock()
        layer.subsetString.return_value = ""
        layer.selectedFeatureCount.return_value = 3
        ctx = OGRSourceContext(
            source_layer=layer,
            task_parameters={},
            is_field_expression=(True, "__all_features__"),
        )
        mode, data = determine_source_mode(ctx)
        assert mode == "FIELD_BASED"

    def test_subset_mode_wins_over_stale_selection_when_field_based(self):
        layer = MagicMock()
        layer.subsetString.return_value = '"homecount" > 5'
        layer.selectedFeatureCount.return_value = 2
        ctx = OGRSourceContext(
            source_layer=layer,
            task_parameters={},
            is_field_expression=(True, "__all_features__"),
        )
        mode, data = determine_source_mode(ctx)
        assert mode == "SUBSET"


def _refusal_module(monkeypatch):
    """The real adapters/backends/source_refusal.py, under the name the executor imports it, its texts in English."""
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                        types.SimpleNamespace(translate=lambda context, text: text))
    name = "filter_mate.adapters.backends.source_refusal"
    package = types.ModuleType("filter_mate.adapters.backends")
    package.__path__ = []
    monkeypatch.setitem(sys.modules, "filter_mate.adapters.backends", package)
    path = os.path.join(os.path.dirname(_executor_path), "..", "source_refusal.py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _readable():
    feature = MagicMock()
    feature.hasGeometry.return_value = True
    feature.geometry.return_value.isEmpty.return_value = False
    return feature


def _deleted():
    """A QgsFeature whose C++ object is gone, as PyQt answers."""
    feature, gone = MagicMock(), RuntimeError("wrapped C/C++ object of type QgsFeature has been deleted")
    feature.hasGeometry.side_effect = feature.__eq__.side_effect = gone
    return feature


class TestUnreadFeaturesAreSaid:
    """2026-12-27: a selected feature that QGIS can no longer read stopped the filter on a technical error."""

    @staticmethod
    def _context(features, fids=(), recovered=()):
        layer = MagicMock()
        layer.name.return_value = "communes"
        layer.subsetString.return_value = ""
        layer.selectedFeatureCount.return_value = 0
        layer.getFeatures.return_value = iter(recovered)
        said = []
        feedback = types.SimpleNamespace(_note_result=lambda why, warn: said.append(why) if warn else None)
        parameters = {"task": {"features": features, "feature_fids": list(fids)}}
        return OGRSourceContext(source_layer=layer, task_parameters=parameters, feedback=feedback), said

    def test_the_count_is_said(self, monkeypatch):
        _refusal_module(monkeypatch)
        context, said = self._context([_readable(), _deleted(), _deleted()])
        mode, features = determine_source_mode(context)
        assert mode == "TASK_PARAMS" and len(features) == 1
        (text,) = said
        assert text.startswith("communes: 2 ") and "could not be read" in text

    def test_a_feature_without_geometry_is_not_one_of_them(self):
        bare = MagicMock()
        bare.hasGeometry.return_value = False
        context, said = self._context([_readable(), bare])
        assert determine_source_mode(context)[0] == "TASK_PARAMS" and said == []

    def test_read_again_by_their_ids_nothing_is_missing(self, monkeypatch):
        _refusal_module(monkeypatch)
        context, said = self._context([_deleted(), _deleted()], fids=[4, 9], recovered=[_readable(), _readable()])
        mode, features = determine_source_mode(context)
        assert mode == "TASK_PARAMS" and len(features) == 2 and said == []

    @pytest.mark.parametrize("recovered, said_count", [(1, 0), (0, 1)])
    def test_some_of_them_only_are_read_again_too(self, monkeypatch, recovered, said_count):
        """2026-12-28: the source of a target of a file; that of SpatiaLite and PostgreSQL say the same."""
        _refusal_module(monkeypatch)
        read = _readable()
        read.id.return_value = 4
        gone = _deleted()
        gone.id.side_effect = RuntimeError("deleted")
        context, said = self._context([read, gone], fids=[4, 9], recovered=[_readable()] * recovered)
        requested = []
        request = types.SimpleNamespace(setFilterFids=lambda fids: requested.append(fids))
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsFeatureRequest", lambda: request)
        _mode, features = determine_source_mode(context)
        assert requested == [[9]], "only the missing one is asked for"
        assert len(features) == 1 + recovered and len(said) == said_count

    @pytest.mark.parametrize("fids", [[4], []])
    def test_none_read_never_means_the_whole_layer(self, monkeypatch, fids):
        """Left aside one by one, they would leave the mode DIRECT: every feature of the source layer."""
        refusal = _refusal_module(monkeypatch)
        context, _said = self._context([_deleted()], fids=fids)
        with pytest.raises(refusal.SourceSelectionError, match="communes"):
            determine_source_mode(context)

    def test_features_without_geometry_never_mean_the_whole_layer(self, monkeypatch):
        """2026-12-28: refused without their ids too: they left the mode DIRECT."""
        refusal = _refusal_module(monkeypatch)
        bare = MagicMock()
        bare.hasGeometry.return_value = False
        context, _said = self._context([bare, bare])
        with pytest.raises(refusal.SourceSelectionError, match="communes"):
            determine_source_mode(context)

    def test_the_rows_of_a_view_are_not_read_again_by_their_numbers(self, monkeypatch):
        """2026-12-28: through a filter, the number 4 of a view of a GeoPackage is another feature."""
        refusal = _refusal_module(monkeypatch)
        monkeypatch.setattr(refusal, "ids_may_change", lambda layer: True)
        context, said = self._context([_readable(), _deleted()], fids=[4, 9], recovered=[_readable()])
        assert len(determine_source_mode(context)[1]) == 1 and len(said) == 1


# ===========================================================================
# The CRS the buffer of the source is drawn in (2026-12-18)
# ===========================================================================

@pytest.mark.unit
class TestKeepsTaskMetricCrs:
    """The UTM zone ``configure_metric_crs`` chose is kept: EPSG:3857 drew 150 m as 121 m at 36° N, smaller than the
    buffer of a GeoPackage target filtered by the same Filter."""

    @pytest.fixture(autouse=True)
    def metres(self, monkeypatch):
        monkeypatch.setattr(_mod, "_in_metres", lambda authid: authid in ("EPSG:32633", "EPSG:3857"))

    @pytest.mark.parametrize("reprojected, authid, kept", [
        (True, "EPSG:32633", True),  # the zone the task chose
        (True, "EPSG:4326", False),  # degrees: EPSG:3857 as before
        (False, "EPSG:4326", False),  # nothing chosen
        (True, None, False),
        (True, "", False),
    ])
    def test_the_choice_of_the_task(self, reprojected, authid, kept):
        ctx = OGRSourceContext(source_layer=MagicMock(), task_parameters={},
                               has_to_reproject_source_layer=reprojected, source_layer_crs_authid=authid)
        assert _mod._keeps_task_metric_crs(ctx) is kept
