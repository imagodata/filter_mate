# -*- coding: utf-8 -*-
"""Defensive reading of a point cloud layer and subset application.

``adapters/qgis/point_cloud_layer_adapter.py`` is loaded by path under a
private synthetic package; the WP-A domain dataclasses it imports are
stubbed with contract-shaped frozen dataclasses so this suite does not
depend on the real domain module. Layers are plain Python fakes.
"""
import importlib.util
import json
import logging
import math
import os
import sys
import types
from dataclasses import dataclass
from typing import Optional, Tuple
from unittest.mock import MagicMock

import pytest

_PKG = "filter_mate_pc_adp"
_PROJECT_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


@dataclass(frozen=True)
class _AttributeSummary:
    name: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None


@dataclass(frozen=True)
class _LayerSummary:
    layer_id: str
    layer_name: str
    provider: str = ""
    point_count: int = -1
    attributes: Tuple[str, ...] = ()
    classes: Tuple[Tuple[int, int], ...] = ()
    ranges: Tuple[_AttributeSummary, ...] = ()
    statistics_available: bool = False
    current_subset: str = ""

    def has_attribute(self, name):
        return name in self.attributes

    @property
    def class_codes(self):
        return tuple(code for code, _ in self.classes)

    def range_of(self, name):
        for item in self.ranges:
            if item.name == name:
                return item
        return None


def _install_package() -> None:
    if _PKG in sys.modules:
        return

    root = types.ModuleType(_PKG)
    root.__path__ = [_PROJECT_ROOT]
    sys.modules[_PKG] = root
    for sub in ("adapters", "adapters.qgis", "filtermate_core", "filtermate_core.domain"):
        full = f"{_PKG}.{sub}"
        mod = types.ModuleType(full)
        mod.__path__ = [os.path.join(_PROJECT_ROOT, *sub.split("."))]
        sys.modules[full] = mod

    criteria_mod = types.ModuleType(f"{_PKG}.filtermate_core.domain.point_cloud_filter_criteria")
    criteria_mod.PointCloudAttributeSummary = _AttributeSummary
    criteria_mod.PointCloudLayerSummary = _LayerSummary
    # The attribute registry (real, pure) imports these two from the criteria module.
    real_path = os.path.join(_PROJECT_ROOT, "filtermate_core", "domain", "point_cloud_filter_criteria.py")
    real_spec = importlib.util.spec_from_file_location(f"{_PKG}_real_criteria", real_path)
    real_criteria = importlib.util.module_from_spec(real_spec)
    real_spec.loader.exec_module(real_criteria)
    criteria_mod.AttributeRange = real_criteria.AttributeRange
    criteria_mod.format_number = real_criteria.format_number
    sys.modules[f"{_PKG}.filtermate_core.domain.point_cloud_filter_criteria"] = criteria_mod

    full = f"{_PKG}.adapters.qgis.point_cloud_layer_adapter"
    path = os.path.join(_PROJECT_ROOT, "adapters", "qgis", "point_cloud_layer_adapter.py")
    spec = importlib.util.spec_from_file_location(full, path)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = f"{_PKG}.adapters.qgis"
    sys.modules[full] = mod
    spec.loader.exec_module(mod)


_install_package()
adapter = sys.modules[f"{_PKG}.adapters.qgis.point_cloud_layer_adapter"]


class _Attribute:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class _AttributeCollection:
    def __init__(self, names):
        self._names = names

    def attributes(self):
        return [_Attribute(n) for n in self._names]


class _Stats:
    """``QgsPointCloudStatistics``: ``classesOf`` lists the codes, their counts are in the JSON only."""

    def __init__(self, classes=None, minimums=None, maximums=None, sampled=0,
                 classes_raises=False, json_raises=False, range_raises=False):
        self._classes = classes
        self._min = minimums or {}
        self._max = maximums or {}
        self._sampled = sampled
        self._classes_raises = classes_raises
        self._json_raises = json_raises
        self._range_raises = range_raises

    def classesOf(self, attribute):
        if self._classes_raises:
            raise RuntimeError("stats not ready")
        return list(self._classes or {}) if attribute == "Classification" else []

    def toStatisticsJson(self):
        if self._json_raises:
            raise RuntimeError("no json")
        counts = {str(code): count for code, count in (self._classes or {}).items()}
        return json.dumps({"sampled-points": self._sampled, "stats": {"Classification": {"class-count": counts}}}).encode()

    def minimum(self, attribute):
        if self._range_raises:
            raise RuntimeError("no stats")
        return self._min.get(attribute, float("nan"))

    def maximum(self, attribute):
        if self._range_raises:
            raise RuntimeError("no stats")
        return self._max.get(attribute, float("nan"))

    def sampledPointsCount(self):
        return self._sampled


