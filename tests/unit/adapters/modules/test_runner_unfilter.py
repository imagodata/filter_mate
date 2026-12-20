"""Unfilter puts back the subset a layer had before the panel, from what the project stored."""
import importlib
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import pytest

from core.modules import model
from core.modules.cross import fingerprint

pytestmark = pytest.mark.unit

USER = '"a" = 1'


class FakeLayer:
    def __init__(self, layer_id, subset):
        self._id, self.subset, self.writes = layer_id, subset, []

    def id(self):
        return self._id

    def name(self):
        return "Layer " + self._id

    def isEditable(self):
        return False

    def subsetString(self):
        return self.subset

    def setSubsetString(self, value):
        self.subset = value
        self.writes.append(value)
        return True


class Signal:
    def connect(self, _slot):
        pass

    disconnect = connect


class FakeProject:
    cleared, readProject = Signal(), Signal()

    def __init__(self, *layers):
        self.layers = {layer.id(): layer for layer in layers}

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)


@pytest.fixture
def runner(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    name = "fm_runner_unfilter_test"
    for suffix in ("", ".adapters", ".adapters.modules", ".adapters.agent", ".adapters.public_api",
                   ".adapters.qgis", ".adapters.qgis.coverage_layers", ".core", ".core.modules", ".core.agent",
                   ".core.services"):
        package = types.ModuleType(name + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for real in ("core.modules.model", "core.modules.apply_plan", "core.modules.cross", "core.modules.pass_state",
                 "core.agent.widgets"):
        monkeypatch.setitem(sys.modules, f"{name}.{real}", importlib.import_module(real))
    written = {}

    def filter_of(layer):  # as adapters.agent.agent_widgets.filter_of
        held = layer.subsetString() or ""
        asked, answered = written.get(layer.id(), ("", None))
        return asked if held == answered and asked else held

    widgets = types.SimpleNamespace(filter_of=filter_of, _WRITTEN=written, quote_field=str, quote_value=str)
    operations = types.SimpleNamespace(busy_reason=lambda: "")
    stubs = {".adapters.agent.agent_widgets": widgets, ".adapters.public_api.operations": operations,
             ".adapters.qgis.coverage_layers.snapshots": types.SimpleNamespace(
                 take_snapshot=lambda layer, kind: types.SimpleNamespace(
                     layer_id=layer.id(), subset=layer.subsetString(), same_state=lambda other: False),
                 restore_snapshot=MagicMock()),
             ".adapters.modules.store": types.SimpleNamespace(layer_of=MagicMock(), read_modules=MagicMock()),
             ".core.services.cross_filter_service": types.SimpleNamespace(
                 CrossFilterService=MagicMock, get_cross_filter_service=MagicMock())}
    for suffix, stub in stubs.items():
        monkeypatch.setitem(sys.modules, name + suffix, stub)
    monkeypatch.setattr(sys.modules[name + ".adapters.agent"], "agent_widgets", widgets, raising=False)
    monkeypatch.setattr(sys.modules[name + ".adapters.public_api"], "operations", operations, raising=False)
    module_name = name + ".adapters.modules.runner"
    monkeypatch.delitem(sys.modules, module_name, raising=False)
    return importlib.import_module(module_name)


def module_with(applied, rows=()):
    return dict(model.make_module([], "Zones"), id="m1", rows=list(rows), applied=applied)


def test_unfilter_after_reopening_puts_back_the_filter_of_before(runner):
    printed = f'({USER}) AND ("pop" >= 10)'
    layer = FakeLayer("L", printed)
    stored = {"L": {"print": fingerprint(printed), "conditions": ['"pop" >= 10'], "base": USER}}
    # What the project holds after a reopening: the module comes back through the model.
    reopened = model.parse(model.dumps([module_with(stored)]))[0][0]
    report = runner.unfilter(reopened, FakeProject(layer))
    assert report.error == "" and report.skipped == {}
    assert layer.writes == [USER] and layer.subset == USER
    assert report.applied == {}  # nothing of the panel is recorded any more


def test_unfilter_leaves_a_layer_changed_since_as_it_is(runner):
    layer = FakeLayer("L", '"other" = 2')
    stored = {"L": {"print": fingerprint("before"), "conditions": [], "spatial": True, "base": USER}}
    report = runner.unfilter(module_with(stored), FakeProject(layer))
    assert report.skipped == {"Layer L": "Changed since, left as is."} and layer.writes == []


def test_what_a_spatial_list_left_is_taken_out_from_under_what_another_panel_added_since(runner):
    """A layer filtered by two blocks of the panels window (20/12/2026), the first with a spatial list, the second
    with its conditions added on it since: the first is still seen filtering it (``standing``, not ``carried``), and
    its Unfilter takes out what its list left, puts back what it replaced, leaves the conditions of the other. Gone in
    part, the layer is left as it is."""
    from core.agent.widgets import conjuncts
    spatial, other = '"fid" IN (1,2,3)', '"old" = 0'
    left = f"({USER}) AND ({spatial})"
    stored = {"L": {"print": fingerprint(left), "conditions": [], "spatial": True, "base": USER,
                    "left": [fingerprint(part) for part in conjuncts(left)]}}
    layer = FakeLayer("L", f"{left} AND ({other})")
    project = FakeProject(layer)
    assert runner.carried(module_with(stored), project) == set()
    assert runner.standing(module_with(stored), project) == {"L"}
    report = runner.unfilter(module_with(stored), project)
    assert report.error == "" and report.skipped == {} and layer.subset == f"({USER}) AND ({other})"
    assert runner.standing(module_with(stored), project) == set()
    layer.subset, layer.writes = f"({spatial}) AND ({other})", []  # what it replaced, gone since
    assert runner.standing(module_with(stored), project) == set()
    report = runner.unfilter(module_with(stored), project)
    assert report.skipped == {"Layer L": "Changed since, left as is."} and layer.writes == []


def test_unfilter_of_an_entry_of_5_1_5_still_recomposes(runner):
    printed = f'({USER}) AND ("pop" >= 10) AND ("pop" <= 20)'
    layer = FakeLayer("L", printed)
    stored = {"L": {"print": fingerprint(printed), "conditions": ['"pop" >= 10 AND "pop" <= 20']}}
    assert runner.unfilter(module_with(stored), FakeProject(layer)).error == ""
    assert layer.subset == USER
    sparse = FakeLayer("S", '"id" IN (1)')
    old = {"S": {"print": fingerprint('"id" IN (1)'), "conditions": []}}
    cross = dict(kind="cross", targets=[{"layer_id": "S"}])
    assert runner.unfilter(module_with(old, [cross]), FakeProject(sparse)).error == "" and sparse.subset == ""


def test_two_panels_on_a_raster_know_their_filter_after_the_project_is_opened_again(runner, monkeypatch):
    """A raster holds one selection: what two panels asked is crossed in it, no longer their two texts."""
    layer, held = FakeLayer("R", ""), '"@1" >= 5.0'
    monkeypatch.setattr(runner, "is_raster_layer", lambda _layer: True)
    monkeypatch.setattr(runner.layer_filter, "read", lambda _layer: held)
    monkeypatch.setattr(runner.agent_widgets, "filter_of", lambda layer: next(
        (asked for asked, answered in [runner.agent_widgets._WRITTEN.get(layer.id(), ("", ""))] if asked), held))
    first = {"R": {"print": fingerprint('"@1" >= 3'), "conditions": ['"@1" >= 3'], "base": ""}}
    second = {"R": {"print": fingerprint(held), "conditions": ['"@1" >= 5'], "base": '"@1" >= 3'}}
    panels = [module_with(first), dict(module_with(second), id="m2")]
    monkeypatch.setattr(runner, "read_modules", lambda: panels)
    assert [runner.state_of(panel, FakeProject(layer)) for panel in panels] == ["applied", "applied"]
    assert runner.agent_widgets._WRITTEN["R"] == ('("@1" >= 3) AND ("@1" >= 5)', held)
    runner.agent_widgets._WRITTEN.clear()
    monkeypatch.setattr(runner, "read_modules", lambda: panels[:1])  # another hand filtered it since
    assert runner.state_of(panels[0], FakeProject(layer)) == "changed" and not runner.agent_widgets._WRITTEN
