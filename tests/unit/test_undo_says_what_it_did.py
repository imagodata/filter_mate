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
                 "show_info": said.append, "QCoreApplication": types.SimpleNamespace(translate=lambda c, t: t),
                 "is_layer_source_available": lambda layer: True}
    exec(compile(ast.Module(body=[func], type_ignores=[]), "filter_mate_app.py", "exec"), namespace)
    return namespace["_handle_undo_redo"]


class History:
    def __init__(self, undo, redo):
        self.undo, self.redo = list(undo), list(redo)

    def peek_undo(self):
        return self.undo[-1] if self.undo else None

    def peek_redo(self):
        return self.redo[-1] if self.redo else None


def _app(history, moves):
    layer = MagicMock()
    layer.id.return_value = "communes"
    dock = MagicMock()
    dock.current_layer = layer
    dock.PROJECT_LAYERS = {"communes": {}}
    dock.pushButton_checkable_filtering_layers_to_filter.isChecked.return_value = False
    handler = MagicMock()

    def undo(**_kw):
        if moves:
            history.redo.append(history.undo.pop())
        return moves
    handler.handle_undo.side_effect = undo
    return types.SimpleNamespace(_filter_task_running=lambda: False, _undo_redo_handler=handler, dockwidget=dock,
                                 update_undo_redo_buttons=MagicMock(), _filter_result_handler=None,
                                 history_manager=history)


def test_an_undo_that_worked_says_what_it_undid():
    said = []
    entry = types.SimpleNamespace(description="Roads in towns", expression='"type" = 1')
    _handle(said)(_app(History([entry], []), True), True)
    assert said == ["Undone: Roads in towns"]


def test_an_undo_whose_step_stayed_says_nothing_more():
    said = []
    entry = types.SimpleNamespace(description="", expression='"type" = 1')
    history = History([entry], [])
    app = _app(history, False)
    app._undo_redo_handler.handle_undo.side_effect = lambda **_kw: True  # taken, but a layer refused: the step stays
    _handle(said)(app, True)
    assert said == []
