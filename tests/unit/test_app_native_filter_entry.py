# -*- coding: utf-8 -*-
"""A native filter launched without the dock (FilterMateApp.run_native_filter).

A panel launches the native engine with parameters it built (adapters/native_filter): behind the guards of
FILTERING's Filter, never through the dock's current layer, its combo protection or its history (design of the
composite panels, section 9). The methods are extracted with ast, like the other app tests.
"""
import ast
import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_APP = Path(__file__).resolve().parents[2] / "filter_mate_app.py"
_PKG = "fm_app_native_filter_entry_test"
_METHODS = ["run_native_filter", "_native_filter_succeeded", "_native_filter_terminated", "_report_native_filter",
            "_layer_in_project", "_edit_mode_layers", "_get_edit_mode_layers_for_filter"]


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot, *args):
        self.slots.append(slot)

    def emit(self):
        for slot in self.slots:
            slot()


class _Project:
    layers = {}

    @classmethod
    def instance(cls):
        return cls

    @classmethod
    def mapLayer(cls, layer_id):
        return cls.layers.get(layer_id)


class _Task:
    def __init__(self, description, task_name, task_parameters, backend_registry=None):
        self.description_, self.task_name = description, task_name
        self.taskCompleted, self.taskTerminated = _Signal(), _Signal()
        self.task_parameters = dict(task_parameters, _copied_by_the_task=True)
        self.canceled = False
        self.dependent_layers = None

    def setDependentLayers(self, layers):
        self.dependent_layers = list(layers)

    def cancel(self):
        self.canceled = True

    def isCanceled(self):
        return self.canceled


_STATE = {"api": False, "server": False, "matching": []}


def _real_parameters():
    """adapters/native_filter/parameters.py (standard library only), loaded from its file."""
    spec = importlib.util.spec_from_file_location(_PKG + "_parameters", _APP.parent / "adapters" / "native_filter"
                                                  / "parameters.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _extract():
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in _METHODS]
    assert len(methods) == len(_METHODS)
    tasks = types.ModuleType(_PKG + ".core.tasks")
    tasks.FilterEngineTask = _Task
    for name in ("", ".core", ".filtermate_core", ".filtermate_core.filter"):
        package = types.ModuleType(_PKG + name)
        package.__path__ = []
        sys.modules.setdefault(_PKG + name, package)
    sys.modules[_PKG + ".core.tasks"] = tasks
    # Where the plugin imports it from since #802 (the alias under core/filter is gone)
    state = types.ModuleType(_PKG + '.filtermate_core.filter.server_filter_state')
    state.server_filter_pending = lambda: _STATE["server"]
    sys.modules[state.__name__] = state
    manager = MagicMock()
    namespace = {"__package__": _PKG, "__name__": _PKG + ".filter_mate_app", "logger": MagicMock(),
                 "iface": MagicMock(), "QCoreApplication": MagicMock(), "perf_mark_start": lambda name: None,
                 "show_warning": MagicMock(), "_api_operation_running": lambda: _STATE["api"],
                 "QgsApplication": types.SimpleNamespace(taskManager=lambda: manager), "QgsProject": _Project,
                 "hold_until_over": lambda task: None,
                 "sip": types.SimpleNamespace(isdeleted=lambda obj: getattr(obj, "deleted", False) is True),
                 "features_matching": lambda layer, expression: list(_STATE["matching"]),
                 "with_features": _real_parameters().with_features, "REFUSED_KEEPS_NOTHING": "keeps_nothing",
                 **{name: getattr(_real_parameters(), name) for name in (
                     "NOT_LAUNCHED_BUSY", "NOT_LAUNCHED_CLOSING", "NOT_LAUNCHED_EDITS", "NOT_LAUNCHED_GONE")}}
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(_APP), "exec"), namespace)
    namespace["manager"] = manager
    return namespace


def _layer(layer_id, editable=False):
    layer = MagicMock()
    layer.id.return_value = layer_id
    layer.isEditable.return_value = editable
    return layer


