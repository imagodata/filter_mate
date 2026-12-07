# -*- coding: utf-8 -*-
"""The completion of a native filter launched without the dock (FilterResultHandler.handle_entry_completion).

Only what holds for any filter: the canvas, the zoom of FILTERING, the expression cache of the layers changed.
Never FILTERING's history, its buttons, its messages, its backend indicator, PROJECT_LAYERS or its widgets
(design of the composite panels, section 9).
"""
import importlib
import pathlib
import sys
import types
from unittest.mock import MagicMock, call

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_filter_result_entry_test"


def _load():
    for name, path in (("", _ROOT), (".adapters", _ROOT / "adapters"), (".infrastructure", _ROOT / "infrastructure"),
                       (".config", _ROOT / "config")):
        if _PKG + name not in sys.modules:
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.filter_result_handler")


def test_entry_completion_runs_only_the_parts_of_any_filter(monkeypatch):
    module = _load()
    zoom = MagicMock()
    monkeypatch.setattr(module.FilterResultHandler, "_handle_auto_zoom", zoom)
    monkeypatch.setattr(module, "_feature_count_or_none", lambda layer: 7)
    callbacks = {name: MagicMock() for name in ("refresh_layers_and_canvas_callback", "push_filter_to_history_callback",
                                                "clear_filter_history_callback", "update_undo_redo_buttons_callback")}
    dock = MagicMock(spec=["invalidate_expression_cache"])
    project_layers = {"zones": {"filtering": {}}}
    handler = module.FilterResultHandler(get_project_layers_callback=lambda: project_layers,
                                         get_dockwidget_callback=lambda: dock, get_iface_callback=MagicMock,
                                         **callbacks)
    source = MagicMock()
    source.id.return_value = "zones"
    parameters = {"infos": {"layer_provider_type": "ogr"}, "task": {"layers": [{"layer_id": "roads"}]}}

    assert handler.handle_entry_completion(source, parameters) == 7

    callbacks["refresh_layers_and_canvas_callback"].assert_called_once_with(source)
    zoom.assert_called_once_with(source, parameters)
    for name in ("push_filter_to_history_callback", "clear_filter_history_callback", "update_undo_redo_buttons_callback"):
        callbacks[name].assert_not_called()
    # the dock is only told the feature lists of the layers changed are stale (EXPLORING's expression cache)
    assert dock.method_calls == [call.invalidate_expression_cache("zones"), call.invalidate_expression_cache("roads")]
    assert project_layers == {"zones": {"filtering": {}}}
