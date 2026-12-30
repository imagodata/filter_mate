# -*- coding: utf-8 -*-
"""
The undo point of a turn of the agent when its project closes, and the count widget on a web service.

``turn_checkpoint`` and ``agent_widgets`` are loaded by path under a private package: the pure domain is the real
one (``core``), QGIS and the other adapters are stand-ins.
"""
import importlib.util
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_turn_lifecycle_test"


class Layer:
    def __init__(self, layer_id, subset=""):
        self._id, self.subset = layer_id, subset

    def id(self):
        return self._id

    def name(self):
        return self._id

    def isValid(self):
        return True


class Project:
    def __init__(self, layers):
        self.layers = {layer.id(): layer for layer in layers}

    def mapLayers(self):
        return dict(self.layers)

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def removeMapLayer(self, layer_id):
        self.layers.pop(layer_id, None)


class Effects:
    """EffectsRecorder stand-in: a project note the turn kept, compared at its end (the recorder of a step,
    ``settings=False``, saw nothing)."""

    def __init__(self, settings=True):
        self._turn = settings

    def before_call(self, call, step=0):
        pass

    def finish(self):
        return (("notes", "", (), ("a note",)),) if self._turn else ()


def _module(monkeypatch, name, **attrs):
    module = types.ModuleType(f"{_PKG}{name}")
    module.__path__ = []
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


def _load(monkeypatch, name, rel):
    spec = importlib.util.spec_from_file_location(f"{_PKG}.{name}", _ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def packages(monkeypatch):
    _module(monkeypatch, "")
    core = types.ModuleType(f"{_PKG}.core")
    core.__path__ = [str(_ROOT / "core")]
    monkeypatch.setitem(sys.modules, core.__name__, core)
    for name in (".adapters", ".adapters.agent", ".adapters.public_api", ".adapters.qgis",
                 ".adapters.qgis.coverage_layers"):
        _module(monkeypatch, name)


@pytest.fixture
def checkpoint_module(monkeypatch, packages):
    filter_state = importlib.import_module("filtermate_core.domain.filter_state")
    layer_kind = importlib.import_module("filtermate_core.domain.layer_kind")
    service = types.SimpleNamespace(history=filter_state.CrossOperationHistory())
    _module(monkeypatch, ".adapters.public_api.operations", _api_service=lambda: service, busy_reason=lambda: "",
            layer_kind=lambda layer: layer_kind.LayerKind.VECTOR)
    _module(monkeypatch, ".adapters.qgis.coverage_layers.snapshots",
            take_snapshot=lambda layer, kind: filter_state.LayerSnapshot(layer.id(), kind.value, subset=layer.subset))
    _module(monkeypatch, ".adapters.agent.turn_effects", EffectsRecorder=Effects, apply_effects=MagicMock(),
            MODULE_TOOLS=("set_widget", "create_widget", "set_module"),
            # as adapters/agent/turn_effects.takes_away (the module itself needs QGIS)
            takes_away=lambda effect, undo: effect[0] in ("added", "removed") and (effect[0] == "removed") != undo)
    holder = types.SimpleNamespace(project=None)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject",
                        types.SimpleNamespace(instance=lambda: holder.project), raising=False)
    module = _load(monkeypatch, "adapters.agent.turn_checkpoint", "adapters/agent/turn_checkpoint.py")
    module._test_service, module._test_holder = service, holder
    return module


def test_a_turn_discarded_with_its_project_is_never_recorded(checkpoint_module):
    """2026-11-12: committed after the project changed, the turn compared the closed project with the next one."""
    holder, history = checkpoint_module._test_holder, checkpoint_module._test_service.history
    old = Layer("roads")
    holder.project = Project([old])
    checkpoint = checkpoint_module.TurnCheckpoint()
    checkpoint.begin(types.SimpleNamespace(name="add_project_note", arguments={}))
    old.subset = "x > 1"
    checkpoint.discard()  # the project is cleared while the request runs
    holder.project = Project([Layer("rivers")])  # the next project
    assert checkpoint.commit() == ()  # the end of the cancelled request
    assert not history.can_undo(checkpoint_module.HISTORY_KEY)


def test_only_the_last_recorded_turns_real_buffer_edits_are_offered_for_commit(checkpoint_module):
    module = checkpoint_module
    module._test_holder.project = Project([Layer('roads')])
    checkpoint = module.TurnCheckpoint()
    assert checkpoint.pending_edit_commits() == ()
    checkpoint.begin(types.SimpleNamespace(name='update_features', arguments={'layer': 'roads'}))
    checkpoint._effects.finish = lambda: (('edits', 'roads', 0, 2, 'roads', True),)
    checkpoint.commit()
    assert checkpoint.pending_edit_commits() == (('roads', 2),)
    # A user Undo, a different history entry or a turn with no changes cannot revive an old save offer.
    module._test_service.history.undo(module.HISTORY_KEY)
    assert checkpoint.pending_edit_commits() == ()
    checkpoint.discard()
    assert checkpoint.pending_edit_commits() == ()


