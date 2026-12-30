"""Cancellable reads from a layer snapshot; delivery always runs on the GUI thread."""
import builtins
import logging
import threading
import time
from contextlib import nullcontext
from functools import partial

from qgis.core import QgsFeedback, QgsTask, QgsVectorLayerFeatureSource

try:
    from ...filtermate_core.domain.layer_facts import canceled_with
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import canceled_with

logger = logging.getLogger(__name__)


_GROUPS = getattr(builtins, 'BaseExceptionGroup', ())  # several errors raised as one, since Python 3.11


class UnsafeExpressionError(ValueError):
    """A source expression would access live project objects from a worker."""


class UnsafeVirtualFieldError(UnsafeExpressionError):
    """A virtual field the request evaluates would access live project objects from a worker."""


def _task_flags():
    """Cancellable, closed without a prompt and hidden from the task bar where the QGIS version allows.

    CancelWithoutPrompt keeps a pending read from blocking the QGIS exit
    dialog; Hidden (QGIS 3.26+) keeps keystroke reads out of the task bar:
    the dock shows its own loading state.
    """
    flags = QgsTask.Flag.CanCancel
    for name in ('CancelWithoutPrompt', 'Hidden'):
        flag = getattr(QgsTask.Flag, name, None)
        if flag is not None:
            flags = flags | flag
    return flags


def task_source(layer, make=None, lasting=False):
    """The source a task reads the features of ``layer`` from, made where the layer lives; for a layer whose query or
    subset may look into a memory layer of the project, main_thread_reads.worker_source; for one with calculated fields,
    a ``_CalculatedSource``.

    Args:
        make: Makes it: QgsVectorLayerFeatureSource by default.
        lasting: Whether its calculated fields are read more than CALCULATED_READINGS times: until it is released.
    """
    make, fields, calculated = make or QgsVectorLayerFeatureSource, layer.fields(), calculated_fields(layer)
    return _CalculatedSource(layer, make, fields, calculated, lasting) if calculated else _one_source([layer], make)


def calculated_fields(layer):
    """The names of the fields QGIS evaluates to read ``layer``: the calculated ones and, when it is joined by one of them,
    those the provider does not hold: to read a field of a join, it evaluates the one the join goes by."""
    fields = layer.fields()
    calculated = {fields.at(index).name() for index in range(len(fields))
                  if isinstance(layer.expressionField(index), str) and layer.expressionField(index)}
    if calculated and any(join.targetFieldName() in calculated for join in layer.vectorJoins()):
        calculated |= set(fields.names()) - set(layer.dataProvider().fields().names())
    return calculated


def _one_source(held, make):
    """A source of the layer ``held``, unless it was let go of since: it may be deleted."""
    if not held:
        raise RuntimeError('No more source of this layer')
    layer, = held
    source = make(layer)
    if layer.providerType() not in ('virtual', 'memory'):
        return source
    from . import main_thread_reads  # it reads this module
    return main_thread_reads.worker_source(source, layer)


class _CalculatedSource:
    """A source of the features of a layer that has calculated fields, for any thread to read.

    QGIS 4.3 and 4.4 crash when two readings evaluate these fields from one source: each reading has its own, taken with
    the first one (layer_reading._Sources). 2026-12-28: the panels were the first to have a task read them again, when a
    GeoPackage gives nothing (long_reads.read_in), and this thread after the task (« Several » of EXPLORING).
    """

    def __init__(self, layer, make, fields, calculated, lasting):
        from ...infrastructure.utils.layer_reading import _Sources
        self._fields, self._calculated, self._unsafe = fields, calculated, unsafe_virtual_fields(layer)
        self._held = [layer]  # for one more source: this object is not in it, nothing would let go of the two
        self._sources = _Sources(partial(_one_source, self._held, make), True)
        if not lasting:
            self.release()

    def release(self):
        """The layer may be deleted from now on: no more source is made of it."""
        self._held.clear()

    def one(self, request, in_a_worker=False):
        """The source ``request`` is for, and whether it evaluates a calculated field.

        Raises:
            UnsafeVirtualFieldError: ``in_a_worker``, and it evaluates one that a worker cannot (unsafe_virtual_fields).
        """
        if in_a_worker and request_reads_fields(request, self._unsafe, self._fields):
            raise UnsafeVirtualFieldError('Unsafe virtual field expression')
        calculated = request_reads_fields(request, self._calculated, self._fields)
        return self._sources.one(calculated), calculated

    def getFeatures(self, request):  # noqa: N802 - QGIS name
        return self.one(request)[0].getFeatures(request)


def _without_traces(error):
    """``error``, with no frame left: its own trace, and those of the errors it was raised from or while handling. The
    frames hold what was being read. Kept by a task until finished(), QGIS closed it on the thread of the interface; kept
    by a read in slices, with the read itself, it stayed open until Python looked for what nothing reaches any more."""
    seen, left = set(), [error]
    while left:
        one = left.pop()
        if one is None or id(one) in seen:
            continue
        seen.add(id(one))
        # Not ``one.__traceback__ = None``: an error may be a frozen dataclass. Nor its own ``with_traceback``: it may
        # have written another
        BaseException.with_traceback(one, None)
        left += [one.__cause__, one.__context__]
        if isinstance(one, _GROUPS):
            left += one.exceptions
    return error


