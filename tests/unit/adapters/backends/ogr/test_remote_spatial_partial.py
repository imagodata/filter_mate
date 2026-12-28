# -*- coding: utf-8 -*-
"""A partial web service read never writes ``(old) AND NOT (keys)`` (dock, lot B).

2026-10-20: ``apply_remote_spatial_filter`` applied ``(previous filter) AND
NOT (partial keys)`` when the feature or time budget was reached. The
matching features never read were not in the list, so the filter kept
features it had to exclude. The public API refuses that case (#200,
``VectorTargetJob``); the dock now does the same, with the same message.
"""
import ast
import importlib.util
import os
import sys
import types
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_PKG = "filter_mate"
_EXECUTOR = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "..", "..", "adapters", "backends", "ogr", "filter_executor.py"))


def _load_executor():
    """filter_executor.py under a private name; its lazy imports resolve to the stubs below."""
    # A private name in the real package: never replaces filter_executor in sys.modules.
    spec = importlib.util.spec_from_file_location(f"{_PKG}.adapters.backends.ogr._remote_partial_executor", _EXECUTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


executor = _load_executor()


class Outcome(SimpleNamespace):
    pass


class _Geometry:
    """The few QgsGeometry calls of the remote path (a non-empty, valid union)."""

    def __init__(self, other=None):
        pass

    def isEmpty(self):
        return False

    def isGeosValid(self):
        return True

    def boundingBox(self):
        return "bbox"

    def constGet(self):
        return self

    @staticmethod
    def createGeometryEngine(geometry):
        tests = ("intersects", "within", "isEqual", "touches", "overlaps", "contains", "crosses", "relate")
        return SimpleNamespace(prepareGeometry=lambda: None, **{name: lambda other: True for name in tests})


class _Builder:
    """OGRExpressionBuilder's helpers used by apply_remote_spatial_filter (same combine rule)."""

    def __init__(self, queued):
        self.task_params = {"_subset_queue_callback": lambda layer, subset: queued.append(subset)}
        self.user_warnings = []
        self.last_error = ""
        self._feedback = None
        self.remote_materialization_outcome = None

    def _key_list_refusal(self, layer, count=None):
        return ""

    def _source_geometry(self, source, buffer_value, buffer_expression):
        return _Geometry()

    def _unfiltered_target(self, layer, old_subset=None, combine_operator=None):
        return layer

    def _transform_context(self):
        return None

    def _get_primary_key(self, layer):
        return "id"

    def _build_fid_filter_with_values(self, layer, keys, primary_key):
        return '"{}" IN ({})'.format(primary_key, ", ".join(str(key) for key in keys))

    def _is_geometric_filter(self, subset):
        return "intersects(" in (subset or "").lower()

    def _keeps_old_subset(self, old_subset, combine_operator):
        return bool(old_subset and combine_operator)  # a spatial filter too, under any operator (2026-12-17)

    def _listed_keys(self, layer, old_subset, combine_operator, key_count, through_old=False, complement=False):
        return key_count

    def _final_subset(self, layer, old_subset, combine_operator, key_filter, through_old, complement):
        return self._combine_with_old_subset(old_subset, combine_operator, key_filter)

    def _combine_with_old_subset(self, old_subset, combine_operator, new_filter):
        if self._keeps_old_subset(old_subset, combine_operator):
            return f"({old_subset}) {combine_operator} ({new_filter})"
        if combine_operator == "AND NOT":  # no filter (the builder's rule)
            return f"NOT (\n{new_filter}\n)"
        return new_filter


@pytest.fixture
def remote(monkeypatch):
    """Stubs for lot B's materializer, the capability probe and Qt's translate."""
    state = SimpleNamespace(outcome=None, marked=[])
    for name in ("adapters", "adapters.qgis", "adapters.backends", "adapters.backends.ogr"):
        if f"{_PKG}.{name}" not in sys.modules:
            package = types.ModuleType(f"{_PKG}.{name}")
            package.__path__ = []
            monkeypatch.setitem(sys.modules, package.__name__, package)
    materializer = types.ModuleType(f"{_PKG}.adapters.qgis.remote_materializer")
    materializer.require_worker = lambda: None
    materializer.materialization_limits = lambda params=None: "limits"
    materializer.materialize = lambda target, rect, server, matches, limits, feedback: state.outcome
    materializer.mark_partial_result = lambda layer, partial, final: state.marked.append((partial, final))
    state.cut_by_extent = []
    materializer.mark_extent_result = lambda layer, expression: state.cut_by_extent.append(expression)
    materializer.is_extent_source = lambda layer: False
    state.request_bytes = 8000
    materializer.request_bytes_limit = lambda params=None: state.request_bytes
    state.checks_replies = False  # a QGIS that cannot check a service: what UNVERIFIED stands for below
    materializer.supports_reply_validation = lambda: state.checks_replies
    monkeypatch.setitem(sys.modules, materializer.__name__, materializer)
    # The cut by extent left for a list of keys the service refuses: the real module, pure Python.
    path = os.path.normpath(os.path.join(os.path.dirname(_EXECUTOR), "..", "..", "qgis", "extent_fallback.py"))
    spec = importlib.util.spec_from_file_location(f"{_PKG}.adapters.qgis.extent_fallback", path)
    state.fallback = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(state.fallback)
    monkeypatch.setitem(sys.modules, spec.name, state.fallback)
    probe = types.ModuleType(f"{_PKG}.adapters.qgis.source_capability_probe")
    probe.capability_for_layer = lambda layer: SimpleNamespace(provider_key="wfs")
    monkeypatch.setitem(sys.modules, probe.__name__, probe)
    builder_module = types.ModuleType(f"{_PKG}.adapters.backends.ogr.expression_builder")
    builder_module.COVERED_BY_PATTERNS = builder_module.COVERS_PATTERNS = ()
    builder_module._de9im_any = lambda matrix, patterns: False
    monkeypatch.setitem(sys.modules, builder_module.__name__, builder_module)
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsGeometry", _Geometry, raising=False)
    monkeypatch.setattr(core, "QgsCoordinateTransform", lambda *args: None, raising=False)
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                        SimpleNamespace(translate=lambda context, text: text), raising=False)
    return state


