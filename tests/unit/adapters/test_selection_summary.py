"""Selection reads are bounded independently of total size and keep field/geometry requests narrow."""
import importlib
import sys
import types
from unittest.mock import Mock

import pytest

from tests.unit.agent import test_widget_charts_reading as support

chart_bars = support.chart_bars
pytestmark = pytest.mark.unit


class Request(support._Request):
    def setFlags(self, flags):  # noqa: N802 - QGIS
        self.flags = flags
        return self

    def setSubsetOfAttributes(self, attributes):  # noqa: N802 - QGIS
        self.attributes = attributes
        return self

    def setNoAttributes(self):  # noqa: N802 - QGIS
        return self

    def setFilterFids(self, fids):  # noqa: N802 - QGIS
        self.fids = fids
        return self

    def setFilterExpression(self, expression):  # noqa: N802 - QGIS
        self.expression = expression
        return self


class Layer(support._Layer):
    def __init__(self, values=(1, 2), selected=2):
        super().__init__(values, 1_000_000)
        self.selected = selected
        self.requests = []
        self.selectedFeatureIds = Mock(return_value=[11, 12])

    def id(self):
        return "L"

    def providerType(self):  # noqa: N802 - QGIS
        return "memory"

    def selectedFeatureCount(self):  # noqa: N802 - QGIS
        return self.selected

    def featureCount(self):  # noqa: N802 - QGIS
        raise AssertionError("A selected read must not count the entire layer")

    def getFeatures(self, request):  # noqa: N802 - QGIS
        self.requests.append(request)
        return super().getFeatures(request)


@pytest.fixture
def env(chart_bars, monkeypatch):
    widgets = sys.modules[support._PKG + ".adapters.agent.agent_widgets"]
    introspection = sys.modules[support._PKG + ".adapters.public_api.introspection"]
    introspection.layer_statistics = Mock(return_value={"feature_count": 0, "statistics": {"mean": 2.5, "sum": 5}})
    layer = Layer()
    monkeypatch.setattr(widgets, "widget_layer", lambda _row: layer)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsFeatureRequest", Request)
    name = support._PKG + ".adapters.modules.selection_summary"
    monkeypatch.delitem(sys.modules, name, raising=False)
    adapter = importlib.import_module(name)
    row = dict(kind="chart", layer_id="L", field="pop", mode="histogram")
    return types.SimpleNamespace(widgets=widgets, introspection=introspection, layer=layer, adapter=adapter, row=row)


def test_a_small_selection_does_not_count_or_read_the_whole_layer(env):
    bars = [dict(low=1.0, high=2.0, count=800_000)]
    result = env.adapter.read(env.row, bars)
    assert result == dict(value=None, counts=[2], limited=False)
    request, = env.layer.requests
    assert request.fids == [11, 12] and request.attributes == [0]
    assert request.flags == Request.Flag.NoGeometry and request.limit == 6


@pytest.mark.parametrize("indexes, editing, identifier", [([0], False, '"source_id"'), ([], False, "$id"),
                                                           ([0], True, "$id")])
def test_filtered_ogr_uses_an_expression_to_keep_the_subset(env, monkeypatch, indexes, editing, identifier):
    env.layer.providerType = lambda: "ogr"
    env.layer.subsetString = lambda: '"pop" > 0'
    env.layer.primaryKeyAttributes = lambda: indexes
    env.layer.isEditable = lambda: editing
    env.layer.fields = lambda: types.SimpleNamespace(lookupField=lambda _name: 0,
                                                     at=lambda _index: types.SimpleNamespace(name=lambda: "source_id"))
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsExpression",
                        types.SimpleNamespace(quotedColumnRef=lambda name: f'"{name}"'))
    env.adapter.read(env.row, [dict(low=1.0, high=2.0, count=2)])
    request, = env.layer.requests
    assert request.expression == f"{identifier} IN (11, 12)"
    assert not hasattr(request, "fids")
    assert request.attributes == [0] and request.flags == Request.Flag.NoGeometry and request.limit == 6


def test_no_selection_is_inactive_and_does_not_enumerate_ids(env):
    env.layer.selected = 0
    assert env.adapter.read(env.row, []) is None
    env.layer.selectedFeatureIds.assert_not_called()
    assert env.layer.requests == []


def test_oversized_selection_is_reported_before_any_feature_or_id_read(env):
    env.layer.selected = 6
    assert env.adapter.read(env.row, []) == dict(value=None, counts=None, limited=True)
    env.layer.selectedFeatureIds.assert_not_called()
    assert env.layer.requests == []