class SnapshotQueryTask(QgsTask):
    """Run a read against an independent snapshot, never against the live layer."""

    REQUEST_TIMEOUT_MS = 30000
    WFS_EXPRESSION_TIMEOUT_MS = 120000
    reads_the_project = True  # while it holds its _run_lock (features)

    def __init__(self, description, layer, compute, deliver):
        super().__init__(description, _task_flags())
        self._run_lock = threading.Lock()
        self._provider_key = layer.providerType().lower()
        self.source = task_source(layer, lasting=True)
        self.feedback = QgsFeedback()
        self.compute = compute
        self.deliver = deliver
        # Called once, last, from finished(): the read lets go of its UI state there (see submit_query).
        self.on_settled = None
        # Called once each after on_settled (see when_settled); None once the read has settled.
        self._followers = []
        self.result = None
        self.error = None
        self.setDependentLayers([layer])

    def features(self, request, source=None):
        """Read with feedback, a provider timeout, and worker-owned iterator cleanup.

        Cancellation is cooperative: Python feedback cannot interrupt every
        blocked provider fetch, and some providers renew or ignore timeouts.
        Request a timeout and reject slow returns instead of presenting a
        potentially partial extent or selection as complete.

        Args:
            request: Left as it is: another read of it would be given up with this one, whose feedback it would hold.
            source: A source to read instead of the one of the layer (task_source).

        2026-12-28: before QGIS 4.3 the iterator that evaluates a calculated field reads the variables of the project as
        it is made, and only then: the lock is held for it, and the main thread clears no project under it
        (task_management_service.safe_cancel_all_tasks).
        """
        from qgis.core import QgsFeatureRequest
        if self.isCanceled():
            return
        source = self.source if source is None else source
        calculated = False
        if isinstance(source, _CalculatedSource):
            source, calculated = source.one(request, in_a_worker=True)
        request = QgsFeatureRequest(request)
        request.setFeedback(self.feedback)
        timeout = self.REQUEST_TIMEOUT_MS
        if self._provider_key == 'wfs' and request.filterExpression() is not None:
            # WFS request expressions can filter downloaded pages locally.
            # The first matching feature may require scanning the whole source.
            timeout = self.WFS_EXPRESSION_TIMEOUT_MS
        request.setTimeout(timeout)
        started = time.monotonic()
        with self._run_lock if calculated else nullcontext():
            if self.isCanceled():
                return
            iterator = source.getFeatures(request)
        try:
            for feature in iterator:
                if self.isCanceled():
                    return
                # A valid matching feature may arrive after a long client-side
                # expression scan. Its latency alone is not a provider timeout.
                yield feature
                started = time.monotonic()
            if not self.isCanceled() and time.monotonic() - started >= timeout / 1000 * 0.9:
                raise TimeoutError('Feature fetch timed out')
        finally:
            iterator.close()

    def own_source(self, layer):
        """``task_source``, in the task, for a layer it opened itself: since QGIS 4.3 the project is read to make it, and
        the main thread waits meanwhile (2026-12-30: a layer added or removed then crashed QGIS)."""
        from ...infrastructure.utils.layer_facts import project_is_read_with_a_layer, where_it_lives
        if self.isCanceled():
            raise RuntimeError('Canceled')
        return where_it_lives(task_source, layer) if project_is_read_with_a_layer() else task_source(layer)

    def when_settled(self, callback):
        """Call ``callback()`` once, from finished(), after the read let go of its UI state.

        For code that waits for a read (a Filter or an Identify clicked while
        the selection loads), instead of a function connected to taskCompleted
        / taskTerminated (see submit_query). Called whether the read completed,
        failed, was cancelled (running or still queued: QgsTask.cancel() then
        calls finished() before it returns) or replaced; at once if the read
        has already settled. Dropped once called.
        """
        if self._followers is None:
            callback()
        else:
            self._followers.append(callback)

    def cancel(self):
        self.feedback.cancel()
        if isinstance(self.source, _CalculatedSource):
            self.source.release()
        super().cancel()

    def run(self):
        try:
            if self.isCanceled():
                return False
            with canceled_with(self.isCanceled):
                self.result = self.compute(self)
            return not self.isCanceled()
        except Exception as exc:
            self.error = _without_traces(exc)  # what it holds goes here: a layer the task opened for itself
            return False

    def finished(self, success):
        try:
            if success and not self.isCanceled():
                self.deliver(self.result)
            elif self.error is not None and not self.isCanceled():
                logger.warning("Snapshot query failed (%s)", type(self.error).__name__)
        except Exception as exc:
            self.error = _without_traces(exc)  # its frames hold this task, or this read, and what it found
            logger.warning("Snapshot delivery failed (%s)", type(exc).__name__)
        finally:
            self.deliver = None
            self.compute = None
            if isinstance(getattr(self, 'source', None), _CalculatedSource):
                self.source.release()
            on_settled, self.on_settled = self.on_settled, None
            if on_settled is not None:
                try:
                    on_settled()
                except Exception as exc:  # a Python error must not escape a C++ virtual
                    logger.warning("Snapshot settlement failed (%s)", type(exc).__name__)
            followers, self._followers = self._followers, None
            for follower in followers or ():
                try:
                    follower()
                except Exception as exc:  # a Python error must not escape a C++ virtual
                    logger.warning("Snapshot follower failed (%s)", type(exc).__name__)


