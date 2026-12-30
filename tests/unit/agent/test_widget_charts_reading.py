# -*- coding: utf-8 -*-
"""The bars of a chart widget read from its layer: never more features than the limit, whatever the count says."""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_widget_charts_test"


class _Request:
    class Flag:
        NoGeometry = 1

    def __init__(self):
        self.limit = -1

    def setFlags(self, _flags):  # noqa: N802 - QGIS name
        return self

    def setSubsetOfAttributes(self, _attributes):  # noqa: N802 - QGIS name
        return self

    def setLimit(self, limit):  # noqa: N802 - QGIS name
        self.limit = limit
        return self


class _Layer:
    def __init__(self, values, count):
        self.values, self.count, self.read = values, count, 0

    def fields(self):
        return types.SimpleNamespace(lookupField=lambda name: 0 if name == "pop" else -1)

    def featureCount(self):  # noqa: N802 - QGIS name
        return self.count

    def getFeatures(self, request):  # noqa: N802 - QGIS name
        for number, value in enumerate(self.values):
            if 0 <= request.limit <= number:
                return
            self.read += 1
            yield types.SimpleNamespace(attribute=lambda _index, value=value: value)


def _agent_widgets(monkeypatch):
    # The module alone, under a private package: the __init__ of adapters loads every backend.
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                       (".adapters.public_api", None)):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)] if path else []
        monkeypatch.setitem(sys.modules, _PKG + name, package)
    introspection = types.ModuleType(_PKG + ".adapters.public_api.introspection")
    introspection.MAX_STAT_FEATURES = 5
    introspection._refuse_web_service = lambda layer: None
    monkeypatch.setitem(sys.modules, introspection.__name__, introspection)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsFeatureRequest", _Request, raising=False)
    agent_widgets = importlib.import_module(_PKG + ".adapters.agent.agent_widgets")
    return agent_widgets


@pytest.fixture
def chart_bars(monkeypatch):
    agent_widgets = _agent_widgets(monkeypatch)
    layers = {}
    monkeypatch.setattr(agent_widgets, "widget_layer", lambda widget: layers.get(widget["layer_id"]))

    def read(layer, mode="histogram"):
        layers["L1"] = layer
        return agent_widgets.chart_bars({"layer_id": "L1", "field": "pop", "mode": mode})
    return read


@pytest.mark.parametrize("count", [-1, -2])
def test_a_count_the_provider_does_not_know_reads_no_more_than_the_limit(chart_bars, count):
    layer = _Layer(list(range(1000)), count)
    assert chart_bars(layer) is None
    assert layer.read == 6  # the limit, and one more to know it is passed


def test_within_the_limit_the_bars_are_read(chart_bars):
    layer = _Layer([1, 2, 2, 3], -1)
    assert sum(bar["count"] for bar in chart_bars(layer)) == 4
    assert [bar["count"] for bar in chart_bars(_Layer(["a", "b", "a"], 3), mode="categories")] == [2, 1]


def test_a_known_count_beyond_the_limit_reads_nothing(chart_bars):
    layer = _Layer(list(range(10)), 10)
    assert chart_bars(layer) is None and layer.read == 0


@pytest.mark.parametrize("aggregate", ["sum", "mean", "min"])
def test_a_figure_of_texts_a_task_would_read_is_none_and_is_not_read(monkeypatch, aggregate):
    """2026-12-28: past 50 000 features, the sum of a field of texts was 0, and nothing under them."""
    agent_widgets, numeric, asked = _agent_widgets(monkeypatch), [False], []
    introspection = sys.modules[_PKG + ".adapters.public_api.introspection"]
    introspection._Series = introspection.layer_statistics = None  # nothing is worked out
    layer = _Layer([1, 2], 2)
    layer.fields = lambda: types.SimpleNamespace(
        lookupField=lambda name: 0 if name == "pop" else -1,
        at=lambda _index: types.SimpleNamespace(isNumeric=lambda: numeric[0]))
    monkeypatch.setattr(agent_widgets, "widget_layer", lambda _widget: layer)

    def ahead(_request, _gather):
        asked.append("a task")
    widget = {"layer_id": "L1", "field": "pop", "aggregate": aggregate}
    assert agent_widgets.stat_value(widget, ahead=ahead) is None and asked == []
    assert agent_widgets.stat_value(dict(widget, field="gone"), ahead=ahead) is None and asked == []
    numeric[0] = True
    agent_widgets.stat_value(widget, ahead=ahead)
    assert asked == ["a task"]