@pytest.fixture
def app():
    _STATE.update(api=False, server=False, matching=[])
    namespace = _extract()
    dock = types.SimpleNamespace(_combo_protection_gen=4, _filtering_in_progress=False)
    instance = types.SimpleNamespace(
        dockwidget=dock, _backend_registry=MagicMock(), tasks_descriptions={"filter": "Filter"}, appTasks={},
        _current_layer_id_before_filter="current", _filter_result_handler=MagicMock(),
        _cancel_conflicting_tasks=MagicMock(), _freeze_canvas_for_task=MagicMock(return_value=1),
        _unfreeze_canvas_after_task=MagicMock(), _handle_edit_mode_before_task=MagicMock(return_value=True),
        manager=namespace["manager"], NATIVE_FILTER_TASK="native_filter",  # a class constant of the app
    )
    instance._filter_result_handler.handle_entry_completion.return_value = 12
    for name in _METHODS:
        method = namespace[name]
        if isinstance(method, staticmethod):
            setattr(instance, name, method.__func__)
        else:
            setattr(instance, name, types.MethodType(method, instance))
    _Project.layers = {"zones": _layer("zones"), "roads": _layer("roads")}
    return instance


def _parameters():
    return {"infos": {"layer_id": "zones"}, "task": {"layers": [{"layer_id": "roads", "layer_name": "roads"}]}}


def _run(app, outcomes=None):
    launched = app.run_native_filter(_parameters(), on_finished=(outcomes.append if outcomes is not None else None))
    return launched, app.appTasks.get("native_filter")


@pytest.mark.parametrize("guard, reason", [("_unloading", "closing"), ("_removing_all_layers", "closing"),
                                           ("api", "busy"), ("server", "busy"), ("no_source", "gone")])
def test_entry_launches_behind_the_guards(app, guard, reason):
    if guard in ("api", "server"):
        _STATE[guard] = True
    elif guard == "no_source":
        _Project.layers.pop("zones")
    else:
        setattr(app, guard, True)
    launched, task = _run(app)
    assert launched is False and task is None
    app.manager.addTask.assert_not_called()
    assert app.native_filter_refusal == reason  # what the panel says, rather than « FilterMate is busy. » (M4)


def test_entry_in_edit_mode_canceled_launches_nothing(app):
    _Project.layers["roads"] = _layer("roads", editable=True)
    app._handle_edit_mode_before_task.return_value = False
    launched, task = _run(app)
    assert launched is False and task is None
    assert app._handle_edit_mode_before_task.call_args.args[0] == [_Project.layers["roads"]]
    assert app.native_filter_refusal == "edits"  # the user's own cancel: not an error of the panel


class _Feature:
    def __init__(self, fid):
        self.fid = fid

    def id(self):
        return self.fid


def _edited_source_parameters():
    parameters = _parameters()
    parameters["task"].update(features=[_Feature(1), _Feature(2)], feature_fids=[1, 2], expression='"code" IN (1, 2)')
    return parameters


def test_entry_reads_its_choice_again_after_the_edit_dialog(app):
    """Save or Discard of the edit dialog changes the source: the choice is read again by its expression."""
    _Project.layers["zones"] = _layer("zones", editable=True)
    _STATE["matching"] = [_Feature(7)]
    launched = app.run_native_filter(_edited_source_parameters())
    task = app.appTasks["native_filter"]
    assert launched is True
    assert [feature.id() for feature in task.task_parameters["task"]["features"]] == [7]
    assert task.task_parameters["task"]["feature_fids"] == [7]


def test_entry_edited_source_that_keeps_nothing_launches_nothing(app):
    _Project.layers["zones"] = _layer("zones", editable=True)
    launched = app.run_native_filter(_edited_source_parameters())
    assert launched is False and "native_filter" not in app.appTasks
    app.manager.addTask.assert_not_called()
    assert app.native_filter_refusal == "keeps_nothing"


def test_entry_source_not_edited_keeps_its_features(app):
    _STATE["matching"] = [_Feature(7)]
    app.run_native_filter(_edited_source_parameters())
    assert app.appTasks["native_filter"].task_parameters["task"]["feature_fids"] == [1, 2]