def _apply(state, outcome, old_subset, operator):
    queued = []
    builder = _Builder(queued)
    crs = object()
    layer = SimpleNamespace(crs=lambda: crs, subsetString=lambda: "", id=lambda: "target", name=lambda: "communes",
                            source=lambda: getattr(state, "source", "typename='a:b' url='https://example.org/wfs'"))
    source = SimpleNamespace(crs=lambda: crs)
    state.outcome = outcome
    result = executor.apply_remote_spatial_filter(builder, layer, source, ["intersects"], None, None, False,
                                                  old_subset, operator)
    return result, queued, builder


PARTIAL = Outcome(keys=(1,), complete=False, fetched=20001, reason="feature_limit")


def test_and_not_with_a_previous_filter_refuses_a_partial_result(remote):
    applied, queued, builder = _apply(remote, PARTIAL, '"nature" = 2', "AND NOT")
    assert applied is False
    assert queued == [] and remote.marked == []
    assert builder.last_error == ("Partial result: the remote feature limit was reached. AND NOT would keep "
                                  "the features not read; the previous filter is kept.")
    assert builder.last_error in builder.user_warnings


def test_the_time_budget_is_refused_alike(remote):
    outcome = Outcome(keys=(1, 2), complete=False, fetched=40, reason="timeout")
    applied, queued, builder = _apply(remote, outcome, '"nature" = 2', "AND NOT")
    assert applied is False and queued == []
    assert builder.last_error.startswith("Partial result: the remote time limit was reached. AND NOT")


@pytest.mark.parametrize("old_subset", [None, ""])
def test_and_not_without_a_filter_refuses_a_partial_result(remote, old_subset):
    """2026-11-12: no filter yet, AND NOT writes NOT (keys): the matching features never read would stay,
    as with (old) AND NOT (keys). The partial keys used to be listed (the opposite of AND NOT)."""
    applied, queued, builder = _apply(remote, PARTIAL, old_subset, "AND NOT")
    assert applied is False and queued == []
    assert builder.last_error.endswith("AND NOT would keep the features not read; the previous filter is kept.")