SLICE = 0.03  # seconds in a row a ``SlicedRead`` holds the thread of the interface
BETWEEN_SLICES = 5  # milliseconds left to QGIS after each: what the user does comes first, the screen is drawn


class SlicedRead:
    """A read of the live layer on the GUI thread, ``SLICE`` seconds at a time, for what only that thread can read: a
    joined field (its table is a layer too, read where the features are asked for), an aggregate, the project.

    What ``submit_query`` knows of a ``SnapshotQueryTask``; its ``compute(read)`` is a generator function, gone through a
    part at a time, whose return value is delivered.
    """

    finished, when_settled = SnapshotQueryTask.finished, SnapshotQueryTask.when_settled

    def __init__(self, layer, compute, deliver):
        self._layer, self.compute, self.deliver = layer, compute, deliver
        self.on_settled, self._followers = None, []
        self.result = self.error = self._steps = self._opening = self._turn = None
        self._cancelled = False

    def start(self):
        """Read from a next turn of the event loop on; a long file once a task had QGIS open it (`open_first`)."""
        from qgis.core import QgsApplication
        from ..modules.long_reads import long_file, open_first
        if long_file(self._layer) is None:
            self._later()
            return
        self._opening = SnapshotQueryTask('', self._layer, open_first, lambda _none: None)
        self._opening.on_settled = self._opened
        QgsApplication.taskManager().addTask(self._opening)

    def _opened(self):
        """Or not: this read tells what fails. No other task opens the file until this one reads it, or is given up."""
        self._turn = self._opening.result
        if self._followers is None:
            self._next_turn()
        self._later()

    def _next_turn(self):
        turn, self._turn = self._turn, None
        if turn is not None:
            turn()

    def _later(self):
        from qgis.PyQt.QtCore import QTimer
        self._opening = None
        QTimer.singleShot(BETWEEN_SLICES, lambda: self._advance())

    def isCanceled(self):  # noqa: N802 - as QgsTask
        return self._cancelled

    def features(self, request, source=None):
        try:
            return (self._layer if source is None else source).getFeatures(request)
        finally:
            self._next_turn()

    def _advance(self):
        if self._followers is None:
            return  # given up since
        until, success = time.monotonic() + SLICE, False
        try:
            if self._steps is None:
                self._steps = self.compute(self)
            while not self._cancelled and time.monotonic() < until:
                next(self._steps)
            if not self._cancelled:
                self._later()
                return
        except StopIteration as done:
            self.result, success = done.value, True
        except Exception as exc:
            self.error = _without_traces(exc)  # its frames hold the read, which holds the error: the file stayed open
        self._end(success)

    def _end(self, success):
        """Nothing is held of the layer any more: a file, a database written by QGIS would wait for its iterator."""
        self._steps = self._layer = None
        self._next_turn()
        self.finished(success)

    def cancel(self):
        if self._cancelled or self._followers is None:
            return
        self._cancelled = True
        if self._opening is not None:
            self._opening.cancel()
        try:
            if self._steps is not None:
                self._steps.close()
        except ValueError:  # cancelled by what it evaluates: ``_advance`` ends it
            return
        self._end(False)


def collect_extent(task, request):
    """Return the exact extent, including points, without a preliminary count."""
    return extent_of(task.features(request))


def extent_of(features):
    """The extent of ``features``, None when none of them has a geometry."""
    from qgis.core import QgsRectangle
    extent = None
    for feature in features:
        if feature.hasGeometry() and not feature.geometry().isEmpty():
            bbox = feature.geometry().boundingBox()
            if extent is None:
                extent = QgsRectangle(bbox)
            else:
                extent.combineExtentWith(bbox)
    return extent


class QuerySlot:
    """Own one generation of a UI read, cancelling the previous one."""

    def __init__(self):
        self.generation = 0
        self.task = None
        self.loading = None

    def cancel(self, *args, reset_loading=True):
        self.generation += 1
        if self.task is not None:
            self.task.cancel()
            self.task = None
        if self.loading is not None and reset_loading:
            try:
                self.loading(False)
            except RuntimeError:
                pass
            self.loading = None

    def replace(self, task, keep_loading=False):
        self.cancel(reset_loading=not keep_loading)
        self.task = task
        return self.generation

    def accepts(self, generation):
        return self.generation == generation


_WATCHER_CLASS = None


def _watcher(on_change):
    """A QObject whose slot ``changed`` calls ``on_change``: deleting it drops every connection made to it."""
    global _WATCHER_CLASS
    if _WATCHER_CLASS is None:
        from qgis.PyQt.QtCore import QObject, pyqtSlot

        class ReadWatcher(QObject):
            def __init__(self, callback):
                super().__init__()
                self._callback = callback

            @pyqtSlot()
            def changed(self):
                callback = self._callback
                if callback is not None:
                    callback()

        _WATCHER_CLASS = ReadWatcher
    return _WATCHER_CLASS(on_change)


