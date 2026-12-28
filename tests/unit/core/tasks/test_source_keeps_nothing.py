# -*- coding: utf-8 -*-
"""
2026-11-12: a source filter expression that keeps no feature never filters the
targets by the whole source layer.

The source filter is queued for the main thread, so in the worker the source
layer still shows everything: the SpatiaLite FALLBACK mode and its "final
fallback", and the OGR EXPRESSION_FALLBACK (empty result or parse error), used
every feature of the layer. They now raise ``SourceSelectionError``, which the
geometry preparation lets through its backend fallbacks and the filtering
orchestrator shows to the user.

The modules are loaded inside a private package whose sub-packages point at
the repository folders, so their relative imports find the real files.
"""
import importlib.util
import logging
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

_ROOT = Path(__file__).resolve().parents[4]
_PKG = "fmtest_srcnothing_pkg"


def _module(name, path=None, **attrs):
    mod = types.ModuleType(name)
    if path is not None:
        mod.__path__ = [str(path)]
    mod.__package__ = name
    for key, value in attrs.items():
        setattr(mod, key, value)
    sys.modules[name] = mod
    return mod


def _load(dotted, relpath):
    full = f"{_PKG}.{dotted}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, _ROOT / relpath)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = full.rpartition('.')[0]
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


def _packages():
    if _PKG in sys.modules:
        return
    sys.modules.setdefault("qgis", MagicMock())
    sys.modules.setdefault("qgis.core", MagicMock())
    sys.modules.setdefault("qgis.PyQt", MagicMock())
    sys.modules.setdefault("qgis.PyQt.QtCore", MagicMock())
    _module(_PKG, _ROOT)
    _module(f"{_PKG}.adapters", _ROOT / "adapters")
    _module(f"{_PKG}.adapters.backends", _ROOT / "adapters" / "backends")
    _module(f"{_PKG}.adapters.backends.spatialite", _ROOT / "adapters" / "backends" / "spatialite")
    _module(f"{_PKG}.adapters.backends.ogr", _ROOT / "adapters" / "backends" / "ogr")
    _module(f"{_PKG}.adapters.repositories", _ROOT / "adapters" / "repositories")
    _module(f"{_PKG}.adapters.repositories.history_repository", HistoryRepository=MagicMock())
    _module(f"{_PKG}.adapters.qgis", _ROOT / "adapters" / "qgis")
    _module(f"{_PKG}.adapters.qgis.source_capability_probe", capability_for_layer=lambda layer: None)
    _module(f"{_PKG}.core", _ROOT / "core")
    _module(f"{_PKG}.core.tasks", _ROOT / "core" / "tasks")
    _module(f"{_PKG}.core.services", _ROOT / "core" / "services")
    _module(f"{_PKG}.infrastructure", _ROOT / "infrastructure")
    _module(f"{_PKG}.infrastructure.logging",
            setup_logger=lambda name, *args, **kwargs: logging.getLogger(name))
    _module(f"{_PKG}.infrastructure.constants", PROVIDER_POSTGRES="postgresql")
    _module(f"{_PKG}.infrastructure.utils", is_layer_valid=lambda layer: True)
    _module(f"{_PKG}.infrastructure.parallel", ParallelFilterExecutor=MagicMock(), ParallelConfig=MagicMock())
    _module(f"{_PKG}.config", _ROOT / "config")
    _module(f"{_PKG}.config.config", ENV_VARS={})


