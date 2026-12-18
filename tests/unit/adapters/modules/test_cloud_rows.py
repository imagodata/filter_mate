# -*- coding: utf-8 -*-
"""What a range and a list of values read on a point cloud (adapters/modules/cloud_rows.py), on fakes of QGIS."""
import importlib
import json
from pathlib import Path
import sys
import types

import pytest

pytestmark = pytest.mark.unit
_PKG = "fm_cloud_rows_test"


class Stats:
    """``QgsPointCloudStatistics``: the codes by ``classesOf``, their points in the JSON."""

    def __init__(self, counts=None, minimums=None, maximums=None, sampled=0):
        self.counts, self.minimums, self.maximums, self.sampled = counts or {}, minimums or {}, maximums or {}, sampled

    def classesOf(self, attribute):
        return list(self.counts.get(attribute, {}))

    def toStatisticsJson(self):
        stats = {name: {"class-count": {str(code): count for code, count in found.items()}}
                 for name, found in self.counts.items()}
        return json.dumps({"stats": stats}).encode()

    def minimum(self, attribute):
        return self.minimums.get(attribute, float("nan"))

    def maximum(self, attribute):
        return self.maximums.get(attribute, float("nan"))

    def sampledPointsCount(self):
        return self.sampled


class Attribute:
    def __init__(self, name, kind=6):
        self._name, self._kind = name, kind

    def name(self):
        return self._name

    def type(self):
        return self._kind


class Cloud:
    PointCloudStatisticsCalculationState = types.SimpleNamespace(Calculated="calculated")

    def __init__(self, names=("X", "Y", "Z", "Intensity", "Classification", "ReturnNumber", "NIR", "Amplitude"),
                 stats=None, points=1000, provider="copc", renderer=None, subset=""):
        self._names, self._stats, self._points, self._provider = names, stats, points, provider
        self._renderer, self._subset = renderer, subset

    def statisticsCalculationState(self):
        return "calculated" if self._stats is not None and self._stats.sampled else "calculating"

    def source(self):
        return "/data/tile.copc.laz"

    def attributes(self):
        kinds = {"Amplitude": 8}
        return types.SimpleNamespace(attributes=lambda: [Attribute(name, kinds.get(name, 6)) for name in self._names])

    def statistics(self):
        return self._stats

    def pointCount(self):
        return self._points

    def providerType(self):
        return self._provider

    def name(self):
        return "LiDAR"

    def subsetString(self):
        return self._subset

    def renderer(self):
        return self._renderer


WHOLE = Stats(counts={"Classification": {2: 600, 6: 300, 1: 100}, "ReturnNumber": {1: 700, 2: 300}},
              minimums={"Z": 140.5, "Intensity": 0, "Amplitude": -2.5}, maximums={"Z": 304.25, "Intensity": 255,
                                                                               "Amplitude": 7.25}, sampled=1000)


@pytest.fixture
def rows(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.qgis", ".core", ".core.modules",
                   ".filtermate_core", ".filtermate_core.domain"):
        package = types.ModuleType(_PKG + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, _PKG + ".adapters.qgis.point_cloud_capability",
                        types.SimpleNamespace(is_point_cloud_layer=lambda layer: isinstance(layer, Cloud)))
    module = importlib.import_module(_PKG + ".adapters.modules.cloud_rows")
    words = types.SimpleNamespace(translate=lambda _context, text: text)
    monkeypatch.setattr(module, "QCoreApplication", words)
    monkeypatch.setattr(module, "_tr", lambda text: text)
    yield module
    for name in [name for name in sys.modules if name.startswith(_PKG)]:
        sys.modules.pop(name, None)


def test_the_attributes_of_a_cloud_are_those_a_filter_reads(rows):
    cloud = Cloud(stats=WHOLE)
    assert rows.names(cloud)[:4] == ["Classification", "Z", "Intensity", "ReturnNumber"]
    assert "X" not in rows.names(cloud) and "Y" not in rows.names(cloud)
    assert rows.names(cloud, "values") == ["Classification", "ReturnNumber"]  # a measure takes a range


def test_an_attribute_is_written_as_the_cloud_writes_it(rows):
    cloud = Cloud(stats=WHOLE)
    assert rows.spelled(cloud, "classification") == "Classification"
    assert rows.spelled(cloud, "Infrared") == "NIR"  # its other name
    assert rows.spelled(cloud, "Nothing") == "Nothing"


def test_a_class_is_a_list_a_measure_a_range(rows):
    assert rows.kind_for("Classification") == "values" and rows.kind_for("ReturnNumber") == "values"
    assert rows.kind_for("Z") == "range" and rows.kind_for("Intensity") == "range"


def test_the_classes_are_a_list_of_codes_shown_by_their_names(rows):
    cloud = Cloud(stats=WHOLE)
    assert rows.options(cloud, "values", "Classification") == dict(values=[1, 2, 6], coding="las")
    assert rows.options(cloud, "values", "ReturnNumber") == dict(values=[1, 2], coding="")


def test_a_range_takes_the_extremes_QGIS_read(rows):
    cloud = Cloud(stats=WHOLE)
    assert rows.options(cloud, "range", "Z") == dict(minimum=140.5, maximum=304.25, integer=False)
    assert rows.options(cloud, "range", "Intensity") == dict(minimum=0.0, maximum=255.0, integer=True)
    assert rows.options(cloud, "range", "Amplitude")["integer"] is False  # a float of the cloud