# What gives a read up: the layer goes, or is no longer the one that was asked for
GIVEN_UP_BY = ('willBeDeleted', 'subsetStringChanged', 'dataChanged', 'geometryChanged', 'updatedFields', 'crsChanged',
               'dataSourceChanged')


def submit_query(owner, attribute, layer, description, compute, deliver, loading=None, dependencies=None,
                 quiet=False, in_slices=False, given_up_by=GIVEN_UP_BY):
    """Submit a guarded read, bound to the owner and layer lifetimes.

    `loading` receives False on success, error or cancellation, but an older
    generation can never clear the loading state of a newer request.
    `dependencies`: the layers whose change gives the read up, `layer` by
    default. None at all: what it reads is no state of `layer` (the total of its
    file, without its filter), which may change or go before the end.
    `quiet`: a failure is not told to the user, who was told of it already.
    `in_slices`: read on this thread, a part at a time (`SlicedRead`): `compute` is a generator function. Another layer of
    its file gives it up too, as QGIS is about to write in it.
    `given_up_by`: the signals of a layer that give the read up.
    """
    from qgis.core import QgsApplication
    from .source_capability_probe import is_remote_layer
    slot = getattr(owner, attribute, None)
    if slot is None:
        slot = QuerySlot()
        setattr(owner, attribute, slot)
        destroyed = getattr(owner, 'destroyed', None)
        if destroyed is not None:
            destroyed.connect(slot.cancel)
    fingerprint = (layer.id(), layer.source(), layer.subsetString())
    title, remote = layer.name(), is_remote_layer(layer)  # for a failure: the layer may be gone by then

    def complete(result):
        if not slot.accepts(generation):
            return
        try:
            if dependent_layers and fingerprint != (layer.id(), layer.source(), layer.subsetString()):
                return
            deliver(result)
        except RuntimeError:
            # The C++ owner / layer may have been destroyed while delivery was queued.
            return

    dependent_layers = list(dependencies) if dependencies is not None else [layer]
    if in_slices:
        task = SlicedRead(layer, compute, complete)
    else:
        task = SnapshotQueryTask(description, layer, compute, complete)
        task.setDependentLayers(dependent_layers)
    # Replacing the same UI read keeps its loading lease. Re-polishing the
    # widget twice per keystroke (idle -> busy) both flickers and blocks Qt.
    keep_loading = loading is not None and slot.loading == loading
    generation = slot.replace(task, keep_loading=keep_loading)
    slot.loading = loading
    # The signals of the layers go to a receiver of this read alone, never to a plain function: once the read
    # settles the receiver is deleted and Qt lets go of its connections, whether the layers are still there or not.
    # Disconnecting through the signals of the layers read their memory: a layer QGIS loaded from a project is not
    # followed by sip, so one deleted meanwhile was an access violation no except can catch (QGIS 4.2.2 on Windows,
    # async_query.settled, 2026-11-11, twice: watching willBeDeleted to skip the layers gone was not enough).
    live = [True]

    def invalidate():
        if live[0] and slot.accepts(generation):
            slot.cancel()

    watch = _watcher(invalidate)
    for dependent in dependent_layers:
        for name in given_up_by:
            signal = getattr(dependent, name, None)
            if signal is not None:
                signal.connect(watch.changed)
    if in_slices:
        from ..modules.long_reads import WRITTEN_AFTER, beside
        for other in beside(layer):
            for name in WRITTEN_AFTER:
                getattr(other, name).connect(watch.changed)

    def settled():
        if live[0]:
            live[0] = False
            try:
                watch.deleteLater()
            except RuntimeError:  # already gone with the application
                pass
        if slot.accepts(generation):
            slot.task = None
            slot.loading = None
            if loading is not None:
                loading(False)
            if task.error is not None and not quiet:
                from qgis.PyQt.QtCore import QCoreApplication
                from ...infrastructure.feedback import show_warning
                if isinstance(task.error, UnsafeVirtualFieldError):
                    message = refusal_message(VIRTUAL_FIELD)
                elif isinstance(task.error, UnsafeExpressionError):
                    message = refusal_message(UNSAFE)
                elif remote:
                    message = QCoreApplication.translate('FilterMate', 'The service could not be read. Please retry.')
                else:
                    message = title  # a file, a database: no service, and « Read failed » says the rest
                show_warning(message, QCoreApplication.translate('FilterMate', 'Read failed'))

    # Settled from finished(), which the task manager calls on the main thread for a completed or a terminated
    # task while the task is alive, before it schedules its deletion. Not from taskCompleted / taskTerminated: a
    # Python function connected to them is reached through a PyQt proxy, and QGIS 4.2.2 on Windows died entering
    # it (access violation, async_query.settled at line ???, i.e. before its first line, 2026-11-11, a third time
    # after #309 and #341 had changed only its body).
    task.on_settled = settled
    if loading is not None and not keep_loading:
        loading(True)
    if in_slices:
        task.start()
        return task
    try:
        QgsApplication.taskManager().addTask(task)
    except Exception:
        # Never added, so finished() never comes: settle the read here, or the slot keeps the task and its lease.
        task.finished(False)
        raise
    return task


