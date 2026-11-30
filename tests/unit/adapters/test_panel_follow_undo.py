# -*- coding: utf-8 -*-
"""The panel follows a cross filter of the agent, and the undo of the turn takes it back (review of 2026-11-29).

The real recorder of the turn (adapters/agent/turn_effects.py), the real writing of the panel
(adapters/public_api/panel_options.py) and its replay (exploring_drive.py), loaded under a synthetic package; QGIS
stays mocked by the root conftest, the project, the dock and the active layer of QGIS are stand-ins. A restoration
that breaks (the options, the layer shown, the active layer) fails a test here.
"""
import importlib
import pathlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_panel_follow_undo_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".adapters", _ROOT / "adapters"),
                       (".adapters.agent", _ROOT / "adapters" / "agent"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubs = [name for name in ("qgis.PyQt.QtXml", "qgis.PyQt.QtNetwork") if name not in sys.modules]
    sys.modules.update({name: MagicMock() for name in stubs})
    try:
        return tuple(importlib.import_module(f"{_PKG}.adapters.{name}") for name in (
            "agent.turn_effects", "public_api.panel_options", "public_api.exploring_drive",
            "public_api.project_control"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


turn_effects, panel_options, drive, project_control = _load()


class _Layer:
    def __init__(self, layer_id, name):
        self._id, self._name, self.vector = layer_id, name, True

    def id(self):
        return self._id

    def name(self):
        return self._name


RIVER, BUILDINGS, ROADS, OTHER = (_Layer("river_1", "Urumea"), _Layer("bat_2", "Batiments"), _Layer("roads_3", "Voies"),
                                  _Layer("other_4", "Autre"))


def _props():
    return {"exploring": {"current_exploring_groupbox": "single_selection", "custom_selection_expression": '"name"',
                          "is_selecting": False, "is_tracking": False},
            "filtering": {"has_layers_to_filter": False, "layers_to_filter": [], "has_geometric_predicates": False,
                          "geometric_predicates": [], "has_buffer_value": False, "buffer_value": 0.0,
                          "has_combine_operator": False, "other_layers_combine_operator": "AND",
                          "source_layer_combine_operator": "AND"}}


@pytest.fixture
def qgis(monkeypatch):
    """A project of four layers, a dock showing Voies, QGIS with Voies active and a legend linked to the dock."""
    layers = {layer.id(): layer for layer in (RIVER, BUILDINGS, ROADS, OTHER)}
    project = SimpleNamespace(mapLayers=lambda: dict(layers), mapLayer=layers.get,
                              mapLayersByName=lambda name: [item for item in layers.values() if item.name() == name],
                              relationManager=lambda: SimpleNamespace(relations=lambda: {}))
    state = SimpleNamespace(active=ROADS.id(), linked=True)

    def current_layer_changed(layer, manual_change=False):
        dock.current_layer = layer
        if state.linked:
            state.active = layer.id()

    dock = SimpleNamespace(widgets_initialized=True, current_layer=ROADS, current_layer_changed=current_layer_changed,
                           PROJECT_LAYERS={layer_id: _props() for layer_id in layers},
                           settingLayerVariable=MagicMock(), resettingLayerVariable=MagicMock(),
                           _synchronize_layer_widgets=MagicMock())
    monkeypatch.setattr(turn_effects, "QgsProject", SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(turn_effects, "_widgets_text", lambda project: "[]")  # read, or the call is refused
    monkeypatch.setattr(project_control, "map_has_layer", lambda: True)
    monkeypatch.setattr(panel_options, "_project", lambda value=None: project)
    monkeypatch.setattr(drive, "_project", lambda value=None: project)
    monkeypatch.setattr(panel_options, "running_dock", lambda: dock)
    monkeypatch.setattr(panel_options, "_is_vector", lambda layer: layer.vector)
    monkeypatch.setattr(panel_options, "_is_listed_target", lambda layer: False)
    monkeypatch.setattr(panel_options, "_is_remote", lambda layer: False)
    monkeypatch.setattr(panel_options, "_active_id", lambda: state.active)
    monkeypatch.setattr(drive, "_active_id", lambda: state.active)
    monkeypatch.setattr(drive, "_set_active", lambda layer: setattr(state, "active", layer.id()))
    monkeypatch.setattr(drive, "_protected", lambda layer: False)
    monkeypatch.setattr(drive, "_busy", lambda _dock: "")
    panel_options.arm_follow(None)
    state.dock, state.project = dock, project
    return state


CALL = {"source_layer": "Urumea", "target_layers": ["Batiments"], "predicates": ["Intersect"], "buffer": 500.0,
        "operator": "AND", "selected_only": False}


def _call(name="cross_filter", arguments=None):
    return SimpleNamespace(name=name, arguments=dict(arguments or CALL), call_id="c1")


def _turn(qgis, *sources):
    """A turn of cross filters from ``sources``, recorded as the checkpoint records them, the panel following each."""
    recorder = turn_effects.EffectsRecorder()
    followed = []
    for source in sources:
        recorder.before_call(_call(arguments=dict(CALL, source_layer=source)))
        followed.append(panel_options.follow_cross_filter(qgis.dock, source, ["Batiments"], ["Intersect"], buffer=500.0,
                                                          operator="AND"))
        recorder.after_call()
    return followed, recorder.finish()


def _filtering(qgis, layer):
    return dict(qgis.dock.PROJECT_LAYERS[layer.id()]["filtering"])


def test_undo_and_redo_take_the_panel_back_and_forth(qgis):
    before = _filtering(qgis, RIVER)
    followed, effects = _turn(qgis, "Urumea")
    after = _filtering(qgis, RIVER)
    assert followed == [True] and after["layers_to_filter"] == [BUILDINGS.id()] and after["buffer_value"] == 500.0
    assert qgis.dock.current_layer is RIVER and qgis.active == RIVER.id()
    assert [effect[0] for effect in effects] == ["layer_options", "exploring"]
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert _filtering(qgis, RIVER) == before and qgis.dock.current_layer is ROADS and qgis.active == ROADS.id()
    assert not left and "Urumea" in done
    done, left = turn_effects.apply_effects(effects, undo=False)
    assert _filtering(qgis, RIVER) == after and qgis.dock.current_layer is RIVER and qgis.active == RIVER.id()
    assert not left


def test_two_sources_in_one_turn_are_both_taken_back(qgis):
    followed, effects = _turn(qgis, "Urumea", "Autre")
    assert followed == [True, True] and qgis.dock.current_layer is OTHER
    turn_effects.apply_effects(effects, undo=True)
    assert qgis.dock.current_layer is ROADS and qgis.active == ROADS.id()
    assert _filtering(qgis, RIVER) == _props()["filtering"] and _filtering(qgis, OTHER) == _props()["filtering"]


def test_the_active_layer_comes_back_when_the_panel_shows_another_layer(qgis):
    """The legend unlinked after the turn, the panel moved by the user: the layer shown is theirs (left), the active
    layer of QGIS the turn moved comes back all the same."""
    _followed, effects = _turn(qgis, "Urumea")
    qgis.linked = False
    qgis.dock.current_layer_changed(OTHER)
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert qgis.dock.current_layer is OTHER and qgis.active == ROADS.id()
    assert left  # the change of layer is left, and said so


def test_an_active_layer_the_user_chose_since_stays(qgis):
    """Another layer picked in the legend since (the dock linked to it follows): both are the user's."""
    _followed, effects = _turn(qgis, "Urumea")
    qgis.dock.current_layer_changed(OTHER)
    turn_effects.apply_effects(effects, undo=True)
    assert qgis.active == OTHER.id() and qgis.dock.current_layer is OTHER


def test_an_option_the_user_changed_since_stays(qgis):
    _followed, effects = _turn(qgis, "Urumea")
    qgis.dock.PROJECT_LAYERS[RIVER.id()]["filtering"]["buffer_value"] = 300.0
    _done, left = turn_effects.apply_effects(effects, undo=True)
    assert _filtering(qgis, RIVER)["buffer_value"] == 300.0 and "Urumea" in left


def test_a_failed_capture_leaves_the_panel_as_it_is(qgis, monkeypatch):
    """The checkpoint lets a filter run when its capture fails: the panel is then not changed (review of 2026-11-29)."""
    def broken(dock, layer_id):
        raise RuntimeError("the panel went away")
    monkeypatch.setattr(panel_options, "layer_state", broken)
    panel_options.arm_follow(RIVER.id())  # armed by an earlier call that never followed
    recorder = turn_effects.EffectsRecorder()
    with pytest.raises(RuntimeError):
        recorder.before_call(_call())
    assert panel_options.follow_cross_filter(qgis.dock, "Urumea", ["Batiments"], ["Intersect"]) is False
    assert _filtering(qgis, RIVER) == _props()["filtering"] and qgis.dock.current_layer is ROADS


def test_the_recorder_of_a_step_alone_never_arms_the_panel(qgis):
    turn_effects.EffectsRecorder(settings=False).before_call(_call())
    assert panel_options.follow_cross_filter(qgis.dock, "Urumea", ["Batiments"], ["Intersect"]) is False


def test_no_selection_is_kept_for_a_cross_filter(qgis):
    """The panel never selects: a selection the user changes while the model thinks is not undone with the turn."""
    recorder = turn_effects.EffectsRecorder()
    recorder.before_call(_call())
    assert recorder._selection == {}