def test_a_later_turn_that_does_not_edit_does_not_offer_the_save_again(checkpoint_module):
    """P15 of the audit of 29/11: the edits of a turn kept pending are not offered again by the next turn, which
    filters but does not edit; a turn that edits again asks again."""
    module = checkpoint_module
    module._test_holder.project = Project([Layer('roads')])
    checkpoint = module.TurnCheckpoint()
    checkpoint.begin(types.SimpleNamespace(name='update_features', arguments={'layer': 'roads'}))
    checkpoint._effects.finish = lambda: (('edits', 'roads', 0, 2, 'roads', True),)
    checkpoint.commit()
    assert checkpoint.pending_edit_commits() == (('roads', 2),)  # offered once, kept pending by the user
    checkpoint.begin(types.SimpleNamespace(name='apply_filter', arguments={'layer_name': 'roads'}))
    module._test_holder.project.mapLayer('roads').subset = '"x" > 1'
    checkpoint._effects.finish = lambda: ()
    checkpoint.commit()
    assert checkpoint.pending_edit_commits() == ()  # the filter turn offers nothing
    checkpoint.begin(types.SimpleNamespace(name='update_features', arguments={'layer': 'roads'}))
    checkpoint._effects.finish = lambda: (('edits', 'roads', 2, 3, 'roads', False),)
    checkpoint.commit()
    assert checkpoint.pending_edit_commits() == (('roads', 3),)  # a new edit asks again


def test_a_required_capture_failure_refuses_the_call_but_a_step_capture_can_degrade(monkeypatch, checkpoint_module):
    """A required effect must be recoverable; a failed optional per-step capture keeps whole-turn undo."""
    class Failing(Effects):
        def before_call(self, call, step=0):
            raise ValueError("not serialisable")

    class FailingStep(Effects):
        def before_call(self, call, step=0):
            if not self._turn:
                raise ValueError("not serialisable")

    holder = checkpoint_module._test_holder
    holder.project = Project([Layer("roads")])
    call = types.SimpleNamespace(name="set_layer_options", arguments={"layers": []})
    monkeypatch.setattr(checkpoint_module, "EffectsRecorder", Failing)
    refused = checkpoint_module.TurnCheckpoint()
    with pytest.raises(ValueError, match='not serialisable'):
        refused.begin(call)
    holder.project.mapLayers()['roads'].subset = 'manual edit'
    assert refused.commit() == ()
    monkeypatch.setattr(checkpoint_module, "EffectsRecorder", FailingStep)
    checkpoint_module.TurnCheckpoint().begin(call)  # does not raise


def test_an_unrecorded_call_is_warned_where_operators_look(monkeypatch, checkpoint_module, caplog):
    """2026-11-26: the recorder failing no longer refuses the tool, but the gap must stay visible: an undo
    restores the recorded filters, not what the call did beside them, and a debug-only line made an
    incomplete undo look complete."""
    class Failing(Effects):
        def before_call(self, call, step=0):
            raise ValueError("not serialisable")

    holder = checkpoint_module._test_holder
    holder.project = Project([Layer("roads")])
    monkeypatch.setattr(checkpoint_module, "EffectsRecorder", Failing)
    with caplog.at_level("WARNING", logger="FilterMate.agent"):
        checkpoint_module.TurnCheckpoint().begin(
            types.SimpleNamespace(name="apply_filter", arguments={}))
    assert "apply_filter" in caplog.text and "undo restores the filters" in caplog.text


def test_a_turn_kept_open_is_recorded(checkpoint_module):
    holder, history = checkpoint_module._test_holder, checkpoint_module._test_service.history
    layer = Layer("roads")
    holder.project = Project([layer])
    checkpoint = checkpoint_module.TurnCheckpoint()
    checkpoint.begin(types.SimpleNamespace(name="apply_filter", arguments={}))
    layer.subset = "x > 1"
    assert list(checkpoint.commit()) == ["roads"]
    assert history.can_undo(checkpoint_module.HISTORY_KEY)