@pytest.fixture
def qgis(monkeypatch):
    """qgis.core with a QgsExpression whose parse result the test sets, plain translations."""
    _packages()
    core = sys.modules["qgis.core"]
    state = SimpleNamespace(parse_error=False)

    class _Expression:
        def __init__(self, text):
            self.text = text

        def hasParserError(self):
            return state.parse_error

        def parserErrorString(self):
            return "syntax error"

    class _Request:
        def __init__(self, *args):
            self.args = args  # (expression,) for a filtered request
            self.context = None

        def setNoAttributes(self):
            return self

        def setExpressionContext(self, context):
            self.context = context
            return self

    monkeypatch.setattr(core, "QgsExpression", _Expression, raising=False)
    monkeypatch.setattr(core, "QgsFeatureRequest", _Request, raising=False)
    # the context of a layer: its scopes, as QgsExpressionContextUtils.globalProjectLayerScopes gives them
    monkeypatch.setattr(core, "QgsExpressionContextUtils", SimpleNamespace(
        globalProjectLayerScopes=lambda layer: ('global', 'project', layer.name())), raising=False)
    monkeypatch.setattr(core, "QgsExpressionContext", lambda scopes: ('context',) + tuple(scopes), raising=False)
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                        SimpleNamespace(translate=lambda context, text: text), raising=False)
    return state


def _refusal_class():
    return _load("adapters.backends.source_refusal", "adapters/backends/source_refusal.py").SourceSelectionError


class _Layer:
    """A source layer with no subset, no selection and 12 features; the expression keeps ``kept``."""

    def __init__(self, kept=()):
        self.kept = list(kept)
        self.requests = []

    def name(self):
        return "routes"

    def id(self):
        return "routes_id"

    def providerType(self):
        return "ogr"

    def subsetString(self):
        return ""

    def selectedFeatureCount(self):
        return 0

    def featureCount(self):
        return 12

    def crs(self):
        return "EPSG:2154"

    def getFeatures(self, request=None):
        self.requests.append(request)
        if request is not None and getattr(request, "args", None):
            return iter(self.kept)  # filtered by the expression
        return iter([MagicMock(name=f"feature{i}") for i in range(12)])  # the whole layer


# ---------------------------------------------------------------------------
# SpatiaLite
# ---------------------------------------------------------------------------

def _spatialite_context(mod, layer, expression):
    return mod.SpatialiteSourceContext(
        source_layer=layer,
        task_parameters={"task": {"features": []}},
        expression=expression,
    )


def test_spatialite_expression_keeping_nothing_is_refused(qgis):
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")
    layer = _Layer(kept=[])

    with pytest.raises(_refusal_class(), match="keeps no feature"):
        mod.prepare_spatialite_source_geom(_spatialite_context(mod, layer, '"class" = \'none\''))

    assert all(getattr(request, "args", None) for request in layer.requests), "the whole layer was read"


def test_spatialite_unreadable_expression_is_refused(qgis):
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")
    qgis.parse_error = True

    with pytest.raises(_refusal_class(), match="cannot be evaluated"):
        mod.prepare_spatialite_source_geom(_spatialite_context(mod, _Layer(kept=[]), 'CAST("x" AS TEXT) GLOB'))


def test_spatialite_fallback_reads_the_features_of_the_expression(qgis):
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")
    kept = [MagicMock(name="kept")]
    layer = _Layer(kept=kept)
    context = _spatialite_context(mod, layer, '"class" = \'major\'')

    mode, metadata = mod.determine_spatialite_source_mode(context)
    features, recovery = mod.resolve_spatialite_features(context, mode, metadata)

    assert mode == mod.SourceMode.FALLBACK
    assert features == kept


def test_spatialite_fallback_without_expression_keeps_every_feature(qgis):
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")
    context = _spatialite_context(mod, _Layer(), None)

    mode, metadata = mod.determine_spatialite_source_mode(context)
    features, _ = mod.resolve_spatialite_features(context, mode, metadata)

    assert len(features) == 12


def test_spatialite_filtered_source_showing_nothing_keeps_no_feature(qgis):
    """A filtered source read empty by its mode, with an expression in the SQL of its provider: no feature kept
    (not "cannot be evaluated"), and never the whole layer."""
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")

    class _Filtered(_Layer):
        def subsetString(self):
            return '"class" GLOB \'x*\''

        def getFeatures(self, request=None):
            self.requests.append(request)
            return iter([])

    qgis.parse_error = True
    with pytest.raises(_refusal_class(), match="keeps no feature"):
        mod.prepare_spatialite_source_geom(_spatialite_context(mod, _Filtered(), '"class" GLOB \'x*\''))


