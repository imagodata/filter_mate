"""Filtrer runs the widgets of a panel in their order, spatial filters on FILTERING's native engine, in one pass."""
import importlib
import re
from pathlib import Path
import sys
import types

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_panel_pass_test"
USER = '"a" = 1'


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class Feature:
    def __init__(self, fid):
        self._fid = fid

    def id(self):
        return self._fid


class Layer:
    """A vector layer: its filter, the features a choice keeps (``keeps``), its fields."""

    def __init__(self, layer_id, name=None, subset="", keeps=(1,), remote=False):
        self._id, self._name, self.subset = layer_id, name or layer_id, subset
        self.keeps, self.remote, self.editable, self.writes = list(keeps), remote, False, []

    def id(self):
        return self._id

    def name(self):
        return self._name

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def isEditable(self):  # noqa: N802 - QGIS name
        return self.editable

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def setSubsetString(self, expression):  # noqa: N802 - QGIS name
        self.subset = expression
        self.writes.append(expression)
        return True

    def fields(self):
        return types.SimpleNamespace(indexOf=lambda name: 0 if name in ("fid", "code") else -1)

    def getFeatures(self, _request):  # noqa: N802 - QGIS name
        return iter([Feature(fid) for fid in self.keeps])


class Project:
    def __init__(self, *layers):
        self.layers = {layer.id(): layer for layer in layers}
        self.cleared, self.readProject = Signal(), Signal()
        self.entries = {}

    def readEntry(self, scope, key, default=""):  # noqa: N802 - QGIS name
        return self.entries.get((scope, key), default), (scope, key) in self.entries

    def mapLayer(self, layer_id):  # noqa: N802 - QGIS name
        return self.layers.get(layer_id)


def _and(layer, condition, operator="AND"):
    """``condition`` combined with the filter of ``layer`` by ``operator``; None replaces it."""
    old = layer.subsetString()
    layer.setSubsetString(f"({old}) {operator} ({condition})" if old and operator else condition)


class Engine:
    """FILTERING's native engine: the source filtered on the choice, each target on the source (AND)."""

    def __init__(self, project, sync=True):
        self.project, self.sync = project, sync
        self.launched, self.pending, self.statuses, self.accept = [], [], [], True
        self.replace = False  # the combination « — »: each target takes the filter of the step alone
        # The operators as FILTERING's engine reads them (filter_config_builder): none at all replaces on both
        # sides; else each side combines by its own, AND when it has none.
        self.by_settings = False
        self.refused = {}  # the index of a task -> the layers whose provider refused its filter (left as they were)

    def __call__(self, parameters, on_finished):
        if not self.accept:
            return False
        self.launched.append(parameters)
        self.pending.append((parameters, on_finished))
        if self.sync:
            self.finish()
        return True

    def finish(self):
        parameters, on_finished = self.pending.pop(0)
        status = self.statuses.pop(0) if self.statuses else "completed"
        source = self.project.mapLayer(parameters["infos"]["layer_id"])
        refused = self.refused.get(len(self.launched) - len(self.pending) - 1, ())
        filtering = parameters.get("filtering") or {}
        if not self.by_settings:
            source_operator, other_operator = "AND", None if self.replace else "AND"
        elif filtering.get("has_combine_operator"):
            source_operator = filtering.get("source_layer_combine_operator") or "AND"
            other_operator = filtering.get("other_layers_combine_operator") or "AND"
        else:
            source_operator = other_operator = None
        if status == "completed":
            _and(source, parameters["task"]["expression"], source_operator)
            for info in parameters["task"]["layers"]:
                target, condition = self.project.mapLayer(info["layer_id"]), f"\"near\" = '{source.id()}'"
                if target.id() not in refused:
                    _and(target, condition, other_operator)
        on_finished({"status": status, "source_layer_id": source.id(), "feature_count": None,
                     "refused": [f"{name}: the data provider refused the filter" for name in refused],
                     "task_parameters": parameters})

    def drain(self):
        while self.pending:
            self.finish()