def test_a_turn_keeps_when_it_and_its_steps_began(monkeypatch, checkpoint_module):
    """The history of the project places an operation done during a turn among its steps (history_timeline)."""
    holder, history = checkpoint_module._test_holder, checkpoint_module._test_service.history
    roads, towns = Layer("roads"), Layer("towns")
    holder.project = Project([roads, towns])
    clock = iter([100.0, 140.0, 160.0, 300.0])
    monkeypatch.setattr(checkpoint_module, "time", types.SimpleNamespace(time=lambda: next(clock)))  # not logging's
    checkpoint = checkpoint_module.TurnCheckpoint()
    for layer, subset in ((roads, "a"), (None, None), (towns, "b")):  # the second call changes nothing
        checkpoint.begin(types.SimpleNamespace(name="apply_filter", arguments={}))
        if layer is not None:
            layer.subset = subset
    checkpoint.commit()
    turn = history.peek_undo(checkpoint_module.HISTORY_KEY)
    assert turn.started == 100.0 and turn.step_times == (100.0, 160.0)  # the steps recorded: those that changed
    assert [label for label, _states in turn.steps] == ["apply_filter", "apply_filter"]
    # The next turn begins afresh.
    clock = iter([400.0])
    checkpoint.begin(types.SimpleNamespace(name="apply_filter", arguments={}))
    roads.subset = "c"
    checkpoint.commit()
    single = history.peek_undo(checkpoint_module.HISTORY_KEY)
    assert single.started == 400.0 and single.steps == () and single.step_times == ()


def test_each_call_finds_its_step_and_the_commit_says_where_it_was_recorded(checkpoint_module):
    """The cards of the thread compare their own step: by the call object (two calls may share an id), only the steps
    recorded (one that changed nothing is not), by their rank among them; a turn of one step keeps no list."""
    holder, history = checkpoint_module._test_holder, checkpoint_module._test_service.history
    roads, towns = Layer("roads"), Layer("towns")
    holder.project = Project([roads, towns])
    opened = []
    checkpoint = checkpoint_module.TurnCheckpoint()
    checkpoint.on_open = lambda: opened.append(roads.subset)
    calls = [types.SimpleNamespace(name="apply_filter", arguments={}, call_id="same") for _ in range(3)]
    for index, (call, (layer, subset)) in enumerate(zip(calls, ((roads, "a"), (None, None), (towns, "b")))):
        checkpoint.begin(call)  # the second call changes nothing
        assert checkpoint.step_of(call) == index  # equal calls (SimpleNamespace compares fields): told apart
        if layer is not None:
            layer.subset = subset
    assert opened == [""]  # once, before the first change
    assert checkpoint.step_of(types.SimpleNamespace(name="apply_filter", call_id="same")) is None
    checkpoint.commit()
    turn = history.peek_undo(checkpoint_module.HISTORY_KEY)
    assert checkpoint.recorded == (turn.op_id, {0: 0, 2: 1}) and len(turn.steps) == 2
    assert checkpoint.step_of(calls[0]) is None  # the turn is over
    assert checkpoint_module.TurnCheckpoint.applied()[-1] is turn
    single = types.SimpleNamespace(name="apply_filter", arguments={})
    checkpoint.begin(single)
    roads.subset = "c"
    checkpoint.commit()
    assert checkpoint.recorded == (history.peek_undo(checkpoint_module.HISTORY_KEY).op_id, {0: None})
    assert opened == ["", "a"]  # a new turn opens again
    checkpoint.begin(types.SimpleNamespace(name="apply_filter", arguments={}))
    checkpoint.commit()  # no layer changed, a note kept (the stand-in of the effects): no step to compare
    assert checkpoint.recorded[1] == {}
    checkpoint.commit()  # no turn open: nothing recorded
    assert checkpoint.recorded is None


def test_a_failure_when_a_turn_opens_never_stops_its_change(checkpoint_module):
    holder = checkpoint_module._test_holder
    layer = Layer("roads")
    holder.project = Project([layer])
    checkpoint = checkpoint_module.TurnCheckpoint()

    def broken():
        raise RuntimeError("the map cannot be read")
    checkpoint.on_open = broken
    checkpoint.begin(types.SimpleNamespace(name="apply_filter", arguments={}))
    layer.subset = "x"
    assert list(checkpoint.commit()) == ["roads"]


def test_settings_effects_are_placed_among_the_recorded_steps(checkpoint_module):
    """The call of a settings effect becomes the number of recorded steps up to it (calls that changed a layer)."""
    effects = (("notes", "", (), ("n",)), ("settings", "", "{}", "{}", 2), ("settings", "", "{}", "{}", 5))
    placed = checkpoint_module.TurnCheckpoint._settings_at_steps(effects, [0, 3, 4])
    assert placed[0] == effects[0]
    assert placed[1][4] == 1 and placed[2][4] == 3  # one recorded step up to call 2, three up to call 5


