# -*- coding: utf-8 -*-
"""Undo and Redo of FILTERING reload the lists of EXPLORING, as Filter and Unfilter do (reported 2026-12-10).

After Filter then Undo, the multiple selection list of the source layer kept the features of the filter undone:
only the end of a Filter, Unfilter or Reset task reloaded it (FilterResultHandler._refresh_ui_after_filtering); the
single selection picker follows subsetStringChanged by itself, the multiple list does not.
"""
import ast
import importlib
import logging
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_undo_reloads_exploring_test"


def _handler_module():
    for name, path in (("", _ROOT), (".adapters", _ROOT / "adapters"), (".infrastructure", _ROOT / "infrastructure"),
                       (".config", _ROOT / "config")):
        if _PKG + name not in sys.modules:
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.filter_result_handler")


def _handle_undo_redo(**names):
    tree = ast.parse((_ROOT / "filter_mate_app.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    func = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "_handle_undo_redo")
    namespace = {"__name__": "fm_undo_reloads", "logger": logging.getLogger("test"),
                 "show_warning": lambda *_a: None, "QCoreApplication": types.SimpleNamespace(translate=lambda c, t: t),
                 "is_layer_source_available": lambda layer: True, **names}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "filter_mate_app.py", "exec"), namespace)
    return namespace["_handle_undo_redo"]


def _app(result):
    layer = MagicMock()
    layer.id.return_value = "communes"
    dock = MagicMock()
    dock.current_layer = layer
    dock.PROJECT_LAYERS = {"communes": {}}
    dock.pushButton_checkable_filtering_layers_to_filter.isChecked.return_value = False
    handler = MagicMock()
    handler.handle_undo.return_value = handler.handle_redo.return_value = result
    results = MagicMock()
    app = types.SimpleNamespace(_filter_task_running=lambda: False, _undo_redo_handler=handler, dockwidget=dock,
                                update_undo_redo_buttons=MagicMock(), _filter_result_handler=results)
    return app, layer, results


@pytest.mark.parametrize("is_undo", [True, False])
def test_a_step_taken_reloads_the_lists_of_the_source_layer(is_undo):
    app, layer, results = _app(True)
    _handle_undo_redo()(app, is_undo)
    results.reload_exploring_after_history_step.assert_called_once_with(layer)


def test_no_step_taken_leaves_the_lists_alone():
    app, layer, results = _app(False)
    _handle_undo_redo()(app, True)
    results.reload_exploring_after_history_step.assert_not_called()


def test_the_handler_reloads_the_widgets_of_exploring_without_zooming():
    """As after a filter: the reload must not let a partial list zoom the map (_suppress_tracking_zoom)."""
    module = _handler_module()
    layer = MagicMock()
    layer.id.return_value = "communes"
    layer.isValid.return_value = True
    dock = MagicMock()
    dock._suppress_tracking_zoom = False
    seen = []
    dock._reload_exploration_widgets.side_effect = lambda *_a: seen.append(dock._suppress_tracking_zoom)
    for name in ("step_taken", "let_go"):
        getattr(dock._fm_whole, name).side_effect = lambda which, name=name: seen.append((name, which is layer))
    props = {"communes": {"exploring": {}}}
    handler = module.FilterResultHandler(get_dockwidget_callback=lambda: dock,
                                         get_project_layers_callback=lambda: props)
    handler.reload_exploring_after_history_step(layer)
    dock._reload_exploration_widgets.assert_called_once_with(layer, props["communes"])
    # The rows ticked that go as its lists are read are no longer chosen (26/12/2026)
    assert seen == [("step_taken", True), True, ("let_go", True)] and dock._suppress_tracking_zoom is False
    dock._update_exploring_buttons_state.assert_called_once_with()


def test_a_list_deleted_meanwhile_does_not_undo_the_step():
    module = _handler_module()
    layer, dock = MagicMock(), MagicMock(_suppress_tracking_zoom=False)
    layer.id.return_value = "communes"
    dock._fm_whole.let_go.side_effect = RuntimeError("wrapped C/C++ object has been deleted")
    module.FilterResultHandler(get_dockwidget_callback=lambda: dock, get_project_layers_callback=lambda: {
        "communes": {"exploring": {}}}).reload_exploring_after_history_step(layer)
    assert dock._suppress_tracking_zoom is False
