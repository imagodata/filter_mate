# -*- coding: utf-8 -*-
"""FilterMateApp hands LayerTaskCompletionHandler the ids a layer task registered or
unregistered (LayersManagementEngineTask.changed_layer_ids), so overlapping add / remove
tasks are merged into the current PROJECT_LAYERS instead of replacing it.

The methods are extracted from filter_mate_app.py with ast (the module needs QGIS)."""
import ast
import pathlib
import sys
import types
import weakref
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_APP = pathlib.Path(__file__).resolve().parents[2] / "filter_mate_app.py"
_PKG = "_fm_wiring_pkg"


def _extract(names, namespace):
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(methods) == len(names)
    namespace.setdefault("hold_until_over", lambda task: None)
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(_APP), "exec"), namespace)
    return namespace


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot, *args):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class _FakeTask:
    def __init__(self, description, task_action, task_parameters):
        self.changed_layer_ids = []
        self.settings_to_ask = {}
        self.resultingLayers = _Signal()
        self.savingLayerVariable = _Signal()
        self.removingLayerVariable = _Signal()
        self.taskTerminated = _Signal()
        self.taskCompleted = _Signal()
        self.begun = _Signal()

    def setDependentLayers(self, layers):
        pass


@pytest.fixture
def tasks_package(monkeypatch):
    package = types.ModuleType(_PKG)
    package.__path__ = []
    core = types.ModuleType(f"{_PKG}.core")
    core.__path__ = []
    core_tasks = types.ModuleType(f"{_PKG}.core.tasks")
    core_tasks.LayersManagementEngineTask = _FakeTask
    for module in (package, core, core_tasks):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return core_tasks


def test_the_completion_receives_the_ids_the_task_changed(tasks_package):
    task_manager = MagicMock()
    namespace = _extract(["_execute_layer_task"], {
        "__package__": _PKG, "Qt": MagicMock(),
        "QgsApplication": MagicMock(taskManager=lambda: task_manager),
    })
    app = types.SimpleNamespace(appTasks={}, tasks_descriptions={"remove_layers": "Removing layers"},
                                dockwidget=None, on_remove_layer_task_begun=MagicMock(),
                                layer_management_engine_task_completed=MagicMock())
    namespace["_execute_layer_task"](app, "remove_layers", {"task": {"layers": ["B"]}})
    task = app.appTasks["remove_layers"]

    task.changed_layer_ids.append("B")  # filled by run(), before resultingLayers is emitted
    task.resultingLayers.slots[0]({"A": {}})

    app.layer_management_engine_task_completed.assert_called_once_with({"A": {}}, "remove_layers", ["B"])


def test_the_ids_reach_the_handler():
    handler = MagicMock()
    namespace = _extract(["layer_management_engine_task_completed"], {
        "init_env_vars": lambda: None, "ENV_VARS": {"PROJECT": object()}, "logger": MagicMock(),
    })
    app = types.SimpleNamespace(_layer_task_completion_handler=handler, _loading_new_project=False,
                                _register_layers_back=MagicMock())

    namespace["layer_management_engine_task_completed"](app, {"A": {}}, "remove_layers", ["B"])
    namespace["layer_management_engine_task_completed"](app, {"A": {}}, "add_layers")

    first, second = handler.handle_task_completion.call_args_list
    assert first.kwargs["changed_layer_ids"] == ["B"]
    assert second.kwargs["changed_layer_ids"] is None
    app._register_layers_back.assert_called_once_with(["B"])  # after a removal only


def test_a_layer_back_is_registered_again_when_the_end_of_its_removal_fails():
    """2026-12-30: an error of the dock, once the layer was forgotten, left it unknown until F5."""
    handler = MagicMock()
    handler.handle_task_completion.side_effect = RuntimeError("the dock")
    namespace = _extract(["layer_management_engine_task_completed"], {
        "init_env_vars": lambda: None, "ENV_VARS": {"PROJECT": object()}, "logger": MagicMock(),
    })
    app = types.SimpleNamespace(_layer_task_completion_handler=handler, _loading_new_project=False,
                                _register_layers_back=MagicMock())
    namespace["layer_management_engine_task_completed"](app, {"A": {}}, "remove_layers", ["B"])
    app._register_layers_back.assert_called_once_with(["B"])