def test_back_to_a_step_restores_the_settings_changed_from_it(monkeypatch, checkpoint_module):
    """2026-11-12: undo_to_step restored the layers only; the settings changed at or after the step came back too."""
    import json
    now = {"APP.A": 2, "APP.B": 20}
    _module(monkeypatch, ".adapters.agent.plugin_settings",
            current_values=lambda paths: {path: now[path] for path in paths if path in now})
    effects = (("settings", "", json.dumps({"APP.A": 1}), json.dumps({"APP.A": 2}), 1),  # before recorded step 1
               ("settings", "", json.dumps({"APP.B": 10}), json.dumps({"APP.B": 20}), 2))  # after it
    back = checkpoint_module.TurnCheckpoint._settings_back_to(effects, 1)
    assert len(back) == 1 and json.loads(back[0][2]) == {"APP.B": 20} and json.loads(back[0][3]) == {"APP.B": 10}
    assert checkpoint_module.TurnCheckpoint._settings_back_to(effects, 2) == ()
    both = checkpoint_module.TurnCheckpoint._settings_back_to(effects, 0)
    assert json.loads(both[0][3]) == {"APP.A": 1, "APP.B": 10}
    now["APP.B"] = 10  # already back: nothing to do
    assert json.loads(checkpoint_module.TurnCheckpoint._settings_back_to(effects, 0)[0][3]) == {"APP.A": 1}
    now["APP.A"] = 5  # the user changed it since the turn: theirs, left as it is
    assert checkpoint_module.TurnCheckpoint._settings_back_to(effects, 0) == ()


def test_a_count_widget_does_not_count_a_web_service(monkeypatch, packages):
    """2026-11-12: featureCount() of a WFS layer can be a request to its server, at each refresh of the widgets."""
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.long_reads", filtered_file=lambda _layer: None, file_count=None)
    _module(monkeypatch, ".adapters.qgis.source_capability_probe", counts_cheaply=lambda layer: not layer.remote)
    _module(monkeypatch, ".adapters.qgis.feature_count", exact_feature_count=lambda layer: layer.featureCount(),
            of_result=lambda layer, count: count)
    _module(monkeypatch, ".adapters.qgis.point_cloud_capability", is_point_cloud_layer=lambda layer: False,
            is_raster_layer=lambda layer: False)
    for name in ("qgis.PyQt.QtCore",):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    module = _load(monkeypatch, "adapters.agent.agent_widgets", "adapters/agent/agent_widgets.py")
    wfs = MagicMock(remote=True)
    wfs.featureCount.side_effect = AssertionError("a request to the server")
    local = MagicMock(remote=False)
    local.featureCount.return_value = 7
    layers = {"wfs": wfs, "local": local}
    monkeypatch.setattr(module, "widget_layer", lambda widget: layers[widget["layer_id"]])
    assert module.stat_value({"layer_id": "wfs", "aggregate": "count"}) is None
    assert module.stat_value({"layer_id": "local", "aggregate": "count"}) == 7.0


def test_a_count_widget_keeps_that_postgresql_only_estimates_it(monkeypatch, packages):
    """A figure of a panel said « 300 000 » for the ``reltuples`` of a table, « ≈ 300 000 » everywhere else (left by
    the review of #181): the mark was lost with ``float``. A ratio of an estimate is one too."""
    spec = importlib.util.spec_from_file_location("fm_counts_of_stats", _ROOT / "adapters/qgis/feature_count.py")
    counts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(counts)
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.long_reads", filtered_file=lambda _layer: None, file_count=None)
    _module(monkeypatch, ".adapters.qgis.source_capability_probe", counts_cheaply=lambda layer: True)
    _module(monkeypatch, ".adapters.qgis.feature_count", exact_feature_count=lambda layer: layer,
            Estimate=counts.Estimate, EstimatedRatio=counts.EstimatedRatio,
            of_result=lambda layer, count: counts.Approximate(count) if count == 45 else count)
    _module(monkeypatch, ".adapters.qgis.point_cloud_capability", is_point_cloud_layer=lambda layer: False,
            is_raster_layer=lambda layer: False)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", MagicMock())
    module = _load(monkeypatch, "adapters.agent.agent_widgets", "adapters/agent/agent_widgets.py")
    layers = {"table": counts.Estimate(300_000), "read": 200, "none": counts.Estimate(0), "unknown": None,
              "empty": 0, "about": 45}
    monkeypatch.setattr(module, "widget_layer", lambda widget: layers[widget["layer_id"]])

    def figure(layer, per=None):
        value = module.stat_value({"layer_id": layer, "aggregate": "per" if per else "count", "per": {"layer_id": per}})
        return value, getattr(value, "estimated", False)
    assert figure("table") == (300_000, True) and figure("read") == (200, False) and figure("unknown") == (None, False)
    assert figure("about") == (45, True), "its filter is not exactly what was asked (2026-12-28)"
    assert figure("table", "read") == (1500.0, True) and figure("read", "table") == (200 / 300_000, True)
    assert figure("read", "read") == (1.0, False) and type(module.stat_value(
        {"layer_id": "read", "aggregate": "per", "per": {"layer_id": "read"}})) is float
    assert figure("empty", "table") == (0.0, False), "nothing kept, whatever the other holds"
    assert figure("table", "none") == figure("table", "unknown") == (None, False)