NAVIGATION_WATCHER = 'filtermate_navigation_watcher'


def _navigation_watcher(canvas):
    """The watcher of the navigation of ``canvas``, found among its children, None when there is none yet.

    Not an attribute of ``canvas``: the sip wrapper of the canvas QGIS made is dropped when nothing in Python holds
    it, and the attributes go with it. Each call then made a watcher of its own, all kept by the canvas (their
    parent) and all connected to its signals for as long as QGIS runs."""
    from qgis.PyQt.QtCore import QObject
    try:
        watch = canvas.findChild(QObject, NAVIGATION_WATCHER)
    except (AttributeError, RuntimeError, TypeError):
        return None
    return watch if isinstance(getattr(watch, 'revision', None), list) else None


def navigation_stamp(canvas):
    """Revision and view of a canvas, including a manual move away and back during an async read."""
    watch = _navigation_watcher(canvas)
    revision = watch.revision if watch is not None else None
    if not isinstance(revision, list):
        revision = [0]
        try:
            def changed():
                revision[0] += 1
            watch = _watcher(changed)
            watch.setObjectName(NAVIGATION_WATCHER)
            watch.revision = revision
            watch.setParent(canvas)
            canvas.extentsChanged.connect(watch.changed)
            rotation = getattr(canvas, 'rotationChanged', None)
            if rotation is not None:
                rotation.connect(watch.changed)
            canvas._filtermate_navigation_revision = revision
            canvas._filtermate_navigation_watcher = watch
        except (AttributeError, RuntimeError, TypeError):
            pass
    box = canvas.extent()
    return revision[0], (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())


def queue_union_zoom(layers, canvas, expected_token=None, grow_by=0):
    """Compute a filtered union in canvas CRS without GUI-thread provider reads."""
    from qgis.core import QgsCoordinateTransform, QgsFeatureRequest, QgsProject, QgsRectangle
    from ..auto_zoom import current_subset_change_token
    from .navigation import navigate_extent, stop_navigation
    stop_navigation(canvas)
    layers = list(layers)
    view_before = navigation_stamp(canvas)
    context = QgsProject.instance().transformContext()
    target_crs = canvas.mapSettings().destinationCrs()
    vectors = [layer for layer in layers if hasattr(layer, 'getFeatures')]
    fingerprints = [(layer.id(), layer.source(), getattr(layer, 'subsetString', lambda: '')()) for layer in layers]
    fixed = []
    for layer in layers:
        if layer not in vectors:
            extent = QgsRectangle(layer.extent())
            if not extent.isNull():
                if grow_by > 0:
                    extent.grow(grow_by)
                fixed.append(QgsCoordinateTransform(layer.crs(), target_crs, context).transformBoundingBox(extent))
    snapshots = []
    for layer in vectors:
        snapshots.append((task_source(layer),
                          QgsCoordinateTransform(layer.crs(), target_crs, context),
                          (layer.id(), layer.source(), layer.subsetString())))
    request = QgsFeatureRequest().setNoAttributes()

    def compute(task):
        union = None
        for extent in fixed:
            if union is None:
                union = QgsRectangle(extent)
            else:
                union.combineExtentWith(extent)
        for source, transform, fingerprint in snapshots:
            if task.isCanceled():
                return None
            extent = None
            for feature in task.features(request, source):
                if feature.hasGeometry() and not feature.geometry().isEmpty():
                    bbox = feature.geometry().boundingBox()
                    if extent is None:
                        extent = QgsRectangle(bbox)
                    else:
                        extent.combineExtentWith(bbox)
            if extent is not None:
                if grow_by > 0:
                    extent.grow(grow_by)
                extent = transform.transformBoundingBox(extent)
                if union is None:
                    union = extent
                else:
                    union.combineExtentWith(extent)
        return union

    def deliver(extent):
        if navigation_stamp(canvas) != view_before:
            return
        if expected_token is not None and current_subset_change_token() > expected_token:
            return
        if canvas.mapSettings().destinationCrs() != target_crs:
            return
        for layer, fingerprint in zip(layers, fingerprints):
            if fingerprint != (layer.id(), layer.source(), getattr(layer, 'subsetString', lambda: '')()):
                return
        if extent is not None:
            if extent.isEmpty():
                # One point, or points on a line: same pixel margin as the
                # synchronous path, else no zoom at all (audit of 2026-11-24).
                from ..auto_zoom import _grow_degenerate
                extent = _grow_degenerate(extent, canvas)
            navigate_extent(canvas, extent, feature_margin=True)
        canvas.refresh()

    from qgis.PyQt.QtCore import QCoreApplication
    task = submit_query(canvas, '_filtermate_union_zoom', vectors[0],
                        QCoreApplication.translate('FilterMate', 'Loading filtered extent…'), compute, deliver, dependencies=layers)
    # Extra layers are snapshotted too; validate their fingerprints at delivery.
    return task