class _Layer:
    """Duck-typed ``QgsPointCloudLayer`` fake; ``None`` stats means no ``statistics`` attribute."""

    def __init__(self, layer_id="pc1", name="tile.copc.laz", provider="copc", point_count=1_000_000,
                 attributes=("X", "Y", "Z", "Classification", "Intensity"), stats=None,
                 subset="", set_result=True, set_raises=False, repaint_raises=False,
                 stats_raises=False, attributes_raise=False, count_raises=False, subset_raises=False):
        self._id = layer_id
        self._name = name
        self._provider = provider
        self._point_count = point_count
        self._attributes = attributes
        self._stats = stats
        self._subset = subset
        self._set_result = set_result
        self._set_raises = set_raises
        self._repaint_raises = repaint_raises
        self._attributes_raise = attributes_raise
        self._count_raises = count_raises
        self._subset_raises = subset_raises
        self.applied = []
        self.repaints = 0
        if stats is not None or stats_raises:
            self._stats_raises = stats_raises
            self.statistics = self._statistics

    def id(self):
        return self._id

    def name(self):
        return self._name

    def providerType(self):
        return self._provider

    def pointCount(self):
        if self._count_raises:
            raise RuntimeError("index not loaded")
        return self._point_count

    def attributes(self):
        if self._attributes_raise:
            raise RuntimeError("no index")
        return _AttributeCollection(self._attributes)

    def _statistics(self):
        if self._stats_raises:
            raise RuntimeError("statistics failed")
        return self._stats

    def subsetString(self):
        if self._subset_raises:
            raise RuntimeError("gone")
        return self._subset

    def setSubsetString(self, subset):
        if self._set_raises:
            raise RuntimeError("provider rejected")
        self.applied.append(subset)
        if self._set_result:
            self._subset = subset
        return self._set_result

    def triggerRepaint(self):
        if self._repaint_raises:
            raise RuntimeError("canvas gone")
        self.repaints += 1


class TestReadSummaryBasics:
    def test_identity_and_counts(self):
        summary = adapter.read_point_cloud_summary(_Layer(subset="Classification = 2"))
        assert summary.layer_id == "pc1"
        assert summary.layer_name == "tile.copc.laz"
        assert summary.provider == "copc"
        assert summary.point_count == 1_000_000
        assert summary.current_subset == "Classification = 2"
        assert summary.attributes == ("X", "Y", "Z", "Classification", "Intensity")
        assert summary.has_attribute("Z") and not summary.has_attribute("GpsTime")

    def test_no_statistics_method(self):
        summary = adapter.read_point_cloud_summary(_Layer())
        assert summary.classes == ()
        assert summary.ranges == ()
        assert summary.statistics_available is False

    def test_range_attributes_constant(self):
        assert adapter.POINT_CLOUD_RANGE_ATTRIBUTES == ("Z", "Intensity", "ReturnNumber", "NumberOfReturns", "GpsTime")