@pytest.fixture
def env(monkeypatch):
    """The pass on fake layers: the real runner, choice reading and parameters; the engine is ``Engine``."""
    for suffix in ("", ".adapters", ".adapters.modules", ".core"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    for name in [name for name in sys.modules if name.startswith(PKG + ".")]:
        if name.count(".") > 1 and name not in (PKG + ".adapters.modules",):
            monkeypatch.delitem(sys.modules, name, raising=False)
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    choice = importlib.import_module(PKG + ".adapters.native_filter.choice")
    parameters = importlib.import_module(PKG + ".adapters.native_filter.parameters")
    filter_state = importlib.import_module(PKG + ".filtermate_core.domain.filter_state")
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    monkeypatch.setattr(runner.operations, "busy_reason", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(runner, "_ACTIVE", False)
    monkeypatch.setattr(panel_pass, "layer_of", lambda row, project=None: project.mapLayer(row.get("layer_id")))
    monkeypatch.setattr(panel_pass, "classify_layer", lambda layer: types.SimpleNamespace(
        is_remote_service=layer.remote))

    def snapshot(layer, _kind=None):
        return filter_state.LayerSnapshot(layer.id(), "vector", subset=layer.subsetString())

    def restore(layer, taken):
        layer.setSubsetString(taken.subset)
        return True

    monkeypatch.setattr(runner, "snapshot", snapshot)
    monkeypatch.setattr(panel_pass, "restore_snapshot", restore)
    monkeypatch.setattr(snapshots, "take_snapshot", snapshot)  # Undo / Redo of the cross filter service
    monkeypatch.setattr(snapshots, "restore_snapshot", restore)
    monkeypatch.setattr(runner.agent_widgets, "quote_field", lambda name: '"' + name + '"')
    monkeypatch.setattr(runner.agent_widgets, "quote_value",
                        lambda value: "'" + value + "'" if isinstance(value, str) else repr(value))
    monkeypatch.setattr(runner.agent_widgets, "_WRITTEN", {})
    monkeypatch.setattr(choice, "QgsFeatureRequest", lambda: types.SimpleNamespace(
        setFilterExpression=lambda expression: types.SimpleNamespace(expression=expression)))
    monkeypatch.setattr(choice, "_with_layer_context", lambda request, _layer: request)
    monkeypatch.setattr(choice, "_is_web_service", lambda layer: layer.remote)
    monkeypatch.setattr(choice, "_in_list_max", lambda _layer: None)
    monkeypatch.setattr(parameters, "_targets", lambda _source, layer_ids, project_layers, _project: [
        dict(project_layers[layer_id]["infos"]) for layer_id in layer_ids])
    read = []
    real_read = panel_pass.read_choice

    def read_choice(layer, infos, mode, expression="", keys=()):
        read.append(dict(layer=layer.id(), infos=infos, mode=mode, expression=expression, keys=list(keys),
                         subset=layer.subsetString()))
        return real_read(layer, infos, mode, expression, keys)

    monkeypatch.setattr(panel_pass, "read_choice", read_choice)
    return types.SimpleNamespace(
        panel_pass=panel_pass, runner=runner, choice=choice, read=read, filtering={},
        kinds=importlib.import_module(PKG + ".core.modules.kinds"),
        model=importlib.import_module(PKG + ".core.modules.model"),
        fingerprint=importlib.import_module(PKG + ".core.modules.cross").fingerprint,
        service=importlib.import_module(PKG + ".core.services.cross_filter_service").get_cross_filter_service)


def _environment(env, project):
    def environment():
        layers = {key: {"infos": {"layer_id": key, "layer_name": layer.name(), "primary_key_name": "fid",
                                  "primary_key_is_numeric": True},
                        "exploring": {}, "filtering": dict(env.filtering.get(key, {}))}
                  for key, layer in project.layers.items()}
        return dict(project_layers=layers, config_data={"APP": {}}, options={}, session_id="s", db_file_path="",
                    project_uuid="u", forced_backends=None)
    return environment


def _panel(env, *rows, applied=None):
    tab = env.model.make_module([], "Zones")
    tab["rows"] = [dict(row, id=f"{tab['id']}.w{number}") for number, row in enumerate(rows, 1)]
    if applied is not None:
        tab["applied"] = applied
    return tab


def _range(env, low, high, layer="L"):
    row = env.kinds.get("range").make(dict(id="w", kind="range", layer_id=layer, layer_name=layer, field="pop",
                                           title=""), minimum=0, maximum=100)
    return dict(row, low=float(low), high=float(high))


def _values(env, chosen, layer="L"):
    row = env.kinds.get("values").make(dict(id="w", kind="values", layer_id=layer, layer_name=layer, field="t",
                                            title=""), values=["a", "b", "c"])
    return dict(row, chosen=list(chosen))


def _spatial(env, source, *targets, chosen=(3,), **more):
    row = env.kinds.get("spatial").make(dict(id="w", kind="spatial", layer_id=source, layer_name=source, title=""),
                                        key=more.pop("key", "code"), targets=[dict(layer_id=t, layer_name=t)
                                                                               for t in targets], **more)
    return dict(row, chosen=list(chosen))


def _run(env, tab, project, engine=None, **more):
    """Start a pass of ``tab``; its reports (one, or none while it runs) and the pass."""
    reports = []
    engine = engine if engine is not None else Engine(project)
    run = env.panel_pass.PanelPass(tab, project=project, launch=engine, environment=_environment(env, project),
                                   on_done=reports.append, **more)
    started = run.start()
    return types.SimpleNamespace(reports=reports, run=run, started=started, engine=engine)


def _again(env, tab, project, *rows, **more):
    """Filter the panel with ``rows``, holding what the last pass left; the panel as the controller saves it."""
    again = dict(_panel(env, *rows), id=tab["id"], applied=tab.get("applied", {}))
    done = _run(env, again, project, **more)
    assert len(done.reports) == 1 and not done.reports[0].error, done.reports
    return dict(again, applied=done.reports[0].applied), done.reports[0]


# --- the brief ---------------------------------------------------------------------------------------------------

def test_steps_run_in_order_one_task_at_a_time(env):
    zones, buildings, cables = Layer("Z"), Layer("B"), Layer("C")
    project = Project(zones, buildings, cables)
    engine = Engine(project, sync=False)
    tab = _panel(env, _values(env, ["a"], layer="Z"), _spatial(env, "Z", "B"), _range(env, 1, 5, layer="B"),
                 _spatial(env, "B", "C"))

    done = _run(env, tab, project, engine)

    assert done.started and done.run.running and done.reports == []
    assert zones.subset == '"t" IN (\'a\')' and len(engine.launched) == 1
    assert engine.launched[0]["infos"]["layer_id"] == "Z" and buildings.subset == ""
    engine.finish()  # Z -> B done: the range of B, then B -> C
    assert len(engine.launched) == 2 and engine.launched[1]["infos"]["layer_id"] == "B"
    assert buildings.subset == '("near" = \'Z\') AND ("pop" >= 1.0) AND ("pop" <= 5.0)'
    assert done.reports == []
    engine.finish()
    assert not done.run.running and len(done.reports) == 1 and not done.reports[0].error
    assert [step["layer"] for step in env.read] == ["Z", "B"]
    assert set(done.reports[0].applied) == {"Z", "B", "C"}
    assert done.reports[0].applied["C"]["spatial"] is True and done.reports[0].applied["C"]["base"] == ""
    assert not env.runner._ACTIVE


@pytest.mark.parametrize("replace, recorded", [(True, []), (False, ['"pop" >= 1.0', '"pop" <= 5.0'])])
def test_a_target_records_the_conditions_it_still_holds_after_a_spatial_step(env, replace, recorded):
    """A range on B, then a spatial filter of B: with « — » the engine replaces the filter of B, the range with it,
    and the panel records on B none of its conditions; with AND B holds both, and the range is recorded."""
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.replace = replace
    tab = _panel(env, _range(env, 1, 5, layer="B"), _spatial(env, "Z", "B"))

    done = _run(env, tab, project, engine)

    assert not done.reports[0].error
    entry = done.reports[0].applied["B"]
    assert entry["spatial"] is True and entry["conditions"] == recorded
    assert (buildings.subset == "\"near\" = 'Z'") is replace


def _operators(source="", others=""):
    return dict(geometric_predicates=["Intersect"], source_layer_combine_operator=source,
                other_layers_combine_operator=others)


@pytest.mark.parametrize("source, others, expected", [
    ("", "AND", ('"code" IN (3)', '("h" > 1) AND ("near" = \'Z\')')),
    ("AND", "", (f'({USER}) AND ("code" IN (3))', '"near" = \'Z\'')),
    ("", "", ('"code" IN (3)', '"near" = \'Z\'')),
    ("AND", "OR", (f'({USER}) AND ("code" IN (3))', '("h" > 1) OR ("near" = \'Z\')')),
])
def test_the_combination_of_each_side_is_the_one_set_even_when_the_other_is_replace(env, source, others, expected):
    """« — » replaces the filter of a layer, an operator combines with it, each side by its own (I1).

    FILTERING's engine reads a « — » side as AND as soon as the other side has an operator: the pass clears the
    layers of the « — » side first, so that the step leaves its new filter alone there.
    """
    zones, buildings = Layer("Z", subset=USER), Layer("B", subset='"h" > 1')
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.by_settings = True
    tab = _panel(env, _spatial(env, "Z", "B", settings=_operators(source, others)))

    done = _run(env, tab, project, engine)

    assert not done.reports[0].error, done.reports[0].error
    assert (zones.subset, buildings.subset) == expected
    assert env.read[0]["subset"] == USER  # the choice is read on the source as it was before the step
    assert done.reports[0].stages == {tab["rows"][0]["id"]: USER}
    env.runner.undo(tab["id"], project)
    assert (zones.subset, buildings.subset) == (USER, '"h" > 1')


def test_a_source_kept_with_replace_on_its_side_gets_its_filter_back(env):
    zones, buildings = Layer("Z", subset=USER), Layer("B", subset='"h" > 1')
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.by_settings = True
    tab = _panel(env, _spatial(env, "Z", "B", settings=_operators("", "AND"), filter_source=False))

    done = _run(env, tab, project, engine)

    assert not done.reports[0].error
    assert (zones.subset, buildings.subset) == (USER, '("h" > 1) AND ("near" = \'Z\')')


def test_a_source_kept_is_not_cleared_by_the_replace_of_its_side(env):
    """B2: the source kept (filter_source off), « — » on its side, AND on the targets: the engine reads the choice
    through the filter the source has, which stays, and the panel records nothing on it."""
    zones, buildings = Layer("Z", subset=USER), Layer("B", subset='"h" > 1')
    project = Project(zones, buildings)
    engine = Engine(project, sync=False)
    engine.by_settings = True
    tab = _panel(env, _spatial(env, "Z", "B", settings=_operators("", "AND"), filter_source=False))

    done = _run(env, tab, project, engine)
    at_launch = zones.subset
    engine.drain()

    assert at_launch == USER
    assert not done.reports[0].error and zones.subset == USER
    assert "Z" not in done.reports[0].applied


def test_two_spatial_filters_on_one_target_with_replace_keep_the_last_and_the_first_says_so(env):
    """Both « — »: the second replaces the filter the first left on B; the first is told (I3, the old runner check)."""
    zones, other, buildings = Layer("Z"), Layer("Y"), Layer("B", subset=USER)
    project = Project(zones, other, buildings)
    engine = Engine(project)
    engine.by_settings = True
    tab = _panel(env, _spatial(env, "Z", "B"), _spatial(env, "Y", "B"))

    done = _run(env, tab, project, engine)

    first, second = (row["id"] for row in tab["rows"])
    assert not done.reports[0].error and buildings.subset == "\"near\" = 'Y'"
    assert done.reports[0].replaced == {first: ["B"]}
    both = _operators("AND", "AND")  # AND on B: both stay, nothing replaced
    tab = dict(_panel(env, _spatial(env, "Z", "B", settings=both), _spatial(env, "Y", "B", settings=both)),
               applied=done.reports[0].applied)
    done = _run(env, tab, project, engine)
    assert buildings.subset == f"(({USER}) AND (\"near\" = 'Z')) AND (\"near\" = 'Y')"
    assert done.reports[0].replaced == {}


def test_a_field_widget_whose_condition_a_later_replace_took_off_says_so(env):
    """[Range on B, Spatial Z→B] with « — »: B holds the spatial filter alone, the range row is told (I3)."""
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.by_settings = True
    tab = _panel(env, _range(env, 1, 5, layer="B"), _range(env, 2, 6, layer="Z"), _spatial(env, "Z", "B"))

    done = _run(env, tab, project, engine)

    field, other, spatial = (row["id"] for row in tab["rows"])
    assert buildings.subset == "\"near\" = 'Z'" and zones.subset == '"code" IN (3)'
    assert done.reports[0].replaced == {field: ["B"], other: ["Z"]}  # the range on Z went with the source too
    assert done.reports[0].applied["B"]["conditions"] == []
    tab = _panel(env, _range(env, 1, 5, layer="B"), _spatial(env, "Z", "B",
                                                              settings=_operators("AND", "AND")))
    zones.subset = buildings.subset = ""
    assert _run(env, tab, project, engine).reports[0].replaced == {}


def test_a_spatial_filter_starts_from_what_the_list_of_its_layer_chooses(env):
    """[Values on Z, Spatial Z→B]: the filter reads the values ticked, not the choice made in its own row, and leaves
    Z to the list (core/modules/shared_choice.py): nothing of the list is replaced."""
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.by_settings = True
    tab = _panel(env, _values(env, ["a"], layer="Z"), _spatial(env, "Z", "B"))

    done = _run(env, tab, project, engine)

    report = done.reports[0]
    assert not report.error and len(engine.launched) == 1
    assert env.read[-1]["mode"] == "custom_selection" and env.read[-1]["expression"] == '"t" IN (\'a\')'
    assert env.read[-1]["keys"] == [] and env.read[-1]["subset"] == '"t" IN (\'a\')'  # read in the layer as listed
    assert zones.subset == '"t" IN (\'a\')' and buildings.subset == "\"near\" = 'Z'"
    assert report.replaced == {}
    assert report.applied["Z"]["conditions"] == ['"t" IN (\'a\')'] and "spatial" not in report.applied["Z"]
    assert report.applied["B"]["spatial"] is True


def test_a_list_that_chooses_nothing_leaves_the_filter_without_a_step(env):
    """Every value ticked: nothing is chosen, and what was chosen in the row of the filter is not read instead."""
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    engine = Engine(project)
    tab = _panel(env, _values(env, ["a", "b", "c"], layer="Z"), _spatial(env, "Z", "B", chosen=(3,)))

    done = _run(env, tab, project, engine)

    assert not done.reports[0].error and engine.launched == [] and env.read == []
    assert zones.subset == "" and buildings.subset == ""
    # The list turned off: the filter chooses by itself again
    tab["rows"][0]["on"] = False
    done = _run(env, tab, project, engine)
    assert env.read[-1]["mode"] == "multiple_selection" and env.read[-1]["keys"] == [3]
    assert zones.subset == '"code" IN (3)' and buildings.subset == "\"near\" = 'Z'"


def test_relaunching_starts_from_the_state_before_the_panel(env):
    zones, buildings = Layer("Z", subset='"dep" = 38'), Layer("B", subset='"h" > 1')
    project = Project(zones, buildings)
    rows = (_spatial(env, "Z", "B"),)
    tab, _report = _again(env, _panel(env), project, *rows)
    first = (zones.subset, buildings.subset)
    assert first == ('("dep" = 38) AND ("code" IN (3))', '("h" > 1) AND ("near" = \'Z\')')

    tab, _report = _again(env, tab, project, *rows)

    assert (zones.subset, buildings.subset) == first  # from the state before the panel, not from its own result
    assert env.read[-1]["subset"] == '"dep" = 38'
    assert tab["applied"]["B"]["base"] == '"h" > 1' and tab["applied"]["Z"]["base"] == '"dep" = 38'


def test_a_failed_second_step_puts_every_layer_back(env):
    zones, buildings, cables = Layer("Z", subset=USER), Layer("B"), Layer("C", subset='"k" = 2')
    project = Project(zones, buildings, cables)
    engine = Engine(project)
    engine.statuses = ["completed", "failed"]
    tab = _panel(env, _spatial(env, "Z", "B"), _values(env, ["b"], layer="C"), _spatial(env, "B", "C"))

    done = _run(env, tab, project, engine)

    assert len(done.reports) == 1 and done.reports[0].error == "The filter was refused by B."
    assert (zones.subset, buildings.subset, cables.subset) == (USER, "", '"k" = 2')
    assert done.reports[0].applied == {}
    assert not env.runner.can_undo(tab["id"]) and not env.runner._ACTIVE


def test_a_target_whose_provider_refused_the_filter_puts_every_layer_back(env):
    """The task of a step completes, but the provider of a target refused its filter (the target was made editable
    meanwhile): the pass is not applied by halves (seen in the bench of Task 9: "Filter applied" with B unfiltered)."""
    zones, buildings, cables = Layer("Z", subset=USER), Layer("B"), Layer("C")
    project = Project(zones, buildings, cables)
    engine = Engine(project)
    engine.refused = {1: ("C",)}
    tab = _panel(env, _spatial(env, "Z", "B"), _spatial(env, "B", "C"))

    done = _run(env, tab, project, engine)

    assert len(done.reports) == 1
    assert done.reports[0].error == "The filter was refused: C: the data provider refused the filter"
    assert (zones.subset, buildings.subset, cables.subset) == (USER, "", "")
    assert done.reports[0].applied == {} and not env.runner.can_undo(tab["id"]) and not env.runner._ACTIVE


def test_a_project_change_stops_the_pass_and_writes_nothing(env):
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)
    engine = Engine(project, sync=False)
    tab = _panel(env, _spatial(env, "Z", "B"), _spatial(env, "B", "Z"))
    done = _run(env, tab, project, engine)
    writes = (list(zones.writes), list(buildings.writes))

    project.cleared.emit()

    assert len(done.reports) == 1 and done.reports[0].error == "Canceled."
    assert (zones.writes, buildings.writes) == writes  # nothing put back into the layers of another project
    assert project.cleared.slots == [] and project.readProject.slots == []
    engine.finish()  # the task of the old project ends later: nothing more
    assert len(done.reports) == 1 and len(engine.launched) == 1
    assert not env.runner.can_undo(tab["id"]) and not env.runner._ACTIVE


def test_an_empty_choice_is_skipped_and_a_choice_keeping_nothing_refuses(env, monkeypatch):
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    reading = env.choice.ChoiceReading(empty=True)
    real = env.panel_pass.read_choice
    monkeypatch.setattr(env.panel_pass, "read_choice", lambda *args: reading)
    tab = _panel(env, _spatial(env, "Z", "B"), _values(env, ["a"], layer="B"))

    done = _run(env, tab, project)

    assert not done.reports[0].error and done.engine.launched == []
    assert buildings.subset == '"t" IN (\'a\')'
    monkeypatch.setattr(env.panel_pass, "read_choice", real)
    zones.keeps = []

    done = _run(env, dict(tab, applied=done.reports[0].applied), project)

    assert done.reports[0].error == "The selection of 'Z' keeps no feature: nothing was filtered."
    assert done.engine.launched == [] and buildings.subset == '"t" IN (\'a\')'


def test_filter_source_off_gives_the_source_its_subset_back(env):
    zones, buildings = Layer("Z", subset=USER), Layer("B")
    project = Project(zones, buildings)

    tab, report = _again(env, _panel(env), project, _spatial(env, "Z", "B", filter_source=False))

    assert zones.subset == USER and buildings.subset == '"near" = \'Z\''
    assert set(report.applied) == {"B"}


def test_a_web_service_source_is_refused_with_its_reason(env):
    zones, buildings = Layer("Z", remote=True), Layer("B", subset=USER)
    project = Project(zones, buildings)

    done = _run(env, _panel(env, _values(env, ["a"], layer="B"), _spatial(env, "Z", "B")), project)

    assert done.started and len(done.reports) == 1
    assert done.reports[0].error == env.panel_pass.WEB_SERVICE_SOURCE
    assert (zones.writes, buildings.writes, done.engine.launched) == ([], [], [])


def test_one_pass_is_one_undo_step(env):
    zones, buildings = Layer("Z", subset=USER), Layer("B")
    project = Project(zones, buildings)
    tab, _report = _again(env, _panel(env), project, _values(env, ["a"], layer="Z"), _spatial(env, "Z", "B"),
                          _range(env, 1, 2, layer="B"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    history = env.service().history
    assert len(history.undo_stack(env.model.history_key(tab["id"]))) == 1

    report = env.runner.undo(tab["id"], project)

    assert not report.error and not report.skipped
    assert (zones.subset, buildings.subset) == (USER, "")
    assert report.applied == {}


def test_stages_hold_the_source_before_each_step(env):
    zones, buildings, cables = Layer("Z", subset=USER), Layer("B", subset='"h" > 1'), Layer("C")
    project = Project(zones, buildings, cables)
    tab = _panel(env, _values(env, ["a"], layer="Z"), _spatial(env, "Z", "B"), _spatial(env, "B", "C"))

    report = _run(env, tab, project).reports[0]

    first, second = tab["rows"][1]["id"], tab["rows"][2]["id"]
    assert report.stages == {first: '("a" = 1) AND ("t" IN (\'a\'))', second: '("h" > 1) AND ("near" = \'Z\')'}


def test_undo_and_redo_hand_back_the_stages_of_the_pass_they_go_to(env):
    """A Redo puts the result of a pass back: its rows propose again what its sources held before its steps (I2)."""
    zones, buildings = Layer("Z", subset=USER), Layer("B")
    project = Project(zones, buildings)
    tab, first = _again(env, _panel(env), project, _values(env, ["a"], layer="Z"), _spatial(env, "Z", "B"))
    tab, second = _again(env, tab, project, _spatial(env, "Z", "B"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    assert first.stages == {tab["id"] + ".w2": f'({USER}) AND ("t" IN (\'a\'))'}
    assert second.stages == {tab["id"] + ".w1": USER}

    assert env.runner.undo(tab["id"], project).stages == first.stages  # back to the result of the first pass
    assert env.runner.undo(tab["id"], project).stages is None  # before the panel: nothing to say
    assert env.runner.redo(tab["id"], project).stages == first.stages
    assert env.runner.redo(tab["id"], project).stages == second.stages


def test_undo_and_redo_hand_back_the_rows_of_the_pass_they_go_to(env):
    """What a panel that applies by itself shows again after an Undo or a Redo: the rows of that pass."""
    zones = Layer("Z", subset=USER)
    project = Project(zones)
    first, _report = _again(env, _panel(env), project, _values(env, ["a"], layer="Z"))
    tab, _report = _again(env, first, project, _values(env, ["b"], layer="Z"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])

    assert env.runner.undo(tab["id"], project).rows == first["rows"]
    assert env.runner.undo(tab["id"], project).rows is None  # before the panel: nothing to say
    assert env.runner.redo(tab["id"], project).rows == first["rows"]
    assert env.runner.redo(tab["id"], project).rows == tab["rows"]


def _chart(env, values=None, layer="L", name=None):
    row = env.kinds.get("chart").make(dict(id="w", kind="chart", layer_id=layer, layer_name=name or layer, field="t",
                                           title=""))
    return dict(row, applied_pick=dict(values=list(values), named=["a", "b"], others=False)) if values else row


def _picked(env, tab, project, *rows):
    """Filter the panel ``tab`` with ``rows``, its charts with their choices: the panel as the controller saves it,
    with the charts of the report (what ``ModulesController._apply_report`` does)."""
    again = dict(_panel(env, *rows), id=tab["id"], applied=tab.get("applied", {}))
    done = _run(env, again, project, rows_before=tab["rows"])
    assert len(done.reports) == 1 and not done.reports[0].error, done.reports
    report = done.reports[0]
    return env.model.with_applied_picks(dict(again, applied=report.applied), report.charts), report


def _picks(charts):
    return [(chart["id"], (chart.get("applied_pick") or {}).get("values")) for chart in charts]


def test_undo_and_redo_hand_back_the_choices_the_charts_applied(env):
    """The choice a chart applied follows the step Undo or Redo goes to, the first one undone included (review 7)."""
    zones = Layer("Z", subset=USER)
    project = Project(zones)
    first, report = _picked(env, _panel(env, _chart(env, layer="Z")), project, _chart(env, ["a"], layer="Z"))
    assert _picks(report.charts) == [("m1.w1", ["a"])] and zones.subset == f'({USER}) AND ("t" IN (\'a\'))'
    tab, _report = _picked(env, first, project, _chart(env, ["b"], layer="Z"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])

    assert _picks(env.runner.undo(tab["id"], project).charts) == [("m1.w1", ["a"])]
    assert _picks(env.runner.undo(tab["id"], project).charts) == [("m1.w1", None)]  # before the first pass
    assert zones.subset == USER
    assert _picks(env.runner.redo(tab["id"], project).charts) == [("m1.w1", ["a"])]
    assert _picks(env.runner.redo(tab["id"], project).charts) == [("m1.w1", ["b"])]
    assert env.runner.undo("m9", project).charts is None  # no step: the charts keep what they hold


def test_unfilter_takes_back_the_choices_of_the_charts_and_its_undo_gives_them_back(env):
    zones = Layer("Z", subset=USER)
    project = Project(zones)
    tab, _report = _picked(env, _panel(env, _chart(env, layer="Z")), project, _chart(env, ["a"], layer="Z"))
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])

    released = env.runner.unfilter(tab, project)

    assert not released.error and zones.subset == USER and _picks(released.charts) == [("m1.w1", None)]
    assert _picks(env.runner.undo(tab["id"], project).charts) == [("m1.w1", ["a"])]


def test_unfilter_of_one_layer_leaves_the_panel_its_filter_on_the_others(env):
    zones, towns = Layer("Z", subset=USER), Layer("T")
    project = Project(zones, towns)
    rows = [_chart(env, layer="Z"), _chart(env, layer="T")]
    picked = [_chart(env, ["a"], layer="Z"), _chart(env, ["b"], layer="T")]
    tab, _report = _picked(env, _panel(env, *rows), project, *picked)
    project.entries["FilterMate", "modules"] = env.model.dumps([tab])
    assert set(tab["applied"]) == {"Z", "T"}

    released = env.runner.unfilter(tab, project, only={"Z"})

    assert not released.error and zones.subset == USER and towns.subset == '"t" IN (\'b\')'
    assert released.applied == {"T": tab["applied"]["T"]}
    assert [values for _row, values in _picks(released.charts)] == [None, ["b"]]
    assert [values for _row, values in _picks(env.runner.undo(tab["id"], project).charts)] == [["a"], ["b"]]
    assert zones.subset == f'({USER}) AND ("t" IN (\'a\'))'


def test_a_layer_ticked_is_left_without_any_filter(env):
    """Chosen in the bubble of Unfilter: what FILTERING wrote under the panel, or after it, goes too."""
    zones, towns = Layer("Z", subset=USER), Layer("T", subset=USER)
    project = Project(zones, towns)
    tab, _report = _picked(env, _panel(env, _chart(env, layer="Z"), _chart(env, layer="T")), project,
                           _chart(env, ["a"], layer="Z"), _chart(env, ["b"], layer="T"))
    released = env.runner.unfilter(tab, project, whole={"Z"})
    assert not released.error and zones.subset == "" and towns.subset == USER and released.applied == {}


def test_a_chart_whose_layer_is_gone_is_left_out_without_a_word(env):
    zones = Layer("Z")
    project = Project(zones)
    tab = _panel(env, _chart(env, ["a"], layer="away"), _values(env, ["b"], layer="Z"))

    done = _run(env, tab, project)

    assert not done.reports[0].error and done.reports[0].skipped == {} and zones.subset == '"t" IN (\'b\')'


def test_a_chart_is_found_by_the_name_of_its_layer_as_the_other_rows(env, monkeypatch):
    zones = Layer("Z", name="Zones")
    project = Project(zones)
    monkeypatch.setattr(env.panel_pass, "layer_of", lambda row, project=None: next(
        (layer for layer in project.layers.values() if row.get("layer_id") == layer.id()
         or row.get("layer_name") == layer.name()), None))
    tab = _panel(env, _chart(env, ["a"], layer="old-id", name="Zones"))

    done = _run(env, tab, project)

    assert not done.reports[0].error and zones.subset == '"t" IN (\'a\')'
    assert set(done.reports[0].applied) == {"Z"}


# --- the rulings: the choice's key, nothing leaks from FILTERING ------------------------------------------------

def test_the_choice_reads_the_key_of_the_row(env):
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)

    done = _run(env, _panel(env, _spatial(env, "Z", "B", chosen=["x7", "x9"], key="code", key_numeric=False)),
                project)

    assert not done.reports[0].error
    infos = env.read[0]["infos"]
    assert infos["primary_key_name"] == "code" and infos["primary_key_is_numeric"] is False
    assert env.read[0]["keys"] == ["x7", "x9"]
    assert done.engine.launched[0]["task"]["expression"] == '"code" IN (\'x7\', \'x9\')'


def test_the_settings_of_filtering_on_the_source_do_not_leak_into_the_pass(env):
    zones, buildings, other = Layer("Z"), Layer("B"), Layer("O")
    project = Project(zones, buildings, other)
    tab = _panel(env, _spatial(env, "Z", "B"))
    plain = _run(env, tab, project).engine.launched[0]["filtering"]
    zones.subset = buildings.subset = ""
    env.filtering["Z"] = dict(  # what FILTERING keeps for Z: another filter altogether
        has_layers_to_filter=True, layers_to_filter=["O"], has_geometric_predicates=True,
        geometric_predicates=["Touches", "Within"], has_buffer_value=True, buffer_value=50.0,
        buffer_value_property=True, buffer_value_expression='"w" * 2', has_buffer_type=True, buffer_type="Flat",
        buffer_segments=20, has_combine_operator=True, source_layer_combine_operator="OR",
        other_layers_combine_operator="AND NOT", use_centroids_source_layer=True,
        use_centroids_distant_layers=True, centroid_layers=["O", "B"], has_simplify_tolerance=True,
        simplify_tolerance=3.0)

    loaded = _run(env, tab, project).engine.launched[0]["filtering"]

    assert loaded == plain
    assert loaded["layers_to_filter"] == ["B"] and loaded["buffer_value"] == 0.0
    assert loaded["geometric_predicates"] == ["Intersect"] and loaded["has_combine_operator"] is False


# --- refusals, cancel, launch ------------------------------------------------------------------------------------

def test_a_busy_filtermate_starts_nothing(env, monkeypatch):
    project = Project(Layer("L"))
    tab = _panel(env, _range(env, 1, 2))
    monkeypatch.setattr(env.runner, "_ACTIVE", True)
    assert _run(env, tab, project).started is False
    monkeypatch.setattr(env.runner, "_ACTIVE", False)
    monkeypatch.setattr(env.runner.operations, "busy_reason", lambda: "FilterMate is busy.")
    done = _run(env, tab, project)
    assert done.started is False and done.reports == [] and project.layers["L"].writes == []
    monkeypatch.setattr(env.runner.operations, "busy_reason", lambda: "")
    done = _run(env, tab, project)
    assert done.started and done.run.start() is False and len(done.reports) == 1  # once


def test_a_layer_in_edit_mode_refuses_the_pass(env):
    zones, buildings = Layer("Z"), Layer("B")
    buildings.editable = True
    project = Project(zones, buildings)

    done = _run(env, _panel(env, _spatial(env, "Z", "B")), project)

    assert done.reports[0].error == "Save or discard the edits of these layers before filtering: B"
    assert (zones.writes, buildings.writes, done.engine.launched) == ([], [], [])


# --- the layers protected from the agent (27/12/2026) ------------------------------------------------------------

def test_a_pass_of_the_agent_that_would_filter_a_protected_layer_writes_nothing(env):
    """A target, the source of a spatial filter that filters it too, the layer of a range, one the panel holds."""
    refused = env.panel_pass.PROTECTED
    for rows, applied, name in (([_spatial(env, "Z", "B")], None, "B"), ([_spatial(env, "B", "Z")], None, "B"),
                                ([_range(env, 20, 100, layer="B")], None, "B"),
                                ([_range(env, 20, 100, layer="Z")], {"B": dict(print="", conditions=[])}, "B")):
        zones, buildings = Layer("Z", subset=USER), Layer("B", subset=USER)
        done = _run(env, _panel(env, *rows, applied=applied), Project(zones, buildings), protected={"B"})
        report, = done.reports
        assert done.started and report.reason == (refused, name) and name in report.error
        assert not zones.writes and not buildings.writes and not done.engine.launched
        assert not env.runner._ACTIVE, "FilterMate is not left busy"


def test_a_pass_of_the_user_filters_a_layer_protected_from_the_agent(env):
    buildings = Layer("B")
    done = _run(env, _panel(env, _range(env, 20, 100, layer="B")), Project(buildings))
    assert not done.reports[0].error and "20" in buildings.subset


def test_a_pass_of_the_agent_reads_a_protected_source_it_leaves_as_it_is(env):
    zones, buildings = Layer("Z", subset=USER), Layer("B")
    done = _run(env, _panel(env, _spatial(env, "Z", "B", filter_source=False)), Project(zones, buildings),
                protected={"Z"})
    assert not done.reports[0].error and buildings.subset and zones.subset == USER


def test_a_pass_of_the_agent_leaves_a_protected_layer_linked_to_its_choices_and_filters_the_others(env):
    places, visits, cables = Layer("L"), Layer("V", subset='"year" = 2026'), Layer("C")
    links = [_field_step("V", '"place" IN (1, 2)'), _field_step("C", '"place" IN (1, 2)')]
    done = _run(env, _panel(env, _range(env, 20, 100)), Project(places, visits, cables), links=links, protected={"V"})
    report, = done.reports
    assert not report.error and "20" in places.subset and cables.subset == '"place" IN (1, 2)'
    assert visits.subset == '"year" = 2026' and not visits.writes and "V" not in report.applied
    assert report.skipped == {"V": env.panel_pass.LINKED_PROTECTED}


def test_a_layer_gone_is_named_and_its_step_left_out(env):
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    tab = _panel(env, _spatial(env, "Z", "gone"), _spatial(env, "Z", "B", "lost"), _range(env, 1, 2, layer="away"))

    done = _run(env, tab, project)

    assert not done.reports[0].error
    assert done.reports[0].skipped == {name: "Its layer is no longer in the project."
                                       for name in ("gone", "lost", "away")}
    assert buildings.subset == '"near" = \'Z\''
    assert [parameters["filtering"]["layers_to_filter"] for parameters in done.engine.launched] == [["B"]]


def test_a_zone_whose_raster_is_gone_is_named_and_left_out(env):
    places = Layer("L")
    zone = env.kinds.get("map_zone").make(dict(id="w", kind="map_zone", layer_id="heights", layer_name="Heights",
                                               field="@", title="Zone"), wkt="POLYGON((0 0, 1 0, 1 1, 0 0))", area=1.0)
    tab = _panel(env, _range(env, 1, 2), zone)

    done = _run(env, tab, Project(places))

    assert not done.reports[0].error
    assert done.reports[0].skipped == {"Heights": "Its layer is no longer in the project."}
    assert places.subset == '("pop" >= 1.0) AND ("pop" <= 2.0)'


def test_a_launch_refused_puts_every_layer_back(env):
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.accept = False

    done = _run(env, _panel(env, _values(env, ["a"], layer="B"), _spatial(env, "Z", "B")), project, engine)

    assert done.reports[0].error == "FilterMate is busy."
    assert buildings.subset == USER and not env.runner._ACTIVE


@pytest.mark.parametrize("why, error", [
    ("edits", "Canceled."),  # the dialog of the layers in edit mode canceled: the user's own choice
    ("closing", "Canceled."),
    ("gone", "The project layers changed during filtering."),
    ("keeps_nothing", "The selection of 'Z' keeps no feature: nothing was filtered."),
    ("busy", "FilterMate is busy."),
    (False, "FilterMate is busy."),
])
def test_a_launch_refused_says_why(env, why, error):
    """M4: every launch refused was « FilterMate is busy. »."""
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)

    done = _run(env, _panel(env, _spatial(env, "Z", "B")), project, engine=lambda *_args: why)

    assert done.reports[0].error == error and buildings.subset == USER
    assert done.reports[0].reason[0] == error.replace("'Z'", "'{0}'")


def test_the_errors_of_a_pass_carry_their_message_and_values(env):
    """I5: the panel says them in its words, with the names they hold."""
    zones, buildings = Layer("Z"), Layer("B")
    buildings.editable = True
    project = Project(zones, buildings)
    edited = _run(env, _panel(env, _spatial(env, "Z", "B")), project).reports[0]
    assert edited.reason == (env.panel_pass.EDITING, "B")
    buildings.editable = False
    engine = Engine(project)
    engine.statuses = ["failed"]
    refused = _run(env, _panel(env, _spatial(env, "Z", "B")), project, engine).reports[0]
    assert refused.error == "The filter was refused by Z." and refused.reason == (env.runner.REFUSED_BY, "Z")
    zones.keeps = []
    empty = _run(env, _panel(env, _spatial(env, "Z", "B")), project).reports[0]
    assert empty.reason == (env.panel_pass.KEEPS_NOTHING, "Z")


def test_a_source_filtermate_has_not_read_yet_is_said_plainly(env):
    """Right after a project opens: « Layer x is not in PROJECT_LAYERS » was shown as it is (I5)."""
    zones, buildings = Layer("Z", name="Zones"), Layer("B")
    project = Project(zones, buildings)
    reports = []

    def environment():
        return dict(_environment(env, project)(), project_layers={"B": {}})
    run = env.panel_pass.PanelPass(_panel(env, _spatial(env, "Z", "B")), project=project, launch=Engine(project),
                                   environment=environment, on_done=reports.append)
    run.start()

    assert reports[0].error == "FilterMate has not read the layer Zones yet: filter again in a moment."
    assert reports[0].reason == (env.panel_pass.NOT_READY, "Zones") and zones.subset == ""


def test_cancel_puts_every_layer_back_once_the_task_is_over(env):
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)
    engine = Engine(project, sync=False)
    done = _run(env, _panel(env, _spatial(env, "Z", "B"), _spatial(env, "B", "Z")), project, engine)

    done.run.cancel()
    assert done.reports == [] and done.run.running  # the task of FILTERING's engine is not stopped from here
    engine.finish()

    assert len(done.reports) == 1 and done.reports[0].error == "Canceled."
    assert (zones.subset, buildings.subset) == ("", USER) and len(engine.launched) == 1
    done.run.cancel()
    assert len(done.reports) == 1


