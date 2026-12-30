# -*- coding: utf-8 -*-
"""A web service layer counted over an area, off the main thread, within bounds (2026-11-29).

The question the agent asks of a service layer before it decides what to do with it:

* :func:`read`: the features of the area, up to a cap, for the tools that answer from them (values of a field,
  statistics, the features a filter keeps). A read that meets the cap says it did not finish.
* :func:`count`: how many features the server holds in the area. The layer asks the server itself
  (``resultType=hits``, ``numberMatched``: one small request, QGIS writes the extent as an OGC filter), so nothing is
  downloaded. ``None`` when the server does not say (QGIS older than 3.26 cannot check a service while it reads, a
  provider with no count): the caller then keeps the layer on its service.

It runs in a QGIS task, the main thread waits in an event loop that Stop (``bounded_http.on_abort``) and a bound of
time end: the task is asked to stop and the caller gets its answer within a second or two, whatever the server does.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional

from qgis.core import QgsTask

try:
    from ...filtermate_core.domain.layer_facts import until_canceled
    from ...filtermate_core.domain.materialization import MaterializationLimits
    from ...filtermate_core.domain.source_capability import extent_expression, split_extent_subset
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import until_canceled
    from filtermate_core.domain.materialization import MaterializationLimits
    from filtermate_core.domain.source_capability import extent_expression, split_extent_subset

logger = logging.getLogger(__name__)

# How long after Stop, or the bound of time, the wait gives the hand back while the task winds down by itself.
GRACE_SECONDS = 1.5


@dataclass
class AreaCount:
    """What the server holds in an area: ``count`` None when it did not say, with ``reason``."""

    count: Optional[int] = None
    reason: str = ""


@dataclass
class AreaRead:
    """Features read in an area. ``complete``: the read reached the end of the area (not the cap, not the time)."""

    features: List[Any] = field(default_factory=list)
    complete: bool = False
    reason: str = ""
    announced: Optional[int] = None


class _Job(QgsTask):
    """``work(feedback)`` in a worker; the result or the message of what failed is kept for the waiting caller."""

    def __init__(self, description: str, work: Callable) -> None:
        super().__init__(description, QgsTask.Flag.CanCancel)
        from qgis.core import QgsFeedback
        from .source_capability_probe import capture_network_manager
        capture_network_manager()  # the replies QGIS reads in its own threads are heard on the main thread
        self._work = work
        self.feedback = QgsFeedback()
        self.result = None
        self.error = ""
        self.done = False

    def cancel(self) -> None:
        self.feedback.cancel()
        super().cancel()

    @until_canceled
    def run(self) -> bool:
        try:
            self.result = self._work(self.feedback)
            return True
        except Exception as exc:  # the message is ours: a provider's text may hold a key
            self.error = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__
            logger.info("FilterMate service area read failed: %s", exc, exc_info=True)
            return False
        finally:
            self._work = None

    def finished(self, result: bool) -> None:  # main thread
        self.done = True


def _run(description: str, work: Callable, seconds: float) -> _Job:
    """Run ``work`` in a task and wait for it while the event loop turns: Stop, or ``seconds``, cancel it and give the
    hand back within :data:`GRACE_SECONDS`; the returned job then has ``done`` False and ``error`` saying why."""
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import QEventLoop, QTimer
    from ..agent.bounded_http import on_abort
    job = _Job(description, work)
    state = {"stopped_at": None, "reason": ""}
    started = time.monotonic()

    def stop(reason: str) -> None:
        if state["stopped_at"] is None:
            state["stopped_at"], state["reason"] = time.monotonic(), reason
            job.cancel()

    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(50)

    def tick() -> None:
        if job.done:
            loop.quit()
            return
        now = time.monotonic()
        if state["stopped_at"] is None and now - started > seconds:
            stop("it took more than {:.0f} s".format(seconds))
        if state["stopped_at"] is not None and now - state["stopped_at"] > GRACE_SECONDS:
            loop.quit()

    timer.timeout.connect(tick)
    forget = on_abort(lambda: stop("canceled"))
    try:
        QgsApplication.taskManager().addTask(job)
        timer.start()
        loop.exec()
    finally:
        timer.stop()
        forget()
    if state["stopped_at"] is not None:
        # Stop, or the bound of time, whatever the task did meanwhile (it may have ended in the grace): the caller
        # stops too; an answer that came after Stop is not used.
        job.error = state["reason"] or "canceled"
    elif not job.done:
        job.error = job.error or "canceled"
    return job


def _snapshot(layer):
    from .remote_materializer import unfiltered_snapshot
    return unfiltered_snapshot(layer)


def _and(*parts: str) -> str:
    kept = [part for part in parts if part and part.strip()]
    return kept[0] if len(kept) == 1 else " AND ".join(f"({part})" for part in kept)


def supported(layer) -> bool:
    """Whether this QGIS can count and read this service layer within bounds (a provider with a bounded read path,
    and a QGIS that checks what the service answers: 3.26 and later)."""
    try:
        from .remote_materializer import supports_materialization
        return bool(supports_materialization(layer))
    except Exception:
        return False


def count(layer, rect, seconds: float = 45.0, filtered: bool = True) -> AreaCount:
    """How many features ``layer`` holds in ``rect`` (the CRS of the layer), asked of the server: under its own filter, or
    with ``filtered`` False the whole service in the area (what a copy reads, the filter being put back on the copy)."""
    if not supported(layer):
        return AreaCount(None, "this QGIS cannot count what a service holds in an area (3.26 or later does)")
    try:
        from .remote_materializer import bounded_rectangle
        rect = bounded_rectangle(rect)
        snapshot = _snapshot(layer)
        rest = split_extent_subset(layer.subsetString())[0] if filtered else ""  # its filter, not a cut it holds
    except (ValueError, RuntimeError) as exc:
        return AreaCount(None, str(exc))
    if extent_expression(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()) is None:
        return AreaCount(None, "the area has no usable extent")
    job = _run("FilterMate: counting a service in an area", lambda _feedback: count_in(snapshot, rect, rest), seconds)
    if job.error:
        return AreaCount(None, job.error)
    return AreaCount(job.result, "" if job.result is not None else "the server did not say")


# The cap a count is asked under: QGIS may say no more than the most features a layer reads (``maxNumFeatures``), and
# a count is what decides a copy in pieces (2026-11-30): far above the most any copy holds.
_COUNT_CAP = 100_000_000


def count_in(snapshot, rect, subset: str = "") -> Optional[int]:
    """How many features the service of ``snapshot`` holds in ``rect`` (its CRS) under ``subset``, asked of its server
    (``resultType=hits``); None when it does not say. In a worker: it waits for the server.

    Raises:
        ValueError: An area with no usable extent, or one the server does not take as a filter.
    """
    from .remote_materializer import _bbox_source
    box = extent_expression(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
    if box is None:
        raise ValueError("the area has no usable extent")
    clone = _bbox_source(snapshot, MaterializationLimits(max_features=_COUNT_CAP), bbox=True, rect=rect)
    if not clone.setSubsetString(_and(subset, box)) or not clone.isValid():
        raise ValueError("the service did not accept the area as a filter")
    number = clone.featureCount()
    return int(number) if isinstance(number, int) and number >= 0 else None


def read(layer, rect, max_features: int, seconds: float = 90.0, expression: str = "",
         wait: Optional[float] = None, own_filter: bool = True) -> AreaRead:
    """The features of ``layer`` in ``rect`` (the CRS of the layer), at most ``max_features``, under its own filter.

    ``expression`` is kept for the local test of each feature (a QGIS expression); the others are not read.
    ``own_filter`` False: the filter of the layer is not applied (a trial of a filter replaces it).

    Raises:
        ValueError: A service this QGIS cannot read within bounds, or one that did not answer.
    """
    if not supported(layer):
        raise ValueError("this QGIS cannot read a service within bounds: 3.26 or later can; copy the layer in a "
                         "newer QGIS, or use a local file")
    from qgis.core import QgsFeatureRequest
    from .remote_materializer import _bbox_source, _local_predicate, bounded_rectangle, read_bounded_features
    rect = bounded_rectangle(rect)
    snapshot = _snapshot(layer)
    rest, _clip, _clean = split_extent_subset(layer.subsetString())
    rest = rest if own_filter else ""
    limits = MaterializationLimits(max_features=max(1, int(max_features)), timeout_seconds=float(seconds))

    def work(feedback):
        from qgis.core import QgsFeature
        matches = _local_predicate(expression, snapshot.fields) if expression else (lambda feature: True)
        kept: List[Any] = []

        def keep(feature) -> bool:
            if matches(feature):
                kept.append(QgsFeature(feature))
            return False

        outcome = read_bounded_features(
            None, QgsFeatureRequest().setFilterRect(rect), limits, feedback, keep, key=lambda feature: None,
            source_uri=snapshot.uri,
            source_factory=lambda: _with_subset(_bbox_source(snapshot, limits, rect=rect), rest),
            provider_key=snapshot.provider)
        if outcome.reason == "unverified_filter" and not kept:
            return AreaRead([], False, "unverified_filter", outcome.announced)  # a zero the caller confirms by a count
        if outcome.reason not in ("", "feature_limit", "timeout"):
            raise ValueError(_REASONS.get(outcome.reason, "the service could not be read"))
        # A service that says it holds more than it gave cut its answer short: not the end of the area.
        cut = outcome.announced is not None and outcome.fetched < outcome.announced
        return AreaRead(kept, outcome.complete and not cut, outcome.reason or ("cut" if cut else ""),
                        outcome.announced)

    job = _run("FilterMate: reading a service in an area", work, wait if wait is not None else seconds + 5.0)
    if job.error:
        raise ValueError(f"the service could not be read in that area: {job.error}")
    return job.result


_REASONS = {
    "cancelled": "canceled",
    "read_error": "the service did not answer, or answered with an error",
    "invalid_extent": "the area has no usable extent",
    "invalid_expression": "the filter of the layer cannot be sent to the server",
    "unverified_filter": "this QGIS cannot check what the service answers",
    "no_stable_key": "the service has no stable key",
}


def _with_subset(clone, subset: str):
    if subset and not clone.setSubsetString(subset):
        raise ValueError("invalid_expression")
    return clone
