# -*- coding: utf-8 -*-
"""The long layers of the panels, read in a task: QGIS answers meanwhile.

A panel reads its layers whole, one feature after the other in Python (``facets.Tables``, ``agent_widgets``): on the
thread of the interface, nothing in QGIS moves as long as it lasts. Past ``MOST_AT_ONCE`` features the reading goes to a
task, from a snapshot of the layer (``async_query.submit_query``, which gives it up when the layer, its filter or its
data change). Who asked for it is told so (``Waits``), leaves what it shows as it is, and asks again once it is over.
"""
from __future__ import annotations

import logging
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, Hashable, Iterable, Iterator, Optional, Tuple

from qgis.core import QgsFeatureRequest, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QTimer

logger = logging.getLogger("FilterMate.Modules")

# Features read on the thread of the interface: 0.2 s for a panel that reads two fields, 0.45 s for five (QGIS 3.44,
# GeoPackage, 2026-12-27; 100 000 took 0.4 to 0.9 s, 500 000 took 1.9 to 5 s, as much in memory or in PostgreSQL)
MOST_AT_ONCE = 50_000
ASKED_AGAIN = (0.0, 0.05, 0.2, 0.5)  # seconds a task waits before each time it reads a GeoPackage (``read_in``)
FILE_BUDGET = 30.0  # seconds a task gives GDAL to say that a GeoPackage has nothing to give
# Seconds after which what a task could not read is read again: another program held the file, the database was away. Twice
# as long after each failure: a layer that is never read does not keep a task busy
RETRY_AFTER = 30.0
MOST_FAILED = 64  # of what was not read, kept to be told so: a map that moves asks for another part each time
# Bytes past which a file is opened a second time in a task: a GeoJSON is read whole for it, 0.1 s for so many (22 ms a
# megabyte in QGIS 3.44, 2026-12-27: 0.5 s for 100 000 points, 1.5 s for 300 000)
LONG_FILE = 5_000_000


class Waits(Exception):
    """What is asked for is being read in a task: ask again once it is over."""


class Unread(Exception):
    """A task could not read it: no figure for now (``LongReads`` has it read again later)."""


def to_read(layer: Any) -> int:
    """How many features reading ``layer`` goes through (``feature_count.features_to_read``), -1 when it takes more than a
    look to know: a filter on a long table of a GeoPackage has GDAL read what it keeps, one feature after the other
    before GDAL 3.11.4 (0.7 s for 360 000 of them). The task counts them (``read_in``)."""
    from ..qgis.feature_count import _is_geopackage, exact_feature_count, features_to_read
    if not ((layer.subsetString() or "").strip() and _is_geopackage(layer)):
        return features_to_read(layer)
    count = features_to_read(layer, 0)  # counted already, else never fewer than it shows
    return -1 if is_long(count) and exact_feature_count(layer, 0) is None else count


def is_long(count: Any) -> bool:
    """Whether reading ``count`` features (``to_read``) takes a task: more than ``MOST_AT_ONCE``, or nobody knows (-1, or
    the guess of PostgreSQL: 125 for the 168 099 features of a view)."""
    return not isinstance(count, int) or getattr(count, "estimated", False) or not 0 <= count <= MOST_AT_ONCE


def long_file(layer: Any) -> Optional[tuple]:
    """The file of ``layer`` as it is now, when opening it a second time would hold the interface; None for any other."""
    from ..qgis.feature_count import _file_times, source_parts, table_of
    if layer.providerType() != "ogr" or table_of(layer) is not None:
        return None
    path, name, index = source_parts(layer.source())
    times = _file_times(path) if path is not None else None  # None for a file of ``/vsimem/`` too
    return None if times is None or times[0][1] <= LONG_FILE else (path, name, index, times)


def apart(layer: Any) -> Any:
    """What says of ``layer``, in a task, what opening its source again asks for: a task touches no layer."""
    provider, source, name, subset = layer.providerType(), layer.source(), layer.name(), layer.subsetString() or ""
    return SimpleNamespace(providerType=lambda: provider, source=lambda: source, name=lambda: name,
                           subsetString=lambda: subset, isModified=lambda: False)


def geopackage(layer: Any) -> Any:
    """``layer`` for ``read_in``, when it is of a GeoPackage; None for any other."""
    from ..qgis.feature_count import _is_geopackage
    return apart(layer) if _is_geopackage(layer) else None