# Functions below operate on the values / geometry of the evaluated feature only
# (QGIS 3.22 to 4.2 names, aliases resolve to these). Layer / project / style /
# file functions (aggregate, get_feature, overlay_*, represent_value, eval,
# layer_property, is_selected, ramp_color...) may dereference live GUI QObjects
# from a worker, even if the expression context itself has been copied; a name
# unknown here (a newer or a Python function) is refused. Not file_name /
# file_path / base_file_name / file_suffix either: since QGIS 3.30 a text
# argument may name a layer, looked up in the project on the main thread.
_SAFE_FUNCTIONS = frozenset((
    # Conditionals
    'coalesce', 'if', 'nullif', 'try', 'regexp_match',
    # Math
    'abs', 'acos', 'asin', 'atan', 'atan2', 'ceil', 'clamp', 'cos', 'degrees', 'exp', 'floor', 'ln',
    'log', 'log10', 'max', 'min', 'pi', 'radians', 'rand', 'randf', 'round', 'scale_exp',
    'scale_exponential', 'scale_linear', 'scale_polynomial', 'scale_cubic_bezier', 'sin', 'sqrt', 'tan',
    # String
    'ascii', 'char', 'concat', 'concat_ws', 'format', 'format_date', 'format_number', 'left', 'length',
    'lower', 'lpad', 'ltrim', 'regexp_replace', 'regexp_substr', 'repeat', 'replace', 'right', 'rpad',
    'rtrim', 'strpos', 'substr', 'substr_count', 'title', 'trim', 'unaccent', 'upper', 'wordwrap',
    # Conversions
    'from_base64', 'hash', 'md5', 'sha256', 'to_base64', 'to_bool', 'to_date', 'to_datetime',
    'to_decimal', 'to_dm', 'to_dms', 'to_int', 'to_interval', 'to_real', 'to_string', 'to_time',
    'extract_degrees', 'extract_minutes', 'extract_seconds',
    # Date and time
    'age', 'convert_timezone', 'datetime_from_epoch', 'day', 'day_of_week', 'epoch', 'get_timezone',
    'hour', 'make_date', 'make_datetime', 'make_interval', 'make_time', 'minute', 'month', 'now',
    'second', 'set_timezone', 'timezone_from_id', 'timezone_id', 'week', 'year',
    # Fuzzy matching
    'hamming_distance', 'levenshtein', 'longest_common_substring', 'soundex',
    # Arrays
    'array', 'array_all', 'array_append', 'array_cat', 'array_contains', 'array_count', 'array_distinct',
    'array_filter', 'array_find', 'array_first', 'array_foreach', 'array_get', 'array_insert',
    'array_intersect', 'array_last', 'array_length', 'array_majority', 'array_max', 'array_mean',
    'array_median', 'array_min', 'array_minority', 'array_prepend', 'array_prioritize',
    'array_remove_all', 'array_remove_at', 'array_replace', 'array_reverse', 'array_slice', 'array_sort',
    'array_sum', 'array_to_string', 'generate_series', 'geometries_to_array', 'regexp_matches',
    'string_to_array',
    # Maps
    'from_json', 'hstore_to_map', 'map', 'map_akeys', 'map_avals', 'map_concat', 'map_delete', 'map_exist',
    'map_get', 'map_insert', 'map_prefix_keys', 'map_to_hstore', 'map_to_html_dl', 'map_to_html_table',
    'to_json', 'url_encode',
    # Colors built from values (not ramp_color / project_color: style and project lookups)
    'color_cmyk', 'color_cmyka', 'color_cmykf', 'color_grayscale_average', 'color_hsl', 'color_hsla',
    'color_hslf', 'color_hsv', 'color_hsva', 'color_hsvf', 'color_mix', 'color_mix_rgb', 'color_part',
    'color_rgb', 'color_rgba', 'color_rgbf', 'create_ramp', 'darker', 'lighter', 'set_color_part',
    # The evaluated feature
    '$id', '$currentfeature', 'attribute', 'attributes', 'feature_id', 'uuid',
    # Geometry (not overlay_*: other layers; not exif_geotag / magnetic_*: files and models)
    '$area', '$geometry', '$length', '$perimeter', '$x', '$x_at', '$y', '$y_at', '$z',
    'affine_transform', 'angle_at_vertex', 'apply_dash_pattern', 'area', 'azimuth', 'bearing',
    'boundary', 'bounds', 'bounds_height', 'bounds_width', 'buffer', 'buffer_by_m', 'centroid',
    'close_line', 'closest_point', 'collect_geometries', 'combine', 'concave_hull', 'contains',
    'convex_hull', 'crosses', 'densify_by_count', 'densify_by_distance', 'difference', 'disjoint',
    'distance', 'distance_to_vertex', 'end_point', 'equals', 'equals_exact', 'equals_fuzzy',
    'equals_topological', 'exterior_ring', 'extend', 'extrude', 'flip_coordinates', 'force_polygon_ccw',
    'force_polygon_cw', 'force_rhr', 'geom_from_gml', 'geom_from_wkb', 'geom_from_wkt', 'geom_to_wkb',
    'geom_to_wkt', 'geometry', 'geometry_n', 'geometry_type', 'hausdorff_distance', 'inclination',
    'interior_ring_n', 'intersection', 'intersects', 'intersects_bbox', 'is_closed', 'is_empty',
    'is_empty_or_null', 'is_multipart', 'is_valid', 'length3D', 'line_interpolate_angle',
    'line_interpolate_point', 'line_interpolate_point_by_m', 'line_locate_m', 'line_locate_point',
    'line_merge', 'line_substring', 'm', 'm_at', 'm_max', 'm_min', 'main_angle', 'make_circle',
    'make_ellipse', 'make_line', 'make_point', 'make_point_m', 'make_polygon', 'make_rectangle_3points',
    'make_regular_polygon', 'make_square', 'make_triangle', 'make_valid', 'minimal_circle',
    'nodes_to_points', 'num_geometries', 'num_interior_rings', 'num_points', 'num_rings', 'offset_curve',
    'order_parts', 'oriented_bbox', 'overlaps', 'perimeter', 'point_n', 'point_on_surface',
    'pole_of_inaccessibility', 'project', 'relate', 'reverse', 'rotate', 'roundness', 'scale',
    'segments_to_lines', 'shared_paths', 'shortest_line', 'simplify', 'simplify_vw', 'single_sided_buffer',
    'sinuosity', 'smooth', 'square_wave', 'square_wave_randomized', 'start_point', 'straight_distance_2d',
    'sym_difference', 'tapered_buffer', 'touches', 'transform', 'translate', 'triangular_wave',
    'triangular_wave_randomized', 'union', 'wave', 'wave_randomized', 'wedge_buffer', 'within', 'x',
    'x_at', 'x_max', 'x_min', 'y', 'y_at', 'y_max', 'y_min', 'z', 'z_at', 'z_max', 'z_min',
))