@pytest.mark.parametrize("whole_layer", [True, False])
def test_spatialite_selection_read_by_the_operator(qgis, monkeypatch, whole_layer):
    """2026-11-12 (review): with an old subset keeping nothing, a filter that replaces it (or OR) keeps the
    features of the new selection in the whole layer: read without the old subset, not refused. AND / AND NOT
    read it through the old subset (as the dock does)."""
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")

    class _Empty(_Layer):
        def subsetString(self):
            return '"class" = \'none\''

        def getFeatures(self, request=None):
            self.requests.append(request)
            return iter([])

    unfiltered = _Layer(kept=[MagicMock(name="kept outside the old subset")])
    monkeypatch.setattr(mod, "_unfiltered_copy", lambda layer: unfiltered)
    context = _spatialite_context(mod, _Empty(), '"class" = \'major\'')
    context.selection_reads_whole_layer = whole_layer
    mode, metadata = mod.determine_spatialite_source_mode(context)
    if not whole_layer:
        with pytest.raises(_refusal_class(), match="keeps no feature"):
            mod.prepare_spatialite_source_geom(context)
        return
    monkeypatch.setattr(mod, "process_spatialite_geometries", lambda features, context, cancel_check=None: "WKT")
    result = mod.prepare_spatialite_source_geom(context)
    assert result.success and result.wkt == "WKT"


# ---------------------------------------------------------------------------
# OGR
# ---------------------------------------------------------------------------

def _ogr_context(mod, layer, expression, memory=None):
    return mod.OGRSourceContext(
        source_layer=layer,
        task_parameters={"task": {"features": []}},
        expression=expression,
        create_memory_layer_from_features=memory,
    )


def test_ogr_expression_keeping_nothing_is_refused(qgis):
    mod = _load("adapters.backends.ogr.filter_executor", "adapters/backends/ogr/filter_executor.py")
    memory = MagicMock()

    with pytest.raises(_refusal_class(), match="keeps no feature"):
        mod.prepare_ogr_source_geom(_ogr_context(mod, _Layer(kept=[]), '"class" = \'none\'', memory))

    memory.assert_not_called()


def test_ogr_unreadable_expression_is_refused(qgis):
    mod = _load("adapters.backends.ogr.filter_executor", "adapters/backends/ogr/filter_executor.py")
    qgis.parse_error = True

    with pytest.raises(_refusal_class(), match="cannot be evaluated"):
        mod.prepare_ogr_source_geom(_ogr_context(mod, _Layer(kept=[]), '"class" =', MagicMock()))


def test_ogr_expression_features_become_the_source(qgis):
    mod = _load("adapters.backends.ogr.filter_executor", "adapters/backends/ogr/filter_executor.py")
    kept = [MagicMock(name="kept")]
    memory_layer = MagicMock()
    memory_layer.featureCount.return_value = 1
    memory = MagicMock(return_value=memory_layer)
    mod_validate = mod.validate_ogr_result_layer
    try:
        mod.validate_ogr_result_layer = lambda layer: (layer is memory_layer, None)
        result = mod.prepare_ogr_source_geom(_ogr_context(mod, _Layer(kept=kept), '"class" = \'major\'', memory))
    finally:
        mod.validate_ogr_result_layer = mod_validate

    assert result is memory_layer
    assert memory.call_args[0][0] == kept


