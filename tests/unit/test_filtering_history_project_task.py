# -*- coding: utf-8 -*-
"""The history of FILTERING, a project and a running filter (audit of 2026-12-08: H1, H8, H11).

- H1: the history of the vector filters outlived the project: in the next one (or a copy of the same, same layer
  ids), Undo rewrote the filter of a session that was not this one.
- H8: Undo and Redo stayed clickable while a Filter task ran: an Undo then, and the task wrote its filter and its step
  over what Undo had just put back.
- H11: each end of a FILTERING task cut every connection of the action buttons (clicked.disconnect() with no slot):
  Compare no longer stopped on Filter, Undo or Unfilter after the first filter.

The methods are compiled alone with ast; the plugin modules are never imported.
"""
import ast
import logging
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[2]


def _compiled(file_name, class_name, method_name, **names):
    tree = ast.parse((_ROOT / file_name).read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    func = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == method_name)
    namespace = {"__name__": "fm_history_project_task", "logger": logging.getLogger("test"), **names}
    exec(compile(ast.Module(body=[func], type_ignores=[]), file_name, "exec"), namespace)
    return namespace[method_name]


# --- H1 --------------------------------------------------------------------------------------------------------------

def test_a_project_closed_forgets_the_steps_of_its_filters():
    handler = MagicMock()
    app = types.SimpleNamespace(_undo_redo_handler=handler, update_undo_redo_buttons=MagicMock())
    _compiled("filter_mate_app.py", "FilterMateApp", "forget_filter_history")(app)
    handler.forget_project.assert_called_once_with()
    app.update_undo_redo_buttons.assert_called_once_with()


# --- H8 --------------------------------------------------------------------------------------------------------------

class _Task:
    def __init__(self, description):
        self._description = description

    def description(self):
        return self._description


def _running(*descriptions):
    manager = types.SimpleNamespace(activeTasks=lambda: [_Task(text) for text in descriptions])
    any_of = _compiled("filter_mate_app.py", "FilterMateApp", "_task_running",
                       QgsApplication=types.SimpleNamespace(taskManager=lambda: manager))

    def running(app):
        app._task_running = lambda *names: any_of(app, *names)
        return _compiled("filter_mate_app.py", "FilterMateApp", "_filter_task_running")(app)
    return running


@pytest.mark.parametrize("descriptions, running", [
    (("Filtering data",), True), (("Unfiltering data",), True), (("Reseting data",), True),
    (("Exporting data",), False), (("Some other plugin",), False), ((), False)])
def test_a_filter_task_is_running(descriptions, running):
    app = types.SimpleNamespace(tasks_descriptions={"filter": "Filtering data", "unfilter": "Unfiltering data",
                                                    "reset": "Reseting data", "export": "Exporting data"})
    assert _running(*descriptions)(app) is running


def test_undo_waits_for_a_running_filter():
    warned = []
    handle = _compiled("filter_mate_app.py", "FilterMateApp", "_handle_undo_redo",
                       show_warning=warned.append, QCoreApplication=types.SimpleNamespace(translate=lambda c, t: t),
                       is_layer_source_available=lambda layer: True)
    handler = MagicMock()
    app = types.SimpleNamespace(_filter_task_running=lambda: True, _undo_redo_handler=handler, dockwidget=MagicMock())
    handle(app, True)
    assert len(warned) == 1 and "running" in warned[0]
    handler.handle_undo.assert_not_called()


def test_the_buttons_are_greyed_while_a_filter_runs():
    handler = MagicMock()
    handler.update_button_states.side_effect = lambda **kw: (kw["undo_button"].setEnabled(True),
                                                            kw["redo_button"].setEnabled(True))
    dock = types.SimpleNamespace(
        pushButton_action_undo_filter=MagicMock(), pushButton_action_redo_filter=MagicMock(),
        agent_has_focus=lambda: False, refresh_undo_tips=lambda *a: None, tabTools_current_index=0,
        _controller_integration=None, current_layer=MagicMock(), get_layers_to_filter=lambda: [],
        pushButton_checkable_filtering_layers_to_filter=MagicMock())
    app = types.SimpleNamespace(dockwidget=dock, _undo_redo_handler=handler, _filter_task_running=lambda: True)
    _compiled("filter_mate_app.py", "FilterMateApp", "update_undo_redo_buttons", is_sip_deleted=lambda _layer: False)(app)
    dock.pushButton_action_undo_filter.setEnabled.assert_called_with(False)
    dock.pushButton_action_redo_filter.setEnabled.assert_called_with(False)


def test_the_buttons_do_not_read_a_layer_that_has_just_left_the_project():
    handler = MagicMock()
    dock = types.SimpleNamespace(
        pushButton_action_undo_filter=MagicMock(), pushButton_action_redo_filter=MagicMock(),
        agent_has_focus=lambda: False, refresh_undo_tips=lambda *a: None, tabTools_current_index=0,
        _controller_integration=None, current_layer=MagicMock(), get_layers_to_filter=MagicMock(),
        pushButton_checkable_filtering_layers_to_filter=MagicMock())
    app = types.SimpleNamespace(dockwidget=dock, _undo_redo_handler=handler, _filter_task_running=lambda: False)
    _compiled("filter_mate_app.py", "FilterMateApp", "update_undo_redo_buttons", is_sip_deleted=lambda _layer: True)(app)
    assert handler.update_button_states.call_args[1]["current_layer"] is None
    dock.get_layers_to_filter.assert_not_called()


# --- H11 -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("task, stops", [("filter", True), ("unfilter", True), ("undo", True), ("redo", True),
                                         ("reset", True), ("export", False), ("reload_layers", False)])
def test_compare_stops_on_a_task_that_changes_the_filters(task, stops):
    on_task = _compiled("ui/controllers/compare_controller.py", "CompareController", "_on_task",
                        ENDING_TASKS=("filter", "unfilter", "undo", "redo", "reset"))
    controller = types.SimpleNamespace(_on_operation=MagicMock())
    on_task(controller, task)
    assert controller._on_operation.called is stops


def test_compare_listens_to_the_tasks_of_the_dock_not_only_to_its_buttons():
    """The buttons lose every connection at the end of a task (force_reconnect_action_signals): the signal of the
    dock does not."""
    tree = ast.parse((_ROOT / "ui/controllers/compare_controller.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "CompareController")
    init = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    assert '"launchingTask"' in ast.get_source_segment((_ROOT / "ui/controllers/compare_controller.py").read_text(
        encoding="utf-8"), init)