class TestReadSummaryClasses:
    def test_classes_of_sorted_by_code_with_counts(self):
        stats = _Stats(classes={6: 50, 2: 100, 1: 3}, sampled=153)
        summary = adapter.read_point_cloud_summary(_Layer(stats=stats, point_count=153))
        assert summary.classes == ((1, 3), (2, 100), (6, 50))
        assert summary.class_codes == (1, 2, 6)
        assert summary.statistics_available is True

    def test_the_counts_of_a_sample_are_not_those_of_the_cloud(self):
        stats = _Stats(classes={2: 255_296, 6: 69_969, 7: 1}, sampled=992_531)
        summary = adapter.read_point_cloud_summary(_Layer(stats=stats, point_count=7_401_804))
        assert summary.classes == ((2, -1), (6, -1), (7, -1))

    def test_a_cloud_read_whole_keeps_its_counts(self):
        stats = _Stats(classes={2: 3000, 6: 1000}, sampled=5000)
        assert adapter.read_point_cloud_summary(_Layer(stats=stats, point_count=5000)).classes == ((2, 3000), (6, 1000))

    def test_codes_without_their_counts(self):
        stats = _Stats(classes={6: 50, 2: 100}, sampled=10, json_raises=True)
        assert adapter.read_point_cloud_summary(_Layer(stats=stats)).classes == ((2, -1), (6, -1))

    def test_statistics_not_computed_yet(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats=_Stats(classes={}, sampled=1_000_000)))
        assert summary.classes == ()

    def test_class_statistics_raising_gives_empty(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats=_Stats(classes_raises=True)))
        assert summary.classes == ()
        assert summary.statistics_available is False

    def test_another_attribute_counted_by_value(self):
        assert adapter.class_counts(_Layer(stats=_Stats(classes={2: 1})), "Intensity") == {}

    def test_stats_without_class_accessors(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats=types.SimpleNamespace(sampledPointsCount=lambda: 10)))
        assert summary.classes == ()
        assert summary.statistics_available is True

    def test_sampled_points_only_marks_statistics_available(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats=_Stats(sampled=500)))
        assert summary.classes == ()
        assert summary.statistics_available is True

    def test_sampled_points_zero_without_classes(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats=_Stats(sampled=0)))
        assert summary.statistics_available is False


class TestReadSummaryRanges:
    def test_ranges_only_for_present_attributes(self):
        stats = _Stats(minimums={"Z": 1.5, "Intensity": 0, "ReturnNumber": 1},
                       maximums={"Z": 250.0, "Intensity": 65535, "ReturnNumber": 5})
        summary = adapter.read_point_cloud_summary(_Layer(stats=stats))
        # Classification is offered as a condition (class AND height above the DTM)
        assert [r.name for r in summary.ranges] == ["Z", "Intensity", "Classification"]
        assert summary.range_of("Classification") == _AttributeSummary("Classification", None, None)
        assert summary.range_of("Z") == _AttributeSummary("Z", 1.5, 250.0)
        assert summary.range_of("Intensity") == _AttributeSummary("Intensity", 0.0, 65535.0)
        assert summary.range_of("ReturnNumber") is None

    def test_other_attributes_follow_in_layer_order(self):
        stats = _Stats(minimums={"ScanAngleRank": -20.5, "Z": 2.0, "UserData": 0},
                       maximums={"ScanAngleRank": 19.0, "Z": 8.0, "UserData": 3})
        layer = _Layer(attributes=("X", "Y", "UserData", "Classification", "ScanAngleRank", "Z"), stats=stats)
        summary = adapter.read_point_cloud_summary(layer)
        assert [r.name for r in summary.ranges] == ["Z", "UserData", "Classification", "ScanAngleRank"]
        assert summary.range_of("ScanAngleRank") == _AttributeSummary("ScanAngleRank", -20.5, 19.0)

    def test_ranges_follow_constant_order(self):
        stats = _Stats(minimums={"GpsTime": 1.0, "Z": 2.0}, maximums={"GpsTime": 9.0, "Z": 8.0})
        layer = _Layer(attributes=("GpsTime", "NumberOfReturns", "Z"), stats=stats)
        summary = adapter.read_point_cloud_summary(layer)
        assert [r.name for r in summary.ranges] == ["Z", "NumberOfReturns", "GpsTime"]

    def test_nan_none_and_infinite_bounds_become_none(self):
        stats = _Stats(minimums={"Z": float("nan"), "Intensity": None},
                       maximums={"Z": float("inf"), "Intensity": "not a number"})
        summary = adapter.read_point_cloud_summary(_Layer(stats=stats))
        assert summary.range_of("Z") == _AttributeSummary("Z", None, None)
        assert summary.range_of("Intensity") == _AttributeSummary("Intensity", None, None)

    def test_range_accessors_raising(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats=_Stats(range_raises=True)))
        assert summary.range_of("Z") == _AttributeSummary("Z", None, None)

    def test_stats_without_range_accessors(self):
        stats = types.SimpleNamespace(classesOf=lambda a: [2])
        summary = adapter.read_point_cloud_summary(_Layer(stats=stats))
        assert summary.range_of("Z") == _AttributeSummary("Z", None, None)
        assert summary.classes == ((2, -1),)

    def test_no_ranges_without_stats_object(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats_raises=True))
        assert summary.ranges == ()