def test_a_layer_back_before_the_end_of_its_removal_is_registered_again():
    """2026-12-29, a turn of the agent undone while a removal lasts: the addition of the layer, back under its id, found
    it registered, then the end of the removal forgot it until F5."""
    project = _Project("back", "waiting")
    namespace = _extract(["_register_layers_back"], {"QgsProject": MagicMock(instance=lambda: project)})
    app = types.SimpleNamespace(_on_layers_added=MagicMock(), _pending_added_layers=[project.layers["waiting"]],
                                _removing_layer_ids=set())
    namespace["_register_layers_back"](app, ["back", "waiting", "gone"])
    app._on_layers_added.assert_called_once_with([project.layers["back"]])  # the other is about to be registered

    app._on_layers_added.reset_mock()
    namespace["_register_layers_back"](app, ["gone"])
    app._on_layers_added.assert_not_called()


def test_no_slot_calls_a_missing_method(tasks_package):
    """2026-10-17: savingLayerVariable / removingLayerVariable reached self.saving_layer_variable /
    self.removing_layer_variable, which FilterMateApp does not define."""
    namespace = _extract(["_execute_layer_task"], {
        "__package__": _PKG, "Qt": MagicMock(), "QgsApplication": MagicMock(),
    })
    app = types.SimpleNamespace(appTasks={}, tasks_descriptions={"remove_layers": "Removing layers"},
                                dockwidget=None, on_remove_layer_task_begun=MagicMock(),
                                layer_management_engine_task_completed=MagicMock())
    namespace["_execute_layer_task"](app, "remove_layers", {"task": {"layers": ["B"]}})
    task = app.appTasks["remove_layers"]
    assert task.savingLayerVariable.slots == [] and task.removingLayerVariable.slots == []
    source = _APP.read_text(encoding="utf-8")
    for name in ("saving_layer_variable", "removing_layer_variable"):
        assert f"self.{name}(" not in source or f"def {name}(" in source


def _terminated_app(pending):
    namespace = _extract(["_handle_layer_task_terminated"], {"logger": MagicMock()})
    app = types.SimpleNamespace(_pending_add_layers_tasks=pending, _loading_new_project=False,
                                _initializing_project=False, dockwidget=None)
    app._handle_layer_task_terminated = types.MethodType(namespace["_handle_layer_task_terminated"], app)
    return app


def test_a_failed_add_layers_releases_its_counter_once(tasks_package):
    """2026-10-17: a failed run emits resultingLayers (the completion releases the counter) then
    taskTerminated released it again: 2 pending add_layers -> 0, the queue started a third one."""
    namespace = _extract(["_execute_layer_task"], {
        "__package__": _PKG, "Qt": MagicMock(), "QgsApplication": MagicMock(),
    })
    app = types.SimpleNamespace(appTasks={}, tasks_descriptions={"add_layers": "Adding layers"},
                                dockwidget=None, layer_management_engine_task_completed=MagicMock(),
                                _handle_layer_task_terminated=MagicMock(),
                                _layer_settings_question_service=lambda: None)
    namespace["_execute_layer_task"](app, "add_layers", {"task": {"layers": []}})
    task = app.appTasks["add_layers"]
    task.resultingLayers.emit({"A": {}})
    task.taskTerminated.emit()
    app._handle_layer_task_terminated.assert_called_once_with("add_layers", results_delivered=True, layer_ids=[])

    terminated = _terminated_app(pending=2)
    terminated._handle_layer_task_terminated("add_layers", results_delivered=True)
    assert terminated._pending_add_layers_tasks == 2  # already released by the completion
    terminated._handle_layer_task_terminated("add_layers")
    assert terminated._pending_add_layers_tasks == 1  # no results: released here


