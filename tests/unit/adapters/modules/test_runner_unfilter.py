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
             ".adapters.modules.rows": types.SimpleNamespace(chosen_features=MagicMock()),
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


@pytest.fixture
def pass_of(runner, monkeypatch):
    """``apply`` of a panel that writes one condition into layer L, its records in hand."""
    condition = '"pop" >= 10'
    monkeypatch.setattr(runner, "plan", lambda *_args: types.SimpleNamespace(
        cross=(), conditions={"L": (condition,)}, layers=["L"]))
    monkeypatch.setattr(runner, "_prepared", lambda module, _project, _report: module)
    monkeypatch.setattr(runner, "_record", lambda _module, _before, _layers, applied, report: setattr(
        report, "applied", applied))
    feedback = MagicMock()
    feedback.isCanceled.return_value = False
    return lambda module, layer: runner.apply(module, FakeProject(layer), feedback)


def test_the_first_pass_records_the_subset_the_layer_had_before_it(runner, pass_of):
    layer = FakeLayer("L", USER)
    report = pass_of(module_with({}), layer)
    assert report.error == "" and layer.subset == f'({USER}) AND ("pop" >= 10)'
    assert report.applied["L"]["base"] == USER
    assert report.applied["L"]["print"] == fingerprint(layer.subset)


def test_a_later_pass_keeps_the_base_of_the_first_one(runner, pass_of):
    printed = f'({USER}) AND ("pop" >= 5)'
    layer = FakeLayer("L", printed)
    stored = {"L": {"print": fingerprint(printed), "conditions": ['"pop" >= 5'], "base": USER}}
    assert pass_of(module_with(stored), layer).applied["L"]["base"] == USER


def test_a_pass_after_a_change_of_the_layer_takes_the_new_state_as_base(runner, pass_of):
    layer = FakeLayer("L", '"other" = 2')
    stored = {"L": {"print": fingerprint("before"), "conditions": ['"pop" >= 5'], "base": USER}}
    assert pass_of(module_with(stored), layer).applied["L"]["base"] == '"other" = 2'


def test_a_pass_after_5_1_5_works_out_the_base_of_an_entry_without_one(runner, pass_of):
    printed = f'({USER}) AND ("pop" >= 5)'
    layer = FakeLayer("L", printed)
    stored = {"L": {"print": fingerprint(printed), "conditions": ['"pop" >= 5']}}
    assert pass_of(module_with(stored), layer).applied["L"]["base"] == USER


def test_a_pass_after_5_1_5_reads_the_entry_in_the_words_of_the_widgets(runner, pass_of):
    rewritten = '("a"=1) AND ("pop">=5)'  # the provider answered with its own spelling
    layer = FakeLayer("L", rewritten)
    sys.modules["fm_runner_unfilter_test.adapters.agent"].agent_widgets._WRITTEN["L"] = (
        f'({USER}) AND ("pop" >= 5)', rewritten)
    stored = {"L": {"print": fingerprint(rewritten), "conditions": ['"pop" >= 5']}}
    assert pass_of(module_with(stored), layer).applied["L"]["base"] == USER