@pytest.mark.parametrize("kind, field, said", [
    ("values", "Z", "a range filters it"), ("chart", "Classification", "no features"),
    ("range", "Nothing", "has no attribute"), ("range", "GpsTime", "has no attribute")])
def test_what_a_cloud_does_not_take_is_said(rows, kind, field, said):
    with pytest.raises(rows.WidgetError, match=said):
        rows.options(Cloud(stats=WHOLE), kind, field)


def test_statistics_not_read_yet_are_said(rows):
    cloud = Cloud(stats=Stats(sampled=0))
    with pytest.raises(rows.WidgetError, match="not read"):
        rows.options(cloud, "values", "Classification")
    with pytest.raises(rows.WidgetError, match="not read"):
        rows.options(cloud, "range", "Z")


def test_a_section_asks_no_attribute_and_draws_the_elevations(rows, monkeypatch):
    cuts = types.SimpleNamespace(refusal=lambda layer: "")
    monkeypatch.setitem(sys.modules, _PKG + ".adapters.modules.cloud_cuts", cuts)
    cloud = Cloud(stats=Stats(sampled=0))  # its statistics not read yet: a section reads none
    assert rows.names(cloud, "cloud_cut") == ["Z"]
    assert rows.options(cloud, "cloud_cut", "") == {}
    assert rows.title("", "cloud_cut") == "Section" and rows.title("Z") != "Section"
    cuts.refusal = lambda layer: "QGIS is still indexing it."
    with pytest.raises(rows.WidgetError, match="still indexing"):
        rows.options(cloud, "cloud_cut", "")


def test_the_elevations_of_an_ept_cloud_are_refused(rows):
    with pytest.raises(rows.WidgetError, match="EPT"):
        rows.options(Cloud(stats=WHOLE, provider="ept"), "range", "Z")
    assert rows.options(Cloud(stats=WHOLE, provider="ept"), "range", "Intensity")["maximum"] == 255.0


def test_the_points_of_each_class_only_when_QGIS_read_the_whole_cloud(rows):
    assert rows.points(Cloud(stats=WHOLE), "Classification") == {1: 100, 2: 600, 6: 300}
    sampled = Stats(counts=WHOLE.counts, sampled=1000)
    assert rows.points(Cloud(stats=sampled, points=7_400_000), "Classification") is None  # a sample: far off
    assert rows.points(Cloud(stats=Stats()), "Classification") is None


def test_a_widget_given_no_name_is_named_as_in_exploring(rows):
    assert rows.title("Classification") == "Classes"
    assert rows.title("ReturnNumber") == "Return number" and rows.title("Z") == "Z"
    assert rows.title("Amplitude") == "Amplitude"


def test_the_colours_are_those_of_its_legend(rows):
    def category(value, color, shown=True):
        return types.SimpleNamespace(value=lambda: value, color=lambda: types.SimpleNamespace(name=lambda: color),
                                     renderState=lambda: shown)
    legend = types.SimpleNamespace(attribute=lambda: "Classification", categories=lambda: [
        category(2, "#aa5500"), category(6, "#ff0000"), category(9, "#0000ff", shown=False)])
    cloud = Cloud(stats=WHOLE, renderer=legend)
    assert rows.value_colors(cloud, "Classification", [1, 2, 6, 9]) == {2: "#aa5500", 6: "#ff0000"}
    assert rows.value_colors(cloud, "Classification") == {2: "#aa5500", 6: "#ff0000"}
    assert rows.value_colors(cloud, "ReturnNumber", [1]) == {}  # drawn by another attribute
    ramp = types.SimpleNamespace(attribute=lambda: "Z")
    assert rows.value_colors(Cloud(stats=WHOLE, renderer=ramp), "Classification") == {}


def test_statistics_perhaps_read_through_a_filter_wait_for_the_whole_cloud(rows, monkeypatch):
    """A cloud of a project opens with its filter, and QGIS reads its statistics through it: a widget made of them
    would leave the other classes out for good. The whole cloud is read first."""
    adapter = sys.modules[_PKG + ".adapters.qgis.point_cloud_layer_adapter"]
    made = []

    class Reading:
        def __init__(self, key):
            self.waiting = []
            made.append(key)
    monkeypatch.setattr(adapter, "_WholeReading", Reading)
    monkeypatch.setattr(adapter, "_whole", {})
    monkeypatch.setattr(adapter, "_reading", {})
    monkeypatch.setattr(adapter, "_failed", set())
    through = Stats(counts={"Classification": {2: 395}}, minimums={"Z": 150.0}, maximums={"Z": 160.0}, sampled=395)
    cloud = Cloud(stats=through, points=1000, subset='"Classification" = 2')
    with pytest.raises(rows.WidgetError, match="not read"):
        rows.options(cloud, "values", "Classification")
    with pytest.raises(rows.WidgetError, match="not read"):
        rows.options(cloud, "range", "Z")
    assert made == [("/data/tile.copc.laz", "copc", 1000)]  # one reading for both
    adapter._whole[made[0]] = WHOLE
    assert rows.options(cloud, "values", "Classification") == dict(values=[1, 2, 6], coding="las")
    assert rows.options(cloud, "range", "Z")["maximum"] == 304.25