def test_entry_launch_leaves_the_dock_alone(app):
    app.native_filter_refusal = "busy"  # of a launch before
    launched, task = _run(app)
    assert launched is True and app.native_filter_refusal == ""
    app.manager.addTask.assert_called_once_with(task)
    assert task.task_name == "filter" and task.description_ == "Filter"  # a Filter click cancels it, and back
    assert task.dependent_layers == [_Project.layers["zones"]]
    app._backend_registry.update_project_context.assert_called_once_with([_Project.layers["roads"]])
    app._cancel_conflicting_tasks.assert_called_once()
    assert app.dockwidget._combo_protection_gen == 4 and app.dockwidget._filtering_in_progress is False
    assert app._current_layer_id_before_filter == "current"
    assert "filter" not in app.appTasks


def test_entry_completion_calls_the_entry_handler(app):
    outcomes = []
    _, task = _run(app, outcomes)
    task.task_parameters["_apply_failures"] = ["roads"]
    task.taskCompleted.emit()
    handler = app._filter_result_handler
    handler.handle_entry_completion.assert_called_once_with(_Project.layers["zones"], task.task_parameters)
    handler.handle_task_completion.assert_not_called()
    [outcome] = outcomes
    assert outcome["status"] == "completed" and outcome["feature_count"] == 12
    assert outcome["refused"] == ["roads"] and outcome["source_layer_id"] == "zones"
    assert outcome["task_parameters"] is task.task_parameters


def test_entry_task_canceled_or_replaced(app):
    outcomes = []
    _, first = _run(app, outcomes)
    first.cancel()
    first.taskCompleted.emit()
    _, second = _run(app, outcomes)
    _, third = _run(app, outcomes)
    second.taskCompleted.emit()  # completed before the cancel of the third launch reached it
    third.taskTerminated.emit()
    assert [outcome["status"] for outcome in outcomes] == ["canceled", "canceled", "failed"]
    app._filter_result_handler.handle_entry_completion.assert_not_called()
    app._filter_result_handler.handle_task_terminated.assert_not_called()
    assert app.dockwidget._combo_protection_gen == 4 and app.dockwidget._filtering_in_progress is False


def test_entry_source_removed_meanwhile(app):
    outcomes = []
    _, task = _run(app, outcomes)
    _Project.layers = {}
    task.taskCompleted.emit()
    assert [outcome["status"] for outcome in outcomes] == ["ignored"]
    app._filter_result_handler.handle_entry_completion.assert_not_called()


@pytest.mark.parametrize("signal", ["taskTerminated", "taskCompleted"])
def test_entry_source_removed_cancels_as_ignored(app, signal):
    """QGIS cancels a task whose dependent layer is removed: the caller learns its source is gone, not a cancel."""
    outcomes = []
    _, task = _run(app, outcomes)
    _Project.layers = {}
    task.cancel()
    getattr(task, signal).emit()
    assert [outcome["status"] for outcome in outcomes] == ["ignored"]


def test_entry_completion_failing_reports_failed(app):
    outcomes = []
    _, task = _run(app, outcomes)
    app._filter_result_handler.handle_entry_completion.side_effect = RuntimeError("late")
    task.taskCompleted.emit()
    assert [outcome["status"] for outcome in outcomes] == ["failed"]


def test_entry_callback_error_is_no_crash(app):
    app.run_native_filter(_parameters(), on_finished=MagicMock(side_effect=RuntimeError("panel gone")))
    app.appTasks["native_filter"].taskCompleted.emit()  # logged, not raised


def test_filtering_edit_mode_layers_read_its_targets(app):
    """FILTERING's check reads the source and the targets it keeps for the current layer, as before."""
    zones, roads = _layer("zones", editable=True), _layer("roads", editable=True)
    _Project.layers = {"zones": zones, "roads": roads, "rivers": _layer("rivers", editable=True)}
    app.dockwidget.current_layer = zones
    app.PROJECT_LAYERS = {"zones": {"filtering": {"layers_to_filter": ["roads", "zones"]}}}
    assert app._get_edit_mode_layers_for_filter() == [zones, roads]
    app.dockwidget.current_layer = None
    assert app._get_edit_mode_layers_for_filter() == []
