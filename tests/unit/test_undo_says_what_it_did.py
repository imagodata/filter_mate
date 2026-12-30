# -*- coding: utf-8 -*-
"""An Undo or a Redo of FILTERING that worked says so (audit of 2026-12-08, friction 17): the panels and the agent
said it, the vector filters of the dock said nothing. A step that stayed (a layer refused, H17) has its warning."""
import ast
import logging
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[2]


def _handle(said):
    tree = ast.parse((_ROOT / "filter_mate_app.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    func = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "_handle_undo_redo")
    namespace = {"__name__": "fm_undo_says", "logger": logging.getLogger("test"), "show_warning": lambda *_a: None,
                 "show_success": said.append, "QCoreApplication": types.SimpleNamespace(translate=lambda c, t: t),
                 "is_layer_source_available": lambda layer: True}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "filter_mate_app.py", "exec"), namespace)
    return namespace["_handle_undo_redo"]


def _app(taken, restored):
    layer = MagicMock()
    layer.id.return_value = "communes"
    dock = MagicMock()
    dock.current_layer = layer
    dock.PROJECT_LAYERS = {"communes": {}}
    dock.pushButton_checkable_filtering_layers_to_filter.isChecked.return_value = False
    handler = MagicMock()

    def undo(**_kw):
        handler.restored_names = list(restored)
        return taken
    handler.handle_undo.side_effect = undo
    handler.handle_redo.side_effect = undo
    return types.SimpleNamespace(_filter_task_running=lambda: False, _undo_redo_handler=handler, dockwidget=dock,
                                 update_undo_redo_buttons=MagicMock(), _filter_result_handler=None)


def test_an_undo_that_worked_names_the_layers_it_restored():
    said = []
    _handle(said)(_app(True, ["communes", "roads"]), True)
    assert said == ["Filter undone on communes, roads"]
    said.clear()
    _handle(said)(_app(True, ["communes"]), False)
    assert said == ["Filter redone on communes"]


def test_a_step_given_up_says_only_its_warning():
    """A filter refused again on the second click: the handler moves the history and returns True
    (UndoRedoHandler._perform_layer_undo, "skipped"), but restored nothing."""
    said = []
    _handle(said)(_app(True, []), True)
    assert said == []


def test_a_step_left_says_nothing_more():
    said = []
    _handle(said)(_app(False, []), True)
    assert said == []


def test_long_lists_are_cut():
    said = []
    _handle(said)(_app(True, ["a", "b", "c", "d"]), True)
    assert said == ["Filter undone on a, b, c, …"]
