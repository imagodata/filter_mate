# -*- coding: utf-8 -*-
"""The long layers of the panels, read in a task: QGIS answers meanwhile.

A panel reads its layers whole, one feature after the other in Python (``facets.Tables``, ``agent_widgets``): on the
thread of the interface, nothing in QGIS moves as long as it lasts. Past ``MOST_AT_ONCE`` features the reading goes to a
task, from a snapshot of the layer (``async_query.submit_query``, which gives it up when the layer, its filter or its
data change). Who asked for it is told so (``Waits``), leaves what it shows as it is, and asks again once it is over.

What only the thread of the interface can read (a joined field, an aggregate, the project) is read there a part at a time,
QGIS answering between two of them (``async_query.SlicedRead``), under the same signs. An edit gives nothing up: a layer
edited sooner than it is read would never be. What was read before it is shown (``Late``) while it is read again.
"""
from __future__ import annotations

import functools
import logging
import os
import threading
import time
from collections import OrderedDict
from contextlib import ExitStack, contextmanager, suppress
from types import SimpleNamespace
from typing import Any, Callable, Dict, Hashable, Iterable, Iterator, List, Optional, Tuple

from qgis.core import QgsFeatureRequest, QgsProject, QgsProviderRegistry, QgsVectorLayer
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
# Held by the task that opens one, until it lets go of it: QGIS closes all that it keeps open of a file whenever a layer of
# it is opened, filtered, counted or let go, what a task opened for the thread of the interface (``open_first``) too
OPENING = threading.Lock()
LOOKS_AGAIN = 0.1  # seconds after which a task that waits for its turn to open one looks whether it was given up
# {(the source of a layer, its filter in it, its file as it is): the features it shows, None when it could not be counted}
_COUNTED: "OrderedDict[tuple, Optional[int]]" = OrderedDict()
MOST_COUNTED = 64
# The signals of a layer, and of those of its file (``beside``), that also end a reading in slices, which holds that file: QGIS
# is about to write in it, on the same thread
WRITTEN_AFTER = ("beforeEditingStarted", "beforeCommitChanges")


class Waits(Exception):
    """What is asked for is being read in a task: ask again once it is over."""


class Late(Waits):
    """It is being read again: the layer changed since ``found`` was read."""

    def __init__(self, found: Any) -> None:
        super().__init__()
        self.found = found


class Unread(Exception):
    """A task could not read it: no figure for now (``LongReads`` has it read again later)."""


def to_read(layer: Any) -> int:
    """How many features reading ``layer`` goes through (``feature_count.features_to_read``), -1 when it takes more than a
    look to know: a filter on a long table of a GeoPackage has GDAL read what it keeps, one feature after the other
    before GDAL 3.11.4 (0.7 s for 360 000 of them). The task counts them (``read_in``). Nor is a long file that holds
    a filter counted: reading it goes through all of it, whatever it keeps."""
    from ..qgis.feature_count import _is_geopackage, exact_feature_count, features_to_read
    if filtered_file(layer) is not None:
        return -1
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


def beside(layer: Any) -> List[Any]:
    """The other layers of the project read from the file of ``layer``: QGIS writes in it for them too, on the thread of the
    interface, where a reading of ``layer`` in slices holds the file open. Of a SpatiaLite one, QGIS waited for 5 s, then
    refused the edits (3.44 and 4.4, 2026-12-29); it writes in a GeoPackage beside whoever reads it."""
    path = _path_of(layer)
    return [] if not path else [other for other in QgsProject.instance().mapLayers().values() if other is not layer
                                and isinstance(other, QgsVectorLayer) and _path_of(other) == path]


def _path_of(layer: Any) -> Optional[str]:
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source()) or {}
    return os.path.normcase(os.path.normpath(parts["path"])) if parts.get("path") else None


def filtered_file(layer: Any) -> Optional[tuple]:
    """What tells a long file that holds a filter, as it is now, from another: QGIS goes through all of it to count what
    ``layer`` shows, on the thread of the interface (1.1 s for a GeoJSON of 480 000 places opened with a filter,
    2026-12-28). None for any other layer, and for a table of a GeoPackage, that ``feature_count`` counts."""
    from ..qgis.feature_count import _file_times, _is_geopackage, read_by_qgis
    if layer.providerType() != "ogr" or not (layer.subsetString() or "").strip() \
            or _is_geopackage(layer) and not read_by_qgis(layer):
        return None
    source = layer.source()
    times = _file_times(source.split("|")[0])
    return None if times is None or times[0][1] <= LONG_FILE else (source, times)


@contextmanager
def opening(task: Any) -> Iterator[None]:
    """With ``OPENING``, for ``task``.

    2026-12-28: clicks one after the other on the panels of a long file each leave a task that waits: given up meanwhile,
    it would open its file for nobody, and those that wait after it, the one of the last click too, would wait for that.

    Raises:
        Unread: The task was given up.
    """
    while not OPENING.acquire(timeout=LOOKS_AGAIN):
        if task.isCanceled():
            raise Unread
    try:
        if task.isCanceled():
            raise Unread
        yield
    finally:
        OPENING.release()