def test_and_not_after_a_spatial_filter_refuses_a_partial_result(remote):
    """2026-11-12 (review), then 2026-12-17 (the spatial filter is kept): (old) AND NOT (partial keys) would keep the
    features never read. It used to write the partial keys themselves (the opposite)."""
    old_subset = 'intersects($geometry, geom_from_wkt(\'POINT(0 0)\'))'
    applied, queued, builder = _apply(remote, PARTIAL, old_subset, "AND NOT")
    assert applied is False and queued == []
    assert builder.last_error.endswith("AND NOT would keep the features not read; the previous filter is kept.")


def test_and_not_on_an_ogc_api_target_without_filter_is_refused(remote, monkeypatch):
    """2026-11-12 (review): an OGC API Features target wrote the keys themselves under AND NOT (no NOT can be
    proved there), as an operator other than AND already was with a previous filter."""
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.source_capability_probe"], "capability_for_layer",
                        lambda layer: SimpleNamespace(provider_key="oapif"))
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.remote_materializer"], "unfiltered_snapshot",
                        lambda layer: layer, raising=False)
    original = _Builder.__init__

    def init(self, queued):
        original(self, queued)
        self.task_params["_remote_subset_validator"] = lambda layer, expression: True  # the server takes it

    monkeypatch.setattr(_Builder, "__init__", init)
    outcome = Outcome(keys=(1, 3), complete=True, fetched=3, reason="")
    applied, queued, builder = _apply(remote, outcome, None, "AND NOT")
    assert applied is False and queued == []
    assert builder.last_error.startswith("The service filter cannot be proved complete")


@pytest.mark.parametrize("operator, expected", [
    ("AND", '("nature" = 2) AND ("id" IN (1))'),
    ("OR", '("nature" = 2) OR ("id" IN (1))'),
    (None, '"id" IN (1)'),
])
def test_other_operators_still_apply_a_partial_result_with_its_warning(remote, operator, expected):
    applied, queued, builder = _apply(remote, PARTIAL, '"nature" = 2', operator)
    assert applied is True and queued == [expected]
    assert remote.marked == [(True, expected)]


def test_a_complete_result_still_writes_and_not(remote):
    outcome = Outcome(keys=(1, 3), complete=True, fetched=3, reason="")
    applied, queued, builder = _apply(remote, outcome, '"nature" = 2', "AND NOT")
    assert applied is True
    assert queued == ['("nature" = 2) AND NOT ("id" IN (1, 3))']
    assert remote.marked == [(False, queued[0])]


def test_a_complete_result_without_a_filter_writes_not(remote):
    """2026-11-12: AND NOT on a target without a filter takes the keys out of the whole layer."""
    outcome = Outcome(keys=(1, 3), complete=True, fetched=3, reason="")
    applied, queued, builder = _apply(remote, outcome, None, "AND NOT")
    assert applied is True
    assert queued == ['NOT (\n"id" IN (1, 3)\n)']


# --- a service that already has a filter (2026-12-28) ---------------------------------------------------------------

def _real(name):
    """The method ``name`` of OGRExpressionBuilder itself."""
    path = os.path.join(os.path.dirname(_EXECUTOR), "expression_builder.py")
    with open(path, encoding="utf-8") as file:
        tree = ast.parse(file.read())
    node = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {"provider_key_of": lambda layer: "WFS"}
    exec(compile(ast.Module(body=[node], type_ignores=[]), path, "exec"), namespace)
    return namespace[name]


@pytest.fixture
def filtered(remote, monkeypatch):
    """apply(outcome, operator) on a WFS filtered by OLD, its target and its subset made by the real builder."""
    class _Real(_Builder):
        _unfiltered_target, _final_subset = _real("_unfiltered_target"), _real("_final_subset")
        _temp_layers_keep_alive = ()

        def _drops_old_subset(self, *asked):
            return False

        def _build_fid_filter_with_values(self, layer, keys, primary_key):
            return super()._build_fid_filter_with_values(layer, keys, primary_key) if keys else "1 = 0"

    def apply(outcome, operator):
        queued, crs = [], object()
        builder = _Real(queued)
        layer = SimpleNamespace(crs=lambda: crs, subsetString=lambda: OLD, id=lambda: "target", name=lambda: "communes",
                                source=lambda: "typename='a:b' url='https://example.org/wfs'")
        remote.outcome = outcome
        applied = executor.apply_remote_spatial_filter(builder, layer, SimpleNamespace(crs=lambda: crs), ["intersects"],
                                                       None, None, False, OLD, operator)
        return applied, queued, builder

    return apply