def test_the_fallbacks_read_the_selection_in_the_variables_of_the_layer(qgis):
    """2026-11-12 (review): the QGIS text of a native subset may read @variables, folded into the subset;
    a request without context read them as NULL and kept nothing (the targets were refused)."""
    kept = [MagicMock(name="kept")]
    spatialite = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")
    layer = _Layer(kept=kept)
    context = _spatialite_context(spatialite, layer, '"pop" > @seuil')
    mode, metadata = spatialite.determine_spatialite_source_mode(context)
    features, _ = spatialite.resolve_spatialite_features(context, mode, metadata)
    assert features == kept
    filtered = [request for request in layer.requests if getattr(request, "args", None)]
    assert filtered and all(request.context == ('context', 'global', 'project', 'routes') for request in filtered)

    ogr = _load("adapters.backends.ogr.filter_executor", "adapters/backends/ogr/filter_executor.py")
    layer = _Layer(kept=kept)
    memory_layer = MagicMock()
    memory_layer.featureCount.return_value = 1
    validate = ogr.validate_ogr_result_layer
    try:
        ogr.validate_ogr_result_layer = lambda result: (result is memory_layer, None)
        ogr.prepare_ogr_source_geom(_ogr_context(ogr, layer, '"pop" > @seuil', MagicMock(return_value=memory_layer)))
    finally:
        ogr.validate_ogr_result_layer = validate
    filtered = [request for request in layer.requests if getattr(request, "args", None)]
    assert filtered and all(request.context == ('context', 'global', 'project', 'routes') for request in filtered)


# ---------------------------------------------------------------------------
# The features chosen that cannot be read (2026-12-28: said in the message bar only, the counts were written as exact ones)
# ---------------------------------------------------------------------------

def _chosen(shape):
    """A feature of the task: with a geometry, without one ("none"), with an empty one, or that cannot be read."""
    feature = MagicMock()
    feature.hasGeometry.return_value = shape != "none"
    feature.geometry.return_value.isEmpty.return_value = shape == "empty"
    box = feature.geometry.return_value.boundingBox.return_value
    for corner in ("xMinimum", "yMinimum", "xMaximum", "yMaximum"):
        getattr(box, corner).return_value = 1.0
    if shape == "unreadable":
        feature.hasGeometry.side_effect = feature.id.side_effect = RuntimeError("deleted")
    return feature


UNREAD = "routes: {} selected feature(s) could not be read. The filter was made without them."


@pytest.mark.parametrize("engine", ["ogr", "spatialite"])
@pytest.mark.parametrize("shapes, again, said", [
    (["ok", "none", "empty", "unreadable"], [], [UNREAD.format(1)]),
    (["ok", "none", "empty"], [], []),  # nothing meets them: the result without them is the same
    (["ok", "unreadable"], ["ok"], []),  # read again by its id
    (["unreadable", "unreadable"], ["ok", "ok"], []),
    (["unreadable", "unreadable"], ["ok"], [UNREAD.format(1)])],
    ids=["one", "without a geometry", "one read again", "all read again", "all read again but one"])
def test_the_features_that_cannot_be_read_are_said_once_by_the_entry_of_the_counts(
        qgis, monkeypatch, engine, shapes, again, said):
    mod = _load(f"adapters.backends.{engine}.filter_executor", f"adapters/backends/{engine}/filter_executor.py")
    _load("adapters.backends.source_refusal", "adapters/backends/source_refusal.py")
    noted, features = [], [_chosen(shape) for shape in shapes]
    task = SimpleNamespace(_note_result=lambda why, layer_ids=None, warn=False: noted.append((why, layer_ids, warn)),
                           _store_warning_message=lambda message: noted.append(message))
    task_parameters = {"task": {"features": features, "feature_fids": [1, 2]}}
    if engine == "ogr":
        monkeypatch.setattr(mod, "recover_features_from_fids", lambda *_args: [_chosen(shape) for shape in again])
        mod.determine_source_mode(mod.OGRSourceContext(
            source_layer=_Layer(), task_parameters=task_parameters, feedback=task))
    else:
        monkeypatch.setattr(mod, "recover_spatialite_features_from_fids", lambda *_args: [_chosen(shape) for shape in again])
        context = mod.SpatialiteSourceContext(
            source_layer=_Layer(), task_parameters=task_parameters, note_result=task._note_result)
        mod.resolve_spatialite_features(context, mod.SourceMode.TASK_PARAMS, {
            "task_features": features, "feature_fids": [1, 2]})
    assert noted == [(why, None, True) for why in said]  # in the message bar and beside the counts of every layer


