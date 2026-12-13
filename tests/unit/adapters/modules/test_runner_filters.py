"""What a panel writes into the filter of a layer: its own conditions replaced, the rest kept.

The passes run through PanelPass (adapters/modules/panel_pass.py): no spatial step runs here.
"""
import importlib
from pathlib import Path
import sys
import types

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_modules_runner_test"


class FakeSignal:
    def connect(self, _slot):
        pass

    def disconnect(self, _slot):
        pass


class FakeLayer:
    def __init__(self, layer_id, name, subset=""):
        self._id, self._name, self._subset = layer_id, name, subset

    def id(self):
        return self._id

    def name(self):
        return self._name

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def isEditable(self):  # noqa: N802 - QGIS name
        return False

    def subsetString(self):  # noqa: N802 - QGIS name
        return self._subset

    def setSubsetString(self, expression):  # noqa: N802 - QGIS name
        self._subset = expression
        return True


class FakeProject:
    def __init__(self, *layers):
        self.layers = {layer.id(): layer for layer in layers}
        self.cleared, self.readProject = FakeSignal(), FakeSignal()
        self.entries = {}

    def readEntry(self, scope, key, default=""):  # noqa: N802 - QGIS name
        return self.entries.get((scope, key), default), (scope, key) in self.entries

    def mapLayer(self, layer_id):  # noqa: N802 - QGIS name
        return self.layers.get(layer_id)


def _quote_value(value):
    return "'" + value.replace("'", "''") + "'" if isinstance(value, str) else repr(value)


