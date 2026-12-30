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
    namespace = {"logger": logging.getLogger("test_reload_after_removal"),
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
    for name, method in zip(("reload", "_determine_active_layer", "_update_project_layers_data"), _methods(
            "get_project_layers_from_app", "_determine_active_layer", "_update_project_layers_data")):
        setattr(dock, name, types.MethodType(method, dock))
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