# ---------------------------------------------------------------------------
# A memory layer read where the main thread edits it (2026-12-28)
# ---------------------------------------------------------------------------

class _Memory(_Layer):
    def __init__(self, subset="", kept=()):
        super().__init__(kept)
        self.subset = subset

    def subsetString(self):
        return self.subset

    def providerType(self):
        return "memory"

    def isValid(self):
        return True

    def setCustomProperty(self, key, value):
        self.marked = key


@pytest.fixture
def second(qgis, monkeypatch):
    """The second layer ``own_reading`` gives of a memory layer."""
    refusal = _load("adapters.backends.source_refusal", "adapters/backends/source_refusal.py")
    copy = _Memory(kept=[MagicMock(name="kept")])
    monkeypatch.setattr(refusal, "own_reading", lambda layer: copy)
    return copy


@pytest.mark.parametrize("subset, field, expression", [
    ('"class" = 1', None, None), ("", (True, "class"), None), ("", None, '"class" = 1'), ("", None, None)],
    ids=["through its filter", "by a field", "by an expression", "whole"])
def test_ogr_reads_a_memory_source_out_of_the_layer_of_the_project(second, monkeypatch, subset, field, expression):
    mod = _load("adapters.backends.ogr.filter_executor", "adapters/backends/ogr/filter_executor.py")
    monkeypatch.setattr(mod, "validate_ogr_result_layer", lambda layer: (True, None))
    source, read = _Memory(subset), []
    context = _ogr_context(mod, source, expression, lambda features, crs, name: read.append("features") or second)
    context.is_field_expression = field
    context.copy_filtered_layer_to_memory = lambda layer, name: read.append(layer) or layer
    assert mod.prepare_ogr_source_geom(context) is second
    assert source.requests == [] and read == ([second] if subset or field else ["features"] if expression else [])
    assert not hasattr(source, "marked")  # as a layer of FilterMate's own, taken out of the project once read


@pytest.mark.parametrize("subset, expression", [('"class" = 1', None), ("", None), ("", '"class" = 1')],
                         ids=["through its filter", "whole", "by an expression"])
def test_spatialite_reads_a_memory_source_out_of_the_layer_of_the_project(second, subset, expression):
    mod = _load("adapters.backends.spatialite.filter_executor", "adapters/backends/spatialite/filter_executor.py")
    source = _Memory(subset)
    context = _spatialite_context(mod, source, expression)
    mode, metadata = mod.determine_spatialite_source_mode(context)
    features, _ = mod.resolve_spatialite_features(context, mode, metadata)
    assert source.requests == [] and len(second.requests) == 1
    assert len(features) == (1 if expression else 12)


# ---------------------------------------------------------------------------
# Geometry preparation and orchestrator
# ---------------------------------------------------------------------------

def test_geometry_preparer_lets_the_refusal_through(qgis):
    mod = _load("core.services.geometry_preparer", "core/services/geometry_preparer.py")
    refusal = _refusal_class()
    ogr_callback = MagicMock()

    def spatialite_callback():
        raise refusal("The source filter of 'routes' keeps no feature")

    with pytest.raises(refusal):
        mod.prepare_geometries_by_provider(
            provider_list=['spatialite'], task_parameters={'task': {'features': []}},
            source_layer=_Layer(), param_source_provider_type='spatialite', param_buffer_expression='',
            layers_dict={}, prepare_postgresql_geom_callback=MagicMock(),
            prepare_spatialite_geom_callback=spatialite_callback, prepare_ogr_geom_callback=ogr_callback,
            logger=logging.getLogger("test"), postgresql_available=False)

    ogr_callback.assert_not_called()  # no OGR fallback, no source layer used whole