def test_back_to_a_step_undoes_the_later_steps_and_their_settings_in_one_operation(monkeypatch, checkpoint_module):
    """What the later steps did beside the filters and the settings they changed go back together, in an operation
    whose effects run the other way: undone, it applies them again."""
    import json
    filter_state = importlib.import_module("filtermate_core.domain.filter_state")
    holder, history = checkpoint_module._test_holder, checkpoint_module._test_service.history
    holder.project = Project([])
    _module(monkeypatch, ".adapters.agent.plugin_settings", current_values=lambda paths: {"APP.B": 20})
    style = ("style", "roads", "<before/>", "<after/>", "roads")
    history.push(filter_state.CrossOperation(
        checkpoint_module.HISTORY_KEY, (), steps=(("filter", ()), ("style", ())), step_effects=((), (style,)),
        effects=(style, ("settings", "", json.dumps({"APP.B": 10}), json.dumps({"APP.B": 20}), 2))))
    calls = []

    def apply_effects(effects, undo, keep=frozenset(), presence=None, edits=None, close=frozenset(), coming=None,
                      stay=frozenset()):
        calls.append((effects, undo, presence, coming, edits))
        return (["done"] if presence is False and edits is False else []), []
    monkeypatch.setattr(checkpoint_module, "apply_effects", apply_effects)
    done, _left = checkpoint_module.TurnCheckpoint().undo_to_step(1)
    effects = calls[0][0]
    settings = [effect for effect in effects if effect[0] == "settings"]
    assert effects[0] == style and len(settings) == 1
    # Undone (undo=True), it goes to what the setting held before the step.
    assert json.loads(settings[0][2]) == {"APP.B": 10} and json.loads(settings[0][3]) == {"APP.B": 20}
    # The layers that come back, then the edits (before the filters), then (the filters restored) the layers that go
    # away, then the rest.
    assert [call[1:] for call in calls] == [(True, True, True, None), (True, False, None, True),
                                             (True, True, False, None), (True, False, None, False)]
    pushed = history.undo_stack(checkpoint_module.HISTORY_KEY)[-1]
    assert done == ["done"] and pushed.effects_reversed and pushed.effects == effects
    assert pushed.went_back_before is None  # "undo back to here": a step of the agent's own, no go-back (H7)


def test_a_go_back_of_the_history_panel_keeps_the_step_it_went_back_before(monkeypatch, checkpoint_module):
    """H7: the go-back of the history panel is told from "undo back to here" by the step it went back before, which
    Undo and Redo of the action bar name ("Undo the go-back to before: ...") and take first."""
    holder, service = checkpoint_module._test_holder, checkpoint_module._test_service
    holder.project = Project([])
    monkeypatch.setattr(checkpoint_module, "apply_effects", lambda effects, undo, presence=None, edits=None, **kw: (
        (["done"] if presence is False and edits is False else []), []))
    effects = (("visibility", "roads", True, False),)
    checkpoint_module.TurnCheckpoint().back_to({}, effects, "Back to before: F1", went_back_before="F1")
    pushed = service.history.undo_stack(checkpoint_module.HISTORY_KEY)[-1]
    assert pushed.went_back_before == "F1" and pushed.effects_reversed and pushed.description == "Back to before: F1"



def test_a_go_back_keeps_only_the_layers_it_set_back(monkeypatch, checkpoint_module):
    """H7: the layers of a go-back are what Undo and Redo of the action bar freeze; a layer it could not set back
    (changed meanwhile: skipped) is not one of them, nor undone with it."""
    filter_state = importlib.import_module("filtermate_core.domain.filter_state")
    holder, service = checkpoint_module._test_holder, checkpoint_module._test_service
    roads, towns = Layer("roads", subset="c"), Layer("towns", subset="t")
    holder.project = Project([roads, towns])
    monkeypatch.setattr(checkpoint_module, "apply_effects", lambda *args, **kwargs: ([], []))

    def restore(pairs, use_before, project=None):
        for _before, after in pairs:
            if after.layer_id == "roads":
                roads.subset = after.subset
        service.last_skipped = ["towns"]
        return ["roads"]
    service._restore, service.last_skipped = restore, []
    targets = {layer_id: filter_state.LayerSnapshot(layer_id, "vector", subset="") for layer_id in ("roads", "towns")}
    names, left = checkpoint_module.TurnCheckpoint().back_to(targets, (), "Back to before: F1", went_back_before="F1")
    assert names == ["roads"] and left == ["towns"]
    pushed = service.history.undo_stack(checkpoint_module.HISTORY_KEY)[-1]
    assert [before.layer_id for before, _after in pushed.changes] == ["roads"]
    assert [(before.subset, after.subset) for before, after in pushed.changes] == [("c", "")]

# --- 2026-11-13 (review of 5.1.0): an Undo a layer refuses leaves the layers the turn added as they are -----------

ADDED = ("added", "made", "<definition/>", ((), 0), "made")
REMOVED = ("removed", "gone", "<definition/>", ((), 0), "gone")


