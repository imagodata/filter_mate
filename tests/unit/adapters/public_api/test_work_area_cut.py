# -*- coding: utf-8 -*-
"""The cut of the work area of a web service layer, kept with the layer (``adapters.qgis.work_area_cut``), and what
``clear_filters`` of the agent gives back (2026-12-25).

The agent adds a WFS layer cut to its work area. A cross filter in « Replace » writes its own extent over that cut, and
``clear_filters`` took the cut off with the filters: the next filter read the whole service.

The modules are loaded for real under a synthetic package; the layer, its service and QGIS are stand-ins.
"""
import importlib
import pathlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_work_area_cut_test"


def _load():
    for name in ("", ".core", ".core.agent", ".core.domain", ".core.services", ".adapters", ".adapters.agent",
                 ".adapters.public_api", ".adapters.qgis", ".adapters.qgis.coverage_layers", ".infrastructure",
                 ".infrastructure.logging"):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(_ROOT.joinpath(*name.strip(".").split(".")) if name else _ROOT)]
        sys.modules[_PKG + name] = package
    return [importlib.import_module(f"{_PKG}.{name}") for name in (
        "adapters.qgis.work_area_cut", "adapters.public_api.operations", "core.agent.work_area")]


work_area, operations, rules = _load()
from filtermate_core.domain.source_capability import extent_expression  # noqa: E402

AREA, OTHER = extent_expression(0, 0, 100, 50), extent_expression(10, 10, 20, 20)
SOURCE = "url='https://data.example/wfs?apikey=SECRET' typename='fm:parcels' srsname='EPSG:2154'"


class _Uri:
    """``QgsDataSourceUri`` for the three words a service is known by."""

    def __init__(self, text):
        self.text = text

    def param(self, name):
        return self.text.partition(f"{name}='")[2].partition("'")[0]


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        if slot not in self.slots:
            raise TypeError("not connected")
        self.slots.remove(slot)


class Layer:
    def __init__(self, layer_id="W", source=SOURCE, provider="WFS", subset=""):
        self.layer_id, self.address, self.provider, self.subset = layer_id, source, provider, subset
        self.properties, self.refuses, self.reached, self.subsetStringChanged = {}, False, True, Signal()

    id = lambda self: self.layer_id  # noqa: E731
    name = lambda self: "Parcelles"  # noqa: E731
    source = lambda self: self.address  # noqa: E731
    providerType = lambda self: self.provider  # noqa: E731
    subsetString = lambda self: self.subset  # noqa: E731
    isValid = lambda self: self.reached  # noqa: E731

    def set_filter(self, text):
        """``setSubsetString``: QGIS says it changed."""
        self.subset = text
        for slot in list(self.subsetStringChanged.slots):
            slot()

    def customProperty(self, name, default=None):
        return self.properties.get(name, default)

    def setCustomProperty(self, name, value):
        self.properties[name] = value


@pytest.fixture(autouse=True)
def qgis_side(monkeypatch):
    """The parts of QGIS and of the copies the module asks; ``copies``: ``{layer id: record of its local copy}``."""
    copies = {}
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsDataSourceUri", _Uri, raising=False)
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.qgis.stream_copy", SimpleNamespace(
        record_of=lambda layer: copies.get(layer.id()),
        filter_in_source=lambda provider: (provider or "").lower() in ("wfs", "oapif")))
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis"], "stream_copy",
                        sys.modules[f"{_PKG}.adapters.qgis.stream_copy"], raising=False)
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.qgis.server_filter_translation", SimpleNamespace(
        last_server_filter_error=lambda layer: getattr(layer, "error", "")))
    monkeypatch.setattr(operations, "_background_tasks_running", lambda: False)
    monkeypatch.setattr(operations, "layer_kind", lambda layer: operations.LayerKind.VECTOR)
    yield copies
    work_area.unfollow_all()