def test_abort_ends_a_pass_waiting_for_its_task_and_puts_the_layers_back(env):
    """The controller's teardown: the plugin unloads while a native task is under way and never reports."""
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)
    engine = Engine(project, sync=False)
    done = _run(env, _panel(env, _spatial(env, "Z", "B"), _spatial(env, "B", "Z")), project, engine)
    assert done.run.running and env.runner._ACTIVE

    done.run.abort()

    assert len(done.reports) == 1 and done.reports[0].error == "Canceled."
    assert not done.run.running and not env.runner._ACTIVE
    assert (zones.subset, buildings.subset) == ("", USER)
    assert project.cleared.slots == [] and project.readProject.slots == []
    engine.finish()  # the task reports late: nothing more
    assert len(done.reports) == 1 and len(engine.launched) == 1
    done.run.abort()
    assert len(done.reports) == 1


def test_the_runner_says_a_pass_is_running_until_it_ends(env):
    zones = Layer("Z")
    project = Project(zones, Layer("B"))
    engine = Engine(project, sync=False)
    assert env.runner.pass_running() is False
    done = _run(env, _panel(env, _spatial(env, "Z", "B")), project, engine)
    assert env.runner.pass_running() is True
    engine.finish()
    assert len(done.reports) == 1 and env.runner.pass_running() is False