def _turn(checkpoint_module, layers, changes, effects, refuse=()):
    """A turn in the history, over a project of ``layers``; the layers of ``refuse`` keep their filter (QGIS refuses
    the subset of a layer being edited). Returns ``(project, calls of apply_effects, layers asked to restore, the
    stand-in of apply_effects)``; the stand-in keeps in ``closed`` the layers its pass of the edits may close."""
    filter_state = importlib.import_module("filtermate_core.domain.filter_state")
    holder, service = checkpoint_module._test_holder, checkpoint_module._test_service
    project = holder.project = Project(layers)
    for layer in layers:
        if layer.id() in refuse:
            layer.isEditable = lambda: True  # the one reason for which a turn waits (test_agent_undo_never_stuck.py)
    service.history.push(filter_state.CrossOperation(
        checkpoint_module.HISTORY_KEY,
        tuple((filter_state.LayerSnapshot(layer_id, "vector", subset=before),
               filter_state.LayerSnapshot(layer_id, "vector", subset=after)) for layer_id, before, after in changes),
        effects=effects))
    calls, asked = [], []

    def restore(pairs, use_before, project=None):
        restored = []
        for before, after in pairs:
            wanted = before if use_before else after
            asked.append(wanted.layer_id)
            layer = project.mapLayer(wanted.layer_id)
            if layer is not None:
                restored.append(wanted.layer_id)
                if wanted.layer_id not in refuse:
                    layer.subset = wanted.subset
        return restored

    def apply_effects(effects, undo, keep=frozenset(), presence=None, edits=None, close=frozenset(), coming=None,
                      stay=frozenset()):
        calls.append((undo, presence, coming, edits))
        if edits:
            apply_effects.closed.append(close)
        done = []
        for effect in effects:
            if effect[0] not in ("added", "removed") or not presence:
                continue
            away = (effect[0] == "removed") != undo
            if away and coming is not True and effect[1] in project.layers:
                project.removeMapLayer(effect[1])
                done.append(effect[1])
            elif not away and coming is not False and effect[1] not in project.layers:
                project.layers[effect[1]] = Layer(effect[1])
                done.append(effect[1])
        return done, []
    apply_effects.closed = []
    service._restore, service.last_skipped = restore, []
    return project, calls, asked, apply_effects


def test_an_undo_a_layer_refuses_never_removes_the_layers_the_turn_added(monkeypatch, checkpoint_module):
    """The layers going away were removed before the filters, and a refusal loaded them again from their definition:
    a memory layer came back empty, a file layer without its style nor its edits."""
    edited, made = Layer("edited", subset="after"), Layer("made")
    project, calls, _asked, apply_effects = _turn(
        checkpoint_module, [edited, made], [("edited", "before", "after")], (ADDED, REMOVED), refuse={"edited"})
    monkeypatch.setattr(checkpoint_module, "apply_effects", apply_effects)
    names, left = checkpoint_module.TurnCheckpoint().undo()
    # The layer the turn removed came back, the edits went back and forth; nothing went away, nothing else moved.
    assert calls == [(True, True, True, None), (True, False, None, True), (False, False, None, True)]
    assert project.layers == {"edited": edited, "made": made}  # the very layer, never removed; what came back is gone
    assert left == ["edited"] and names == []
    assert checkpoint_module._test_service.history.can_undo(checkpoint_module.HISTORY_KEY)  # it can be tried again


def test_a_refusal_never_takes_back_a_layer_that_came_in_meanwhile(monkeypatch, checkpoint_module):
    """Review of 5b63e895: the refusal removed every layer not there before the move. A layer added while the filters
    were put back (a Processing output finished while QGIS waited on a provider) went with the turn's."""
    edited, made = Layer("edited", subset="after"), Layer("made")
    project, _calls, _asked, apply_effects = _turn(
        checkpoint_module, [edited, made], [("edited", "before", "after")], (ADDED, REMOVED), refuse={"edited"})
    del edited.isEditable
    monkeypatch.setattr(checkpoint_module, "apply_effects", apply_effects)
    service = checkpoint_module._test_service
    restore = service._restore

    def restore_while_a_task_ends(pairs, use_before, project=None):
        project.layers["users_output"] = Layer("users_output")
        edited.isEditable = lambda: True  # the user starts to edit it then: one edited before stops the undo at once
        return restore(pairs, use_before, project=project)
    service._restore = restore_while_a_task_ends
    _names, left = checkpoint_module.TurnCheckpoint().undo()
    assert left == ["edited"]
    assert set(project.layers) == {"edited", "made", "users_output"}  # what came back is gone, the user's output stays