OLD = '"nature" = 2'


@pytest.mark.parametrize("operator, expected", [
    ("AND", '("nature" = 2) AND ("id" IN (1, 3))'),
    ("AND NOT", '("nature" = 2) AND NOT ("id" IN (1, 3))'),  # was refused: "could not be read or filtered"
])
def test_a_filtered_service_is_read_through_its_filter(remote, filtered, operator, expected):
    applied, queued, builder = filtered(Outcome(keys=(1, 3), complete=True, fetched=3, reason=""), operator)
    assert applied is True, builder.last_error
    assert queued == [expected] and remote.marked == [(False, expected)]


def test_nothing_to_take_out_leaves_a_partial_result_marked(remote, filtered):
    """The filter stays as it is: so does what is known of it."""
    applied, queued, builder = filtered(Outcome(keys=(), complete=True, fetched=0, reason=""), "AND NOT")
    assert applied is True, builder.last_error
    assert queued == [OLD] and remote.marked == []


# --- cut by the extent of the source (2026-11-15) -------------------------------------------------------------------

TOO_MANY = Outcome(keys=(), complete=False, fetched=600, reason="key_limit")
BY_EXTENT = "Cut by the extent of the source"
BOX = "intersects_bbox($geometry, geom_from_wkt('POLYGON((10 20, 30 20, 30 40.5, 10 40.5, 10 20))'))"


@pytest.fixture
def extent(remote, monkeypatch):
    """A WFS, which takes a filter by extent, and a source whose rectangle is 10 20, 30 40.5."""
    import filtermate_core.domain.source_capability as capability  # the executor asks it under the package of the plugin
    for name in ("core", "core.domain"):
        if f"{_PKG}.{name}" not in sys.modules:
            package = types.ModuleType(f"{_PKG}.{name}")
            package.__path__ = []
            monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, f"{_PKG}.filtermate_core.domain.source_capability", capability)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.source_capability_probe"], "capability_for_layer",
                        lambda layer: capability.classify("WFS", "url='https://example.org/wfs' typename='a:b'"))
    box = SimpleNamespace(xMinimum=lambda: 10.0, yMinimum=lambda: 20.0, xMaximum=lambda: 30.0, yMaximum=lambda: 40.5)
    monkeypatch.setattr(_Geometry, "boundingBox", lambda self: box)
    return remote


@pytest.mark.parametrize("operator, old_subset, expected", [
    (None, None, BOX), ("AND", '"nature" = 2', f'("nature" = 2) AND ({BOX})'),
    ("OR", '"nature" = 2', f'("nature" = 2) OR ({BOX})'),
])
def test_more_keys_than_a_service_is_sent_cut_it_by_the_extent(extent, operator, old_subset, expected):
    """It was refused: "More than 500 keys would be sent to the service"."""
    applied, queued, builder = _apply(extent, TOO_MANY, old_subset, operator)
    assert applied is True and queued == [expected]
    assert extent.marked == [(False, expected)]  # nothing partial: the server answers every feature of the extent
    assert any(BY_EXTENT in warning for warning in builder.user_warnings) and not builder.last_error
    assert builder.remote_materialization_outcome is None


def test_a_list_too_long_once_the_old_keys_are_counted_is_cut_by_the_extent_too(extent, monkeypatch):
    monkeypatch.setattr(_Builder, "_key_list_refusal",
                        lambda self, layer, count=None: "600 features to list" if count is not None else "")
    outcome = Outcome(keys=(1, 2), complete=True, fetched=2, reason="")
    applied, queued, builder = _apply(extent, outcome, None, None)
    assert applied is True and queued == [BOX]


def test_a_service_without_a_stable_key_is_cut_by_the_extent_and_nothing_is_read(extent, monkeypatch):
    monkeypatch.setattr(_Builder, "_key_list_refusal",
                        lambda self, layer, count=None: "no unique key field" if count is None else "")
    read = []
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.remote_materializer"], "materialize",
                        lambda *args: read.append(1))
    applied, queued, builder = _apply(extent, None, None, None)
    assert applied is True and queued == [BOX] and not read
    assert any(BY_EXTENT in warning for warning in builder.user_warnings)