def test_close_ends_a_pass_waiting_for_its_task_without_touching_the_layers(env):
    """The controller's reload: the project changed, its layers are not put back into the next one."""
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)
    engine = Engine(project, sync=False)
    done = _run(env, _panel(env, _spatial(env, "Z", "B")), project, engine)
    writes = (list(zones.writes), list(buildings.writes))

    done.run.close()

    assert len(done.reports) == 1 and done.reports[0].error == "Canceled."
    assert not done.run.running and not env.runner._ACTIVE
    assert (zones.writes, buildings.writes) == writes
    done.run.close()
    assert len(done.reports) == 1


@pytest.mark.parametrize("status, error", [("canceled", "Canceled."),
                                           ("ignored", "The project layers changed during filtering.")])
def test_a_task_canceled_or_ignored_puts_every_layer_back(env, status, error):
    zones, buildings = Layer("Z"), Layer("B", subset=USER)
    project = Project(zones, buildings)
    engine = Engine(project)
    engine.statuses = [status]

    done = _run(env, _panel(env, _values(env, ["a"], layer="B"), _spatial(env, "Z", "B")), project, engine)

    assert buildings.writes == [f'({USER}) AND ("t" IN (\'a\'))', USER]  # written, then put back
    assert done.reports[0].error == error and (zones.subset, buildings.subset) == ("", USER)