def test_an_undo_removes_the_layers_the_turn_added_once_the_filters_are_back(monkeypatch, checkpoint_module):
    """And the filter of a layer that leaves is not touched: being edited, it would have refused for nothing."""
    target, made = Layer("target", subset="after"), Layer("made", subset="its filter")
    project, calls, asked, apply_effects = _turn(
        checkpoint_module, [target, made], [("target", "before", "after"), ("made", "", "its filter")],
        (ADDED, REMOVED), refuse={"made"})
    monkeypatch.setattr(checkpoint_module, "apply_effects", apply_effects)
    names, left = checkpoint_module.TurnCheckpoint().undo()
    assert calls == [(True, True, True, None), (True, False, None, True), (True, True, False, None),
                     (True, False, None, False)]
    # A layer that leaves keeps the editing mode the turn put it in: its edits come back if a filter refuses.
    assert apply_effects.closed == [frozenset({"target"})]
    assert asked == ["target"] and target.subset == "before"
    assert set(project.layers) == {"target", "gone"} and left == []
    assert set(names) == {"target", "gone", "made"}


def test_a_redo_a_layer_refuses_never_removes_the_layers_the_turn_removed(monkeypatch, checkpoint_module):
    edited, made = Layer("edited", subset="after"), Layer("made")
    project, calls, _asked, apply_effects = _turn(
        checkpoint_module, [edited, made], [("edited", "before", "after")], (ADDED, REMOVED))
    monkeypatch.setattr(checkpoint_module, "apply_effects", apply_effects)
    checkpoint = checkpoint_module.TurnCheckpoint()
    checkpoint.undo()
    back = project.layers["gone"]
    assert set(project.layers) == {"edited", "gone"} and edited.subset == "before"
    del calls[:]
    checkpoint_module._test_service._restore = lambda pairs, use_before, project=None: ["edited"]  # asked, unchanged
    edited.isEditable = lambda: True
    names, left = checkpoint.redo()
    assert calls == [(False, True, True, None)]  # applied again, the edits go with the rest: nothing to put back
    assert project.layers == {"edited": edited, "gone": back} and left == ["edited"]  # "made" came back, then left
    assert checkpoint_module._test_service.history.can_redo(checkpoint_module.HISTORY_KEY)


def test_back_to_a_step_a_layer_refuses_never_removes_the_layers_of_the_later_steps(monkeypatch, checkpoint_module):
    filter_state = importlib.import_module("filtermate_core.domain.filter_state")
    holder, service = checkpoint_module._test_holder, checkpoint_module._test_service
    edited, made = Layer("edited", subset="after"), Layer("made")
    project = holder.project = Project([edited, made])
    _module(monkeypatch, ".adapters.agent.plugin_settings", current_values=lambda paths: {})
    before = filter_state.LayerSnapshot("edited", "vector", subset="before")
    service.history.push(filter_state.CrossOperation(
        checkpoint_module.HISTORY_KEY, ((before, filter_state.LayerSnapshot("edited", "vector", subset="after")),),
        steps=(("filter", (before,)), ("add", ())), step_effects=((), (ADDED,)), effects=(ADDED,)))
    service._restore, service.last_skipped = (lambda pairs, use_before, project=None: ["edited"]), []
    edited.isEditable = lambda: True
    calls = []

    def apply_effects(effects, undo, keep=frozenset(), presence=None, edits=None, close=frozenset(), coming=None,
                      stay=frozenset()):
        calls.append((undo, presence, coming, edits))
        if presence and coming is not True:
            project.removeMapLayer("made")
        return [], []
    monkeypatch.setattr(checkpoint_module, "apply_effects", apply_effects)
    depth = len(service.history.undo_stack(checkpoint_module.HISTORY_KEY))
    names, left = checkpoint_module.TurnCheckpoint().undo_to_step(0)
    assert calls == [(True, True, True, None), (True, False, None, True), (False, False, None, True)]
    assert project.layers == {"edited": edited, "made": made}
    assert left == ["edited"] and len(service.history.undo_stack(checkpoint_module.HISTORY_KEY)) == depth


# --- the passes of the panels a turn asked, at its end (decision of Simon of 24/12/2026) -----------------------------

class Panels:
    """``ModulesController`` stand-in: the passes the calls asked (``hold``) wait until ``release_turn``."""

    def __init__(self, held=True):
        self.held, self.released, self.pending, self.opened, self.started = held, 0, True, 0, None

    def begin_turn(self):
        self.opened += 1

    def release_turn(self, start=True):
        self.released += 1
        self.started = start
        held, self.held = self.held, False
        return held

    def passes_pending(self):
        if isinstance(self.pending, Exception):
            raise self.pending
        return self.pending


class Timer:
    """QTimer stand-in: the test calls ``tick`` where Qt would time out."""
    made = []

    def __init__(self):
        self.slots, self.running, self.interval = [], False, None
        Timer.made.append(self)

    def setInterval(self, interval):  # noqa: N802 - Qt name
        self.interval = interval

    @property
    def timeout(self):
        return types.SimpleNamespace(connect=self.slots.append)

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def deleteLater(self):  # noqa: N802 - Qt name
        self.running = None

    def tick(self):
        for slot in self.slots:
            slot()