def test_an_add_layers_terminated_without_results_still_releases(tasks_package):
    namespace = _extract(["_execute_layer_task"], {
        "__package__": _PKG, "Qt": MagicMock(), "QgsApplication": MagicMock(),
    })
    app = types.SimpleNamespace(appTasks={}, tasks_descriptions={"add_layers": "Adding layers"},
                                dockwidget=None, layer_management_engine_task_completed=MagicMock(),
                                _handle_layer_task_terminated=MagicMock(),
                                _layer_settings_question_service=lambda: None)
    namespace["_execute_layer_task"](app, "add_layers", {"task": {"layers": []}})
    app.appTasks["add_layers"].taskTerminated.emit()
    app._handle_layer_task_terminated.assert_called_once_with("add_layers", results_delivered=False, layer_ids=[])


def test_the_asks_of_a_project_left_meanwhile_are_not_asked(tasks_package):
    """2026-11-24 (review): the settings a registration found different are asked for the project it registered: a
    project read or cleared since (the question's generation changed), or the plugin unloading, leaves them."""
    namespace = _extract(["_execute_layer_task"], {
        "__package__": _PKG, "Qt": MagicMock(), "QgsApplication": MagicMock(),
    })
    question = types.SimpleNamespace(generation=3)
    asked = []
    app = types.SimpleNamespace(appTasks={}, tasks_descriptions={"add_layers": "Adding layers"},
                                dockwidget=None, layer_management_engine_task_completed=MagicMock(),
                                _handle_layer_task_terminated=MagicMock(),
                                _layer_settings_question_service=lambda: question,
                                _ask_layer_settings=lambda asks, generation: asked.append((asks, generation)))
    namespace["_execute_layer_task"](app, "add_layers", {"task": {"layers": []}})
    task = app.appTasks["add_layers"]
    task.settings_to_ask["L"] = {"exploring": {"is_linking": (True, False)}}
    task.resultingLayers.emit({"L": {}})
    assert asked == [({"L": {"exploring": {"is_linking": (True, False)}}}, 3)]  # with the project's generation

    asked.clear()
    namespace["_execute_layer_task"](app, "add_layers", {"task": {"layers": []}})
    task = app.appTasks["add_layers"]
    task.settings_to_ask["L"] = {"exploring": {"is_linking": (True, False)}}
    app._unloading = True
    task.resultingLayers.emit({"L": {}})
    assert asked == []


class _Layer:
    def __init__(self, layer_id):
        self._id = layer_id
        self.gone = False

    def id(self):
        if self.gone:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return self._id


class _Project:
    """The layers of the project; a layer removed is destroyed, as QGIS does."""

    def __init__(self, *layer_ids):
        self.layers = {layer_id: _Layer(layer_id) for layer_id in layer_ids}

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def mapLayers(self):
        return dict(self.layers)

    def remove(self, layer_id):
        self.layers.pop(layer_id).gone = True

    def bring_back(self, layer_id):
        """Another object under the id the layer had (adapters/agent/turn_effects.py, a turn undone)."""
        self.layers[layer_id] = _Layer(layer_id)


class _Timers:
    """QTimer.singleShot: what is scheduled, run by ``fire``."""

    def __init__(self):
        self.waiting, self.delays = [], []

    def singleShot(self, delay, slot):
        self.waiting.append(slot)
        self.delays.append(delay)

    def fire(self):
        waiting, self.waiting = self.waiting, []
        for slot in waiting:
            slot()