def test_the_order_shown_is_the_order_run(env):
    zones, buildings = Layer("Z"), Layer("B")
    project = Project(zones, buildings)
    tab = _panel(env, _spatial(env, "Z", "B"), _spatial(env, "B", "Z"))

    done = _run(env, tab, project, order=[tab["rows"][1]["id"], tab["rows"][0]["id"]])

    assert [parameters["infos"]["layer_id"] for parameters in done.engine.launched] == ["B", "Z"]


# --- the limits #814 handed to PR 3 ------------------------------------------------------------------------------

def _left_by_a_list(env, target_subset='"near" = \'Z\'', base=USER, conditions=()):
    """What a spatial list of the panel left on T: the list ran from ``base``."""
    held = f"({base}) AND ({target_subset})" if base else target_subset
    for condition in conditions:
        held = f"({held}) AND ({condition})"
    return held, dict(print=env.fingerprint(held), conditions=list(conditions), spatial=True, base=base, left=held)


def test_a_list_that_no_longer_runs_gives_its_targets_their_base_back(env):
    held, entry = _left_by_a_list(env)
    zones, target = Layer("Z"), Layer("T", subset=held)
    project = Project(zones, target)
    off = dict(_spatial(env, "Z", "T"), on=False)

    tab, report = _again(env, _panel(env, applied={"T": entry}), project, off)

    assert target.subset == USER and tab["applied"] == {}
    assert not report.skipped