# Why a worker cannot run an expression (see expression_refusal / refusal_message).
SYNTAX = 'syntax'
UNSAFE = 'unsafe'
VIRTUAL_FIELD = 'virtual_field'
# QgsFeatureRequest::ALL_ATTRIBUTES, in referencedColumns() of attributes() / $currentfeature.
_ALL_ATTRIBUTES = '#!allattributes!#'


def expression_refusal(expression, fields=None):
    """Why a worker cannot evaluate ``expression``: None (it can), SYNTAX or UNSAFE.

    SYNTAX: a parser error or a field the layer does not have. UNSAFE: a
    function outside _SAFE_FUNCTIONS or a variable (a worker has no project
    / layer scope to read it from).
    """
    from qgis.core import QgsExpression
    if fields is not None and fields.indexOf(expression) >= 0:
        return None
    expr = QgsExpression(expression)
    if expr.hasParserError():
        return SYNTAX
    if expr.referencedVariables() or not set(expr.referencedFunctions()).issubset(_SAFE_FUNCTIONS):
        return UNSAFE
    if fields is not None and any(fields.lookupField(name) < 0 for name in expr.referencedColumns()
                                  if name != _ALL_ATTRIBUTES):
        return SYNTAX
    return None


def remote_expression_is_safe(expression, fields=None):
    """Whether a worker expression can run without accessing live project objects."""
    return expression_refusal(expression, fields) is None


# The variables QgsExpression::initGeomCalculator reads for $area, $length and $perimeter (transform()
# reads _project_transform_context too): texts, a CRS and a transform context, values a worker can hold.
_MEASURE_VARIABLES = ('project_ellipsoid', '_layer_crs', '_project_transform_context',
                      'project_distance_units', 'project_area_units')
_PLAIN_VALUES = (bool, int, float, str)


def worker_expression_context(layer, expression, metres=False):
    """The context a worker evaluates ``expression`` of ``layer`` in; None when only the main thread can.

    Read on the main thread, it holds values only, never a layer or another
    project object: the variables the expression reads (NULL, booleans,
    numbers, texts) and those of the measures. A worker then keeps the
    features the main thread keeps in the global, project and layer scopes
    (2026-11-13: ``$area > 500000`` kept nothing on a layer in degrees, the
    measure being planar without the ellipsoid of the project).

    None for a function outside _SAFE_FUNCTIONS (aggregates, is_selected(),
    get_feature(), var() and the like: they read the live layer or project) or
    a variable holding another kind of value (@layer...).

    ``metres``: ``$area``, ``$length`` and ``$perimeter`` in square metres and metres on the ellipsoid, whatever the
    measure settings of the project (the tools of the agent say so); False follows the project, as the dock does.
    """
    from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextScope, QgsExpressionContextUtils
    expr = QgsExpression(expression or '')
    if not set(expr.referencedFunctions()).issubset(_SAFE_FUNCTIONS):
        return None
    source = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    scope = QgsExpressionContextScope()
    for name in sorted(expr.referencedVariables()):
        value = source.variable(name)
        if value is not None and not isinstance(value, _PLAIN_VALUES):
            return None
        scope.setVariable(name, value)
    for name in _MEASURE_VARIABLES:
        if source.hasVariable(name):
            scope.setVariable(name, source.variable(name))
    if metres:
        from ..public_api.measures import measure_scope
        override = measure_scope(source.variable('_layer_crs'))
        for name in ('project_ellipsoid', 'project_distance_units', 'project_area_units'):
            scope.setVariable(name, override.variable(name))
    context = QgsExpressionContext()
    context.appendScope(scope)
    return context