class TestReadSummaryDefensive:
    def test_statistics_raising(self):
        summary = adapter.read_point_cloud_summary(_Layer(stats_raises=True))
        assert summary.layer_id == "pc1"
        assert summary.classes == ()
        assert summary.statistics_available is False

    def test_attributes_raising(self):
        summary = adapter.read_point_cloud_summary(_Layer(attributes_raise=True, stats=_Stats(minimums={"Z": 1})))
        assert summary.attributes == ()
        assert summary.ranges == ()

    def test_attribute_collection_without_attributes_method(self):
        layer = _Layer()
        layer.attributes = lambda: [_Attribute("Z"), _Attribute("")]
        assert adapter.read_point_cloud_summary(layer).attributes == ("Z",)

    def test_point_count_raising_or_invalid(self):
        assert adapter.read_point_cloud_summary(_Layer(count_raises=True)).point_count == -1
        assert adapter.read_point_cloud_summary(_Layer(point_count="lots")).point_count == -1
        assert adapter.read_point_cloud_summary(_Layer(point_count=True)).point_count == -1
        assert adapter.read_point_cloud_summary(_Layer(point_count=12.0)).point_count == 12

    def test_subset_string_raising_or_none(self):
        assert adapter.read_point_cloud_summary(_Layer(subset_raises=True)).current_subset == ""
        assert adapter.read_point_cloud_summary(_Layer(subset=None)).current_subset == ""

    def test_plain_object_and_none(self):
        for layer in (object(), None, 42):
            summary = adapter.read_point_cloud_summary(layer)
            assert summary.layer_id == ""
            assert summary.layer_name == ""
            assert summary.point_count == -1
            assert summary.attributes == ()
            assert summary.statistics_available is False

    def test_layer_whose_every_method_raises(self):
        class _Broken:
            def __getattr__(self, name):
                def boom(*args, **kwargs):
                    raise RuntimeError(name)
                return boom

        summary = adapter.read_point_cloud_summary(_Broken())
        assert summary.layer_id == ""
        assert summary.classes == ()
        assert summary.ranges == ()


class TestApplySubset:
    def test_success_applies_and_repaints(self, caplog):
        layer = _Layer()
        with caplog.at_level(logging.INFO, logger=adapter.__name__):
            assert adapter.apply_point_cloud_subset(layer, "Classification = 2") is True
        assert layer.applied == ["Classification = 2"]
        assert layer.repaints == 1
        assert any("[PC] subset applied" in record.message for record in caplog.records)

    def test_empty_and_none_clear_the_filter(self):
        layer = _Layer(subset="Z > 1")
        assert adapter.apply_point_cloud_subset(layer, "") is True
        assert adapter.apply_point_cloud_subset(layer, None) is True
        assert layer.applied == ["", ""]
        assert layer.subsetString() == ""

    def test_provider_rejection_returns_false(self, caplog):
        layer = _Layer(set_result=False)
        with caplog.at_level(logging.WARNING, logger=adapter.__name__):
            assert adapter.apply_point_cloud_subset(layer, "Bogus = 1") is False
        assert layer.repaints == 0
        assert any("rejected" in record.message for record in caplog.records)

    def test_exception_returns_false(self, caplog):
        layer = _Layer(set_raises=True)
        with caplog.at_level(logging.WARNING, logger=adapter.__name__):
            assert adapter.apply_point_cloud_subset(layer, "Z > 1") is False
        assert any("setSubsetString failed" in record.message for record in caplog.records)

    def test_repaint_failure_does_not_fail_apply(self):
        layer = _Layer(repaint_raises=True)
        assert adapter.apply_point_cloud_subset(layer, "Z > 1") is True
        assert layer.applied == ["Z > 1"]

    def test_none_return_from_provider_is_failure(self):
        layer = _Layer(set_result=None)
        assert adapter.apply_point_cloud_subset(layer, "Z > 1") is False

    def test_layer_without_set_subset_string(self):
        assert adapter.apply_point_cloud_subset(object(), "Z > 1") is False
        assert adapter.apply_point_cloud_subset(None, "Z > 1") is False