def test_geometry_preparer_lets_the_postgresql_refusal_through(qgis):
    """2026-11-12 (review): ExpressionBuilder.check_source_selection, called by the PostgreSQL source
    preparation, refuses before any target and before the OGR geometry of a PostgreSQL source."""
    mod = _load("core.services.geometry_preparer", "core/services/geometry_preparer.py")
    refusal = _refusal_class()
    ogr_callback = MagicMock()

    def postgresql_callback():
        raise refusal("The selection of 'routes' keeps no feature: nothing was filtered.")

    with pytest.raises(refusal):
        mod.prepare_geometries_by_provider(
            provider_list=['postgresql'], task_parameters={'task': {'features': []}},
            source_layer=_Layer(), param_source_provider_type='postgresql', param_buffer_expression='',
            layers_dict={'postgresql': [(MagicMock(), {})]}, prepare_postgresql_geom_callback=postgresql_callback,
            prepare_spatialite_geom_callback=MagicMock(), prepare_ogr_geom_callback=ogr_callback,
            logger=logging.getLogger("test"), postgresql_available=True)

    ogr_callback.assert_not_called()


class _ValidLayer(_Layer):
    def isValid(self):
        return True


class _LargeLayer(_ValidLayer):
    def featureCount(self):
        return 120  # past the 50 features of the PostgreSQL WKT mode


def test_no_source_geometry_is_refused_never_the_whole_source_layer(qgis):
    """2026-11-13: the "EMERGENCY FALLBACK" used the source layer, whole, as the source geometry when none could be
    prepared: the targets were filtered by all its features where a selection kept some. Reached by PostgreSQL
    targets of a source of another provider (OGR added to the providers, no WKT below 50 features)."""
    mod = _load("core.services.geometry_preparer", "core/services/geometry_preparer.py")
    refusal = _refusal_class()
    ogr_callback = MagicMock(return_value=None)
    with pytest.raises(refusal, match="cannot be evaluated"):
        mod.prepare_geometries_by_provider(
            provider_list=['postgresql'], task_parameters={'task': {'features': []}},
            source_layer=_LargeLayer(), param_source_provider_type='ogr', param_buffer_expression='',
            layers_dict={}, prepare_postgresql_geom_callback=MagicMock(),
            prepare_spatialite_geom_callback=MagicMock(return_value=None),
            prepare_ogr_geom_callback=ogr_callback,
            logger=logging.getLogger("test"), postgresql_available=True)
    ogr_callback.assert_called_once()  # the OGR preparation was tried, and gave nothing


def test_a_postgresql_source_of_postgresql_targets_needs_no_other_geometry(qgis):
    mod = _load("core.services.geometry_preparer", "core/services/geometry_preparer.py")
    result = mod.prepare_geometries_by_provider(
        provider_list=['postgresql'], task_parameters={'task': {'features': []}},
        source_layer=_ValidLayer(), param_source_provider_type='postgresql', param_buffer_expression='',
        layers_dict={'postgresql': [(MagicMock(), {})]},
        prepare_postgresql_geom_callback=MagicMock(return_value='EXISTS (SELECT 1)'),
        prepare_spatialite_geom_callback=MagicMock(return_value=None),
        prepare_ogr_geom_callback=MagicMock(return_value=None),
        logger=logging.getLogger("test"), postgresql_available=True)
    assert result['postgresql_source_geom'] == 'EXISTS (SELECT 1)' and result['ogr_source_geom'] is None


def test_orchestrator_shows_the_refusal_and_leaves_the_targets(qgis):
    mod = _load("core.tasks.filtering_orchestrator", "core/tasks/filtering_orchestrator.py")
    refusal = _refusal_class()
    source = MagicMock()
    source.name.return_value = "routes"

    def distant():
        raise refusal("The source filter of 'routes' keeps no feature: the target layers were not filtered.")

    result = mod.FilteringOrchestrator().execute_filtering(
        task_parameters={
            "task": {"features": [], "expression": '"class" = \'none\'', "layers": [{"layer_name": "batiments"}]},
            "filtering": {"has_geometric_predicates": True, "has_layers_to_filter": True,
                          "geometric_predicates": ["Intersect"]},
        },
        source_layer=source, layers={"ogr": [(MagicMock(), {})]}, layers_count=1, current_predicates={},
        initialize_current_predicates_callback=lambda: None,
        execute_source_layer_filtering_callback=lambda: True,
        manage_distant_layers_callback=distant,
        is_canceled_callback=lambda: False, set_progress_callback=lambda percent: None,
    )

    assert result['success'] is False
    assert result['message'] == "The source filter of 'routes' keeps no feature: the target layers were not filtered."
    assert result['source_refused'] is True


