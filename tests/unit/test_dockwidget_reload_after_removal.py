# -*- coding: utf-8 -*-
"""
The layer the panel turns to leaves the project meanwhile.

2026-12-29: folding a group box processes events. A removal of layers played there deleted the layer ``current_layer``
had just taken: each reload of the panel (``get_project_layers_from_app``) then failed on it, before it connected again
the widgets the removal had disconnected. The panel stayed deaf until QGIS was started again.
"""
import ast
import logging
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_DOCK = Path(__file__).resolve().parents[2] / "filter_mate_dockwidget.py"


class _Layer:
    def __init__(self, layer_id):
        self._id, self.deleted = layer_id, False

    def id(self):
        if self.deleted:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return self._id


def _methods(*names):
    cls = next(node for node in ast.parse(_DOCK.read_text(encoding="utf-8")).body
               if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    namespace = {"logger": logging.getLogger("test_reload_after_removal"), "QgsVectorLayer": _Layer,
                 "is_sip_deleted": lambda layer: layer is None or layer.deleted}
    body = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=body, type_ignores=[]), str(_DOCK), "exec"), namespace)
    return [namespace[name] for name in names]


@pytest.fixture
def dock():
    left = _Layer("left")
    dock = types.SimpleNamespace(
        PROJECT=None, PROJECT_LAYERS={}, current_layer=_Layer("current"), said=[], widgets_initialized=True,
        _filtering_in_progress=False, _updating_layers=False, _plugin_busy=False, _signals_connected=True,
        iface=types.SimpleNamespace(activeLayer=lambda: left), left=left)
    for name, method in zip(("reload", "_determine_active_layer", "_update_project_layers_data", "held_back",
                             "_give_back_the_layer_shown"), _methods(
            "get_project_layers_from_app", "_determine_active_layer", "_update_project_layers_data",
            "_show_layers_held_back", "_give_back_the_layer_shown")):
        setattr(dock, name, types.MethodType(method, dock))
    dock.get_project_layers_from_app = dock.reload
    dock._layers_held_back, dock._updating_current_layer = None, False
    dock._held_back_timer = types.SimpleNamespace(start=lambda: dock.said.append("later"))
    dock._controller_integration = types.SimpleNamespace(
        property_controller=types.SimpleNamespace(refill_layers_to_filter=lambda: dock.said.append("targets as ticked")),
        exporting_controller=types.SimpleNamespace(refill_export_combobox=lambda: dock.said.append("exports as ticked")),
        delegate_coverage_activate_awaited=lambda: dock.awaited.append("raster"))
    dock.key = False
    dock.pushButton_checkable_filtering_layers_to_filter = types.SimpleNamespace(isChecked=lambda: dock.key)
    dock.shown = dock.current_layer  # in the list of the current layer
    dock.comboBox_filtering_current_layer = types.SimpleNamespace(
        currentLayer=lambda: dock.shown, setLayer=lambda layer: setattr(dock, "shown", layer))
    dock.manageSignal = lambda path, action, *_signal: dock.said.append((path[1], action))
    dock._fm_whole = types.SimpleNamespace(give_one_its_layer_back=lambda layer: dock.said.append(("one", layer.id())))
    dock.awaited = []
    dock._activate_awaited_vector_layer = lambda: dock.awaited.append(dict(dock.PROJECT_LAYERS))
    dock.connect_widgets_signals = lambda: dock.said.append("connected")
    dock.projectLayersReady = types.SimpleNamespace(emit=lambda: dock.said.append("ready"))
    dock._refresh_layer_specific_widgets = lambda layer: dock.said.append(layer.id())
    # what reads the current layer on the way
    dock._activate_layer_ui = dock.force_reconnect_exploring_signals = lambda: dock.current_layer and dock.current_layer.id()
    dock._coverage_action = lambda _action: None
    dock._show_combo_layer_when_none = lambda: dock.said.append("shows one again") if dock.current_layer is None else None
    return dock


def test_the_panel_hears_again_once_the_layer_it_turned_to_left(dock):
    dock.current_layer.deleted = True
    dock.reload({"left": {}}, types.SimpleNamespace(mapLayer=lambda _layer_id: dock.left))
    assert dock.said == ["left", "connected", "ready", "shows one again"]
    assert not dock._updating_layers


def test_the_layer_shown_stays_when_another_one_left(dock):
    shown = dock.current_layer
    dock.reload({"left": {}}, types.SimpleNamespace(mapLayer=lambda _layer_id: dock.left))
    assert dock.current_layer is shown
    assert dock.said == ["left", "connected", "ready"]


def _held_back(dock, layers):
    dock._layers_held_back = (layers, types.SimpleNamespace(mapLayer=lambda _layer_id: dock.left))
    dock.held_back()
    return dock.said