@pytest.fixture
def adapter(monkeypatch):
    """agent_widgets alone, its layer ``L1`` with ``subset`` as its filter, values quoted as QGIS would."""
    agent_widgets = _agent_widgets(monkeypatch)
    layer = types.SimpleNamespace(id=lambda: "L1", subset="", read=0)

    def subset_string():
        layer.read += 1
        return layer.subset
    layer.subsetString = subset_string
    monkeypatch.setattr(agent_widgets, "widget_layer", lambda widget: layer)
    monkeypatch.setattr(agent_widgets, "quote_field", lambda name: '"' + name + '"')
    monkeypatch.setattr(agent_widgets, "value_quoter", lambda _layer: lambda value: "'" + str(value) + "'")
    return agent_widgets, layer


def test_a_chart_without_a_choice_applied_does_not_filter_and_its_filter_is_not_read(adapter):
    agent_widgets, layer = adapter
    layer.subset = "\"kind\" IN ('a')"
    chart = {"kind": "chart", "layer_id": "L1", "field": "kind", "mode": "categories"}
    assert agent_widgets.filters_now(chart) is False and layer.read == 0
    applied = dict(chart, applied_pick=dict(values=["a"], named=["a", "b"], others=False))
    assert agent_widgets.filters_now(applied) is True
    layer.subset = "\"kind\" IN ('b')"
    assert agent_widgets.filters_now(applied) is False


def test_the_rest_of_a_filter_given_is_read_from_it(adapter):
    agent_widgets, layer = adapter
    applied = {"kind": "chart", "layer_id": "L1", "field": "kind", "mode": "categories",
               "applied_pick": dict(values=["a"], named=["a", "b"], others=False)}
    layer.subset = "\"kind\" IN ('a') AND \"n\" > 1"
    assert agent_widgets.other_filters(applied) == ('"n" > 1',)
    read = layer.read
    assert agent_widgets.other_filters(applied, "\"town\" = 2 AND \"kind\" IN ('a')") == ('"town" = 2',)
    assert layer.read == read


def test_the_count_of_a_filter_that_is_not_exactly_the_one_asked_is_said_about(adapter, monkeypatch):
    """2026-12-28: a widget of the agent wrote 45 where FILTERING says « ≈ 45 »."""
    agent_widgets, layer = adapter
    layer.providerType = lambda: "memory"
    base = _PKG + ".adapters.qgis"
    for name, content in (("", {}), (".source_capability_probe", {"counts_cheaply": lambda layer: True}),
                          (".feature_count", {"_file_times": None, "_is_geopackage": None, "read_by_qgis": None,
                                              "exact_feature_count": lambda layer: 45,
                                              "of_result": lambda layer, count: (layer.id(), count)})):
        module = types.ModuleType(base + name)
        module.__dict__.update(content)
        monkeypatch.setitem(sys.modules, base + name, module)
    assert agent_widgets.stat_value({"kind": "stat", "layer_id": "L1", "aggregate": "count"}) == ("L1", 45)


def test_the_features_the_map_shows_of_a_long_layer_are_counted_elsewhere(monkeypatch):
    """2026-12-28: ``layer_statistics`` counted them on the thread of the interface, at each move of the map."""
    agent_widgets, asked = _agent_widgets(monkeypatch), []
    sys.modules[_PKG + ".adapters.public_api.introspection"].layer_statistics = None  # not to be called

    class Request(_Request):
        class Flag:
            NoGeometry, ExactIntersect = 1, 2
        flag = 0

        def flags(self):
            return self.flag

        def setFlags(self, flags):  # noqa: N802 - QGIS name
            self.flag = flags
            return self

        def setNoAttributes(self):  # noqa: N802 - QGIS name
            return self

        def setFilterRect(self, rect):  # noqa: N802 - QGIS name
            self.rect = rect
            return self
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsFeatureRequest", Request, raising=False)
    monkeypatch.setattr(agent_widgets, "widget_layer", lambda _widget: _Layer([], 0))
    given = [5]

    def ahead(request, gather):
        asked.append((request.rect, request.flag, request.limit))
        return gather([types.SimpleNamespace(id=lambda: 1)] * given[0])
    widget = {"kind": "stat", "layer_id": "L1", "aggregate": "count"}
    assert agent_widgets.stat_value(widget, extent="the map", ahead=ahead) == 5.0
    assert asked == [("the map", 3, 6)]
    given[0] = 6
    assert agent_widgets.stat_value(widget, extent="the map", ahead=ahead) is None, "more than a reading takes"