@pytest.mark.parametrize("expression, features, parse_error, message, refused", [
    ('regexp_match("class", \'^none\')', [], False,
     "The selection of 'routes' keeps no feature: nothing was filtered.", True),
    ('regexp_match("class"', [], True, "The selection of 'routes' cannot be evaluated: nothing was filtered.", True),
    ('"class" = \'none\'', [], False, "Failed to filter source layer 'routes'", False),
    ('regexp_match("class", \'^A\')', [MagicMock()], False, "Failed to filter source layer 'routes'", False),
])
def test_a_function_that_tests_alone_and_keeps_nothing_is_a_clear_refusal(
        qgis, expression, features, parse_error, message, refused):
    """2026-12-28 (review): it is filtered by the list of what it keeps. With none, the message sent to the Python
    console, where nothing was written."""
    qgis.parse_error = parse_error
    mod = _load("core.tasks.filtering_orchestrator", "core/tasks/filtering_orchestrator.py")
    source, distant = MagicMock(), MagicMock()
    source.name.return_value = "routes"
    result = mod.FilteringOrchestrator().execute_filtering(
        task_parameters={"task": {"features": features, "expression": expression, "layers": [{"layer_name": "batiments"}]},
                         "filtering": {"has_geometric_predicates": True, "has_layers_to_filter": True,
                                       "geometric_predicates": ["Intersect"]}},
        source_layer=source, layers={"ogr": [(MagicMock(), {})]}, layers_count=1, current_predicates={},
        initialize_current_predicates_callback=lambda: None, execute_source_layer_filtering_callback=lambda: False,
        manage_distant_layers_callback=distant, is_canceled_callback=lambda: False, set_progress_callback=lambda percent: None)
    assert result['success'] is False and result['message'].startswith(message)
    assert bool(result.get('source_refused')) is refused
    distant.assert_not_called()


def _filter_task_method(name):
    import ast
    path = _ROOT / "core" / "tasks" / "filter_task.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for cls in (node for node in tree.body if isinstance(node, ast.ClassDef)):
        for node in cls.body:
            if isinstance(node, ast.FunctionDef) and node.name == name:
                namespace = {}
                exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)  # nosec B102
                return namespace[name]
    raise AssertionError(f"{name} not found")


def test_a_refused_source_keeps_its_previous_filter():
    """2026-11-12 (review): the task failed but its queued source subset was applied (0 feature) with no
    history entry, so Undo did not bring the source back. A refusal now changes nothing."""
    execute_filtering = _filter_task_method("execute_filtering")
    source, other = MagicMock(name="source"), MagicMock(name="other")
    refusal = {'success': False, 'message': "keeps no feature: nothing was filtered.", 'source_refused': True}
    task = SimpleNamespace(
        _filtering_orchestrator=SimpleNamespace(execute_filtering=lambda **kwargs: dict(refusal)),
        task_parameters={}, source_layer=source, layers={}, layers_count=1, current_predicates={},
        _initialize_current_predicates=None, execute_source_layer_filtering=None,
        manage_distant_layers_geometric_filtering=None, isCanceled=None, setProgress=None,
        _pending_subset_requests=[(source, "NOT (\n\"class\" = 'none'\n)"), (other, "kept")], message=None)
    assert execute_filtering(task) is False
    assert task._pending_subset_requests == [(other, "kept")]
    assert task.message == "keeps no feature: nothing was filtered."
    assert task._source_refused is True   # 2026-11-19: finished() deletes the history row run() wrote for it