class TestTheCutKeptWithTheLayer:
    def test_kept_for_the_service_it_was_made_on(self):
        layer = Layer(subset=AREA)
        assert work_area.kept_cut(layer) == ""
        work_area.remember_cut(layer, AREA)
        assert work_area.kept_cut(layer) == AREA

    def test_the_address_of_the_service_is_not_written(self):
        layer = Layer(subset=AREA)
        work_area.remember_cut(layer, AREA)
        written = layer.properties[rules.CUT_PROPERTY]
        assert "SECRET" not in written and "example" not in written and "parcels" not in written

    @pytest.mark.parametrize("source", [SOURCE.replace("fm:parcels", "fm:roads"), SOURCE.replace("data.", "other."),
                                        SOURCE.replace("2154", "4326")])
    def test_not_the_one_of_another_service(self, source):
        layer = Layer(subset=AREA)
        work_area.remember_cut(layer, AREA)
        layer.address = source
        assert work_area.kept_cut(layer) == ""

    def test_none_on_the_local_copy_and_back_with_the_service(self, qgis_side):
        layer = Layer(subset=AREA)
        work_area.remember_cut(layer, AREA)
        qgis_side["W"] = SimpleNamespace(stream_source=SOURCE, stream_provider="WFS")
        layer.address, layer.provider = "/tmp/copy.gpkg", "ogr"
        assert work_area.kept_cut(layer) == "" and work_area.cut_of_service(layer) == AREA
        work_area.remember_cut(layer, OTHER)  # the copy of another area: its service comes back with that one
        qgis_side.clear()
        layer.address, layer.provider = SOURCE, "WFS"
        assert work_area.kept_cut(layer) == OTHER

    def test_nothing_to_keep_for_a_file(self):
        layer = Layer(source="/data/parcels.gpkg", provider="ogr")
        work_area.remember_cut(layer, AREA)
        assert layer.properties == {} and work_area.kept_cut(layer) == ""

    @pytest.mark.parametrize("written", [None, "", "x", "[]", "3", '{"cut": 1, "service": "k"}', '{"cut": "c"}'])
    def test_a_property_that_cannot_be_read_is_none(self, written):
        assert rules.read_cut(written) == ("", "", "")


class TestThePropertyFollowsTheFilter:
    """The user who takes the filter off whole sees the service; the clear_filters of the agent cut the layer again."""

    def _cut(self):
        layer = Layer(subset=AREA)
        work_area.remember_cut(layer, AREA)
        return layer

    def test_off_when_the_filter_is_emptied_and_a_new_filter_does_not_bring_it_back(self):
        layer = self._cut()
        layer.set_filter("")
        assert work_area.kept_cut(layer) == ""
        layer.set_filter('"num" < 3')
        assert work_area.kept_cut(layer) == "" and work_area.cut_alone(layer) == ""

    def test_on_again_with_an_undo_that_gives_the_cut_back(self):
        layer = self._cut()
        layer.set_filter("")
        layer.set_filter(f'("num" < 3) AND {AREA}')
        assert work_area.kept_cut(layer) == AREA

    @pytest.mark.parametrize("written_over", ['"id" IN (1, 2)', f'("num" < 3) AND {OTHER}'])
    def test_an_undo_that_gives_back_a_filter_without_the_cut_too(self, written_over):
        layer = self._cut()
        layer.set_filter(written_over)
        layer.set_filter("")
        layer.set_filter('"num" < 3')  # another filter, then Undo, twice
        assert work_area.kept_cut(layer) == ""
        layer.set_filter("")
        layer.set_filter(written_over)
        assert work_area.kept_cut(layer) == AREA
        assert "num" not in layer.properties[rules.CUT_PROPERTY].replace(AREA, "")

    def test_a_filter_emptied_while_nothing_heard_it_is_read_when_the_project_opens(self):
        cut, read, unreached = self._cut(), Layer("R"), Layer("U")
        for layer in (read, unreached):
            layer.properties.update(cut.properties)
        unreached.reached = False  # its service does not answer: an empty text says nothing
        work_area.follow_layers([read, unreached])
        assert work_area.kept_cut(read) == "" and work_area.kept_cut(unreached) == AREA

    @pytest.mark.parametrize("written_over", ['"id" IN (1, 2)', f'("num" < 3) AND {OTHER}'])
    def test_a_filter_written_over_the_cut_is_not_the_user_taking_it_off(self, written_over):
        layer = self._cut()
        layer.set_filter(written_over)
        assert work_area.kept_cut(layer) == AREA and work_area.cut_alone(layer) == AREA

    def test_the_filter_of_the_local_copy_says_nothing_of_it(self, qgis_side):
        layer = self._cut()
        qgis_side["W"] = SimpleNamespace(stream_source=SOURCE, stream_provider="WFS")
        layer.address, layer.provider = "/tmp/copy.gpkg", "ogr"
        layer.set_filter("")
        assert work_area.cut_of_service(layer) == AREA

    def test_one_slot_a_layer_and_none_once_the_plugin_stops(self):
        layer = self._cut()
        work_area.remember_cut(layer, OTHER)
        work_area.follow_layers([layer, Layer("F"), object()])
        assert len(layer.subsetStringChanged.slots) == 1
        work_area.unfollow_all()
        assert layer.subsetStringChanged.slots == []

    def test_a_layer_read_from_a_project_is_heard_too(self):
        layer, read = self._cut(), Layer()
        read.properties.update(layer.properties)
        read.subset = AREA
        work_area.follow_layers([read])
        read.set_filter("")
        assert work_area.kept_cut(read) == ""