class TestGetSubset:
    def test_returns_current_subset(self):
        assert adapter.get_point_cloud_subset(_Layer(subset="Z >= 10 AND Z <= 150")) == "Z >= 10 AND Z <= 150"

    def test_empty_when_unavailable(self):
        assert adapter.get_point_cloud_subset(_Layer(subset_raises=True)) == ""
        assert adapter.get_point_cloud_subset(_Layer(subset=None)) == ""
        assert adapter.get_point_cloud_subset(object()) == ""
        assert adapter.get_point_cloud_subset(None) == ""


class TestHelpers:
    @pytest.mark.parametrize("value, expected", [
        (None, None), (True, None), (float("nan"), None), (float("-inf"), None),
        ("abc", None), (3, 3.0), ("2.5", 2.5), (0, 0.0),
    ])
    def test_to_float(self, value, expected):
        result = adapter._to_float(value)
        assert result == expected
        assert result is None or not math.isnan(result)

    @pytest.mark.parametrize("value, expected", [
        (None, -1), (True, -1), ("x", -1), (7, 7), (7.9, 7), ("12", 12),
    ])
    def test_to_int(self, value, expected):
        assert adapter._to_int(value) == expected


class TestClassUnderClick:
    def test_most_frequent_class_wins(self):
        points = [{"Classification": 6}, {"Classification": 2}, {"Classification": 6}, {"Classification": 5}]
        assert adapter.dominant_class(points) == 6

    def test_lowest_code_on_a_tie(self):
        assert adapter.dominant_class([{"Classification": 5}, {"Classification": 2}]) == 2

    def test_no_classified_point(self):
        assert adapter.dominant_class([]) is None
        assert adapter.dominant_class(None) is None
        assert adapter.dominant_class([{"Z": 12.0}, {"Classification": None}, object()]) is None

    def test_identify_tool_labels_are_read(self):
        # The QGIS identify tool gives "2 (Ground)", not the bare code.
        points = [{"Classification": "2 (Ground)"}, {"Classification": "6 (Building)"}, {"Classification": "6 (Building)"}]
        assert adapter.dominant_class(points) == 6

    @pytest.mark.parametrize("value, expected", [
        (2, 2), ("2", 2), ("17 (Bridge deck)", 17), (" 9 (Water)", 9), ("Ground", -1), (None, -1), (True, -1),
    ])
    def test_class_code(self, value, expected):
        assert adapter.class_code(value) == expected

    def test_no_canvas_reads_nothing(self):
        assert adapter.class_at(object(), None, None) is None


class TestMayHaveClasses:
    class _Attribute:
        def __init__(self, name):
            self._name = name

        def name(self):
            return self._name

    def _layer(self, *names):
        attributes = [self._Attribute(name) for name in names]
        collection = types.SimpleNamespace(attributes=lambda: attributes)
        return types.SimpleNamespace(attributes=lambda: collection)

    def test_listed_classification(self):
        assert adapter.may_have_classes(self._layer("X", "Y", "Z", "Classification")) is True

    def test_listed_without_classification(self):
        assert adapter.may_have_classes(self._layer("X", "Y", "Z", "Intensity")) is False

    def test_unknown_attributes_keep_the_pipette(self):
        assert adapter.may_have_classes(object()) is True


class _Calculated:
    """``QgsPointCloudLayer.PointCloudStatisticsCalculationState``."""
    Calculating, Calculated = 1, 2


class _SourcedLayer(_Layer):
    PointCloudStatisticsCalculationState = _Calculated

    def __init__(self, source="/data/tile.copc.laz", state=_Calculated.Calculated, **kwargs):
        super().__init__(**kwargs)
        self._source, self._state = source, state

    def source(self):
        return self._source

    def statisticsCalculationState(self):
        return self._state


_REAL_READING = adapter._WholeReading  # the fixture below puts _Reading in its place