def _registering_app(project, known):
    """The app with the add_layers bookkeeping of filter_mate_app.py; ``launched`` holds the ids of each batch given to
    a task, whose signals the test emits as QGIS would."""
    timers, manager = _Timers(), MagicMock()
    names = ["_execute_layer_task", "_handle_layer_task_terminated", "_resume_add_layers", "_process_add_layers_queue"]
    namespace = _extract(names, {
        "__package__": _PKG, "Qt": MagicMock(), "QgsApplication": MagicMock(taskManager=lambda: manager),
        "QgsProject": MagicMock(instance=lambda: project), "QTimer": timers, "weakref": weakref,
        "logger": MagicMock(),
        "STABILITY_CONSTANTS": {"LAYER_RETRY_DELAY_MS": 500, "LAYER_RETRY_SLOW_DELAY_MS": 30000, "MAX_RETRIES": 10},
    })

    class Service:
        @staticmethod
        def process_add_layers_queue(run, queue):
            run("add_layers", queue.pop(0))

    class App:
        def __init__(self):
            self.appTasks, self.tasks_descriptions = {}, {"add_layers": "Adding layers"}
            self.PROJECT, self.PROJECT_LAYERS = project, dict.fromkeys(known, {})
            self.dockwidget = MagicMock()
            self.launched, self._add_layers_queue = [], []
            self._pending_add_layers_tasks = self._layer_recoveries = 0
            self._loading_new_project = self._initializing_project = False
            self._layer_settings_question_service = lambda: None
            self._get_task_management_service = lambda: Service
            self._filter_usable_layers = lambda layers: [layer for layer in layers if not layer.gone]

        def manage_task(self, task_name, layers):  # the queue of the real one
            if self._pending_add_layers_tasks > 0:
                self._add_layers_queue.append(layers)
                return
            self._pending_add_layers_tasks += 1
            self.launched.append([layer.id() for layer in layers])
            self._execute_layer_task(task_name, {"task": {"layers": layers}})

        def layer_management_engine_task_completed(self, result, _task_name, _ids):
            self.PROJECT_LAYERS = dict(result)
            self._pending_add_layers_tasks -= 1
            if self._add_layers_queue:
                self._process_add_layers_queue()

        def register(self):
            """The task running registers its layers."""
            task = self.appTasks["add_layers"]
            task.resultingLayers.emit(dict(self.PROJECT_LAYERS, **dict.fromkeys(self.launched[-1], {})))
            task.taskCompleted.emit()

    for name in names:
        setattr(App, name, namespace[name])
    return App(), timers


def test_a_layer_removed_while_its_batch_is_registered_costs_only_itself(tasks_package):
    """2026-12-27: QGIS cancels the task, which depends on all its layers: with layers already known, the rest of the
    batch was never registered."""
    project = _Project("known", "A", "B", "C")
    app, timers = _registering_app(project, ["known"])
    app.manage_task("add_layers", [project.layers[key] for key in "ABC"])
    project.remove("B")
    app.appTasks["add_layers"].taskTerminated.emit()
    timers.fire()
    assert app.launched == [["A", "B", "C"], ["A", "C"]]  # the layer destroyed is not read: it would raise
    app.register()
    timers.fire()
    assert set(app.PROJECT_LAYERS) == {"known", "A", "C"}
    assert app._pending_add_layers_tasks == 0 and not app._add_layers_queue and not timers.waiting
    assert len(app.launched) == 2


def test_a_batch_canceled_once_its_work_was_done_releases_the_counter(tasks_package):
    """2026-12-27: QGIS then says the task is completed, without results: the counter stayed up, and every layer added
    later waited for good."""
    project = _Project("known", "A", "B")
    app, timers = _registering_app(project, ["known"])
    app.manage_task("add_layers", [project.layers[key] for key in "AB"])
    project.remove("A")
    app.appTasks["add_layers"].taskCompleted.emit()
    assert app._pending_add_layers_tasks == 0
    timers.fire()
    assert app.launched == [["A", "B"], ["B"]]
    app.register()
    assert set(app.PROJECT_LAYERS) == {"known", "B"} and app._pending_add_layers_tasks == 0
    timers.fire()
    assert len(app.launched) == 2  # completed with its results: nothing to start again


def test_the_additions_that_waited_for_a_canceled_batch_follow_it(tasks_package):
    project = _Project("known", "A", "B", "C")
    app, timers = _registering_app(project, ["known"])
    app.manage_task("add_layers", [project.layers["A"], project.layers["B"]])
    app.manage_task("add_layers", [project.layers["C"]])
    project.remove("A")
    app.appTasks["add_layers"].taskTerminated.emit()
    timers.fire()
    app.register()
    app.register()
    assert app.launched == [["A", "B"], ["B"], ["C"]]
    assert set(app.PROJECT_LAYERS) == {"known", "B", "C"}

    project = _Project("known", "A", "C")  # nothing left of the batch
    app, timers = _registering_app(project, ["known"])
    app.manage_task("add_layers", [project.layers["A"]])
    app.manage_task("add_layers", [project.layers["C"]])
    project.remove("A")
    app.appTasks["add_layers"].taskTerminated.emit()
    timers.fire()
    assert app.launched == [["A"], ["C"]]