def refusal_message(reason):
    """The translated message of a refusal reason (SYNTAX, UNSAFE or VIRTUAL_FIELD)."""
    from qgis.PyQt.QtCore import QCoreApplication
    if reason == SYNTAX:
        return QCoreApplication.translate(
            'FilterMate', 'The expression is not valid for this layer. Check its syntax and field names.')
    if reason == VIRTUAL_FIELD:
        return QCoreApplication.translate(
            'FilterMate', 'A virtual field of this layer cannot be evaluated safely for a service.')
    return QCoreApplication.translate('FilterMate', 'This expression cannot be evaluated safely for a service.')


def unsafe_virtual_fields(layer):
    """Names of the virtual fields a worker cannot evaluate, with the virtual fields that use them."""
    from qgis.core import QgsExpression
    fields = layer.fields()
    referenced = {}
    unsafe = set()
    for index in range(len(fields)):
        expression = layer.expressionField(index)
        if not isinstance(expression, str) or not expression:
            continue
        name = fields.at(index).name()
        if expression_refusal(expression, fields) is not None:
            unsafe.add(name)
        else:
            referenced[name] = set(QgsExpression(expression).referencedColumns())
    # A reference reads the field QgsFields.lookupField resolves (exact name, then case, then alias).
    unsafe_indexes = {fields.lookupField(name) for name in unsafe}
    grown = True
    while grown:
        grown = False
        for name, columns in referenced.items():
            if name not in unsafe and unsafe and (_ALL_ATTRIBUTES in columns or unsafe_indexes
                                                  & {fields.lookupField(column) for column in columns}):
                unsafe.add(name)
                unsafe_indexes.add(fields.lookupField(name))
                grown = True
    return unsafe


def _has_flag(flags, flag):
    try:
        return bool(flags & flag)
    except TypeError:
        return bool(int(flags) & int(flag))


def request_reads_fields(request, names, fields):
    """Whether ``request`` makes the layer iterator evaluate one of the fields ``names``.

    All attributes without SubsetOfAttributes; otherwise the requested ones,
    plus those of the filter expression and of the order.
    """
    if not names:
        return False
    from qgis.core import QgsFeatureRequest
    if not _has_flag(request.flags(), QgsFeatureRequest.Flag.SubsetOfAttributes):
        return True
    indexes = {fields.lookupField(name) for name in names} - {-1}
    if indexes & set(request.subsetOfAttributes()):
        return True
    columns = set()
    expression = request.filterExpression()
    if expression is not None:
        columns |= set(expression.referencedColumns())
    columns |= set(request.orderBy().usedAttributes())
    # A reference reads the field QgsFields.lookupField resolves (exact name, then case, then alias).
    return _ALL_ATTRIBUTES in columns or bool(indexes & {fields.lookupField(column) for column in columns})


def read_refusal(layer, request):
    """Why a worker cannot run ``request`` on ``layer`` (SYNTAX, UNSAFE, VIRTUAL_FIELD), None if it can."""
    fields = layer.fields()
    expression = request.filterExpression()
    if expression is not None:
        reason = expression_refusal(expression.expression(), fields)
        if reason is not None:
            return reason
    if request_reads_fields(request, unsafe_virtual_fields(layer), fields):
        return VIRTUAL_FIELD
    return None


def read_now(layer, compute, quiet=False):
    """Run ``compute`` with an ImmediateRead of ``layer``: ``(True, result)``, ``(False, None)`` on error.

    The error is logged and shown (read failed), as a task's error is: a read
    on the GUI thread never raises into the Qt slot that asked for it.
    ``quiet``: it is not shown (submit_query).
    """
    try:
        return True, compute(ImmediateRead(layer))
    except Exception as exc:
        from qgis.PyQt.QtCore import QCoreApplication
        from ...infrastructure.feedback import show_warning
        logger.warning("Read on the GUI thread failed (%s): %s", type(exc).__name__, exc)
        if quiet:
            return False, None
        show_warning(QCoreApplication.translate('FilterMate', 'The service could not be read. Please retry.'),
                     QCoreApplication.translate('FilterMate', 'Read failed'))
        return False, None


class ImmediateRead:
    """The task interface over the live layer, on the calling thread.

    Used for a source that is no web service (network database, remote file)
    when a worker cannot evaluate its expression: it is read the way it was
    before 5.1, on the GUI thread, instead of being refused.
    """

    def __init__(self, layer):
        self._layer = layer

    @staticmethod
    def isCanceled():
        return False

    def features(self, request, source=None):
        return iter((self._layer if source is None else source).getFeatures(request))


def collect_unique_values(task, request, field_index, limit, scan_limit=10000, seconds=10):
    """Return bounded distinct values and an explicit partial-result flag."""
    scan_limit = max(limit + 1, scan_limit)
    request.setLimit(scan_limit + 1)
    values = set()
    partial = False
    started = time.monotonic()
    for scanned, feature in enumerate(task.features(request), 1):
        if scanned > scan_limit or time.monotonic() - started > seconds:
            partial = True
            break
        value = feature[field_index]
        if value is not None:
            values.add(str(value))
        if len(values) > limit:
            partial = True
            break
    return sorted(values)[:limit], partial
