# -*- coding: utf-8 -*-
"""
Task Management Service for FilterMate v4.0

Manages asynchronous task lifecycle:
- Safe task cancellation
- Queue processing for add_layers operations
- Layer-specific task cancellation
- Task termination handling

This service extracts task management logic from the FilterMateApp god class.

Author: FilterMate Team
Date: January 2026
"""
from typing import Any, Callable, Dict, List, Optional
from dataclasses import dataclass
import functools
import logging
import threading
import time

try:
    from qgis.core import QgsApplication, QgsProject, QgsTask
    from qgis.PyQt.QtCore import QObject
    try:
        import sip
    except ImportError:
        from PyQt6 import sip
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False
    sip = None
    QgsTask = Any

logger = logging.getLogger('FilterMate.TaskManagementService')

# Root package of the plugin ('filter_mate' once installed): every FilterMate task
# class is defined under it, whatever the (translated) description of the task.
_PLUGIN_PACKAGE = __name__.split('.')[0]

# 2026-10-17: a FilterEngineTask is canceled too. It was left running: its protections
# (panel in "filtering" state, current-layer combo box blocked) were lifted on
# taskCompleted only, and its cancel() dropped PostgreSQL views on the main thread.
# A canceled filter task now ends its protection however it ends, and its cancel()
# only raises the flag (the worker cleans up).

# 2026-12-28: the longest the main thread waits for the canceled tasks to leave the layers QGIS is about to
# delete. A worker inside a long query of its database is not waited for further: its layers are kept for it.
WORKERS_LEAVE_SECONDS = 3.0

# 2026-12-29: the tasks QGIS has not said over yet, {id(task): task} (hold_until_over).
_held_tasks: Dict[int, Any] = {}


def hold_until_over(task: Any) -> None:
    """Hold the Python object of ``task`` until QGIS says it is over (after its finished()).

    2026-12-29: QGIS holds the C++ task only, and the app forgets a task when the next one of its kind starts. Its Python
    object went then, and with it its finished(), its run() if it was still queued, and the layers kept for it: deleted
    while QGIS was removing them, which killed it.
    """
    key = id(task)
    if key not in _held_tasks:
        _held_tasks[key] = task
        for over in (task.taskCompleted, task.taskTerminated):
            over.connect(lambda: _held_tasks.pop(key, None))


def calls_project_layers(cls):
    """Class decorator of a task whose run() calls layers of the project.

    2026-12-28: a project cleared during a filter deleted, on the main thread, the layer the worker was calling, and
    QGIS died; asking whether a layer is deleted before calling it leaves the same window. run() now holds a lock the
    main thread waits for once the task is canceled (safe_cancel_all_tasks), and the layers removed from the project
    before the end of the task live until finished() (keep_layers_of_running_tasks).
    """
    run, finished = cls.run, cls.finished

    @functools.wraps(run)
    def run_with_lock(self):
        with _run_lock(self):
            # canceled between its start and here: the main thread took the lock first, and waits no more
            return False if self.isCanceled() else run(self)

    @functools.wraps(finished)
    def finished_after_release(self, result):
        try:
            _delete_kept_layers(self)  # what follows finds them deleted, as after any removal
        finally:
            finished(self, result)

    cls.run, cls.finished = run_with_lock, finished_after_release
    cls.calls_project_layers = True
    return cls


def _run_lock(task: Any) -> Any:
    """The lock ``task`` holds while its run() goes on (setdefault: the same one for both threads)."""
    return task.__dict__.setdefault('_run_lock', threading.Lock())


def _delete_kept_layers(task: Any) -> None:
    """Delete the layers kept for ``task`` alone (main thread, its run() is over)."""
    for keeper, users in task.__dict__.pop('_kept_layers', []):
        users.discard(id(task))
        if users:
            continue
        project = QgsProject.instance()
        for layer in keeper.children():  # one taken back meanwhile (takeMapLayer) is no longer a child
            if project.mapLayer(layer.id()) is layer:
                # Its removal is not over: QGIS cancels the tasks of the layer from the same signal, and cancel()
                # calls finished() at once when run() has just ended. Given back, QGIS deletes it itself.
                layer.setParent(project.layerStore())
            else:
                sip.delete(layer)