class TestWhatTheFilterGoesBackTo:
    @pytest.mark.parametrize("subset, back", [
        (f'("num" < 3) AND {AREA}', AREA),
        (f'("num" < 3) AND {OTHER}', AREA),  # « Replace » of a cross filter: its extent, not the one of the area
        (OTHER, AREA),
        ('"num" < 3', AREA),
        (f"({AREA})", f"({AREA})"),  # the same cut written another way: nothing to take off
        (AREA, AREA),
        ("", ""),  # the user took the cut off: the whole service is what they want to see
    ])
    def test_the_cut_of_the_area(self, subset, back):
        layer = Layer(subset=AREA)
        work_area.remember_cut(layer, AREA)
        layer.subset = subset
        assert work_area.cut_alone(layer) == back

    def test_a_layer_with_no_work_area_goes_back_to_nothing(self):
        assert work_area.cut_alone(Layer(subset=f'("num" < 3) AND {OTHER}')) == ""


class TestClearFilters:
    """``clear_filters(keep_work_area=True)``: the agent, the REST API and the MCP server."""

    def _run(self, *layers, keep=True):
        project = MagicMock()
        project.mapLayer.side_effect = {layer.id(): layer for layer in layers}.get
        asked = {}

        def unfilter(_key, ids, _kinds, project=None, subsets=None):
            asked["subsets"] = subsets
            changed = []
            for layer in layers:
                wanted = (subsets or {}).get(layer.id()) or ""
                if layer.id() in ids and layer.subset != wanted:
                    changed.append(layer.id())
                    layer.subset = layer.subset if layer.refuses else wanted
            return changed

        report = operations.clear_filters([layer.id() for layer in layers], project=project,
                                          service=SimpleNamespace(unfilter=unfilter), keep_work_area=keep)
        return report, asked["subsets"]

    def _cut(self, subset, layer_id="W"):
        layer = Layer(layer_id, subset=AREA)
        work_area.remember_cut(layer, AREA)
        layer.subset = subset
        return layer

    def test_the_filters_go_the_cut_stays_and_the_answer_says_it(self):
        layer = self._cut(f'("num" < 3) AND {OTHER}')
        report, _subsets = self._run(layer)
        assert layer.subset == AREA and report.done == {"W": "Parcelles"} and not report.failed
        assert report.details["notes"] == {"Parcelles": rules.CUT_KEPT}

    def test_the_cut_alone_is_not_a_filter(self):
        layer = self._cut(AREA)
        report, _subsets = self._run(layer)
        assert layer.subset == AREA and report.done == {} and report.skipped == {"Parcelles": "not filtered"}
        assert report.details["notes"] == {"Parcelles": rules.CUT_KEPT}

    def test_a_cut_the_service_refuses_is_a_failure_never_done(self):
        layer = self._cut('"num" < 3')
        layer.refuses, layer.error = True, "the layer is being edited"
        report, _subsets = self._run(layer)
        assert report.done == {} and report.failed == {"Parcelles": "the layer is being edited"}
        assert report.details["notes"] == {}

    def test_two_layers_of_one_name_each_with_its_own_word(self):
        cut, free = self._cut('"num" < 3'), Layer("F", source="/data/p.gpkg", provider="ogr", subset='"num" < 3')
        report, subsets = self._run(free, cut)
        assert (free.subset, cut.subset) == ("", AREA) and subsets == {"W": AREA}
        assert report.done == {"F": "Parcelles", "W": "Parcelles (W)"}
        assert report.details["notes"] == {"Parcelles (W)": rules.CUT_KEPT}

    def test_the_unfilter_of_the_dock_takes_everything_off(self):
        layer = self._cut(f'("num" < 3) AND {AREA}')
        report, subsets = self._run(layer, keep=False)
        assert layer.subset == "" and subsets is None and "notes" not in report.details