def count_filtered(task: Any, file: tuple, layer: Any) -> None:
    """In ``task``: what QGIS says that ``layer`` (``apart``) shows of its ``filtered_file``, on a second layer, for
    ``file_count``."""
    from ..backends.source_refusal import unfiltered_copy
    with opening(task):
        copy = unfiltered_copy(layer)
        count = copy.featureCount() if copy is not None and copy.setSubsetString(layer.subsetString()) else -1
        copy = None
    _COUNTED[file] = count if isinstance(count, int) and count >= 0 else None
    while len(_COUNTED) > MOST_COUNTED:
        _COUNTED.popitem(last=False)


def open_first(task: Any) -> Tuple[Callable[[], None], Callable[[], None]]:
    """In the task: QGIS opens the ``long_file`` it reads, and keeps it open for a minute for whoever reads it next. On the
    thread of the interface that was 0.4 to 0.6 s in a row after each filter (300,000 places of a GeoJSON, 2026-12-28).

    Returns:
        What lets go of the file, for the reader to call just before it reads: QGIS, that goes through it for a list of
        its own, would take it meanwhile, and the thread of the interface open it again (0.51 s, 2026-12-30).
        What lets go of ``OPENING`` once it reads: the task that waited for it would do as much (0.45 s, 2026-12-29).
    """
    with ExitStack() as held:
        held.enter_context(opening(task))
        first = task.features(
            QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes().setLimit(1))
        next(first, None)
        return first.close, held.pop_all().close


def file_count(file: tuple, layer: Any) -> Optional[int]:
    """The features ``layer`` shows of its ``filtered_file``, its edits added, once a task counted them: ``featureCount()``
    without having QGIS read it here. -1 until then; None when no task can say it."""
    count = _COUNTED.get(file, -1)
    if count is None or count < 0 or not layer.isModified():
        return count
    buffer = layer.editBuffer()
    if buffer is None or layer.dataProvider().transaction() is not None:  # its edits are in the file, for it alone
        return None
    return count + len(buffer.addedFeatures()) - len(buffer.deletedFeatureIds())


def whole(steps: Callable[..., Iterator[None]]) -> Callable[..., Any]:
    """The generator function ``steps`` as a function that goes through it in one go and gives what it returns; a reading
    in slices takes its ``steps``."""
    @functools.wraps(steps)
    def run(*given: Any) -> Any:
        going = steps(*given)
        while True:
            try:
                next(going)
            except StopIteration as done:
                return done.value
    run.steps = steps
    return run


def apart(layer: Any) -> Any:
    """What says of ``layer``, in a task, what opening its source again asks for: a task touches no layer."""
    provider, source, name, subset = layer.providerType(), layer.source(), layer.name(), layer.subsetString() or ""
    return SimpleNamespace(providerType=lambda: provider, source=lambda: source, name=lambda: name,
                           subsetString=lambda: subset, isModified=lambda: False)


def geopackage(layer: Any) -> Any:
    """``layer`` for ``read_in``, when it is of a GeoPackage; None for any other."""
    from ..qgis.feature_count import _is_geopackage
    return apart(layer) if _is_geopackage(layer) else None