def test_an_addition_of_which_nothing_is_left_does_not_stop_the_queue(tasks_package):
    """2026-12-27: nothing started for it, so nothing ended either, and the additions behind it waited for good."""
    project = _Project("known", "A", "B", "C")
    app, timers = _registering_app(project, ["known"])
    for layer_id in "ABC":
        app.manage_task("add_layers", [project.layers[layer_id]])
    project.remove("B")
    app.register()
    timers.fire()
    app.register()
    assert app.launched == [["A"], ["C"]] and not app._add_layers_queue and not timers.waiting
    assert set(app.PROJECT_LAYERS) == {"known", "A", "C"}


def test_a_layer_removed_between_two_registrations_is_not_given_to_the_next(tasks_package):
    """2026-12-27: a task made with a layer destroyed raises once the counter is up: every later addition waited."""
    for known in ([], ["known"]):
        project = _Project("A", "B", "C", "D", *known)
        app, timers = _registering_app(project, known)
        app.manage_task("add_layers", [project.layers[key] for key in "ABCD"])
        project.remove("B")
        app.appTasks["add_layers"].taskTerminated.emit()
        project.remove("C")
        timers.fire()
        app.register()
        assert {"A", "D"} <= set(app.PROJECT_LAYERS) <= {"known", "A", "D"}
        assert len(app.launched) == 2 and app._pending_add_layers_tasks == 0


def test_a_batch_starts_again_only_when_a_layer_left(tasks_package):
    """No loop: canceled by hand or failed, with its layers all there, the batch does not come back by itself."""
    project = _Project("known", "A", "B", "C")
    app, timers = _registering_app(project, ["known"])
    app.manage_task("add_layers", [project.layers[key] for key in "ABC"])
    app.appTasks["add_layers"].taskTerminated.emit()
    timers.fire()
    assert app.launched == [["A", "B", "C"]] and not timers.waiting and app._pending_add_layers_tasks == 0

    app.manage_task("add_layers", [project.layers[key] for key in "ABC"])
    for layer_id in "ABC":  # each time one more layer leaves: at most as many starts as layers
        project.remove(layer_id)
        app.appTasks["add_layers"].taskTerminated.emit()
        timers.fire()
    assert app.launched[1:] == [["A", "B", "C"], ["B", "C"], ["C"]] and not timers.waiting


def test_a_rest_is_left_when_the_project_or_the_plugin_closes_meanwhile(tasks_package):
    for flag in ("_removing_all_layers", "_unloading"):
        project = _Project("known", "A", "B")
        app, timers = _registering_app(project, ["known"])
        app.manage_task("add_layers", [project.layers["A"], project.layers["B"]])
        project.remove("A")
        app.appTasks["add_layers"].taskTerminated.emit()
        setattr(app, flag, True)
        timers.fire()
        assert app.launched == [["A", "B"]]


def test_an_error_that_lasts_is_tried_again_far_apart(tasks_package):
    """2026-12-27: with no layer known, the project was registered again every 500 ms for ever, its message each time.
    Ten more tries in a row, then one every 30 s: the day the file is let go, the project is registered without F5."""
    project = _Project("A", "B")
    app, timers = _registering_app(project, [])
    app.manage_task("add_layers", list(project.layers.values()))
    for _ in range(13):
        app.appTasks["add_layers"].taskTerminated.emit()
        timers.fire()
    assert len(app.launched) == 14 and timers.delays == [500] * 10 + [30000] * 3

    app.register()  # the error is over
    assert app._layer_recoveries == 0 and set(app.PROJECT_LAYERS) == {"A", "B"}
    assert app._pending_add_layers_tasks == 0 and not timers.waiting