def _unfinished_layer_tasks(mark: str = 'calls_project_layers') -> List[Any]:
    """The tasks calling layers of the project that are queued or running; with ``reads_the_project`` those that hold
    their lock while QGIS reads the project itself in the worker (async_query.SnapshotQueryTask)."""
    over = (QgsTask.TaskStatus.Complete, QgsTask.TaskStatus.Terminated)
    return [task for task in QgsApplication.taskManager().tasks()
            if getattr(task, mark, False) and task.status() not in over]


def _wait_for_workers(tasks: List[Any]) -> None:
    """Wait until the run() of every canceled task is left, WORKERS_LEAVE_SECONDS at most for all of them.

    A task that outlasted the wait is not waited for again: QGIS announces a cleared project twice.
    Not QgsTask.waitForFinished: it waits for ever for a task never started and calls finished() from here. Nor
    status(): a task whose run() is over still says Running until the event loop goes round.
    """
    started = time.monotonic()
    tasks = [task for task in tasks if not getattr(task, '_outlasted_the_wait', False)]
    for task in tasks:
        lock = _run_lock(task)
        if lock.acquire(timeout=max(0.0, started + WORKERS_LEAVE_SECONDS - time.monotonic())):
            lock.release()
        else:
            task._outlasted_the_wait = True
            logger.warning(f"'{task.description()}' still runs {WORKERS_LEAVE_SECONDS:g} s after its cancellation: "
                           + ("its layers are kept until it ends" if getattr(task, 'calls_project_layers', False)
                              else "it reads a copy of its layer, the project does not wait for it any longer"))
    if tasks:
        logger.info(f"{len(tasks)} canceled task(s) waited for: {(time.monotonic() - started) * 1000:.0f} ms")


def is_filtermate_task(task: Any) -> bool:
    """True for a task started by FilterMate: a task class of the plugin, or a
    description starting with "FilterMate" (raster / point cloud tasks)."""
    module = type(task).__module__ or ''
    if module == _PLUGIN_PACKAGE or module.startswith(_PLUGIN_PACKAGE + '.'):
        return True
    try:
        return str(task.description()).startswith('FilterMate')
    except (RuntimeError, AttributeError):
        return False


@dataclass
class TaskManagementConfig:
    """Configuration for task management operations."""
    max_queue_size: int = 50
    retry_delay_ms: int = 500
    processing_flag_timeout_ms: int = 5000