def test_and_not_is_never_cut_by_the_extent(extent, monkeypatch):
    """It would take away the features of the rectangle that do not match the source."""
    applied, queued, builder = _apply(extent, TOO_MANY, '"nature" = 2', "AND NOT")
    assert applied is False and queued == []
    assert builder.last_error.startswith("More than 500 keys would be sent")
    monkeypatch.setattr(_Builder, "_key_list_refusal",
                        lambda self, layer, count=None: "no unique key field" if count is None else "")
    applied, queued, builder = _apply(extent, None, None, "AND NOT")
    assert applied is False and queued == [] and builder.last_error == "no unique key field"


def test_disjoint_is_not_cut_by_extent(extent):
    """What lies outside the rectangle is a negation, which the validated WFS dialect does not write."""
    queued = []
    builder = _Builder(queued)
    crs = object()
    layer = SimpleNamespace(crs=lambda: crs, subsetString=lambda: "", name=lambda: "communes")
    extent.outcome = TOO_MANY
    applied = executor.apply_remote_spatial_filter(builder, layer, SimpleNamespace(crs=lambda: crs), ["disjoint"],
                                                   None, None, False, None, None)
    assert applied is False and queued == []
    assert builder.last_error.startswith("More than 500 keys would be sent")


@pytest.mark.parametrize("provider", ["oapif", "arcgisfeatureserver"])
def test_a_service_that_takes_no_filter_by_extent_is_refused_as_before(extent, monkeypatch, provider):
    from filtermate_core.domain.source_capability import classify
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.source_capability_probe"], "capability_for_layer",
                        lambda layer: classify(provider, "url='https://example.org/x'"))
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.remote_materializer"], "unfiltered_snapshot",
                        lambda layer: layer, raising=False)
    applied, queued, builder = _apply(extent, TOO_MANY, None, None)
    assert applied is False and queued == []
    assert builder.last_error.startswith("More than 500 keys would be sent")


# A QGIS that cannot check what a service answers (before 3.26, or before 3.36 under Python 3.12) reads no service:
# the exact filter was refused there, and a WFS is now cut by the extent of the source, which needs no read.
UNVERIFIED = Outcome(keys=(), complete=False, fetched=0, reason="unverified_filter")


@pytest.mark.parametrize("operator, old_subset, expected", [
    (None, None, BOX), ("AND", '"nature" = 2', f'("nature" = 2) AND ({BOX})'),
])
def test_a_qgis_that_cannot_check_a_service_cuts_it_by_the_extent(extent, operator, old_subset, expected):
    """It was refused: "The service filter cannot be proved complete"."""
    applied, queued, builder = _apply(extent, UNVERIFIED, old_subset, operator)
    assert applied is True and queued == [expected] and not builder.last_error
    said = [warning for warning in builder.user_warnings if BY_EXTENT in warning]
    assert len(said) == 1 and "this version of QGIS cannot check" in said[0] and "more than 500" not in said[0]
    assert builder.remote_materialization_outcome is None


def test_a_qgis_that_cannot_check_a_service_still_refuses_what_an_extent_cannot_say(extent):
    applied, queued, builder = _apply(extent, UNVERIFIED, '"nature" = 2', "AND NOT")
    assert applied is False and queued == []
    queued = []
    builder = _Builder(queued)
    crs = object()
    layer = SimpleNamespace(crs=lambda: crs, subsetString=lambda: "", name=lambda: "communes")
    extent.outcome = UNVERIFIED
    applied = executor.apply_remote_spatial_filter(builder, layer, SimpleNamespace(crs=lambda: crs), ["disjoint"],
                                                   None, None, False, None, None)
    assert applied is False and queued == []
    assert builder.last_error.startswith("The service filter cannot be proved complete")