def test_the_layers_that_came_during_a_filter_are_shown_once_it_is_over(dock):
    """2026-12-30: a target removed during a filter, then added again, stayed in the list as the layer that had left."""
    project = types.SimpleNamespace(mapLayer=lambda _layer_id: dock.left)
    dock._filtering_in_progress = True
    dock.reload({"current": {}}, project)
    dock.reload({"current": {}, "left": {}}, project)
    assert dock.said == ["later", "later"]
    dock.held_back()  # the filter still runs
    assert dock.said == ["later"] * 3
    dock._filtering_in_progress, dock.said[:] = False, []
    dock.held_back()
    assert set(dock.PROJECT_LAYERS) == {"current", "left"}
    once = [("one", "current"), "connected", "targets as ticked", "exports as ticked"]
    assert dock.said == once and dock.awaited == ["raster", dock.PROJECT_LAYERS]
    dock.held_back()
    assert dock.said == once


@pytest.mark.parametrize("pressed", [True, False])
def test_the_key_of_the_targets_pressed_meanwhile_is_saved_before_the_list_is_filled(dock, pressed):
    """The widgets are deaf from the start of the task of the layers: filled from what was saved, the list lost the ticks."""
    dock.key, saved = pressed, []
    dock._controller_integration.property_controller.refill_layers_to_filter = lambda: saved.append(
        dock.PROJECT_LAYERS["current"]["filtering"]["has_layers_to_filter"])
    _held_back(dock, {"current": {"filtering": {"has_layers_to_filter": not pressed}}, "left": {}})
    assert saved == [pressed]


def test_the_list_of_the_current_layer_shows_it_again(dock):
    """The removal of a layer empties it when it begins, a filter running or not."""
    dock.shown = None
    _held_back(dock, {"current": {}})
    assert dock.shown is dock.current_layer
    assert dock.said[:3] == [("CURRENT_LAYER", "disconnect"), ("one", "current"), "connected"]


def test_a_layer_picked_meanwhile_stays_in_the_list_of_the_current_layer(dock):
    dock.shown = dock.left
    _held_back(dock, {"current": {}, "left": {}})
    assert dock.shown is dock.left


def test_a_dock_that_goes_away_shows_no_layer(dock):
    dock._released = True
    assert _held_back(dock, {"current": {}}) == [] and dock.PROJECT_LAYERS == {}


def test_the_layers_held_back_have_a_timer_of_their_own():
    """Nothing else shows them: not connected, the whole of it is dead."""
    init = next(node for cls in ast.parse(_DOCK.read_text(encoding="utf-8")).body
                if isinstance(cls, ast.ClassDef) and cls.name == "FilterMateDockWidget"
                for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    lines = [node for node in init.body if "_held_back_timer" in ast.unparse(node)]
    timer, dock = MagicMock(), types.SimpleNamespace(_show_layers_held_back=object())
    exec(compile(ast.Module(body=lines, type_ignores=[]), str(_DOCK), "exec"), {"self": dock, "QTimer": lambda: timer})
    assert dock._held_back_timer is timer and dock._layers_held_back is None
    timer.setSingleShot.assert_called_once_with(True)
    timer.timeout.connect.assert_called_once_with(dock._show_layers_held_back)


def test_the_layer_shown_is_not_changed_again_for_the_layers_held_back(dock):
    """Its whole change finds the filter just applied and turns « combine » on: the next Filter narrowed that one."""
    shown = dock.current_layer
    assert "current" not in _held_back(dock, {"current": {}, "left": {}}) and dock.current_layer is shown


@pytest.mark.parametrize("change", ["left the project", "destroyed", "no layer"])
def test_the_whole_reload_runs_when_the_layer_shown_left_during_the_filter(dock, change):
    layers = {"left": {}}
    if change == "destroyed":
        dock.current_layer.deleted = True
    elif change == "no layer":
        dock.current_layer = None
    assert _held_back(dock, layers)[:3] == ["left", "connected", "ready"] and dock.PROJECT_LAYERS is layers


@pytest.mark.parametrize("busy", ["_updating_layers", "_updating_current_layer", "_plugin_busy"])
def test_the_layers_held_back_wait_for_a_free_panel(dock, busy):
    setattr(dock, busy, True)
    assert _held_back(dock, {"current": {}}) == ["later"] and dock._layers_held_back is not None


def test_a_later_update_replaces_the_one_a_filter_held_back(dock):
    dock._layers_held_back = ({"old": {}}, None)
    dock.reload({"left": {}}, types.SimpleNamespace(mapLayer=lambda _layer_id: dock.left))
    assert dock._layers_held_back is None
    dock.said.clear()
    dock.held_back()
    assert dock.said == [] and dock.PROJECT_LAYERS == {"left": {}}
