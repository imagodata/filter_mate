# -*- coding: utf-8 -*-
"""The filter of a layer as text, whatever the layer is (adapters/modules/layer_filter.py), on fakes of QGIS."""
import importlib
import json
from pathlib import Path
import sys
import types

import pytest

pytestmark = pytest.mark.unit
_PKG = "fm_layer_filter_test"


class Layer:
    """A vector layer."""

    def __init__(self, subset="", takes=True):
        self.subset, self.takes = subset, takes

    def subsetString(self):
        return self.subset

    def setSubsetString(self, text):
        self.subset = text if self.takes else self.subset
        return self.takes

    def name(self):
        return "L"


class Raster:
    """What ``snapshots`` keeps of it stands here: a selection, or the shape of another layer."""

    def __init__(self, selection="", wkt=""):
        self.selection, self.wkt, self.clips, self.fails, self.released = selection, wkt, False, False, 0

    def name(self):
        return "Hauteurs"


@pytest.fixture
def subject(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.qgis", ".adapters.qgis.coverage_layers", ".core",
                   ".core.agent", ".core.modules", ".filtermate_core", ".filtermate_core.domain"):
        package = types.ModuleType(_PKG + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)

    def module(name, **found):
        monkeypatch.setitem(sys.modules, _PKG + ".adapters.qgis." + name, types.SimpleNamespace(**found))

    def snapshot(layer, _kind):
        return types.SimpleNamespace(derived=bool(layer.selection or layer.wkt), selection=layer.selection,
                                     geometry_wkt=layer.wkt)

    class Job:
        def __init__(self, layer, chosen):
            self.layer, self.chosen, self.clips_source, self.message = layer, chosen, layer.clips, "no"

        def apply(self, layer):
            if layer.fails:
                return None
            layer.selection = json.dumps(self.chosen.to_dict())
            return object()

        def release(self):
            self.layer.released += 1
    module("point_cloud_capability", is_point_cloud_layer=lambda layer: False,
           is_raster_layer=lambda layer: isinstance(layer, Raster))
    module("coverage_layers.raster_adapter", clear_selection_preview=lambda layer: None)
    module("coverage_layers.source_jobs", RasterSourceJob=Job)
    module("coverage_layers.snapshots", take_snapshot=snapshot, base_snapshot=lambda held: None,
           restore_snapshot=lambda layer, _base: layer.__init__(),
           registry=lambda: types.SimpleNamespace(install=lambda: None))
    yield importlib.import_module(_PKG + ".adapters.modules.layer_filter")
    for name in [name for name in sys.modules if name.startswith(_PKG)]:
        sys.modules.pop(name, None)


def test_a_vector_layer_keeps_its_subset_string(subject):
    layer = Layer('"a" = 1')
    assert subject.read(layer) == '"a" = 1' and subject.put(layer, "") and subject.read(layer) == ""
    assert subject.put(Layer(takes=False), "x") is False and subject.has_features(layer)


def test_a_raster_gives_back_the_text_it_was_filtered_with(subject):
    raster = Raster()
    assert subject.read(raster) == "" and not subject.has_features(raster)
    for text in ('("@1" >= 3.0) AND ("@1" <= 8.5)', '"@1" >= 3', '"@1" IN (1, 5)', "1 = 0"):
        assert subject.put(raster, text) and subject.read(raster) == text
    assert subject.put(raster, "") and subject.read(raster) == ""


def test_what_filters_a_raster_another_way_is_named_and_left(subject):
    cut = Raster(wkt="POLYGON((0 0, 1 0, 1 1, 0 0))")
    assert subject.read(cut) == subject.raster_filter.OTHER
    both = f'{subject.read(cut)} AND "@1" >= 3'
    assert subject.put(cut, both) is False and cut.wkt and subject.why_refused(cut, both) == subject.ELSEWHERE
    assert subject.read(Raster(selection="not json")) == subject.raster_filter.OTHER


def test_a_filter_that_reads_the_whole_raster_is_refused_and_lets_go_of_its_files(subject):
    raster = Raster()
    raster.clips = True
    assert subject.put(raster, '"@1" >= 3') is False and raster.released == 1 and subject.read(raster) == ""
    failing = Raster()
    failing.fails = True
    assert subject.put(failing, '"@1" >= 3') is False and subject.why_refused(failing, '"@1" >= 3') == ""