def test_conditions_on_a_former_target_start_from_its_base(env):
    held, entry = _left_by_a_list(env)
    target = Layer("T", subset=held)
    project = Project(Layer("Z"), target)

    tab, _report = _again(env, _panel(env, applied={"T": entry}), project, _values(env, ["b"], layer="T"))

    assert target.subset == f'({USER}) AND ("t" IN (\'b\'))'
    assert tab["applied"]["T"]["base"] == USER and "spatial" not in tab["applied"]["T"]
    env.runner.unfilter(tab, project)
    assert target.subset == USER


def test_a_target_changed_since_loses_the_old_list_of_the_panel(env):
    held, entry = _left_by_a_list(env, '"fid" IN (1, 2)')
    zones, target = Layer("Z"), Layer("T", subset=held + ' AND ("x" = 1)')  # FILTERING added its own since
    project = Project(zones, target)

    tab, report = _again(env, _panel(env, applied={"T": entry}), project, _spatial(env, "Z", "T"))

    assert not report.skipped
    assert tab["applied"]["T"]["base"] == f'({USER}) AND ("x" = 1)'
    assert target.subset == f'(({USER}) AND ("x" = 1)) AND ("near" = \'Z\')'
    env.runner.unfilter(tab, project)
    assert target.subset == f'({USER}) AND ("x" = 1)'  # no old fid list of the panel put back


def test_the_panel_keeps_what_the_engine_left_by_fingerprints_and_takes_it_out_when_changed(env):
    """The subset a spatial step left is not stored (a list of thousands of ids, written at every save, read twice
    a second): the fingerprints of its conditions are, and a relaunch on a target changed since still finds it."""
    zones, target = Layer("Z"), Layer("T", subset=USER)
    project = Project(zones, target)
    rows = (_spatial(env, "Z", "T"),)
    tab, _report = _again(env, _panel(env), project, *rows)
    held = target.subset
    assert held == f'({USER}) AND ("near" = \'Z\')'
    entry = tab["applied"]["T"]
    assert entry["left"] == [env.fingerprint(USER), env.fingerprint('"near" = \'Z\'')]
    assert '"near"' not in env.model.dumps([tab])
    target.setSubsetString(held + ' AND ("x" = 1)')  # FILTERING added its own since

    tab, report = _again(env, tab, project, *rows)

    assert not report.skipped and tab["applied"]["T"]["base"] == f'({USER}) AND ("x" = 1)'
    assert target.subset == f'(({USER}) AND ("x" = 1)) AND ("near" = \'Z\')'


def test_a_target_changed_beyond_recognition_is_left_and_said(env):
    _held, entry = _left_by_a_list(env, '"fid" IN (1, 2)')
    rewritten = '"fid" IN (1, 2) OR "x" = 1'
    zones, target = Layer("Z"), Layer("T", subset=rewritten)
    project = Project(zones, target)

    tab, report = _again(env, _panel(env, applied={"T": entry}), project, _spatial(env, "Z", "T"))

    assert report.skipped == {"T": "Changed since, left as is."}
    assert tab["applied"]["T"]["base"] == rewritten


@pytest.mark.parametrize("replace", [True, False])
def test_a_pass_left_on_its_own_old_zone_does_not_record_it_as_its_base(env, monkeypatch, replace):
    """Review of 21/12/2026 (probe 2): another panel filtered the old places, the « — » of the panel replaced them
    by its zone, the other one filtered the new ones on it since. Filter of the panel leaves the layer as it is (the
    old places are no one's) and says so; its new base held its own old zone, and its Unfilter put that zone back,
    no one's. Its base is the new places now: its Unfilter leaves them, the other one's Unfilter leaves nothing."""
    zone, old, new = "\"near\" = 'Z'", "\"r\" = 1", "\"r\" = 2"
    target = Layer("T", subset=f"({zone}) AND ({new})")
    project = Project(Layer("Z"), target)
    other = dict(env.model.make_module([], "Ratings"), id="m9",
                 applied={"T": dict(print=env.fingerprint(target.subset), conditions=[new], base=zone)})
    monkeypatch.setattr(env.panel_pass, "read_modules", lambda project=None: [other])
    monkeypatch.setattr(env.runner, "read_modules", lambda project=None: [other])
    applied = {"T": dict(print=env.fingerprint(zone), conditions=[], spatial=True, base=old,
                         left=[env.fingerprint(zone)])}
    engine = Engine(project)
    engine.replace = replace

    tab, report = _again(env, _panel(env, applied=applied), project, _spatial(env, "Z", "T", chosen=(4,)),
                         engine=engine)

    assert report.skipped == {"T": "Changed since, left as is."}
    assert tab["applied"]["T"]["base"] == new
    env.runner.unfilter(tab, project)
    assert target.subset == new
    env.runner.unfilter(other, project)
    assert target.subset == ""