@pytest.mark.parametrize("known_meanwhile, launched", [(["A", "B"], 1), (["B"], 2)])
def test_a_retry_starts_only_for_a_layer_still_unknown(tasks_package, known_meanwhile, launched):
    """A retry waits, 30 s maybe: F5 registered the project meanwhile (nothing to do), or a layer added since was
    registered alone (the others are still to register, which nothing else would do)."""
    project = _Project("A", "B")
    app, timers = _registering_app(project, [])
    app.manage_task("add_layers", list(project.layers.values()))
    app.appTasks["add_layers"].taskTerminated.emit()
    app.PROJECT_LAYERS = dict.fromkeys(known_meanwhile, {})
    timers.fire()
    assert len(app.launched) == launched


def test_a_layer_back_under_its_id_does_not_hide_that_it_left(tasks_package):
    """A turn of the agent undone puts a layer back under the id it had, maybe before the rest of its batch starts
    again: counted then, every layer was there, and the rest stayed unknown until F5."""
    project = _Project("known", "A", "B")
    app, timers = _registering_app(project, ["known"])
    app.manage_task("add_layers", [project.layers[key] for key in "AB"])
    project.remove("A")
    app.appTasks["add_layers"].taskTerminated.emit()
    project.bring_back("A")
    timers.fire()
    assert app.launched == [["A", "B"], ["A", "B"]]
    app.register()
    assert set(app.PROJECT_LAYERS) == {"known", "A", "B"} and app._pending_add_layers_tasks == 0


def test_the_layers_removed_one_by_one_from_a_project_just_opened_do_not_end_its_recovery(tasks_package):
    keys = [f"L{number}" for number in range(16)]
    project = _Project(*keys)
    app, timers = _registering_app(project, [])
    app.manage_task("add_layers", list(project.layers.values()))
    for layer_id in keys[:15]:
        project.remove(layer_id)
        app.appTasks["add_layers"].taskTerminated.emit()
        timers.fire()
    app.register()
    assert set(app.PROJECT_LAYERS) == {"L15"}


def _removing_app(project, known):
    """The app with a removal of filter_mate_app.py, from its task to its completion; ``completed``: the ids of each."""
    names = ["_execute_layer_task", "_handle_layer_task_terminated", "layer_management_engine_task_completed",
             "_register_layers_back"]
    manager = MagicMock()
    namespace = _extract(names, {
        "__package__": _PKG, "Qt": MagicMock(), "QgsApplication": MagicMock(taskManager=lambda: manager),
        "QgsProject": MagicMock(instance=lambda: project), "logger": MagicMock(), "init_env_vars": lambda: None,
        "ENV_VARS": {"PROJECT": project},
    })
    app = types.SimpleNamespace(
        appTasks={}, tasks_descriptions={"remove_layers": "Removing layers"}, dockwidget=MagicMock(), completed=[],
        PROJECT=project, PROJECT_LAYERS=dict.fromkeys(known, {}), on_remove_layer_task_begun=MagicMock(),
        _removing_layer_ids=set(), _loading_new_project=False, _initializing_project=False, _pending_add_layers_tasks=0,
        _filter_usable_layers=lambda layers: [], _on_layers_added=MagicMock(), manage_task=MagicMock(), manager=manager)

    def handle_task_completion(result_project_layers, task_name, loading_new_project, changed_layer_ids):
        app.completed.append(changed_layer_ids)
        app.PROJECT_LAYERS = {key: value for key, value in result_project_layers.items() if key not in changed_layer_ids}

    app._layer_task_completion_handler = types.SimpleNamespace(handle_task_completion=handle_task_completion)
    for name in names:
        setattr(app, name, types.MethodType(namespace[name], app))
    return app


