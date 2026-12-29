# -*- coding: utf-8 -*-
"""A project cleared, or a layer removed, while a filter runs (2026-12-28).

QGIS deletes the layers right after its announcement (allLayersRemoved, layersWillBeRemoved). The slot of the first only
raised the flag of the task: its worker went on and called subsetString() on a deleted layer, which killed QGIS 4.5. The
slots now return once the canceled tasks have left run(), and a layer some task may still call is deleted by its
finished() instead of by the project. Real threads and real QObjects; the project, the store and the task manager are
stand-ins that do what QGIS does, in its order.
"""
import ast
import gc
import importlib
import logging
import os
import sys
import threading
import time
import weakref
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.services import layer_lifecycle_service
from core.services import task_management_service as tms

ROOT = Path(__file__).resolve().parents[4]
QtCore = pytest.importorskip(os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5") + ".QtCore")
sip = importlib.import_module(os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5") + ".sip")

pytestmark = pytest.mark.unit

QUEUED, ON_HOLD, RUNNING, COMPLETE, TERMINATED = range(5)
Status = SimpleNamespace(Queued=QUEUED, OnHold=ON_HOLD, Running=RUNNING, Complete=COMPLETE, Terminated=TERMINATED)
calls_project_layers = getattr(tms, "calls_project_layers", lambda cls: cls)  # the code before had none


class Layer(QtCore.QObject):
    def __init__(self, layer_id):
        super().__init__()
        self._id = layer_id

    def id(self):
        return self._id

    def subsetString(self):
        self.objectName()  # RuntimeError once deleted, where QGIS reads freed memory
        return ""


class Project:
    """QgsProject and its QgsMapLayerStore, reduced to what a removal does."""

    def __init__(self, app, tasks, *layers):
        self.app, self.tasks, self.store = app, tasks, QtCore.QObject()
        self.layers = {}
        for layer in layers:
            layer.setParent(self.store)
            self.layers[layer.id()] = layer

    def layerStore(self):
        return self.store

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def clear(self):
        self.app.slots["allLayersRemoved"]()
        self.remove(*self.layers)

    def remove(self, *layer_ids):
        layers = [self.layers[layer_id] for layer_id in layer_ids]
        self.app.slots["layersWillBeRemoved"](list(layer_ids))
        for task in list(self.tasks):  # the second overload of the signal: QgsTaskManager, then the project itself
            if task.status() not in (COMPLETE, TERMINATED) and set(layers) & set(task.dependentLayers()):
                task.cancel()
        assert not any(sip.isdeleted(layer) for layer in layers)
        for layer_id in layer_ids:
            layer = self.layers.pop(layer_id)
            if layer.parent() is self.store:
                sip.delete(layer)


@calls_project_layers
class Task:
    """A filter: ``body`` in run(), on its own thread, and finished() when the test lets the event loop go round."""

    task_action = "filter"

    def __init__(self, body=None, source=None):
        self.body, self.source = body or (lambda task: None), source
        self.canceled, self.state, self.left, self.ended = False, QUEUED, None, False
        self.inside, self.seen = threading.Event(), None
        self.thread = threading.Thread(target=self._start, daemon=True)

    def _start(self):
        self.state = RUNNING
        self.run()
        self.ended = True  # QgsTask.mStatus; status() says it once the event loop has gone round

    def run(self):
        self.inside.set()
        try:
            self.body(self)
        finally:
            self.left = time.monotonic()
        return True

    def finished(self, result):
        self.seen = [sip.isdeleted(layer) for layer in self.layers]

    def start(self, *layers):
        self.layers = layers
        self.thread.start()
        assert self.inside.wait(5)
        return self

    def end(self):
        """The event loop goes round after run()."""
        self.thread.join(5)
        if self.state == RUNNING:
            self.state = TERMINATED if self.canceled else COMPLETE
            self.finished(not self.canceled)

    def isCanceled(self):
        return self.canceled

    def canCancel(self):
        return True

    def cancel(self):
        self.canceled = True
        if self.state == QUEUED or (self.state == RUNNING and self.ended):  # as QGIS: finished() at once
            self.state = TERMINATED
            self.finished(False)

    def status(self):
        return self.state

    def description(self):
        return "FilterMate: filter"

    def dependentLayers(self):
        return [self.source] if self.source is not None else []


class Tasks(list):
    """QgsTaskManager.tasks(). QGIS owns its tasks, not their Python objects: a weak reference stands for a task nothing
    else in Python holds, and is left out once Python dropped it."""

    def __iter__(self):
        entries = (entry() if isinstance(entry, weakref.ref) else entry for entry in super().__iter__())
        return iter([task for task in entries if task is not None])


@pytest.fixture
def world(monkeypatch):
    """The slots of the app as it connects them, on the real services; ``world.tasks``: the task manager."""
    tree = ast.parse((ROOT / "filter_mate_app.py").read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    wanted = ("_connect_layer_store_slots", "_disconnect_layer_store_slots", "_on_layers_will_be_removed",
              "_handle_remove_all_layers", "_safe_cancel_all_tasks")
    namespace = {"logger": logging.getLogger(__name__)}
    exec(compile(ast.Module(body=[node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in wanted],
                            type_ignores=[]), "filter_mate_app.py", "exec"), namespace)
    app = type("App", (), {name: namespace[name] for name in wanted if name in namespace})()
    service = tms.TaskManagementService()
    app._get_task_management_service = lambda: service
    app._get_layer_lifecycle_service = lambda: layer_lifecycle_service.LayerLifecycleService()
    app._stop_pending_layer_additions, app._on_layers_added = MagicMock(), MagicMock()
    app.dockwidget, app.PROJECT_LAYERS, app.dispatched = None, {}, []

    def manage_task(name, data=None):
        app.dispatched.append(name)
        if name == "remove_all_layers":
            app._handle_remove_all_layers()

    app.manage_task = manage_task
    app.slots = {}
    store = SimpleNamespace(**{name: SimpleNamespace(connect=lambda slot, name=name: app.slots.update({name: slot}))
                               for name in ("layersAdded", "layersWillBeRemoved", "allLayersRemoved")})
    app._connect_layer_store_slots(store)

    tasks = Tasks()
    monkeypatch.setattr(tms, "QgsApplication", SimpleNamespace(taskManager=lambda: SimpleNamespace(tasks=lambda: list(tasks))))
    monkeypatch.setattr(tms, "QgsTask", SimpleNamespace(TaskStatus=Status))
    monkeypatch.setattr(tms, "sip", sip)
    monkeypatch.setattr(tms, "QObject", QtCore.QObject, raising=False)
    monkeypatch.setattr(tms, "WORKERS_LEAVE_SECONDS", 5.0, raising=False)
    monkeypatch.setattr(tms, "_kept_layers", [], raising=False)

    def project(*layers):
        made = Project(app, tasks, *layers)
        monkeypatch.setattr(tms, "QgsProject", SimpleNamespace(instance=lambda: made), raising=False)
        return made

    return SimpleNamespace(app=app, tasks=tasks, project=project, service=service)


class Read(Task):
    """A read of the dock (async_query.SnapshotQueryTask): it calls no layer, and holds its lock while QGIS reads the
    project in its thread, no longer."""

    calls_project_layers, reads_the_project = False, True

    def run(self):
        self.inside.set()
        self.body(self)
        self.left = time.monotonic()
        return True

    def finished(self, result):
        pass


def _calls_its_layer_until_canceled(layer, errors, after=0.15):
    def body(task):
        until = None
        while until is None or time.monotonic() < until:
            try:
                layer.subsetString()
            except RuntimeError as error:
                errors.append(str(error))
                return
            if until is None and task.isCanceled():
                until = time.monotonic() + after  # the calls left before the next check of the flag
    return body


def test_a_cleared_project_waits_for_the_worker_that_calls_its_layer(world):
    """Red before: clear() deleted the layer 150 ms before the worker stopped calling it."""
    layer, errors = Layer("zones"), []
    task = Task(_calls_its_layer_until_canceled(layer, errors)).start(layer)
    world.tasks.append(task)

    world.project(layer).clear()

    assert task.isCanceled()
    assert task.left is not None and not errors
    task.end()
    assert task.seen == [True]  # finished() finds the layer deleted, as before


def test_a_cleared_project_waits_for_the_worker_that_reads_it_and_no_longer(world):
    """2026-12-28: before QGIS 4.3 the variables of the project are read in the worker as the iterator that evaluates a
    calculated field is made (the reads of n° 349 waited for were those of the filters)."""
    layer = Layer("zones")
    project, seen, over = world.project(layer), [], threading.Event()

    def body(task):
        with task._run_lock:  # the iterator is made
            time.sleep(0.15)
            seen.append(dict(project.layers))
        over.wait(5)  # the features are read: from its source alone
    task = Read(body)
    task._run_lock = threading.Lock()
    world.tasks.append(task.start(layer))
    while not task._run_lock.locked():
        time.sleep(0.001)

    project.clear()

    assert task.isCanceled() and task.left is None
    assert seen == [{"zones": layer}], "the project was cleared as the worker read it"
    over.set()
    task.end()


def test_the_wait_is_bounded_and_the_layer_kept_until_the_worker_ends(world, monkeypatch):
    monkeypatch.setattr(tms, "WORKERS_LEAVE_SECONDS", 0.2, raising=False)
    layer, errors = Layer("zones"), []
    task = Task(_calls_its_layer_until_canceled(layer, errors, after=0.8)).start(layer)
    world.tasks.append(task)

    started = time.monotonic()
    world.app._safe_cancel_all_tasks(wait=True)  # aboutToBeCleared
    world.project(layer).clear()
    waited = time.monotonic() - started

    assert 0.2 <= waited < 0.39, waited  # once for the project, not once for each of its announcements
    assert task.left is None and not sip.isdeleted(layer)
    task.end()
    assert not errors
    assert task.seen == [True] and sip.isdeleted(layer)


def test_a_removed_source_ends_its_filter_and_waits_for_it(world):
    source, other, errors = Layer("zones"), Layer("roads"), []
    task = Task(_calls_its_layer_until_canceled(source, errors), source=source).start(source, other)
    world.tasks.append(task)

    world.project(source, other).remove("zones")

    assert task.isCanceled() and task.left is not None and not errors
    # QGIS canceled it too, once run() was over: finished() came before the end of the removal, which still needs the layer
    assert task.seen == [False, False]
    assert sip.isdeleted(source) and not sip.isdeleted(other)


def test_a_removed_target_leaves_the_filter_run(world):
    """2026-10-17: a target removed during the task is left out, the other targets are filtered."""
    source, target, errors, stop = Layer("zones"), Layer("roads"), [], threading.Event()

    def body(task):
        while not stop.is_set():
            try:
                target.subsetString()
            except RuntimeError as error:
                errors.append(str(error))
                return

    task = Task(body, source=source).start(source, target)
    world.tasks.append(task)

    project = world.project(source, target)
    project.remove("roads")
    time.sleep(0.05)

    assert not task.isCanceled() and task.left is None and project.mapLayer("roads") is None
    stop.set()
    task.end()
    assert not errors
    assert task.seen == [False, True]
    assert world.app.dispatched == ["remove_layers"]


def test_a_layer_two_tasks_may_call_lives_until_the_second_ends(world):
    layer, stop = Layer("roads"), threading.Event()
    first, second = (Task(lambda task: stop.wait(5)).start(layer) for _ in range(2))
    world.tasks.extend([first, second])

    world.project(layer).remove("roads")
    stop.set()
    first.end()
    assert not sip.isdeleted(layer)
    second.end()
    assert sip.isdeleted(layer)


@pytest.mark.parametrize("at_work", [False, True])
def test_a_task_the_next_one_replaces_still_keeps_its_layer(world, at_work):
    """2026-12-29, two layers removed one by one: the task of the second takes the place of the first in the app, the
    only one that held it in Python. Dropped with its keeper, at once or as its run() ended, it deleted the layer, in the
    middle of its removal in the first case, and its finished() never came."""
    layer, stop, held = Layer("roads"), threading.Event(), {}
    if not at_work:
        stop.set()  # run() is over and QGIS has not told it yet
    held["remove_layers"] = Task(lambda task: stop.wait(5)).start(layer)
    if not at_work:
        held["remove_layers"].thread.join(5)
    first = weakref.ref(held["remove_layers"])
    world.tasks.append(first)

    def manage_task(name, data=None):
        held[name] = Task()
        gc.collect()

    world.app.manage_task = manage_task
    world.project(layer).remove("roads")

    assert not sip.isdeleted(layer)
    worker = first().thread
    stop.set()
    worker.join(5)
    gc.collect()
    assert first() is not None and not sip.isdeleted(layer)
    first().end()
    gc.collect()
    assert sip.isdeleted(layer) and first() is None  # nothing is held any more


def test_a_layer_taken_back_or_lent_is_not_deleted(world):
    taken, lent, stop = Layer("taken"), Layer("lent"), threading.Event()
    task = Task(lambda task: stop.wait(5)).start(taken, lent)
    world.tasks.append(task)
    project = world.project(taken, lent)
    lent.setParent(None)  # addMapLayer(layer, takeOwnership=False)

    world.app.slots["layersWillBeRemoved"](["taken", "lent"])  # QgsProject.takeMapLayer announces it the same way
    taken.setParent(None)
    project.layers.clear()
    stop.set()
    task.end()
    assert task.seen == [False, False]


def test_a_task_canceled_before_its_start_never_runs(world):
    ran = []
    task = Task(lambda task: ran.append(1))
    world.tasks.append(task)
    task.layers = ()
    world.project(Layer("zones")).clear()
    assert task.run() is False and ran == []


def test_without_a_running_task_the_project_deletes_its_layers_itself(world):
    layer = Layer("zones")
    over = Task()
    over.layers, over.state = (), COMPLETE
    world.tasks.extend([over, SimpleNamespace(status=lambda: RUNNING, canCancel=lambda: False, cancel=None,
                                              description=lambda: "Buffer", dependentLayers=lambda: [])])  # of QGIS
    project = world.project(layer)
    started = time.monotonic()
    project.clear()
    assert sip.isdeleted(layer) and time.monotonic() - started < 0.5


def _plugin(monkeypatch, *signals):
    """filter_mate.py's connections to a project that has ``signals``; the plugin and its project."""
    connected = {}

    def signal(name):
        return SimpleNamespace(connect=lambda slot: connected.setdefault(name, []).append(slot),
                               disconnect=lambda slot: connected[name].remove(slot))

    project = SimpleNamespace(connected=connected, **{name: signal(name) for name in signals})
    iface = SimpleNamespace(projectRead=signal("projectRead"), newProjectCreated=signal("newProjectCreated"))
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", SimpleNamespace(instance=lambda: project))
    for name in ("fm_n833", "fm_n833.config", "fm_n833.config.config"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
        sys.modules[name].__path__ = []
    sys.modules["fm_n833.config.config"].ENV_VARS = {}
    tree = ast.parse((ROOT / "filter_mate.py").read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMate")
    names = ("_connect_auto_activation_signals", "_disconnect_auto_activation_signals")
    namespace = {"logger": MagicMock(), "weakref": weakref, "__package__": "fm_n833", "__name__": "fm_n833.filter_mate"}
    exec(compile(ast.Module(body=[node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names],
                            type_ignores=[]), "filter_mate.py", "exec"), namespace)
    plugin = type("Plugin", (), {name: namespace[name] for name in names})()
    plugin.iface, plugin.app, plugin._auto_activation_signals_connected = iface, MagicMock(), False
    return plugin, project


def test_the_workers_leave_before_the_project_is_emptied(monkeypatch):
    """A worker that reads features builds the variables of the project, which clear() drops before allLayersRemoved."""
    plugin, project = _plugin(monkeypatch, "layersAdded", "cleared", "aboutToBeCleared")
    plugin._connect_auto_activation_signals()
    (slot,) = project.connected["aboutToBeCleared"]
    slot()
    plugin.app._safe_cancel_all_tasks.assert_called_once_with(wait=True)
    plugin.app = None  # unloaded, or not built yet
    slot()
    plugin._disconnect_auto_activation_signals()
    assert project.connected["aboutToBeCleared"] == project.connected["cleared"] == []


def test_a_qgis_without_that_signal_is_connected_to_the_others(monkeypatch):
    plugin, project = _plugin(monkeypatch, "layersAdded", "cleared")  # QGIS 3.22 to 3.32
    plugin._connect_auto_activation_signals()
    plugin._disconnect_auto_activation_signals()
    assert not plugin._auto_activation_signals_connected and project.connected["cleared"] == []


@pytest.mark.parametrize("path, name", [("filter_task.py", "FilterEngineTask"),
                                        ("layer_management_task.py", "LayersManagementEngineTask")])
def test_the_tasks_that_call_project_layers_say_so(path, name):
    tree = ast.parse((ROOT / "core" / "tasks" / path).read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)
    assert [node.id for node in cls.decorator_list if isinstance(node, ast.Name)] == ["calls_project_layers"]
    assert {"run", "finished"} <= {node.name for node in cls.body if isinstance(node, ast.FunctionDef)}


@pytest.mark.parametrize("subset", ["", '"id" > 5'])
def test_the_source_left_as_it_is_is_not_called_for_the_log(subset):
    from core.services.source_layer_filter_executor import FilterExecutionContext, SourceLayerFilterExecutor
    context = FilterExecutionContext(task_parameters={}, source_layer=object(), param_source_old_subset=subset,
                                     primary_key_name="id")
    executor = SourceLayerFilterExecutor()
    assert executor._execute_all_features_mode(context).expression == subset
    assert executor._execute_field_based_mode(context, "drop_ID", {"has_geometric_filtering": True}).expression == subset