class TaskManagementService:
    """
    Service for managing asynchronous tasks in FilterMate.

    Responsibilities:
    - Cancel all tasks safely
    - Cancel layer-specific tasks
    - Process add_layers queue
    - Handle task termination recovery

    This service maintains task state and provides safe operations
    for concurrent task management.
    """

    def __init__(self, config: Optional[TaskManagementConfig] = None):
        """
        Initialize the task management service.

        Args:
            config: Optional configuration for task operations
        """
        self.config = config or TaskManagementConfig()
        self._add_layers_queue: List[List[Any]] = []
        self._processing_queue = False
        self._pending_add_layers_tasks = 0

    def safe_cancel_all_tasks(self, keep_exports: bool = False, wait: bool = False) -> None:
        """
        Safely cancel all FilterMate tasks in the task manager.

        Cancels tasks individually instead of using cancelAll() to avoid
        Windows access violations during project transitions. Tasks of QGIS
        (Processing in the background) and of other plugins are left alone:
        a project change or the plugin unload is no reason to stop them.

        Args:
            keep_exports: Leave a running export alone (F5, force_reload_layers).
            wait: Wait until the canceled tasks have left the project and its layers (QGIS is about to
                delete them), WORKERS_LEAVE_SECONDS at most.
        """
        try:
            task_manager = QgsApplication.taskManager()
            if not task_manager:
                return

            # tasks(), not task(i) for i < count(): task() takes a task id, not an index
            for task in reversed(list(task_manager.tasks())):
                try:
                    if keep_exports and getattr(task, 'task_action', None) == 'export':
                        continue  # 2026-10-17: F5 reloads the layers; a running export goes on
                    if task and is_filtermate_task(task) and task.canCancel():
                        task.cancel()
                except RuntimeError as e:  # task deleted meanwhile: the others are still canceled
                    logger.debug(f"Task not canceled: {e}")

            if wait:
                _wait_for_workers(_unfinished_layer_tasks('reads_the_project') + _unfinished_layer_tasks())

        except Exception as e:
            logger.warning(f"Could not cancel tasks: {e}")

    def keep_layers_of_running_tasks(self, layer_ids: List[str]) -> None:
        """QGIS is about to delete these layers: they leave the project now, and are deleted once no task calls them.

        Called from layersWillBeRemoved: the store deletes only the layers it is still the parent of. The tasks of a
        removed source, which QGIS cancels right after this signal, are canceled and waited for here; one that only
        filters a removed layer goes on with its other targets (2026-10-17) and finds this one deleted in finished().

        Args:
            layer_ids: The ids of the layers about to be removed
        """
        try:
            leaving = [task for task in _unfinished_layer_tasks() if not task.isCanceled()
                       and any(layer.id() in layer_ids for layer in task.dependentLayers())]
            for task in leaving:
                task.cancel()
            _wait_for_workers(leaving)

            tasks = _unfinished_layer_tasks()  # without the queued ones, over as soon as they are canceled
            if not tasks:
                return
            keeper = QObject()
            kept = (keeper, {id(task) for task in tasks})
            for task in tasks:
                hold_until_over(task)
                # On the task: its finished() finds it there, also when the plugin was reloaded since its start
                task.__dict__.setdefault('_kept_layers', []).append(kept)
            project = QgsProject.instance()
            for layer in [project.mapLayer(layer_id) for layer_id in layer_ids]:
                if layer is not None and layer.parent() is project.layerStore():  # not a layer lent to the project
                    layer.setParent(keeper)
        except Exception as e:  # catch-all safety net: a slot of QGIS, the removal goes on
            logger.warning(f"Could not keep the removed layers for the running tasks: {e}")

    def keep_layers_after_unload(self) -> None:
        """The plugin goes while tasks it canceled still run: the layers removed until they end are kept for them.

        2026-12-29: a worker inside a long query of its database leaves run() long after its cancellation, and the slots
        of the app are released by then: a layer removed was deleted under it. This slot goes at the first removal
        once they are over.
        """
        if not _unfinished_layer_tasks():
            return
        project = QgsProject.instance()

        def keep(layer_ids):
            if _unfinished_layer_tasks():
                self.keep_layers_of_running_tasks(layer_ids)
            else:
                project.layersWillBeRemoved.disconnect(keep)

        project.layersWillBeRemoved.connect(keep)

    def cancel_layer_tasks(
        self,
        layer_id: str,
        dockwidget: Any
    ) -> None:
        """
        Cancel all running tasks for a specific layer.

        CRASH FIX: Must be called before modifying layer variables to prevent
        race conditions where background tasks iterate features while main
        thread modifies layer state.

        Args:
            layer_id: The ID of the layer whose tasks should be cancelled
            dockwidget: Dockwidget instance containing widgets with tasks
        """
        try:
            if not dockwidget:
                return

            exploring_widget = dockwidget.widgets.get("EXPLORING", {})
            for widget_key in ["SINGLE_SELECTION_FEATURES", "MULTIPLE_SELECTION_FEATURES"]:
                widget_data = exploring_widget.get(widget_key, {})
                widget = widget_data.get("WIDGET")
                if widget and hasattr(widget, 'tasks'):
                    for task_type in widget.tasks:
                        if layer_id in widget.tasks[task_type]:
                            task = widget.tasks[task_type][layer_id]
                            if isinstance(task, QgsTask) and not sip.isdeleted(task):
                                if task.status() in [QgsTask.TaskStatus.Running, QgsTask.TaskStatus.Queued]:
                                    logger.debug(f"Cancelling {task_type} task for layer {layer_id}")
                                    task.cancel()
        except Exception as e:
            logger.debug(f"cancel_layer_tasks: Error cancelling tasks: {e}")

    def enqueue_add_layers(self, layers: List[Any]) -> bool:
        """
        Add layers to the processing queue.

        Args:
            layers: List of layers to add

        Returns:
            True if enqueued successfully, False if queue full
        """
        if len(self._add_layers_queue) >= self.config.max_queue_size:
            logger.warning(f"Add layers queue is full ({self.config.max_queue_size}), dropping request")
            return False

        self._add_layers_queue.append(layers)
        logger.info(f"Enqueued add_layers operation (queue size: {len(self._add_layers_queue)})")
        return True

    def process_add_layers_queue(
        self,
        manage_task_callback: Callable[[str, List[Any]], None],
        queue: Optional[List[Any]] = None
    ) -> None:
        """
        Process queued add_layers operations.

        Processes the first queued operation from the queue.
        Called after a previous add_layers task completes.

        Args:
            manage_task_callback: Callback to trigger manage_task('add_layers', layers)
            queue: The queue to process (2026-10-17: FilterMateApp passes the
                one manage_task fills; this service's own queue otherwise)
        """
        pending = self._add_layers_queue if queue is None else queue

        # Prevent concurrent queue processing
        if self._processing_queue:
            logger.debug("Queue already being processed, skipping")
            return

        if not pending:
            logger.debug("Queue is empty, nothing to process")
            return

        self._processing_queue = True

        try:
            # Get first queued operation
            queued_layers = pending.pop(0)
            logger.info(f"Processing queued add_layers operation with {len(queued_layers) if queued_layers else 0} layers (queue size: {len(pending)})")

            # Process via callback (which will increment _pending_add_layers_tasks)
            manage_task_callback('add_layers', queued_layers)

        except Exception as e:
            logger.error(f"Error processing add_layers queue: {e}")
            import traceback
            logger.debug(traceback.format_exc())
        finally:
            self._processing_queue = False

    def increment_pending_tasks(self) -> None:
        """Increment counter for pending add_layers tasks."""
        self._pending_add_layers_tasks += 1
        logger.debug(f"Pending add_layers tasks: {self._pending_add_layers_tasks}")

    def decrement_pending_tasks(self) -> int:
        """
        Decrement counter for pending add_layers tasks.

        Returns:
            Remaining pending tasks count
        """
        if self._pending_add_layers_tasks > 0:
            self._pending_add_layers_tasks -= 1
        logger.debug(f"Pending add_layers tasks: {self._pending_add_layers_tasks}")
        return self._pending_add_layers_tasks

    def get_pending_tasks_count(self) -> int:
        """Get number of pending add_layers tasks."""
        return self._pending_add_layers_tasks

    def get_queue_size(self) -> int:
        """Get current size of add_layers queue."""
        return len(self._add_layers_queue)

    def clear_queue(self) -> None:
        """Clear all queued add_layers operations."""
        size = len(self._add_layers_queue)
        self._add_layers_queue.clear()
        self._processing_queue = False
        if size > 0:
            logger.info(f"Cleared {size} queued add_layers operations")

    def reset_counters(self) -> None:
        """Reset all task counters."""
        self._pending_add_layers_tasks = 0
        logger.debug("Reset task counters")