@pytest.fixture
def env(monkeypatch):
    """The runner and the pass on plain layers: no spatial step runs here, only what they write into the filters."""
    for suffix in ("", ".adapters", ".adapters.modules", ".core"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for name in [name for name in sys.modules if name.startswith(PKG + ".")]:
        if name.count(".") > 1 and name not in (PKG + ".adapters.modules",):
            monkeypatch.delitem(sys.modules, name, raising=False)
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    snapshots = importlib.import_module(PKG + ".filtermate_core.domain.filter_state")
    monkeypatch.setattr(runner.operations, "busy_reason", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(panel_pass, "layer_of", lambda row, project=None: project.mapLayer(row.get("layer_id")))
    monkeypatch.setattr(runner, "snapshot",
                        lambda layer: snapshots.LayerSnapshot(layer.id(), "vector", subset=layer.subsetString()))
    monkeypatch.setattr(runner.agent_widgets, "quote_field", lambda name: '"' + name + '"')
    monkeypatch.setattr(runner.agent_widgets, "quote_value", _quote_value)
    monkeypatch.setattr(runner.agent_widgets, "_WRITTEN", {})
    return types.SimpleNamespace(
        runner=runner, panel_pass=panel_pass, kinds=importlib.import_module(PKG + ".core.modules.kinds"),
        model=importlib.import_module(PKG + ".core.modules.model"))


def _panel(env, *rows):
    tab = env.model.make_module([], "Zones")
    tab["rows"] = [dict(row, id=f"{tab['id']}.w{number}") for number, row in enumerate(rows, 1)]
    return tab


def _range(env, low, high, layer="L"):
    row = env.kinds.get("range").make(dict(id="w", kind="range", layer_id=layer, layer_name=layer, field="pop",
                                           title=""), minimum=0, maximum=100)
    return dict(row, low=float(low), high=float(high))


def _values(env, chosen, layer="L", values=("a", "b", None)):
    row = env.kinds.get("values").make(dict(id="w", kind="values", layer_id=layer, layer_name=layer, field="t",
                                            title=""), values=list(values))
    return dict(row, chosen=list(chosen))


def _cross(env, source, target, chosen=()):
    row = env.kinds.get("cross").make(dict(id="w", kind="cross", layer_id=source, layer_name=source, title=""),
                                      key="id", targets=[dict(layer_id=target, layer_name=target)])
    return dict(row, chosen=list(chosen))


def _filtered(env, tab, project, *rows):
    """Filter the panel again with other rows, holding what its last pass left."""
    again = dict(_panel(env, *rows), applied=tab["applied"])
    reports = []

    def launch(_parameters, _on_finished):
        raise AssertionError("no spatial step runs here")

    started = env.panel_pass.PanelPass(again, project=project, launch=launch, environment=dict,
                                       on_done=reports.append).start()
    assert started and len(reports) == 1 and not reports[0].error
    return dict(again, applied=reports[0].applied)


def test_a_range_set_again_replaces_both_its_bounds(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    assert layer.subsetString() == '("pop" >= 10.0) AND ("pop" <= 20.0)'

    _filtered(env, tab, project, _range(env, 5, 50))

    assert layer.subsetString() == '("pop" >= 5.0) AND ("pop" <= 50.0)'


def test_unfilter_takes_back_both_bounds_of_a_range(env):
    layer = FakeLayer("L", "communes", '"dep" = 38')
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))

    report = env.runner.unfilter(tab, project)

    assert not report.error and not report.skipped
    assert layer.subsetString() == '"dep" = 38'
    assert report.applied == {}


def test_values_with_null_ticked_are_replaced_by_the_next_choice(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _values(env, ["a", None]))

    _filtered(env, tab, project, _values(env, ["b"]))

    assert layer.subsetString() == '"t" IN (\'b\')'


def test_conditions_kept_whole_by_an_earlier_version_are_still_replaced(env):
    layer = FakeLayer("L", "communes", '"pop" >= 10.0 AND "pop" <= 20.0')
    project = FakeProject(layer)
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    tab = dict(_panel(env), applied={"L": dict(print=fingerprint(layer.subsetString()),
                                               conditions=['"pop" >= 10.0 AND "pop" <= 20.0'])})

    _filtered(env, tab, project, _range(env, 5, 50))

    assert layer.subsetString() == '("pop" >= 5.0) AND ("pop" <= 50.0)'


def test_a_spatial_list_that_never_ran_leaves_what_others_filtered(env):
    buildings = FakeLayer("B", "buildings", '"height" > 10')
    project = FakeProject(buildings, FakeLayer("Z", "zones"))
    rows = lambda chosen: (_cross(env, "Z", "B"), _values(env, chosen, layer="B", values=("a", "b", "c")))  # noqa: E731
    tab = _filtered(env, _panel(env), project, *rows(["a"]))
    assert buildings.subsetString() == '("height" > 10) AND ("t" IN (\'a\'))'

    tab = _filtered(env, tab, project, *rows(["a", "b"]))

    assert buildings.subsetString() == '("height" > 10) AND ("t" IN (\'a\', \'b\'))'
    env.runner.unfilter(tab, project)
    assert buildings.subsetString() == '"height" > 10'


def test_unfilter_takes_its_conditions_back_from_a_layer_another_panel_filtered_since(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    layer.setSubsetString('("pop" >= 10.0) AND ("pop" <= 20.0) AND ("dep" = 38)')  # another panel, FILTERING...

    report = env.runner.unfilter(tab, project)

    assert not report.error and not report.skipped
    assert layer.subsetString() == '"dep" = 38'
    assert report.applied == {}


def test_unfilter_lets_go_of_a_layer_that_no_longer_holds_its_conditions(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    layer.setSubsetString('"pop" >= 10.0 OR "dep" = 38')  # rewritten: the conditions of the panel are no longer there

    report = env.runner.unfilter(tab, project)

    assert report.skipped == {"communes": "Changed since, left as is."}
    assert layer.subsetString() == '"pop" >= 10.0 OR "dep" = 38'
    assert report.applied == {}  # nothing of the panel is left there: it holds the layer no more


def test_unfilter_takes_back_what_is_left_of_its_conditions(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    layer.setSubsetString('("pop" >= 10.0) AND ("dep" = 38)')  # the upper bound was taken away, a condition added

    report = env.runner.unfilter(tab, project)

    assert not report.error and not report.skipped
    assert layer.subsetString() == '"dep" = 38'
    assert report.applied == {}


def test_unfilter_of_an_entry_of_5_1_5_leaves_what_others_filtered_on_a_layer_a_list_names(env):
    buildings = FakeLayer("B", "buildings", '("height" > 10) AND ("t" IN (\'a\'))')
    project = FakeProject(buildings, FakeLayer("Z", "zones"))
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    # 5.1.5 kept no state of before: the list names the layer, and never filtered it (no "spatial" in the entry).
    tab = dict(_panel(env, _cross(env, "Z", "B"), _values(env, ["a"], layer="B", values=("a", "b", "c"))),
               applied={"B": dict(print=fingerprint(buildings.subsetString()), conditions=['"t" IN (\'a\')'])})

    report = env.runner.unfilter(tab, project)

    assert not report.error and not report.skipped
    assert buildings.subsetString() == '"height" > 10'


def test_unfilter_after_a_pass_on_a_layer_changed_since_puts_no_old_condition_back(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    layer.setSubsetString(layer.subsetString() + ' AND ("dep" = 38)')  # FILTERING adds its own
    tab = _filtered(env, tab, project, _range(env, 5, 50))
    assert layer.subsetString() == '("pop" >= 5.0) AND ("pop" <= 50.0) AND ("dep" = 38)'

    report = env.runner.unfilter(tab, project)

    assert not report.error and not report.skipped
    assert layer.subsetString() == '"dep" = 38'


def test_unfilter_after_a_pass_on_a_spatial_target_changed_since_puts_no_old_condition_back(env):
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    left = '("fid" IN (1, 2)) AND ("t" IN (\'a\'))'  # what a list and a widget of values of the panel left
    buildings = FakeLayer("B", "buildings", left + ' AND ("x" = 1)')  # FILTERING added its own since
    project = FakeProject(buildings, FakeLayer("Z", "zones"))
    held = {"B": dict(print=fingerprint(left), conditions=['"t" IN (\'a\')'], spatial=True, base='"dep" = 38')}
    # The list has no choice this time: it does not run, the values change.
    rows = (_cross(env, "Z", "B"), _values(env, ["b"], layer="B", values=("a", "b", "c")))
    tab = _filtered(env, dict(_panel(env), applied=held), project, *rows)
    assert buildings.subsetString() == '("fid" IN (1, 2)) AND ("t" IN (\'b\')) AND ("x" = 1)'

    env.runner.unfilter(tab, project)

    assert buildings.subsetString() == '("fid" IN (1, 2)) AND ("x" = 1)'  # neither value of the panel is left


def test_undo_keeps_hold_of_a_layer_it_leaves_as_it_is(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    layer.setSubsetString('"dep" = 38')  # FILTERING, another panel: no longer what the panel left there

    report = env.runner.undo(tab["id"], project)

    assert report.skipped == {"communes": "Changed since, left as is."}
    assert layer.subsetString() == '"dep" = 38'
    assert report.applied == tab["applied"]


def test_a_panel_holds_its_filter_while_its_conditions_stand(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    assert env.runner.state_of(_panel(env), project) == "none"
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    assert env.runner.state_of(tab, project) == "applied"

    layer.setSubsetString('("pop" >= 10.0) AND ("pop" <= 20.0) AND ("dep" = 38)')  # another panel added its own
    assert env.runner.state_of(tab, project) == "applied"

    layer.setSubsetString('"dep" = 38')
    assert env.runner.state_of(tab, project) == "changed"
    assert env.runner.state_of(tab, FakeProject()) == "changed"  # its layer left the project


def _counted(env, monkeypatch, limit=None):
    """The filters the runner cuts at their ANDs from now on (none longer than ``limit``)."""
    cut, real = [], env.runner.conjuncts

    def conjuncts(expression):
        assert limit is None or len(expression) <= limit, "a long filter was cut"
        cut.append(expression)
        return real(expression)

    monkeypatch.setattr(env.runner, "conjuncts", conjuncts)
    return cut


def test_the_state_of_a_panel_cuts_a_filter_once(env, monkeypatch):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    layer.setSubsetString('("pop" >= 10.0) AND ("pop" <= 20.0) AND ("dep" = 38)')
    cut = _counted(env, monkeypatch)
    assert env.runner.state_of(tab, project) == "applied"
    assert cut

    del cut[:]
    # The dock asks twice a second, for each panel: cutting a filter of thousands of ids each time froze it.
    assert env.runner.state_of(tab, project) == "applied"
    assert cut == []


def test_the_state_of_a_panel_does_not_cut_the_filter_a_spatial_list_left(env, monkeypatch):
    fingerprint = importlib.import_module(PKG + ".core.modules.cross").fingerprint
    target = FakeLayer("T", "targets", '("fid" IN (1, 2)) AND ("x" = 1)')  # changed since: someone added a condition
    tab = dict(_panel(env), applied={"T": dict(print=fingerprint('"fid" IN (1, 2)'), conditions=[], spatial=True)})
    cut = _counted(env, monkeypatch)

    assert env.runner.state_of(tab, FakeProject(target)) == "changed"
    assert cut == []  # the filter of a spatial list is the panel's to the letter, or not at all


def test_the_state_of_a_panel_reads_a_very_long_filter_without_cutting_it(env, monkeypatch):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    ids = ", ".join(str(number) for number in range(20000))
    _counted(env, monkeypatch, limit=env.runner.STATUS_CUTS)

    layer.setSubsetString(f'("pop" >= 10.0) AND ("pop" <= 20.0) AND ("fid" IN ({ids}))')
    assert env.runner.state_of(tab, project) == "applied"
    layer.setSubsetString(f'"fid" IN ({ids})')
    assert env.runner.state_of(tab, project) == "changed"


def test_undo_tells_apart_two_layers_of_the_same_name(env, monkeypatch):
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    monkeypatch.setattr(snapshots, "take_snapshot", lambda layer, _kind: env.runner.snapshot(layer))
    monkeypatch.setattr(snapshots, "restore_snapshot",
                        lambda layer, snapshot: layer.setSubsetString(snapshot.subset))
    first, second = FakeLayer("A", "communes"), FakeLayer("B", "communes")
    project = FakeProject(first, second)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20, layer="A"), _range(env, 10, 20, layer="B"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    second.setSubsetString('"dep" = 38')  # changed since: left as it is

    report = env.runner.undo(tab["id"], project)

    assert (first.subsetString(), second.subsetString()) == ("", '"dep" = 38')
    assert set(report.applied) == {"B"}  # A was put back: the panel holds nothing there any more


def test_undo_says_a_layer_it_could_not_put_back_and_keeps_hold_of_it(env, monkeypatch):
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    monkeypatch.setattr(snapshots, "take_snapshot", lambda layer, _kind: env.runner.snapshot(layer))

    def restore(layer, snapshot):
        if layer.id() == "B":
            raise RuntimeError("The saved source could not be opened")
        return layer.setSubsetString(snapshot.subset)

    monkeypatch.setattr(snapshots, "restore_snapshot", restore)
    first, second = FakeLayer("A", "communes"), FakeLayer("B", "routes")
    project = FakeProject(first, second)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20, layer="A"), _range(env, 10, 20, layer="B"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    left = second.subsetString()

    report = env.runner.undo(tab["id"], project)

    assert (first.subsetString(), second.subsetString()) == ("", left)
    assert report.skipped == {"routes": "Changed since, left as is."}
    assert report.applied == {"B": tab["applied"]["B"]}  # not put back: the panel still holds it


def test_reset_all_is_one_step_whose_undo_hands_back_the_layers_and_the_choices(env, monkeypatch):
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    monkeypatch.setattr(snapshots, "take_snapshot", lambda layer, _kind: env.runner.snapshot(layer))
    monkeypatch.setattr(snapshots, "restore_snapshot",
                        lambda layer, snapshot: layer.setSubsetString(snapshot.subset))
    layer = FakeLayer("L", "communes", '"dep" = 38')
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    assert layer.subsetString() == '("dep" = 38) AND ("pop" >= 10.0) AND ("pop" <= 20.0)'
    tab["rows"][0]["low"] = 15.0  # a choice made since, not applied yet: Undo hands it back as well
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    neutral = env.model.neutral(tab)["rows"]

    report = env.runner.unfilter(tab, project, rows=neutral)

    assert not report.error and layer.subsetString() == '"dep" = 38'
    assert report.choices and report.rows == neutral and report.applied == {}
    assert (report.rows[0]["low"], report.rows[0]["high"]) == (0, 100)
    filtered = '("dep" = 38) AND ("pop" >= 10.0) AND ("pop" <= 20.0)'  # what the pass left
    undone = env.runner.undo(tab["id"], project)
    assert layer.subsetString() == filtered
    assert undone.choices and undone.rows[0]["low"] == 15.0 and undone.applied == tab["applied"]
    redone = env.runner.redo(tab["id"], project)
    assert layer.subsetString() == '"dep" = 38' and redone.choices and redone.rows == neutral
    assert env.runner.undo(tab["id"], project).choices
    plain = env.runner.undo(tab["id"], project)  # the pass undone in turn: an Undo of a pass hands back no choices
    assert not plain.choices and layer.subsetString() == '"dep" = 38'


def test_an_undo_of_reset_all_that_leaves_a_layer_changed_since_hands_back_no_choices(env, monkeypatch):
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    monkeypatch.setattr(snapshots, "take_snapshot", lambda layer, _kind: env.runner.snapshot(layer))
    monkeypatch.setattr(snapshots, "restore_snapshot",
                        lambda layer, snapshot: layer.setSubsetString(snapshot.subset))
    layer = FakeLayer("L", "communes", '"dep" = 38')
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))
    tab["rows"][0]["low"] = 15.0
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    env.runner.unfilter(tab, project, rows=env.model.neutral(tab)["rows"], picks={"m1.w9": {"values": ["a"]}})
    layer.setSubsetString('"dep" = 73')  # changed by hand since

    undone = env.runner.undo(tab["id"], project)

    # The layer is left as it is: the choices of the pass it no longer shows are not handed back either
    assert undone.skipped and layer.subsetString() == '"dep" = 73'
    assert not undone.choices and undone.picks is None


def test_reset_all_of_a_panel_that_filters_nothing_is_a_step_of_its_choices_that_undo_takes_back(env, monkeypatch):
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    monkeypatch.setattr(snapshots, "take_snapshot", lambda layer, _kind: env.runner.snapshot(layer))
    monkeypatch.setattr(snapshots, "restore_snapshot",
                        lambda layer, snapshot: layer.setSubsetString(snapshot.subset))
    layer = FakeLayer("L", "communes", '"dep" = 38')
    project = FakeProject(layer)
    tab = _filtered(env, _panel(env), project, _range(env, 10, 20))  # a pass
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    tab = dict(tab, applied=env.runner.unfilter(tab, project).applied)  # Unfilter: the layer as it was
    assert layer.subsetString() == '"dep" = 38' and tab["applied"] == {}
    tab["rows"][0]["low"] = 15.0  # a choice made since, not applied
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    neutral = env.model.neutral(tab)["rows"]

    report = env.runner.unfilter(tab, project, rows=neutral, picks={"m1.w9": {"values": ["a"]}})

    assert not report.error and report.choices and report.rows == neutral and report.picks == {}
    assert report.done == {} and layer.subsetString() == '"dep" = 38'  # no layer changed: a step all the same
    undone = env.runner.undo(tab["id"], project)
    # Undo takes back « Reset all », not the Unfilter before it: the layer stays, the choices come back
    assert layer.subsetString() == '"dep" = 38' and undone.done == {}
    assert undone.choices and undone.rows[0]["low"] == 15.0 and undone.picks == {"m1.w9": {"values": ["a"]}}
    assert undone.stages is None and undone.applied == {}
    redone = env.runner.redo(tab["id"], project)
    assert redone.choices and redone.rows == neutral and redone.picks == {} and layer.subsetString() == '"dep" = 38'
    env.runner.undo(tab["id"], project)
    before = env.runner.undo(tab["id"], project)  # then the Unfilter, in its turn
    assert not before.choices and layer.subsetString() == '("dep" = 38) AND ("pop" >= 10.0) AND ("pop" <= 20.0)'


def test_reset_all_with_nothing_to_take_back_is_no_step(env):
    layer = FakeLayer("L", "communes")
    project = FakeProject(layer)
    tab = dict(_panel(env, _range(env, 10, 20)), applied={})
    neutral = env.model.neutral(tab)

    report = env.runner.unfilter(neutral, project, rows=neutral["rows"], picks={})

    assert not report.error and report.choices and report.rows[0]["low"] == 0
    assert not env.runner.can_undo(tab["id"]) and layer.subsetString() == ""