@pytest.mark.parametrize("end", ["taskTerminated", "taskCompleted"])
def test_the_layers_of_a_canceled_removal_are_forgotten(tasks_package, end):
    """2026-12-30: canceled in the task list of QGIS, at work or once its work was over (QGIS then says it completed,
    without results), it left the layers of its whole group registered. No other task, which could be canceled too."""
    project = _Project("known", "back", "leaving")
    app = _removing_app(project, ["known", "A", "B", "back", "leaving"])
    app._removing_layer_ids.add("leaving")  # a slot of another extension runs the event loop during its removal
    app._execute_layer_task("remove_layers", {"task": {"layers": ["A", "B", "back", "leaving", "unknown"]}})
    getattr(app.appTasks["remove_layers"], end).emit()
    assert app.completed == [["A", "B", "leaving"]] and set(app.PROJECT_LAYERS) == {"known", "back"}
    assert app.manager.addTask.call_count == 1 and not app.manage_task.called and not app._on_layers_added.called


def test_a_removal_that_failed_midway_forgets_the_rest(tasks_package):
    app = _removing_app(_Project("known"), ["known", "A", "B"])
    app._execute_layer_task("remove_layers", {"task": {"layers": ["A", "B"]}})
    task = app.appTasks["remove_layers"]
    task.changed_layer_ids.append("A")
    task.resultingLayers.emit({"known": {}, "B": {}})
    task.taskTerminated.emit()
    assert app.completed == [["A"], ["B"]] and set(app.PROJECT_LAYERS) == {"known"}


def test_a_removal_that_ends_well_is_completed_once(tasks_package):
    app = _removing_app(_Project("known"), ["known", "A"])
    app._execute_layer_task("remove_layers", {"task": {"layers": ["A"]}})
    task = app.appTasks["remove_layers"]
    task.changed_layer_ids.append("A")
    task.resultingLayers.emit({"known": {}})
    task.taskCompleted.emit()
    assert app.completed == [["A"]] and not app.dockwidget.get_project_layers_from_app.called


def test_a_canceled_unregistration_of_a_kind_turned_off_deletes_nothing(tasks_package):
    """Given as layers, and still in the project: their settings and their history are not deleted."""
    project = _Project("known", "heights")
    app = _removing_app(project, ["known", "heights"])
    app._execute_layer_task("remove_layers", {"task": {"layers": [project.layers["heights"]]}})
    app.appTasks["remove_layers"].taskTerminated.emit()
    assert app.completed == [] and set(app.PROJECT_LAYERS) == {"known", "heights"}


class _ReentrantDock:
    """Clearing the combo with its signals connected processes events: the task results land there."""

    def __init__(self):
        self.connected = True
        self._filtering_in_progress = False
        self.current_layer = object()
        self.mFeaturePickerWidget_exploring_single_selection = MagicMock()
        self.reset_multiple_checkable_combobox = MagicMock()
        self.comboBox_filtering_current_layer = MagicMock()

    def disconnect_widgets_signals(self):
        self.connected = False


def test_the_remove_task_disconnects_before_clearing_the_widgets():
    dock = _ReentrantDock()
    calls = []
    dock.disconnect_widgets_signals = lambda: calls.append("disconnect")
    dock.comboBox_filtering_current_layer.setLayer.side_effect = lambda layer: calls.append("combo")
    dock.mFeaturePickerWidget_exploring_single_selection.setLayer.side_effect = lambda layer: calls.append("picker")
    namespace = _extract(["on_remove_layer_task_begun"], {"logger": MagicMock()})
    namespace["on_remove_layer_task_begun"](types.SimpleNamespace(dockwidget=dock))
    assert calls == ["disconnect", "combo", "picker"]


def test_results_landing_during_the_remove_task_begin_leave_the_dock_connected():
    dock = _ReentrantDock()
    dock.comboBox_filtering_current_layer.setLayer.side_effect = lambda layer: setattr(dock, "connected", True)
    namespace = _extract(["on_remove_layer_task_begun"], {"logger": MagicMock()})
    namespace["on_remove_layer_task_begun"](types.SimpleNamespace(dockwidget=dock))
    assert dock.connected is True


def test_the_remove_task_begin_without_a_dock_is_no_error():
    namespace = _extract(["on_remove_layer_task_begun"], {"logger": MagicMock()})
    namespace["on_remove_layer_task_begun"](types.SimpleNamespace(dockwidget=None))