class _Reading:
    """``_WholeReading`` without QGIS: what asked to be told, and whether it was stopped."""
    made = []

    def __init__(self, key):
        self.key, self.waiting, self.stopped = key, [], False
        _Reading.made.append(self)

    def stop(self):
        self.stopped = True


@pytest.fixture
def whole(monkeypatch):
    monkeypatch.setattr(adapter, "_whole", {})
    monkeypatch.setattr(adapter, "_reading", {})
    monkeypatch.setattr(adapter, "_failed", set())
    monkeypatch.setattr(adapter, "_through", set())
    monkeypatch.setattr(adapter, "_WholeReading", _Reading)
    _Reading.made = []
    return adapter._whole


class TestStatisticsOfAFilteredCloud:
    """A cloud of a project opens with its filter, and QGIS reads its statistics through it, once."""

    def test_a_cloud_read_whole_is_not_suspected(self, whole):
        assert not adapter._perhaps_filtered(_Layer(point_count=5000), _Stats(sampled=5000))
        assert not adapter._perhaps_filtered(_Layer(point_count=7_400_000), _Stats(sampled=992_000))  # a sample

    def test_fewer_points_than_the_cloud_under_a_filter_are_suspected(self, whole):
        assert adapter._perhaps_filtered(_Layer(point_count=146_906, subset='"Classification" IN (2)'),
                                         _Stats(sampled=39_695))
        assert adapter._perhaps_filtered(_Layer(point_count=7_400_000, subset="Z > 10"), _Stats(sampled=992_000))
        # the filter taken back since: QGIS kept the statistics it read through it
        assert adapter._perhaps_filtered(_Layer(point_count=146_906), _Stats(sampled=39_695))

    def test_the_statistics_of_the_whole_cloud_take_their_place(self, whole):
        through, entire = _Stats(classes={2: 39_695}, sampled=39_695), _Stats(classes={2: 39_695, 6: 12_000},
                                                                             sampled=146_906)
        layer = _SourcedLayer(stats=through, point_count=146_906, subset='"Classification" IN (2)')
        assert adapter.cloud_statistics(layer) is through  # not known yet
        whole[adapter._cloud_key(layer)] = entire
        assert adapter.cloud_statistics(layer) is entire
        assert adapter.class_counts(layer) == {2: 39_695, 6: 12_000}
        other = _SourcedLayer(source="/data/other.copc.laz", stats=through, point_count=146_906)
        assert adapter.cloud_statistics(other) is through  # another cloud

    def test_a_wide_filter_taken_back_leaves_the_classes_of_the_whole_cloud(self, whole):
        # Noise left out of 7.4 million points: QGIS sampled as many as it does without a filter, the size says nothing.
        through = _Stats(classes={2: 600_000, 5: 392_000}, sampled=992_000)
        entire = _Stats(classes={2: 590_000, 5: 390_000, 18: 12_000}, sampled=992_000)
        layer = _SourcedLayer(stats=through, point_count=7_400_000, subset="Classification NOT IN (18)")
        adapter._read_whole(layer, lambda: None)
        assert len(_Reading.made) == 1
        whole[adapter._cloud_key(layer)] = entire
        layer._subset = ""
        assert sorted(adapter.class_counts(layer)) == [2, 5, 18]
        adapter._read_whole(layer, lambda: None)
        assert whole[adapter._cloud_key(layer)] is entire  # not those of the filter in their place
        # Its classes edited, read again by QGIS: these are the ones of the whole cloud now.
        layer._stats = _Stats(classes={2: 980_000, 18: 12_000}, sampled=992_000)
        adapter._read_whole(layer, lambda: None)
        assert whole[adapter._cloud_key(layer)] is layer._stats

    def test_statistics_read_without_a_filter_are_kept_without_a_second_reading(self, whole):
        stats = _Stats(classes={2: 3000}, sampled=5000)
        layer = _SourcedLayer(stats=stats, point_count=5000)
        adapter._read_whole(layer, lambda: None)
        assert whole == {adapter._cloud_key(layer): stats} and not _Reading.made

    def test_statistics_read_through_a_filter_have_the_whole_cloud_read_once(self, whole):
        layer = _SourcedLayer(stats=_Stats(sampled=39_695), point_count=146_906, subset="Classification = 2")
        told, again = (lambda: None), (lambda: None)
        adapter._read_whole(layer, told)
        adapter._read_whole(layer, told)
        adapter._read_whole(_SourcedLayer(stats=_Stats(sampled=39_695), point_count=146_906, subset="Z > 1"), again)
        assert len(_Reading.made) == 1 and _Reading.made[0].waiting == [told, again] and not whole
        adapter._forget_reading(told)
        assert not _Reading.made[0].stopped  # another one waits
        adapter._forget_reading(again)
        assert _Reading.made[0].stopped and not adapter._reading

    def test_nothing_is_read_before_QGIS_has_its_statistics(self, whole):
        layer = _SourcedLayer(stats=_Stats(sampled=0), point_count=146_906, state=_Calculated.Calculating)
        adapter._read_whole(layer, lambda: None)
        assert not whole and not _Reading.made

    def test_statistics_read_again_without_a_filter_take_the_place_of_the_old_ones(self, whole):
        layer = _SourcedLayer(stats=_Stats(classes={2: 3000}, sampled=5000), point_count=5000)
        adapter._read_whole(layer, lambda: None)
        edited = _Stats(classes={2: 2000, 6: 1000}, sampled=5000)  # QGIS read the cloud again, its classes edited
        adapter._read_whole(_SourcedLayer(stats=edited, point_count=5000), lambda: None)
        assert whole[adapter._cloud_key(layer)] is edited

    def test_a_widget_waits_for_the_whole_cloud_when_its_statistics_may_be_filtered(self, whole):
        assert adapter.read_whole(_SourcedLayer(stats=_Stats(sampled=5000), point_count=5000))
        layer = _SourcedLayer(stats=_Stats(sampled=39_695), point_count=146_906, subset="Classification = 2")
        assert not adapter.read_whole(layer) and len(_Reading.made) == 1  # read, nobody watching it
        assert not adapter.read_whole(layer) and len(_Reading.made) == 1
        whole[adapter._cloud_key(layer)] = _Stats(sampled=146_906)
        assert adapter.read_whole(layer)
        busy = _SourcedLayer(stats=_Stats(sampled=0), point_count=146_906, state=_Calculated.Calculating)
        assert not adapter.read_whole(busy)

    def test_a_cloud_that_cannot_be_opened_twice_keeps_the_statistics_qgis_gives(self, whole, monkeypatch):
        def refused(_key):
            raise RuntimeError("no second layer")
        monkeypatch.setattr(adapter, "_WholeReading", refused)
        through = _Stats(sampled=39_695)
        layer = _SourcedLayer(stats=through, point_count=146_906, subset="Classification = 2")
        assert adapter.read_whole(layer)  # nothing better will come: the widget is not refused forever
        assert adapter.cloud_statistics(layer) is through and not adapter._reading

    def test_a_reading_over_tells_each_one_even_after_one_failed_and_frees_its_layer(self, whole):
        reading = object.__new__(_REAL_READING)
        reading._key, reading._timer, reading._patience, reading._layer = ("/c", "copc", 9), MagicMock(), \
            MagicMock(), MagicMock()
        told = []

        def wrong():
            raise ValueError("a panel gone")
        reading.waiting = [wrong, lambda: told.append(1)]
        adapter._reading[reading._key] = reading
        reading._layer.isValid.return_value = False  # it could not be opened
        reading._look()
        assert told == [1] and reading._layer.deleteLater.called and reading._key in adapter._failed
        assert not adapter._reading and not reading.waiting

    def test_a_reading_that_does_not_end_is_given_up(self, whole):
        reading = object.__new__(_REAL_READING)
        reading._key, reading._timer, reading._patience, reading._layer = ("/c", "copc", 9), MagicMock(), \
            MagicMock(), MagicMock()
        reading.waiting = []
        adapter._reading[reading._key] = reading
        reading._give_up()
        assert reading._key in adapter._failed and not adapter._reading and reading._layer.deleteLater.called

    def test_the_readings_stop_with_the_plugin(self, whole):
        layer = _SourcedLayer(stats=_Stats(sampled=39_695), point_count=146_906, subset="Classification = 2")
        adapter._read_whole(layer, lambda: None)
        adapter.stop_readings()
        assert _Reading.made[0].stopped and not adapter._reading