def read_in(task: Any, request: Any, gather: Callable[[Iterable[Any]], Any], file: Any = None, source: Any = None) -> Any:
    """What ``gather`` makes of the features of a long layer, in the task that reads it (``task.features``).

    2026-12-28: a GeoPackage the task opens while another layer of the same file is given its first filter opens without
    its tables, two times out of three (QGIS 3.44 and 4.4). The iterator gives no feature of the file, without a word:
    the panel would say 0. Read again, it is as it should; but twice in a thousand QGIS keeps that connection, for the
    map too, as long as nothing tells it to let go (``_let_go``).

    Args:
        file: The GeoPackage (``geopackage``). None for any other layer: one without a feature is believed.

    Returns:
        None too, without a reading, for a GeoPackage whose filter keeps as many features as ``request`` has for limit.

    Raises:
        Unread: Nothing came from the GeoPackage, and nothing says that it has nothing to give.
    """
    from ..qgis.feature_count import COUNT_BUDGET, count_in_file
    if file is not None and file.subsetString().strip() and request.filterRect().isNull():
        count = count_in_file(file, COUNT_BUDGET)  # left to it by ``to_read``; the band says that number too
        if count is not None and 0 < request.limit() <= count:
            return None
    answers = False
    for turn, seconds in enumerate(ASKED_AGAIN):
        time.sleep(seconds)
        if turn > 1:
            _let_go(file)
        given = []

        def told(features: Iterator[Any]) -> Iterator[Any]:
            for feature in features:
                if feature.id() >= 0:  # under 0: added by the edits, the file does not hold it
                    given.append(True)
                yield feature
                if given:
                    break
            yield from features
        found = gather(told(task.features(request, source)))
        if file is None or given or task.isCanceled():
            return found
        before, answers = answers, False
        if not request.filterRect().isNull():
            # Nothing in that part of the map: believed from a file that gave a feature of elsewhere before and after
            anywhere = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes()
            answers = any(feature.id() >= 0 for feature in task.features(anywhere, source))
            if before and answers:
                return found
        if not answers and count_in_file(file, FILE_BUDGET) == 0:
            return found
    raise Unread


def _let_go(file: Any) -> None:
    """QGIS lets go of the connections it keeps on ``file``: the provider of a layer does so as it goes, and nothing else
    can be told to (``invalidateConnections`` does nothing for OGR)."""
    options = QgsVectorLayer.LayerOptions(False, False)
    options.skipCrsValidation = True
    QgsVectorLayer(file.source(), "", "ogr", options)


class LongReads:
    """One reading at a time: what waits for its turn asks again when the one before is over.

    Args:
        over: Told each time a reading is over (done, given up or failed), and when one that failed may be tried again.
    """

    def __init__(self, over: Callable[[], None]) -> None:
        self._over = over
        self._key: Hashable = None  # what is being read
        self._task: Any = None
        self._wanted = False  # whether it was asked for since ``settle``
        self._found: Dict[Hashable, Any] = {}  # what was read, until ``settle``
        self._copy: Any = None  # the layer the task reads instead of the one of the project: let go on this thread
        self._failed: Dict[Hashable, Tuple[float, float]] = {}  # what was not read: (when to try again, the wait)
        self._of: Tuple[str, Hashable] = ("", None)  # the layer being read, and its filter
        self._told: Dict[str, Hashable] = {}  # {layer: the filter it had when the user was told it is not read}

    @property
    def busy(self) -> bool:
        return self._key is not None

    def is_reading(self, layer: Any) -> bool:
        """Whether ``layer`` is being read, filtered as it is now."""
        return self._key is not None and self._of == (layer.id(), layer.subsetString() or "")

    def taken(self, key: Hashable) -> Optional[Tuple[Any]]:
        """``(what was read for key,)``, until the end of the turn (``settle``): who asks keeps it; None when it was not
        asked for yet. ``Waits`` while it is being read, ``Unread`` for ``RETRY_AFTER`` seconds when it could not be."""
        if key in self._found:
            return self._found[key],
        if key in self._failed and time.monotonic() < self._failed[key][0]:
            raise Unread
        if self._key is not None and key == self._key:
            self._wanted = True
            raise Waits
        return None

    def read(self, key: Hashable, layer: Any, compute: Callable[[Any], Any], copy: Any = None) -> Any:
        """What ``compute`` reads of ``layer`` in a task, once it is there; ``Waits`` until then.

        Args:
            key: What is read, and the state it is read in: another one is another reading.
            compute: ``compute(task)``, run in the task: it reads with ``read_in`` and touches no layer, no widget.
            copy: The layer ``compute`` reads in the place of ``layer``, kept until the task is over.
        """
        from ..qgis.async_query import submit_query
        given = self.taken(key)
        if given is not None:
            return given[0]
        if self._key is None:
            self._of = layer.id(), layer.subsetString() or ""
            task = submit_query(
                self, "_slot", layer, QCoreApplication.translate("FilterMateDockWidget", "Loading values…"), compute,
                lambda found: self._found.update({key: found}), quiet=self._told.get(self._of[0]) == self._of[1])
            self._key, self._task, self._wanted, self._copy = key, task, True, copy
            task.when_settled(lambda: self._settled(task))
        raise Waits

    def _settled(self, task: Any) -> None:
        if task is self._task:
            if self._key in self._found:
                self._failed.pop(self._key, None)
                self._told.pop(self._of[0], None)
            elif task.error is not None and not task.isCanceled():
                wait = 2 * self._failed.pop(self._key, (0.0, RETRY_AFTER / 2))[1]
                self._failed[self._key] = time.monotonic() + wait, wait
                while len(self._failed) > MOST_FAILED:
                    self._failed.pop(next(iter(self._failed)))
                self._told.update([self._of])
                QTimer.singleShot(int(wait * 1100), self._over)  # a timer of Qt may come 5 % too soon
            self._key = self._task = self._copy = None
        self._over()

    def settle(self) -> None:
        """All the panels in view asked for what they show: what none of them asked for is given up (a panel closed or
        hidden, a layer it no longer reads)."""
        self._found.clear()
        if self._key is not None and not self._wanted:
            self.forget()
        self._wanted = False

    def forget(self) -> None:
        """Give up what is being read, and what was read for nobody yet."""
        self._found.clear()
        if self._key is not None:
            self._key = self._task = self._copy = None
            self._slot.cancel()