@pytest.fixture
def settling(monkeypatch, checkpoint_module):
    panels = Panels()
    _module(monkeypatch, ".adapters.public_api.panel_options",
            running_dock=lambda: types.SimpleNamespace(_fm_modules=panels))
    Timer.made = []
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QTimer", Timer, raising=False)
    checkpoint_module._test_holder.project = Project([Layer("roads")])
    checkpoint = checkpoint_module.TurnCheckpoint()
    checkpoint.begin(types.SimpleNamespace(name="remove_widget", arguments={}))
    return checkpoint, panels


def test_each_change_of_a_turn_holds_the_passes_it_asks(settling):
    """Out of a turn (a bench that runs the tools alone) none is held: nothing would let it go."""
    checkpoint, panels = settling
    assert panels.opened == 1
    checkpoint.begin(types.SimpleNamespace(name="set_widget", arguments={}))
    assert panels.opened == 2


def test_a_choice_that_waits_is_written_before_the_panels_are_photographed(monkeypatch, checkpoint_module, settling):
    """Written after (by its timer, or by set_widget while it runs), the photo did not hold it, and the Undo of the turn
    took the choice of the user back with the change of the agent (review of #171). Written before the step under way
    ends too: in neither of two steps, « undo back to here » left the panel, taken for changed by the user."""
    done = []

    class Photo(Effects):
        def before_call(self, call, step=0):
            done.append("photo of the turn" if self._turn else "photo of the step")

        def finish(self):
            done.append("end of the step")
            return ()

    monkeypatch.setattr(checkpoint_module, "EffectsRecorder", Photo)
    settling[1].settle_choices = lambda: done.append("written")
    checkpoint = checkpoint_module.TurnCheckpoint()
    for name in checkpoint_module.MODULE_TOOLS:
        checkpoint.begin(types.SimpleNamespace(name=name, arguments={}))
        assert done == ["written", *([] if name == checkpoint_module.MODULE_TOOLS[0] else ["end of the step"]),
                        "photo of the turn", "photo of the step"], name
        done.clear()
    checkpoint.begin(types.SimpleNamespace(name="apply_filter", arguments={}))
    checkpoint.begin()
    assert "written" not in done  # these change no panel


def test_a_choice_that_cannot_be_written_keeps_no_change_from_being_made(settling):
    checkpoint, panels = settling

    def gone():
        raise RuntimeError("wrapped C/C++ object has been deleted")
    panels.settle_choices = gone
    checkpoint.begin(types.SimpleNamespace(name="set_widget", arguments={}))
    assert panels.opened == 2  # begun all the same


def test_the_end_of_a_turn_starts_its_passes_and_waits_for_them(settling):
    checkpoint, panels = settling
    done = []
    checkpoint.settle(lambda: done.append(True))
    assert panels.released == 1 and done == []
    timer, = Timer.made
    assert timer.running and timer.interval == 100
    timer.tick()
    assert done == []  # a pass still runs: the turn is recorded once it is over
    panels.pending = False
    timer.tick()
    assert done == [True] and not timer.running and checkpoint._settle_timer is None


def test_a_turn_that_asked_no_pass_ends_at_once(settling):
    checkpoint, panels = settling
    panels.held = False
    done = []
    checkpoint.settle(lambda: done.append(True))
    assert done == [True] and Timer.made == []


def test_a_turn_not_open_starts_nothing(settling):
    checkpoint, panels = settling
    checkpoint.commit()  # the safety net of the commit starts what waited
    assert panels.released == 1
    panels.held = True
    done = []
    checkpoint.settle(lambda: done.append(True))
    assert done == [True] and panels.released == 1 and Timer.made == []


def test_passes_that_never_end_are_not_waited_for_beyond_the_limit(settling, checkpoint_module, monkeypatch):
    checkpoint, panels = settling
    now = [1000.0]
    monkeypatch.setattr(checkpoint_module.time, "monotonic", lambda: now[0])
    done = []
    checkpoint.settle(lambda: done.append(True))
    timer, = Timer.made
    now[0] += checkpoint_module.SETTLE_LIMIT - 1
    timer.tick()
    assert done == []
    now[0] += 2
    timer.tick()
    assert done == [True] and not timer.running


def test_a_dock_deleted_while_the_passes_run_ends_the_wait(settling):
    checkpoint, panels = settling
    done = []
    checkpoint.settle(lambda: done.append(True))
    panels.pending = RuntimeError("wrapped C/C++ object has been deleted")
    Timer.made[0].tick()
    assert done == [True]


@pytest.mark.parametrize("end", ["commit", "discard"])
def test_what_a_call_asked_never_stays_held(settling, end):
    """A recipe, a panel proposed or a change of another application commits without ``settle``: their passes start
    then, after the record, as before. Those of a project that closes never start."""
    checkpoint, panels = settling
    getattr(checkpoint, end)()
    assert panels.released == 1 and panels.held is False and panels.started is (end == "commit")