@pytest.mark.parametrize("provider", ["oapif", "arcgisfeatureserver"])
def test_a_qgis_that_cannot_check_a_service_refuses_those_that_take_no_filter_by_extent(extent, monkeypatch, provider):
    from filtermate_core.domain.source_capability import classify
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.source_capability_probe"], "capability_for_layer",
                        lambda layer: classify(provider, "url='https://example.org/x'"))
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.remote_materializer"], "unfiltered_snapshot",
                        lambda layer: layer, raising=False)
    applied, queued, builder = _apply(extent, UNVERIFIED, None, None)
    assert applied is False and queued == []
    assert builder.last_error.startswith("The service filter cannot be proved complete")


# QGIS writes the keys in the address of every request, and a server stops reading an address at a length of its
# own: 8 KB for most. Read on a real WFS, 25 keys are taken and about 100 are refused; on a server that reads less
# of the longer form a layer writes when it only asks the rectangle of the map, the layer came back empty.

def _keys(count):
    return Outcome(keys=tuple(range(1000, 1000 + count)), complete=True, fetched=count, reason="")


def test_a_list_of_keys_that_fits_in_an_address_is_sent_and_leaves_its_cut_by_extent(extent):
    applied, queued, builder = _apply(extent, _keys(30), None, None)
    assert applied is True and len(queued) == 1 and queued[0].startswith('"id" IN (') and not builder.user_warnings
    # Should the service refuse it all the same, whoever sets the filter finds the cut by extent to set instead.
    assert extent.fallback.take("target", queued[0]) == BOX


def test_a_list_of_keys_too_long_for_an_address_is_not_sent(extent):
    """It was sent: refused by the service, or taken and answered by an empty layer."""
    applied, queued, builder = _apply(extent, _keys(60), None, None)
    assert applied is True and queued == [BOX] and not builder.last_error
    assert any(BY_EXTENT in warning for warning in builder.user_warnings)
    assert extent.fallback.pending() == 0


def test_a_layer_that_asks_by_rectangle_writes_a_longer_address(extent):
    extent.source = "restrictToRequestBBOX='1' typename='a:b' url='https://example.org/wfs'"
    applied, queued, _builder = _apply(extent, _keys(30), None, None)
    assert applied is True and queued == [BOX]
    applied, queued, _builder = _apply(extent, _keys(15), None, None)
    assert applied is True and queued[0].startswith('"id" IN (')


def test_the_length_of_an_address_is_a_setting(extent):
    extent.request_bytes = 64000
    applied, queued, builder = _apply(extent, _keys(60), None, None)
    assert applied is True and queued[0].startswith('"id" IN (') and not builder.user_warnings


def test_a_long_list_stays_a_list_where_an_extent_cannot_say_it(extent):
    """AND NOT has no cut by extent: the keys are sent as before."""
    applied, queued, _builder = _apply(extent, _keys(60), '"nature" = 2', "AND NOT")
    assert applied is True and len(queued) == 1 and '"id" IN (' in queued[0] and BOX not in queued[0]


@pytest.mark.parametrize("provider", ["arcgisfeatureserver"])
def test_a_service_that_takes_no_filter_by_extent_keeps_its_list(extent, monkeypatch, provider):
    from filtermate_core.domain.source_capability import classify
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.source_capability_probe"], "capability_for_layer",
                        lambda layer: classify(provider, "url='https://example.org/x'"))
    applied, queued, _builder = _apply(extent, _keys(60), None, None)
    assert applied is True and queued[0].startswith('"id" IN (')


def test_a_read_that_found_nothing_on_a_qgis_that_checks_replies_is_refused_as_before(extent):
    """Not a cut by extent with the reason of an older QGIS: the server may have answered with an error."""
    extent.checks_replies = True
    applied, queued, builder = _apply(extent, UNVERIFIED, None, None)
    assert applied is False and queued == []
    assert builder.last_error.startswith("The service filter cannot be proved complete")


def test_the_message_of_a_cut_by_extent_names_its_layer(extent):
    """The dock shows one message per text: two layers cut by extent are told apart by their names."""
    _applied, _queued, builder = _apply(extent, TOO_MANY, None, None)
    assert any(warning.startswith("communes: ") and BY_EXTENT in warning for warning in builder.user_warnings)


