# -*- coding: utf-8 -*-
"""
QgsTask running a cross filter: source geometry, then every target.

``run`` (task thread) computes the source geometry and each target's result;
``finished`` (main thread) applies them and reports the before / after
snapshots to the ``on_done`` callback, which records the history.
"""
import logging
import time
from typing import Callable, List, Optional, Tuple

from qgis.core import QgsFeedback, QgsProject, QgsTask

try:
    from ....filtermate_core.domain.filter_state import LayerSnapshot
    from ....filtermate_core.domain.layer_facts import canceled_with
    from ....filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_state import LayerSnapshot
    from filtermate_core.domain.layer_facts import canceled_with
    from filtermate_core.domain.layer_kind import LayerKind
from ..result_notes import note_result

logger = logging.getLogger(__name__)


class CrossFilterTask(QgsTask):
    """Apply one source selection to target layers of any kind."""

    def __init__(self, description: str, request, source_job, target_jobs: list,
                 on_done: Optional[Callable] = None, project=None) -> None:
        super().__init__(description, QgsTask.Flag.CanCancel)
        self.request = request
        self.source_job = source_job
        self.target_jobs = list(target_jobs)
        self.on_done = on_done
        self.project = project if project is not None else QgsProject.instance()
        self.transform_context = self.project.transformContext()
        self.error: str = ''
        self.internal_error = False
        self.source_conflict = False
        self.changes: List[Tuple[LayerSnapshot, LayerSnapshot]] = []
        self.outcomes = []
        self.elapsed = 0.0
        # Canceled with the task, for the QGIS calls that only take a feedback.
        self.feedback = QgsFeedback()
        self._prepared_states = {}
        from .snapshots import take_snapshot
        for job in [self.source_job] + self.target_jobs:
            layer_id, kind = getattr(job, 'layer_id', None), getattr(job, 'kind', None)
            if not isinstance(layer_id, str) or kind is None:
                continue
            if job is self.source_job and not kind.is_coverage:
                # Vector features / fixed geometries are already copied. The
                # linked vector engine may filter its own source while this
                # task runs; this read-only job never writes that layer back.
                continue
            layer = self.project.mapLayer(layer_id)
            if layer is not None:
                # Capture the actual prepared state: a point-cloud source's
                # criteria may already differ from its history's before state.
                self._prepared_states[id(job)] = (take_snapshot(layer, kind), layer.source(), layer.providerType())

    def _unchanged(self, job, layer) -> bool:
        from .snapshots import take_snapshot
        expected = self._prepared_states.get(id(job))
        if expected is None:
            return True  # a source outside the project is read only
        try:
            snapshot, source, provider = expected
            return (layer.source(), layer.providerType()) == (source, provider) and take_snapshot(layer, job.kind).same_state(snapshot)
        except (RuntimeError, ValueError):
            return False

    def _empty_source_reason(self) -> str:
        """Why the source geometry is empty, said as it is: "the selection is empty" accused the user when it was the
        buffer that erased the features read (2026-11-29, audit P4: a negative buffer, 75 features read).

        ``details['features']`` counts the source features that have a geometry: when some were read and the raw union is
        empty, the union failed (invalid polygons GEOS could not unite), they do have one.
        """
        read = int(self.source_job.details.get('features') or 0)
        raw = getattr(self.source_job, 'raw_geometry', None)
        if raw is not None and not raw.isEmpty() and getattr(self.request, 'buffer_value', 0):
            return (f"the buffer of {self.request.buffer_value:g} leaves no geometry of the {read or 'selected'} source "
                    "feature(s): a negative buffer wider than the features erases them; use a smaller one, or none")
        if read:
            details = self.source_job.details
            engine = f" (the geometry engine says: {details['union_error']})" if details.get('union_error') else ""
            return (f"the geometries of the {read} source feature(s) could not be united{engine}: "
                    f"{details.get('union_repaired', 0)} invalid polygon(s) were repaired and "
                    f"{details.get('union_dropped', 0)} left out, and the rest still fails. Select fewer features, or make "
                    "the layer valid first (Processing: fix geometries)")
        return 'the selection is empty: nothing to relate to the target layers'

    def cancel(self) -> None:
        self.feedback.cancel()
        super().cancel()

    def run(self) -> bool:
        with canceled_with(self.isCanceled):
            return self._run()

    def _run(self) -> bool:
        started = time.perf_counter()
        # A raster source reports the progress of its tiles: the first half of the bar, the targets the second.
        reports = getattr(self.source_job, 'reports_progress', False)
        source_share = (50.0 if self.target_jobs else 100.0) if reports else 0.0
        try:
            if reports:
                self.source_job.progress = lambda percent: self.setProgress(percent * source_share / 100.0)
            # Without a target the buffer serves nothing: the source is masked by the selection as read.
            geometry = self.source_job.compute(self.request, self.isCanceled, buffer=bool(self.target_jobs))
            logger.info(f"⏱ [FM5] source geometry ({self.source_job.kind.value}) in {self.source_job.elapsed:.2f}s "
                        f"{self.source_job.details}")
            if self.source_job.message:
                # The selection could not be read: never empty the targets for that.
                self.error = self.source_job.message
                return False
            if geometry.isEmpty() and self.target_jobs:
                self.error = self._empty_source_reason()
                return False
            # The selected features of a vector source, apart, for the vector targets only.
            parts = None
            if callable(getattr(self.source_job, 'parts', None)) and any(hasattr(j, 'source_parts') for j in self.target_jobs):
                parts = self.source_job.parts(self.request)
            total = max(1, len(self.target_jobs))
            for index, job in enumerate(self.target_jobs):
                if self.isCanceled():
                    return False
                job.feedback = self.feedback
                if parts is not None and hasattr(job, 'source_parts'):
                    job.source_parts = parts
                try:
                    job.compute(geometry, self.source_job.crs, self.transform_context, self.request, self.isCanceled)
                except Exception as exc:  # one target must not stop the others
                    logger.warning(f"[FM5] target '{job.layer_name}' failed: {exc}", exc_info=True)
                    job.outcome.success = False
                    job.outcome.message = str(exc)
                    job.outcome.details['internal_error'] = True
                self.setProgress(source_share + (100.0 - source_share) * (index + 1) / total)
            prepare = getattr(self.source_job, 'prepare_apply', None)
            if prepare is not None and not self.isCanceled():
                # The clip of a masked raster source: computed here, only applied by finished().
                prepare(self.isCanceled)
            return not self.isCanceled()
        except Exception as exc:
            logger.error(f"[FM5] cross filter failed: {exc}", exc_info=True)
            self.error = str(exc)
            self.internal_error = True
            return False
        finally:
            self.elapsed = time.perf_counter() - started

    def finished(self, result: bool) -> None:
        self.apply_results(result)

    def apply_results(self, result: bool) -> None:
        """Apply the computed results on the main thread (also used by synchronous runs)."""
        from . import cache
        project = self.project
        if result and cache.is_closed():
            # The plugin unloaded while the task ran: its files are gone.
            result = False
            self.error = 'FilterMate was unloaded'
        source_layer = project.mapLayer(self.source_job.layer_id)
        if source_layer is not None and not self._unchanged(self.source_job, source_layer):
            self.source_conflict = True
            if result:
                result = False
                self.error = 'source changed while the filter was running: nothing was applied'
        if result:
            if source_layer is not None:
                try:
                    after = self.source_job.apply(source_layer)
                    if after is not None:
                        self.changes.append((self.source_job.before, after))
                except Exception as exc:
                    logger.warning(f"[FM5] source layer not filtered: {exc}", exc_info=True)
            why = self.source_job.distance_note()
            for job in self.target_jobs:
                layer = project.mapLayer(job.layer_id)
                if layer is None:
                    job.outcome.success = False
                    job.outcome.message = 'layer removed'
                elif job.outcome.success:
                    try:
                        if not self._unchanged(job, layer):
                            job.outcome.success = False
                            job.outcome.message = 'layer changed while the filter was running: its current filter was kept'
                            continue
                        after = job.apply(layer)
                        if after is not None and not after.same_state(job.before):
                            self.changes.append((job.before, after))
                        if why and after is not None and job.kind is LayerKind.VECTOR:
                            note_result(layer, layer.subsetString(), why)
                    except Exception as exc:
                        logger.warning(f"[FM5] target '{job.layer_name}' not applied: {exc}", exc_info=True)
                        job.outcome.success = False
                        job.outcome.message = str(exc)
                        job.outcome.details['internal_error'] = True
                logger.info(f"⏱ [FM5] target {job.kind.value} '{job.layer_name}': success={job.outcome.success} "
                            f"kept={job.outcome.kept_count} {job.outcome.elapsed:.2f}s {job.outcome.message}")
        self.outcomes = [job.outcome for job in self.target_jobs]
        cache.settle(path for job in [self.source_job] + list(self.target_jobs) for path in getattr(job, 'outputs', ()))
        for job in [self.source_job] + list(self.target_jobs):
            release = getattr(job, 'release', None)
            if release is not None:
                release()
        if self.on_done is not None:
            try:
                self.on_done(self, result)
            except Exception as exc:
                logger.error(f"[FM5] cross filter callback failed: {exc}", exc_info=True)