def read_in(task: Any, request: Any, gather: Callable[[Iterable[Any]], Any], file: Any = None, source: Any = None,
            some: bool = False) -> Any:
    """What ``gather`` makes of the features of a long layer, in the task that reads it (``task.features``).

    2026-12-28: a GeoPackage the task opens while another layer of the same file is given its first filter opens without
    its tables, two times out of three (QGIS 3.44 and 4.4). The iterator gives no feature of the file, without a word:
    the panel would say 0. Read again, it is as it should; but twice in a thousand QGIS keeps that connection, for the
    map too, as long as nothing tells it to let go (``_let_go``).

    Args:
        file: The GeoPackage (``geopackage``). None for any other layer: one without a feature is believed.
        source: What it is read from instead of the layer of the task.
        some: ``source`` gives the features selected alone, as a ``request`` of ids does: the file may hold none of them.

    Returns:
        None too, without a reading, for a GeoPackage whose filter keeps as many features as ``request``, that asks for
        them all, has for limit.

    Raises:
        Unread: Nothing came from the GeoPackage, and nothing says that it has nothing to give.
    """
    from ..qgis.feature_count import COUNT_BUDGET, count_in_file
    if file is not None and file.subsetString().strip() and request.filterRect().isNull() \
            and not request.filterFids() and request.filterExpression() is None:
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
        part = not request.filterRect().isNull()
        if part or some or request.filterFids() or request.filterExpression() is not None:
            # Nothing in that part of the map, or among those features, none of which is saved: 5,000 pasted in a layer. Or
            # nothing that holds the text searched. Believed from a file that gave a feature of elsewhere before and after
            anywhere = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes()
            answers = any(feature.id() >= 0 for feature in task.features(anywhere, source if part else None))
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
        self._state: Hashable = None  # the edits of its layer it is read with
        self._task: Any = None
        self._wanted = False  # whether it was asked for since ``settle``
        self._found: Dict[Hashable, Tuple[Hashable, Any]] = {}  # what was read, and with which edits, until ``settle``
        self._copy: Any = None  # the layer the task reads instead of the one of the project: let go on this thread
        # What was not read, and with which edits: (when to try again, the wait)
        self._failed: Dict[Hashable, Tuple[float, float]] = {}
        self._of: Tuple[str, Hashable] = ("", None)  # the layer being read, and its filter
        self._told: Dict[str, Hashable] = {}  # {layer: the filter it had when the user was told it is not read}

    @property
    def busy(self) -> bool:
        return self._key is not None

    def is_reading(self, layer: Any) -> bool:
        """Whether ``layer`` is being read, filtered as it is now."""
        return self._key is not None and self._of == (layer.id(), layer.subsetString() or "")

    def then(self, callback: Callable[[], Any]) -> None:
        """``callback()`` once what ``is_reading`` is over."""
        self._task.when_settled(callback)

    def taken(self, key: Hashable, state: Hashable = None) -> Optional[Tuple[Any]]:
        """``(what was read for key,)``, until nothing is read any more (``settle``): who asks keeps it; None when it was
        not asked for yet. ``Waits`` while it is being read, ``Unread`` for ``RETRY_AFTER`` seconds when it could not
        be."""
        found = self._found.get(key)
        if found is not None and found[0] == state:
            return found[1],
        if (key, state) in self._failed and time.monotonic() < self._failed[key, state][0]:
            raise Unread
        if self._key is not None and key == self._key:
            self._wanted = True
            raise Waits if found is None else Late(found[1])
        return None

    def read(self, key: Hashable, layer: Any, compute: Callable[[Any], Any], copy: Any = None, state: Hashable = None,
             in_slices: bool = False) -> Any:
        """What ``compute`` reads of ``layer`` in a task, once it is there; ``Waits`` until then, ``Late`` with what was
        read before the last edits.

        Args:
            key: What is read: another one is another reading.
            compute: ``compute(task)``, run in the task: it reads with ``read_in`` and touches no layer, no widget.
            copy: The layer ``compute`` reads in the place of ``layer``, kept until the task is over.
            state: The edits of ``layer`` it is read with: a reading under way when they change goes on.
            in_slices: ``compute`` is a generator function, gone through on this thread a part at a time.
        """
        from ..qgis.async_query import GIVEN_UP_BY, submit_query
        given = self.taken(key, state)
        if given is not None:
            return given[0]
        if self._key is None:
            self._of = layer.id(), layer.subsetString() or ""
            given_up_by = [name for name in GIVEN_UP_BY if name != "geometryChanged"]  # an edit, as the others
            task = submit_query(
                self, "_slot", layer, QCoreApplication.translate("FilterMateDockWidget", "Loading values…"), compute,
                lambda found: self._found.update({key: (state, found)}),
                quiet=self._told.get(self._of[0]) == self._of[1], in_slices=in_slices,
                given_up_by=given_up_by + [*WRITTEN_AFTER] if in_slices else given_up_by)
            self._key, self._state, self._task, self._wanted, self._copy = key, state, task, True, copy
            task.when_settled(lambda: self._settled(task))
        raise Waits if key not in self._found else Late(self._found[key][1])

    def _settled(self, task: Any) -> None:
        if task is self._task:
            of = self._key, self._state
            if self._key in self._found and self._found[self._key][0] == self._state:
                self._failed.pop(of, None)
                self._told.pop(self._of[0], None)
            elif task.error is not None and not task.isCanceled():
                wait = 2 * self._failed.pop(of, (0.0, RETRY_AFTER / 2))[1]
                self._failed[of] = time.monotonic() + wait, wait
                while len(self._failed) > MOST_FAILED:
                    self._failed.pop(next(iter(self._failed)))
                self._told.update([self._of])
                QTimer.singleShot(int(wait * 1100), self._again)  # a timer of Qt may come 5 % too soon
            self._key = self._state = self._task = self._copy = None
        self._over()

    def _again(self) -> None:
        with suppress(RuntimeError):  # the dock went away since, with the plugin
            self._over()

    def settle(self) -> None:
        """All the panels in view asked for what they show: what none of them asked for is given up (a panel closed or
        hidden, a layer it no longer reads). What was read stays until the last of what they wait for is: what is read
        again at each turn (``Tables.turn``) would be, one after the other, without end."""
        if self._key is not None and not self._wanted:
            self.forget()
        elif self._key is None:
            self._found.clear()
        self._wanted = False

    def forget(self) -> None:
        """Give up what is being read, and what was read for nobody yet."""
        self._found.clear()
        if self._key is not None:
            self._key = self._state = self._task = self._copy = None
            self._slot.cancel()