def test_a_changed_list_without_its_step_is_taken_out_or_said(env):
    held, entry = _left_by_a_list(env, '"fid" IN (1, 2)')
    target, other = Layer("T", subset=held + ' AND ("x" = 1)'), Layer("U", subset='"fid" IN (5) OR "y" = 2')
    project = Project(Layer("Z"), target, other)
    applied = {"T": entry, "U": dict(entry, print=env.fingerprint("before"), left='"fid" IN (5)', base="")}

    tab, report = _again(env, _panel(env, applied=applied), project, _range(env, 1, 2, layer="Z"))

    assert target.subset == f'({USER}) AND ("x" = 1)' and "T" not in tab["applied"]  # taken out
    assert other.subset == '"fid" IN (5) OR "y" = 2' and "U" not in tab["applied"]  # could not be: said
    assert report.skipped == {"U": "Changed since, left as is."}


# --- the passes of #814 (test_runner_unfilter.py), ported -------------------------------------------------------

@pytest.fixture
def pass_of(env, monkeypatch):
    """A pass of a panel that writes one condition into layer L."""
    step = env.panel_pass.FieldStep("L", '"pop" >= 10')
    monkeypatch.setattr(env.panel_pass, "steps", lambda *_args, **_kwargs: (step,))

    def run(module, layer):
        done = _run(env, module, Project(layer))
        assert len(done.reports) == 1
        return done.reports[0]
    return run


def _module(env, applied):
    return dict(env.model.make_module([], "Zones"), id="m1", applied=applied)


def test_the_first_pass_records_the_subset_the_layer_had_before_it(env, pass_of):
    layer = Layer("L", subset=USER)
    report = pass_of(_module(env, {}), layer)
    assert report.error == "" and layer.subset == f'({USER}) AND ("pop" >= 10)'
    assert report.applied["L"]["base"] == USER
    assert report.applied["L"]["print"] == env.fingerprint(layer.subset)


def test_a_later_pass_keeps_the_base_of_the_first_one(env, pass_of):
    printed = f'({USER}) AND ("pop" >= 5)'
    layer = Layer("L", subset=printed)
    stored = {"L": {"print": env.fingerprint(printed), "conditions": ['"pop" >= 5'], "base": USER}}
    assert pass_of(_module(env, stored), layer).applied["L"]["base"] == USER


def test_a_pass_after_a_change_of_the_layer_takes_the_new_state_as_base(env, pass_of):
    layer = Layer("L", subset='"other" = 2')
    stored = {"L": {"print": env.fingerprint("before"), "conditions": ['"pop" >= 5'], "base": USER}}
    assert pass_of(_module(env, stored), layer).applied["L"]["base"] == '"other" = 2'


def test_a_pass_after_5_1_5_works_out_the_base_of_an_entry_without_one(env, pass_of):
    printed = f'({USER}) AND ("pop" >= 5)'
    layer = Layer("L", subset=printed)
    stored = {"L": {"print": env.fingerprint(printed), "conditions": ['"pop" >= 5']}}
    assert pass_of(_module(env, stored), layer).applied["L"]["base"] == USER


def test_a_pass_after_5_1_5_reads_the_entry_in_the_words_of_the_widgets(env, pass_of):
    rewritten = '("a"=1) AND ("pop">=5)'  # the provider answered with its own spelling
    layer = Layer("L", subset=rewritten)
    env.runner.agent_widgets._WRITTEN["L"] = (f'({USER}) AND ("pop" >= 5)', rewritten)
    stored = {"L": {"print": env.fingerprint(rewritten), "conditions": ['"pop" >= 5']}}
    assert pass_of(_module(env, stored), layer).applied["L"]["base"] == USER


# --- the layers linked by a key ----------------------------------------------------------------------------------

def _field_step(layer, condition):
    return importlib.import_module(PKG + ".core.modules.apply_plan").FieldStep(layer, condition)


def test_the_links_filter_the_layers_under_those_of_the_widgets_and_leave_with_them(env):
    places, visits = Layer("L", subset=USER), Layer("V", subset='"year" = 2026')
    project = Project(places, visits)
    tab = _panel(env, _range(env, 20, 100))
    done = _run(env, tab, project, links=[_field_step("V", '"place" IN (1, 2)')])
    report = done.reports[0]
    assert not report.error and visits.subset == '("year" = 2026) AND ("place" IN (1, 2))'
    assert report.applied["V"]["conditions"] == ['"place" IN (1, 2)']
    # Another choice: the keys of the last one go, the filter of the user stays
    tab = dict(tab, applied=report.applied)
    tab, _report = _again(env, tab, project, _range(env, 40, 100), links=[_field_step("V", '"place" IN (2)')])
    assert visits.subset == '("year" = 2026) AND ("place" IN (2))'
    # Nothing chosen any more: the linked layer has its own filter back
    tab, _report = _again(env, tab, project, _range(env, 0, 100))
    assert visits.subset == '"year" = 2026' and places.subset == USER


def test_a_linked_layer_gone_or_with_too_many_keys_is_left_and_the_second_is_named(env):
    places, visits = Layer("L"), Layer("V")
    project = Project(places, visits)
    done = _run(env, _panel(env, _range(env, 20, 100)), project, links=[_field_step("gone", '"place" IN (1)')],
                unlinked={"Visits": env.panel_pass.TOO_MANY_KEYS})
    report = done.reports[0]
    assert not report.error and visits.subset == "" and "gone" not in report.applied
    assert report.skipped["Visits"] == env.panel_pass.TOO_MANY_KEYS


def test_a_linked_layer_being_edited_refuses_the_pass(env):
    places, visits = Layer("L"), Layer("V")
    visits.editable = True
    done = _run(env, _panel(env, _range(env, 20, 100)), Project(places, visits),
                links=[_field_step("V", '"place" IN (1)')])
    assert done.reports[0].error == env.panel_pass.EDITING.format("V") and places.subset == visits.subset == ""


# --- a list on « Expression » (lot 5) ----------------------------------------------------------------------------

class Keyed(Feature):
    def __getitem__(self, name):
        return self._fid


class Source(Layer):
    """A layer of a provider (``ogr`` by default): its filter is written in its own language."""

    def __init__(self, layer_id, provider="ogr", **more):
        super().__init__(layer_id, **more)
        self.provider = provider

    def providerType(self):  # noqa: N802 - QGIS name
        return self.provider


def _expression(env, expression='"stars" > 40', layer="Z"):
    entry = dict(id="w", kind="pick", layer_id=layer, layer_name=layer, field="name", title="")
    return env.kinds.get("pick").make(entry, key="fid", mode="custom_selection", expression=expression)


@pytest.fixture
def translated(env, monkeypatch):
    """What the translation of QGIS into the language of the source gives (None: not every part)."""
    pick_expression = env.panel_pass.pick_expression
    given = {"sql": None, "asked": []}

    def subset_for_layer(layer, expression, key_name=None, evaluate=False):
        given["asked"].append((layer.id(), expression, key_name, evaluate))
        return given["sql"]

    monkeypatch.setattr(pick_expression, "subset_for_layer", subset_for_layer)
    monkeypatch.setattr(pick_expression, "features_matching", lambda layer, _expression: [
        Keyed(fid) for fid in layer.keeps])
    return given


def test_an_expression_is_written_in_the_language_of_its_source(env, translated):
    zones = Source("Z")
    translated["sql"] = "\"stars\" > 40"
    done = _run(env, _panel(env, _expression(env)), Project(zones))
    assert not done.reports[0].error and zones.subset == '"stars" > 40'
    assert translated["asked"] == [("Z", '"stars" > 40', "fid", True)]


def test_an_expression_the_source_cannot_read_keeps_the_keys_qgis_keeps(env, translated):
    zones = Source("Z", keeps=(4, 9))
    done = _run(env, _panel(env, _expression(env, "regexp_match(\"name\", 'a') = true")), Project(zones))
    assert not done.reports[0].error and zones.subset == '"fid" IN (4, 9)'


def test_an_expression_that_keeps_nothing_filters_nothing_and_says_so(env, translated):
    zones = Source("Z", keeps=())
    done = _run(env, _panel(env, _expression(env)), Project(zones))
    assert done.reports[0].error == "The selection of 'Z' keeps no feature: nothing was filtered."


def test_a_memory_layer_reads_the_expression_of_qgis_as_it_is(env, translated):
    zones = Source("Z", provider="memory")
    done = _run(env, _panel(env, _expression(env, "regexp_match(\"name\", 'a') = true")), Project(zones))
    assert zones.subset == "regexp_match(\"name\", 'a') = true" and translated["asked"] == []


# --- a widget given to another panel (follow-up of #162) --------------------------------------------------------

def _two(env, project, s_rows, t_rows):
    """S (m1) and T (m2) on L, each filtered with its rows, S first."""
    s_tab, _report = _again(env, dict(_panel(env), id="m1"), project, *s_rows)
    t_tab, _report = _again(env, dict(_panel(env), id="m2"), project, *t_rows)
    return s_tab, t_tab