def test_nothing_is_left_for_a_filter_set_at_once(extent):
    """Without the queue of the dock nobody takes a fallback back: none is left."""
    queued = []
    builder = _Builder(queued)
    set_now = []
    builder.task_params = {}
    crs = object()
    layer = SimpleNamespace(crs=lambda: crs, subsetString=lambda: "", id=lambda: "target", name=lambda: "communes",
                            source=lambda: "typename='a:b' url='https://example.org/wfs'")
    extent.outcome = _keys(10)
    sql = types.ModuleType(f"{_PKG}.infrastructure.database.sql_utils")
    sql.safe_set_subset_string = lambda target, subset: set_now.append(subset) or True
    for name in ("infrastructure", "infrastructure.database"):
        package = types.ModuleType(f"{_PKG}.{name}")
        package.__path__ = []
        sys.modules.setdefault(package.__name__, package)
    sys.modules[sql.__name__] = sql
    try:
        applied = executor.apply_remote_spatial_filter(builder, layer, SimpleNamespace(crs=lambda: crs),
                                                       ["intersects"], None, None, False, None, None)
    finally:
        sys.modules.pop(sql.__name__, None)
    assert applied is True and len(set_now) == 1 and extent.fallback.pending() == 0


def test_a_layer_cut_by_extent_is_marked_so(extent):
    """It keeps features beside the source: used later as a source by its filter, it is refused (source_jobs)."""
    _applied, _queued, _builder = _apply(extent, TOO_MANY, None, None)
    assert extent.cut_by_extent == [BOX]
    extent.cut_by_extent.clear()
    _apply(extent, _keys(10), None, None)
    assert extent.cut_by_extent == []  # an exact list is no cut by extent


# ---------------------------------------------------------------------------
# BBOX (2026-12-07): the box of a target read from the service meets the box of ONE source element.
# It was refused as an invalid geometry (no such test of the union).
# ---------------------------------------------------------------------------

class _Box:
    def __init__(self, *box):
        self.box = box

    def intersects(self, other):
        a, b = self.box, other.box
        return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


class _Read:
    """A feature read from the service, known by its box."""

    def __init__(self, *box):
        self._box = _Box(*box)

    def hasGeometry(self):
        return True

    def geometry(self):
        return self

    def isNull(self):
        return False

    def isEmpty(self):
        return False

    def isGeosValid(self):
        return True

    def constGet(self):
        return self

    def boundingBox(self):
        return self._box


def test_bbox_keeps_what_meets_the_box_of_one_source_element(remote, monkeypatch):
    seen = {}

    def materialize(target, rect, server, matches, limits, feedback):
        seen["matches"] = matches
        return Outcome(keys=(7,), complete=True, fetched=3, reason="")

    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.remote_materializer"], "materialize", materialize)
    queued = []
    builder = _Builder(queued)
    asked = []
    builder._source_boxes = lambda source, buffer_value, buffer_expression: (
        asked.append((buffer_value, buffer_expression)) or [_Box(0, 0, 1, 1), _Box(10, 0, 11, 1)])
    crs = object()
    layer = SimpleNamespace(crs=lambda: crs, subsetString=lambda: "", id=lambda: "target", name=lambda: "communes",
                            source=lambda: "typename='a:b' url='https://example.org/wfs'")
    assert executor.apply_remote_spatial_filter(
        builder, layer, SimpleNamespace(crs=lambda: crs), ["bbox"], 2.0, None, False, None, None) is True
    assert queued == ['"id" IN (7)']
    assert asked == [(2.0, None)]  # the boxes of the buffered elements
    assert seen["matches"](_Read(0.8, 0.8, 2, 2)) is True      # meets the box of the first element
    assert seen["matches"](_Read(5, 0, 6, 1)) is False         # between the elements: the box of their union only


def test_the_legacy_selection_refuses_bbox_instead_of_running_an_intersect(remote, monkeypatch):
    """select-by-location has no test of the boxes: the legacy entry point used to fall back to code 0."""
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.source_capability_probe"], "capability_for_layer",
                        lambda layer: None)
    context = SimpleNamespace(current_predicates={"BBOX": "BBOX", "ST_Intersects": "ST_Intersects"},
                              ogr_source_geom=object())
    with pytest.raises(ValueError, match="BBOX"):
        executor.execute_ogr_spatial_selection(object(), object(), "", context)