def test_more_selected_values_than_announced_stop_at_the_limit(env):
    env.layer.values = list(range(1000))
    assert env.adapter.read(env.row, [dict(low=0, high=1000, count=1000)]) == \
        dict(value=None, counts=None, limited=True)
    assert env.layer.read == 6


def test_chart_without_total_bars_does_not_read_selected_features(env):
    assert env.adapter.read(env.row, None) is None
    assert env.layer.requests == []


@pytest.mark.parametrize("aggregate, expected", [("count", 0), ("mean", 2.5), ("sum", 5), ("min", None)])
def test_stats_use_the_existing_selected_statistics_semantics(env, aggregate, expected):
    row = dict(kind="stat", layer_id="L", field="pop", aggregate=aggregate)
    assert env.adapter.read(row) == dict(value=expected, counts=None, limited=False)
    args, kwargs = env.introspection.layer_statistics.call_args
    assert args == ("L", "" if aggregate == "count" else "pop")
    assert kwargs == {"selected_only": True}


def test_web_service_is_refused_without_reading_ids(env):
    env.introspection._refuse_web_service = Mock(side_effect=ValueError("web service"))
    assert env.adapter.read(env.row, []) is None
    env.layer.selectedFeatureIds.assert_not_called()


def test_missing_field_or_deleted_layer_is_safe(env):
    env.row["field"] = "missing"
    assert env.adapter.read(env.row, []) is None
    env.layer.selectedFeatureCount = Mock(side_effect=RuntimeError("deleted"))
    assert env.adapter.read(env.row, []) is None


def test_missing_layer_is_safe(env, monkeypatch):
    monkeypatch.setattr(env.widgets, "widget_layer", lambda _row: None)
    assert env.adapter.read(env.row) is None


class Ahead:
    """What has a long layer read elsewhere (``widgets_driver.Ahead``): the requests it is given, and what it gives."""

    def __init__(self, chosen, values):
        self.chosen, self.values, self.requests = chosen, values, []

    def __call__(self, request, gather):
        self.requests.append(request)
        return gather([types.SimpleNamespace(id=lambda key=key: key, attribute=lambda _index, value=value: value)
                       for key, value in self.values.items()])


@pytest.mark.parametrize("aggregate, expected", [("sum", 6), ("count", 2)])
def test_a_large_selection_is_picked_out_of_the_layer_read_elsewhere(env, aggregate, expected):
    """2026-12-28: it was read on the thread of the interface: 3.7 s for 200 000 places."""
    class Series:
        def __init__(self, numeric):
            self.found = []
            self.add = self.found.append

        def summary(self):
            return dict(sum=sum(self.found))
    env.introspection._Series = Series
    env.layer.fields = lambda: types.SimpleNamespace(
        lookupField=lambda _name: 0, at=lambda _index: types.SimpleNamespace(isNumeric=lambda: True))
    ahead = Ahead(frozenset((1, 3, 9)), {0: 1, 1: 2, 2: 3, 3: 4})  # 9: the filter of the layer hides it
    row = dict(kind="stat", layer_id="L", field="pop", aggregate=aggregate)
    assert env.adapter.read(row, None, ahead) == dict(value=expected, counts=None, limited=False)
    request, = ahead.requests
    assert not hasattr(request, "fids") and not hasattr(request, "expression") and request.limit == -1
    assert env.layer.requests == [] and not env.introspection.layer_statistics.called
    env.layer.selectedFeatureIds.assert_not_called()


def test_the_bars_of_a_large_selection_are_counted_where_it_is_read(env):
    ahead = Ahead(frozenset((1, 3)), {0: 1, 1: 1, 2: 3, 3: 4})
    bars = [dict(low=0.0, high=2.0, count=2), dict(low=2.0, high=4.0, count=2)]
    assert env.adapter.read(env.row, bars, ahead) == dict(value=None, counts=[1, 1], limited=False)
    assert env.layer.requests == []


def test_a_few_features_of_a_long_layer_are_asked_for_by_their_ids(env):
    """Reading the whole of a layer of millions for them would take longer than they do."""
    ahead = Ahead(None, {11: 1, 12: 4})
    assert env.adapter.read(env.row, [dict(low=0.0, high=4.0, count=9)], ahead) == dict(
        value=None, counts=[2], limited=False)
    request, = ahead.requests
    assert request.fids == [11, 12] and env.layer.requests == []