def _passes(env, project, order, s_tab, t_tab, s_rows, t_rows, **more):
    """The passes a move asks, in ``order`` (« S » and « T »), each with the rows its panel holds after it; the panels
    of the project as each pass leaves them (what the next one reads the others hold)."""
    tabs, rows = dict(S=s_tab, T=t_tab), dict(S=s_rows, T=t_rows)
    for name in order:
        tabs[name], _report = _again(env, tabs[name], project, *rows[name], **more)
        project.entries["FilterMate", "modules"] = env.model.dumps([tabs["S"], tabs["T"]])
    return tabs["S"], tabs["T"]


@pytest.mark.parametrize("order", ["ST", "TS"])
def test_a_widget_given_leaves_its_condition_once_and_the_unfilter_of_either_panel_takes_back_its_own(env, order):
    """The one it left passes first (``ModulesController.ask_moved``), but not always (two moves crossed in one
    session): either way the layer holds the condition once, and Unfilter of the panel it went to takes it back, even
    when it started from the condition the panel it left still held there (a review of #162 read the base alone)."""
    zones = Layer("L")
    project = Project(zones)
    s_tab, t_tab = _two(env, project, [_range(env, 3, 5)], [])
    moved = zones.subset
    assert moved
    s_tab, t_tab = _passes(env, project, order, s_tab, t_tab, [], [_range(env, 3, 5)])
    assert zones.subset == moved
    assert not env.runner.unfilter(t_tab, project).error and zones.subset == ""


@pytest.mark.parametrize("order", ["ST", "TS"])
def test_two_widgets_crossed_in_one_session_end_with_each_condition_on_its_panel(env, order):
    """S gives its range to T and T its list to S in one session: whichever passes first, the layer holds both
    conditions once, and the Unfilter of either panel leaves the condition of the other."""
    zones = Layer("L")
    project = Project(zones)
    pop, kind = _range(env, 3, 5), _values(env, ["a"])
    s_tab, t_tab = _two(env, project, [pop], [kind])
    s_tab, t_tab = _passes(env, project, order, s_tab, t_tab, [kind], [pop])
    held = zones.subset
    assert held.count('"pop"') == 2 and held.count('"t"') == 1  # a range is two conditions
    assert not env.runner.unfilter(t_tab, project).error and zones.subset == '"t" IN (\'a\')'
    assert not env.runner.unfilter(s_tab, project).error and zones.subset == ""


@pytest.mark.parametrize("scenario", ["field", "spatial"])
def test_a_widget_given_next_to_a_spatial_dash_ends_right_with_the_panel_it_left_first(env, scenario):
    """S (m1) gives a widget to T (m2), which has or gets a spatial filter from P with « — » on L: S passes first, then
    T (``ModulesController.ask_moved``), and the layers hold each condition, and Unfilter of T then S leaves none. T
    first lost the spatial filter given, or the field given after its « — » (two reviews of #162, by these passes).

    Left (follow-up of #162): S that keeps a condition of its own on a layer the « — » of T replaces loses it there,
    until its next pass; T first or S again after T bring other faults (the second review of #162)."""
    sources, zones, other = Layer("P"), Layer("L"), Layer("M")
    project = Project(sources, zones, other)
    engine = Engine(project)
    engine.replace = engine.by_settings = True
    near, pop = _spatial(env, "P", "L"), _range(env, 3, 5)
    if scenario == "field":  # S gives its only range, written after the « — » of T on L
        first, before, after = "T", ([pop], [near]), ([], [near, pop])
    else:  # S gives its spatial filter to T, which has a range on M
        on_m = _range(env, 1, 2, layer="M")
        first, before, after = "S", ([near], [on_m]), ([], [on_m, near])
    tabs = dict(S=dict(_panel(env), id="m1"), T=dict(_panel(env), id="m2"))
    s_tab, t_tab = _passes(env, project, first + ("T" if first == "S" else "S"), tabs["S"], tabs["T"], *before,
                           engine=engine)
    s_tab, t_tab = _passes(env, project, "ST", s_tab, t_tab, *after, engine=engine)
    held = zones.subset
    assert '"near"' in held and ('"pop"' in held) == (scenario == "field")
    assert sources.subset == '"code" IN (3)' and ('"pop"' in other.subset) == (scenario == "spatial")
    tabs = dict(S=s_tab, T=t_tab)
    for name in "TS":
        released = env.runner.unfilter(tabs[name], project)
        assert not released.error
        tabs[name] = dict(tabs[name], applied=released.applied)  # as the controller saves it
        project.entries["FilterMate", "modules"] = env.model.dumps([tabs["S"], tabs["T"]])
    assert [layer.subset for layer in (sources, zones, other)] == ["", "", ""]


@pytest.mark.parametrize("order", ["ST", "TS"])
def test_two_panels_that_filter_one_field_add_their_conditions(env, order):
    """What the skill panel-design says of it: both hold on the layer, so two different choices leave nothing."""
    zones = Layer("L")
    project = Project(zones)
    s_tab, t_tab = _two(env, project, [_values(env, ["a"])], [])
    _passes(env, project, order, s_tab, t_tab, [_values(env, ["a"])], [_values(env, ["b"])])
    assert "\"t\" IN ('a')" in zones.subset and "\"t\" IN ('b')" in zones.subset and " AND " in zones.subset


# --- joined and virtual fields -----------------------------------------------------------------------------------

class _Columns(list):
    """Fields of a source (``code``) and, after them, a joined one and a virtual one."""

    ORIGINS = {"owner": 2, "upper": 4}  # QgsFields.OriginJoin, OriginExpression; else OriginProvider

    def __init__(self):
        super().__init__(types.SimpleNamespace(name=lambda name=name: name, isNumeric=lambda: False,
                                               typeName=lambda: "String") for name in ("code", "owner", "upper"))

    def at(self, index):
        return self[index]

    def indexOf(self, name):  # noqa: N802 - QGIS name
        return next((index for index, field in enumerate(self) if field.name() == name), -1)

    lookupField = indexOf

    def fieldOrigin(self, index):  # noqa: N802 - QGIS name
        return self.ORIGINS.get(self[index].name(), 1)


class JoinedLayer(Layer):
    def fields(self):
        return _Columns()

    def providerType(self):  # noqa: N802 - QGIS name
        return "memory"


def _joined(env, monkeypatch, kept=(2, 4)):
    """The layer, its project and what QGIS was asked: ``kept``, the ids of the features it keeps."""
    pick_expression = env.panel_pass.pick_expression
    asked = []

    def matching(_layer, expression):
        asked.append(expression)
        return [Feature(fid) for fid in kept]

    monkeypatch.setattr(pick_expression, "features_matching", matching)
    monkeypatch.setattr(pick_expression, "QgsExpression", lambda text: types.SimpleNamespace(
        referencedColumns=lambda: set(re.findall(r'"([^"]+)"', text))))
    layer = JoinedLayer("J", subset=USER)
    return layer, Project(layer), asked


def _listed(env, field, chosen):
    row = env.kinds.get("values").make(dict(id="w", kind="values", layer_id="J", layer_name="J", field=field,
                                            title=""), values=[*chosen, "zz"])
    return dict(row, chosen=list(chosen))


@pytest.mark.parametrize("field", ["owner", "upper"])
def test_a_condition_on_a_joined_or_virtual_field_lists_the_features_it_keeps(env, monkeypatch, field):
    """2026-12-28: ``"owner" IN ('Ann')`` in the filter of a GeoPackage left no feature, without a word."""
    layer, project, asked = _joined(env, monkeypatch)

    tab, report = _again(env, _panel(env), project, _listed(env, field, ["Ann"]))

    assert field not in layer.subset and "$id IN (2, 4)" in layer.subset and layer.subset.startswith("(" + USER)
    assert asked == [f'"{field}" IN (\'Ann\')']
    assert field not in "".join(report.applied["J"]["conditions"])
    _again(env, tab, project, _listed(env, field, ["Bob"]))
    assert layer.subset.count("$id IN") == 1  # the list of the choice before is taken out


def test_a_condition_on_a_field_of_the_source_is_written_as_it_is(env, monkeypatch):
    layer, project, asked = _joined(env, monkeypatch)

    _again(env, _panel(env), project, _listed(env, "code", ["a"]))

    assert '"code" IN (\'a\')' in layer.subset and asked == []


def test_a_condition_on_a_joined_field_that_keeps_nothing_is_said_and_filters_nothing(env, monkeypatch):
    layer, project, _asked = _joined(env, monkeypatch, kept=())

    done = _run(env, _panel(env, _listed(env, "owner", ["Ann"])), project)

    assert done.reports[0].error == "The selection of 'J' keeps no feature: nothing was filtered."
    assert layer.subset == USER
