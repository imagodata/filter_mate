# -*- coding: utf-8 -*-
"""The number of features a vector layer shows: exact, or not told.

``featureCount()`` of an OGR GeoPackage layer can leave its subset out. QGIS
estimates the count of a GeoPackage table itself rather than asking GDAL
(``QgsOgrLayer::GetApproxFeatureCount``):

* without a ``gpkg_ogr_contents`` table (files not written by GDAL, the BD
  TOPO of the IGN), ``COUNT(*)`` of the whole table up to 100 000 rows, then
  ``MAX(fid) - MIN(fid) + 1`` (the filter is taken into account from GDAL
  3.13 only, and never past 100 000 rows);
* with it, from QGIS 3.26, the number it holds when it is 100 000 or more.

A filtered commune layer of 7 features then answers 930, its whole table.
A filtered GeoPackage layer is counted here by reading it as QGIS does: GDAL,
read only, the subset as attribute filter, every field and the geometry
ignored, one feature after the other. The count is what the reading gives
(``LIMIT``, ``GROUP BY``, the table aliased ``m``), on the calling thread; the
clock is looked at every ``CLOCK_EVERY`` features, and past the budget there
is no number rather than the number of the whole table.

A plain filter (a condition, with none of the words below) is read by
batches where GDAL has them and hands them over whole (``ARROW_FROM``): the same
reading done in GDAL rather than feature after feature from Python, ten times
as fast, so ten times as many features counted within the budget. A filter
with LIMIT, ORDER BY, GROUP BY or a query of its own keeps the reading
feature after feature: by batches GDAL leaves those words out and counts more
(2026-11-14: ``"numero" >= 20 LIMIT 10`` read 10 features one way, 270 000 the
other).

Not bounded by the budget: opening the file, and the wait for the first
feature (a selective filter on a big table goes through it all before the
first one). A file locked by another connection is not waited for
(``SQLITE_BUSY_TIMEOUT`` 0 for this thread; GDAL 3.2 has no such setting and
waits 5 s, as for QGIS): no number. A layer without a
subset keeps ``featureCount()``, but for a view of PostgreSQL opened with estimated
metadata, which has no number (``may_be_view``), and for a table of 100 000 features or more
without ``gpkg_ogr_contents``: that count is ``MAX(fid) - MIN(fid) + 1``, more
than the features when fids have holes (deleted features), so the table is
counted (``SELECT COUNT(*)``, read only, within a budget of its own,
``TABLE_BUDGET``: the statement is interrupted past it) and there is no number past it; a count that failed is
remembered, so that a cold table does not freeze the interface at every call, and tried once more ``RETRY_AFTER``
seconds later (a disk cold at the first count is warm by then), then for another state of its file only
(``_Failed.again``). The whole table of a filtered layer, of any size, is counted the same way where its total is said
(``count_table``). A table being
edited adds to that count what its edit buffer adds (the count of QGIS holds the buffer, the file not), and has no
number in a transaction. A subset QGIS may run as a query of its
own (starting with SELECT or WITH), made of several queries (UNION,
INTERSECT, EXCEPT: what it reads depends on the columns asked) or drawn at
random (``random()``: another answer at each reading) has no number.
"""
import logging
import math
import os
import re
import sqlite3
import stat
import threading
import time
from collections import OrderedDict
from contextlib import closing, contextmanager
from typing import Any, Dict, Iterator, Optional, Tuple
from urllib.request import pathname2url

try:
    from ...filtermate_core.domain.layer_facts import facts_of, layer_features, provider_key_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import facts_of, layer_features, provider_key_of

logger = logging.getLogger(__name__)

TABLE_BUDGET = 0.25  # seconds of their own that counting a whole table may take, apart from COUNT_BUDGET
TRIES_EVERY = 1.0  # seconds, in each of which counting whole tables again stops at their budget (``may_try``)
APPROX_FROM = 100_000  # rows of a table from which QGIS stops counting it (without gpkg_ogr_contents, by its fids)
COUNT_BUDGET = 1.0  # seconds of the calling thread one count may take
CLOCK_EVERY = 64  # features read between two looks at the clock (every feature costs no more: measured)
CACHE_SIZE = 64
_CACHE: 'OrderedDict[tuple, int]' = OrderedDict()
_LOCK = threading.Lock()  # a task counts too (``long_reads.read_in``): what is kept is read and changed under it
# Counts made on a copy of a layer under a filter about to be set on it: (path, table, index, subset) -> (count,
# when). See ``note_trial``.
TRIAL_WINDOW = 3.0  # seconds such a count stays good for the layer the same filter is then set on
TRIALS_KEPT = 8
_TRIALS: 'OrderedDict[tuple, Tuple[int, float]]' = OrderedDict()
_clock = time.monotonic
_QUERY = re.compile(r'\s*(SELECT|WITH)\b', re.IGNORECASE)
# Several queries (what they read depends on the columns asked), or a different answer at each reading.
_NO_NUMBER = re.compile(r'\b(UNION|INTERSECT|EXCEPT)\b|\bRANDOM(BLOB)?\s*\(', re.IGNORECASE)
# More than a condition: read feature after feature, as QGIS reads it. Inside a text too ('limit 3'): only slower.
_NOT_PLAIN = re.compile(r'\b(SELECT|WITH|LIMIT|OFFSET|ORDER|GROUP|HAVING|WINDOW|UNION|INTERSECT|EXCEPT)\b|;|--|/\*',
                        re.IGNORECASE)
# GDAL 3.11.4. Before it, a batch of a filtered GeoPackage can be handed over while a thread of GDAL still fills it: the
# count is wrong (18 readings of 1 887 with 3.10.3, 25/12/2026) or QGIS crashes (seen once; « fix random crash in
# GetNextArrowArrayAsynchronous() », GDAL #12934). Batches and features were compared in 3.12 (QGIS 3.44, 4.2, 4.3).
ARROW_FROM = 3110400
ARROW_BATCH = 2048  # features of a batch: the clock is looked at after each


def exact_feature_count(layer: Any, budget: Optional[float] = None, again: bool = True) -> Optional[int]:
    """The features ``layer`` shows; None when the provider does not know or the count could not be made exact.

    ``layer.featureCount()`` for every layer but an OGR GeoPackage one with a subset (but one of one geometry type out
    of a mixed table, ``read_by_qgis``); that one is read by GDAL
    within ``budget`` seconds (``COUNT_BUDGET`` by default), or found in the cache of the counts made on the file as
    it is; its edits are added to that count (``_buffered``). A PostgreSQL layer with estimated metadata and a subset
    is read too (``_estimated_postgres``); without a
    subset its count is what PostgreSQL estimates, an ``Estimate`` (``_estimate``), and there is none for a view,
    nor for a table its server did not tell from one (``may_be_view``). ``again`` False: a whole table whose count
    failed before is not tried again in this call (``count_table``). Calling thread; the caller decides
    whether a web service may be asked (``source_capability_probe.counts_cheaply``).
    """
    try:
        if _estimated_postgres(layer) and (layer.subsetString() or '').strip():
            return _read_ids(layer, COUNT_BUDGET if budget is None else budget)
        geopackage = _is_geopackage(layer)
        subset = (layer.subsetString() or '') if geopackage else ''
        if not subset.strip():
            if may_be_view(layer):
                return None
            count = _known(layer.featureCount())
            if geopackage and count is not None and (count >= APPROX_FROM or layer.isModified()):
                return _whole_table(layer, count, again)
            if count is not None and estimated_count(layer):
                return _estimate(layer, count)
            return count
        if read_by_qgis(layer):  # QGIS reads it, its subset included: its count is right
            return _known(layer.featureCount())
        edits = _buffered(layer)  # the file does not hold them yet
        allowed = COUNT_BUDGET if budget is None else budget
        counted = None if edits is None else count_in_file(layer, allowed)
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None
    return None if counted is None else shown_count(layer, counted, edits, allowed)


def count_in_file(layer: Any, allowed: float) -> Optional[int]:
    """The features the file of a filtered GeoPackage ``layer`` keeps under its subset, its edits left out: read within
    ``allowed`` seconds, or found in the cache; None when they are not known. For ``exact_feature_count``, and for who
    keeps the number of a file of ``/vsimem/``."""
    subset, edited = layer.subsetString() or '', layer.isModified()
    path, table, index = source_parts(layer.source())
    if path is None or _QUERY.match(subset) or _NO_NUMBER.search(subset):
        return None
    key = _cache_key(path, table, index, subset)
    known = _remembered(key)
    if known is not None:
        return known
    if edited and key is not None and _SPENT.get(key, -1.0) >= allowed:
        return None  # each edit would read it again, for as long and for nothing: the file is the same
    count = _read_count(path, table, index, subset, allowed)
    if count is None and key is not None:
        with _LOCK:
            _SPENT[key] = max(allowed, _SPENT.pop(key, allowed))
            while len(_SPENT) > CACHE_SIZE:
                _SPENT.popitem(last=False)
    if count is not None and key is not None:
        _remember(key, count)
    return count


def _remembered(key: Optional[tuple]) -> Optional[int]:
    """The count kept under ``key`` (``_cache_key``), the last one to go from now on; None without one."""
    with _LOCK:
        count = _CACHE.get(key) if key is not None else None
        if count is not None:
            _CACHE.move_to_end(key)
    return count


def _remember(key: tuple, count: int) -> None:
    """``count`` is kept under ``key``, the last of the ``CACHE_SIZE`` that are."""
    with _LOCK:
        _CACHE[key] = count
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.popitem(last=False)


def counted_before(layer: Any) -> Optional[int]:
    """What ``exact_feature_count`` counted of a filtered GeoPackage layer for its file as it is now, its edits added
    (``shown_count``), without counting its file again; None when it counted nothing then, and for any other layer. For
    a caller that does not read the file again at each call: ``featureCount()`` of such a layer can leave its subset
    out."""
    table = _counted_table(layer, edited=True)
    key = _cache_key(*table) if table is not None else None
    count = _CACHE.get(key) if key is not None else None
    if not isinstance(count, int) or isinstance(count, bool):
        return None
    try:
        edits = _buffered(layer)
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None
    try:
        _CACHE.move_to_end(key)
    except KeyError:  # dropped meanwhile by a count of another thread
        pass
    return None if edits is None else shown_count(layer, count, edits)


def read_by_qgis(layer: Any) -> bool:
    """Whether QGIS counts ``layer`` by reading its features, its subset included: an OGR layer of one geometry type
    out of a mixed table (QgsOgrProvider::recalculateFeatureCount). Its ``featureCount()`` is right, filtered or not;
    this module does not count it (``source_parts``)."""
    try:
        return bool(_options(layer.source() or '').get('geometrytype'))
    except (RuntimeError, AttributeError):
        return False


RETRY_AFTER = 60.0  # seconds after which a table whose first count failed is counted once more


class _Failed:
    """A table whose counts fail: the state of its file at the last try (``_cache_key``), when that try was made and the
    first one in that state, and how many there were. A table found too long keeps its first try from one state to the
    next: it stays so until it is counted."""
    __slots__ = ("key", "first", "at", "tries")

    def __init__(self, key: Optional[tuple], before: 'Optional[_Failed]' = None) -> None:
        self.key, self.at = key, _clock()
        self.tries = 1 if before is None else before.tries + 1
        self.first = before.first if before is not None and (before.key == key or before.too_long()) else self.at

    def too_long(self) -> bool:
        """Whether it failed again ``RETRY_AFTER`` seconds after a first try: on a warm disk too, then."""
        return self.at - self.first >= RETRY_AFTER

    def again(self, key: Optional[tuple]) -> bool:
        """Whether the table is worth another try, its file being in the state ``key``.

        A disk cold at the first try is warm ``RETRY_AFTER`` seconds later. A table that fails then too is too long for
        the budget: it is tried again for another state of its file only, once for each. A try comes ``RETRY_AFTER``
        seconds after the last one, but for the first other state of the file, tried at once (its edits saved, or QGIS
        writing it to set a filter): a file written all the time is not read all the time."""
        waited = _clock() - self.at >= RETRY_AFTER
        if self.key == key:
            return waited and not self.too_long()
        return waited or self.tries == 1


# {(path, table, index): its counts that failed}, until one gives a number. Apart from the counts, whose 64 places the
# filters of the layers fill: a failure dropped from there was tried again at once, and a minute later (review of #185).
# Many more of them: with one table more than it keeps, each failure would drop another one, and all be read at each look
_FAILED: 'OrderedDict[tuple, _Failed]' = OrderedDict()
FAILED_KEPT = 4096


_table_seconds = 0.0  # what counting whole tables has taken, for the callers that share one budget between layers


def table_seconds() -> float:
    """Seconds spent so far counting whole tables (``count_table``) and asking what is a view (``may_be_view``). A
    caller that lists many layers within one budget adds the difference to its deadline: a table counted for the first
    time must not eat what the filtered layers listed after it are given."""
    return _table_seconds


_tries = (-math.inf, 0.0)  # (when, the seconds the new tries of tables that failed have taken since): ``may_try``


def may_try() -> bool:
    """Whether a whole table whose count failed may be tried again now, for the ``again`` of ``count_table``: not once
    such tries have taken ``TABLE_BUDGET`` in the last ``TRIES_EVERY`` seconds, whoever asked. The tables that failed
    together, on a cold disk, are due together a minute later: their tries held the interface one after the other, a
    quarter of a second each (review of #185). Those left are tried when they are asked for again. The time of the other
    counts is left out: two tables of a file written all the time, counted at each turn, would leave none to a third."""
    global _tries
    now = _clock()
    if now - _tries[0] >= TRIES_EVERY:
        _tries = (now, 0.0)
    return _tries[1] < TABLE_BUDGET


def counts_table(layer: Any) -> bool:
    """Whether what ``layer`` shows is a whole table of a GeoPackage, which ``count_table`` counts when QGIS does not:
    it says itself when a count that failed is made again, so a number missing may be asked again and again."""
    try:
        return table_of(layer) is not None and not (layer.subsetString() or '').strip()
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return False


def _whole_table(layer: Any, count: int, again: bool = True) -> Optional[int]:
    """The features of a GeoPackage table with no subset, ``count`` being what ``featureCount()`` says of it.

    From ``APPROX_FROM`` rows QGIS does not count a table without a row for it in ``gpkg_ogr_contents``: it answers
    ``MAX(fid) - MIN(fid) + 1``, too many when fids have holes. ``count`` is kept when that row says ``APPROX_FROM`` or
    more, which QGIS read there (GDAL keeps it right), or when it is not a table this module reads (a layer of one geometry type out of a mixed
    table, QGIS counts it by reading); else the table is counted, within ``TABLE_BUDGET`` seconds of its own. A layer
    being edited keeps ``count`` when its provider says fewer than ``APPROX_FROM`` (QGIS counted the table itself),
    else adds its edits to the count of its file (``_edits``: its file does not hold them yet). ``again``:
    ``count_table``.
    """
    try:
        edits: Optional[int] = 0
        if layer.isModified():  # the file does not hold the edits yet: QGIS counts them in
            told = _known(layer.dataProvider().featureCount())
            if told is None:
                return None
            if told < APPROX_FROM:  # counted by QGIS (or read from gpkg_ogr_contents): right, edits included
                return count
            edits = _edits(layer, count, told)
        path, table, index = source_parts(layer.source())
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None
    if path is None:
        return count
    if path.startswith('/vsimem/'):
        counted = _count_in_memory(path, table, index)
        return None if counted is None or edits is None else counted + edits
    counted = count_table((path, table, index), again)
    if isinstance(counted, _Held):  # under the threshold QGIS did not read it, and says more than it: which is right?
        return count if counted >= APPROX_FROM else None
    return None if counted is None or edits is None else counted + edits


def _count_in_memory(path: str, table: str, index: int) -> Optional[int]:
    """The features of a table of a GeoPackage of ``/vsimem/``, which sqlite3 does not open: GDAL says the number
    ``gpkg_ogr_contents`` holds (it keeps it right), or counts the rows; None when it cannot. No budget: GDAL does not
    stop a ``COUNT(*)``, and the file is in memory."""
    try:
        from osgeo import gdal
    except ImportError:
        return None
    gdal.PushErrorHandler('CPLQuietErrorHandler')
    dataset = layer = None
    try:
        dataset = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=['GPKG'])
        layer = None if dataset is None else (dataset.GetLayerByName(table) if table else dataset.GetLayer(index))
        return None if layer is None else _known(layer.GetFeatureCount())
    except RuntimeError:  # GDAL exceptions turned on by someone else
        return None
    finally:
        layer = dataset = None
        gdal.PopErrorHandler()


class _Held(int):
    """The number of features ``gpkg_ogr_contents`` holds for a table, which was not counted."""

    __slots__ = ()


def count_table(where: Tuple[str, str, int], again: bool = True) -> Optional[int]:
    """The features of the table ``where`` of a GeoPackage (``table_of``), whatever filters and edits its layers hold:
    counted in its file, read only, within ``TABLE_BUDGET`` seconds, or found for its file as it is.

    A count that fails, or is cut by that budget, is remembered (a cold table of a million rows would otherwise freeze
    the interface for the budget at every call): None then, but for one more try ``RETRY_AFTER`` seconds later (a cold
    disk had the layer leave the band and the map of the panels for the whole session), and for another state of its file
    (``_Failed.again``). ``again`` False: not in this call, for a caller that spaces the tries of several tables.
    """
    global _table_seconds, _tries
    key = _cache_key(*where, '')
    known = _remembered(key)
    if known is not None:
        return known
    failed = _FAILED.get(where)
    if failed is not None and not (again and failed.again(key)):
        return None
    started = _clock()
    try:
        counted = _count_rows(*where, TABLE_BUDGET)
    finally:
        took = _clock() - started
        _table_seconds += took
        if failed is not None:
            _tries = (_tries[0], _tries[1] + took)
    if counted is _NOT_TRIED:
        return None
    if counted is None:
        _FAILED[where] = _Failed(key, failed)
        _FAILED.move_to_end(where)
        while len(_FAILED) > FAILED_KEPT:
            _FAILED.popitem(last=False)
        return None
    _FAILED.pop(where, None)
    if key is not None:  # the number of GDAL too: the panels ask twice a second, not opening the file each time
        _remember(key, counted)
    return counted


def table_of(layer: Any) -> Optional[Tuple[str, str, int]]:
    """``(path, table, index)`` of the table a GeoPackage layer shows, for ``count_table``; None for any other layer, for
    one of one geometry type out of a mixed table, and for a file of ``/vsimem/``, that sqlite3 does not open."""
    try:
        path, table, index = source_parts(layer.source()) if _is_geopackage(layer) else (None, '', 0)
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None
    return None if path is None or path.startswith('/vsimem/') else (path, table, index)


def _edits(layer: Any, count: int, told: int) -> Optional[int]:
    """What the edits of ``layer`` add to the features of its file: ``count``, its ``featureCount()``, holds them
    (features added less those deleted), ``told``, that of its provider, not. None in a transaction, where the
    provider counts the edits on a connection of its own that another reader of the file does not see."""
    transaction = getattr(layer.dataProvider(), 'transaction', None)
    if callable(transaction) and transaction() is not None:
        return None
    return count - told


def _buffered(layer: Any) -> Optional[int]:
    """What the edits of a filtered ``layer`` add to its features, as QGIS counts them (``_edits``): those added less
    those deleted, whatever its filter; 0 when it has none, None when it is not known. Nothing is read."""
    if not layer.isModified():
        return 0
    count, told = layer.featureCount(), _known(layer.dataProvider().featureCount())
    if told is None or not isinstance(count, int):
        return None
    return _edits(layer, count, told)  # ``count`` is under 0 when more of them are deleted than the filter keeps


def shown_count(layer: Any, counted: int, edits: int, budget: Optional[float] = None) -> Optional[int]:
    """What a filtered GeoPackage ``layer`` shows, ``counted`` being what its file keeps under its subset and ``edits``
    what its edits add to it (``_buffered``); None when it is not known.

    QGIS shows a feature added out of the subset, and still shows one changed to fall out of it, until they are saved:
    what is shown is the count of the file, more the features added, less those deleted (checked in QGIS 3.28, 3.44
    and 4.4, 24/12/2026) that the file gives (``_not_given``)."""
    try:
        missing = _not_given(layer, DELETED_BUDGET if budget is None else budget) if layer.isModified() else 0
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None
    return None if missing is None else _known(counted + edits + missing)


def _deleted(layer: Any) -> frozenset:
    """The ids of the features the edits of ``layer`` delete."""
    buffer = layer.editBuffer() if hasattr(layer, 'editBuffer') else None
    ids = buffer.deletedFeatureIds() if buffer is not None else ()
    return frozenset(ids) if isinstance(ids, (set, frozenset, list, tuple)) else frozenset()


def _not_given(layer: Any, budget: float) -> Optional[int]:
    """Of the features the edits of a filtered GeoPackage ``layer`` delete, those its file does not give under its
    subset: nothing to take off its count. One the subset hides, deleted by its id (a script, another plugin, or
    selected by its id: QGIS keeps it, where a filter set empties the selection), or one another layer or another
    program deleted from the file meanwhile.

    Read by their ids, once for the file as it is and these ids (``told``, the count of its provider, stands for a file
    of ``/vsimem/``, which has no state), within ``budget`` seconds, ``DELETED_BUDGET`` at most. None when it cannot be
    told (a file locked, a subset too long to read or that is more than a condition, more than ``DELETED_MOST`` of
    them): the number is exact or not said. It is not tried again at each feature deleted, but ``RETRY_AFTER`` seconds
    later."""
    provider, subset = layer.dataProvider(), layer.subsetString() or ''
    told = provider.featureCount()
    if told - layer.featureCount() > DELETED_MOST:  # not even copied
        return None
    ids = _deleted(layer)
    if not ids or not subset.strip():
        return 0
    path, table, index = source_parts(layer.source())
    names = [provider.fields().at(at).name() for at in provider.pkAttributeIndexes()]
    if path is None or len(names) != 1 or len(ids) > DELETED_MOST:
        return None
    state = _cache_key(path, table, index, subset) or (path, told, table, index, subset)
    found = _DELETED.pop((state, ids), None)
    if found is None:
        allowed = min(budget, DELETED_BUDGET)
        if allowed <= 0 or _clock() < _NOT_TOLD.get(state, 0.0):
            return None
        column = names[0].replace('"', '""')
        given = _read_count(path, table, index, f'"{column}" IN ({",".join(map(str, sorted(ids)))}) AND ({subset}\n)',
                            allowed)
        if given is None:
            if allowed == DELETED_BUDGET:
                _keep(_NOT_TOLD, state, _clock() + RETRY_AFTER)
            return None
        found = len(ids) - given
    _keep(_DELETED, (state, ids), found)
    return found


def _keep(kept: 'OrderedDict[tuple, Any]', key: tuple, value: Any) -> None:
    """``value`` for ``key``, the last of the ``DELETED_KEPT`` that ``kept`` holds."""
    kept[key] = value
    while len(kept) > DELETED_KEPT:
        kept.popitem(last=False)


def edited_state(layer: Any) -> Any:
    """What a count of ``layer`` answers to beside its filter and its own count, for who keeps one: False when it has no
    edits, else its file as it is and the features deleted when it is counted there (a filtered GeoPackage), True for
    any other. Saved then edited again between two looks, its filter keeps other features while its own count is the
    same; so does one deleted in the place of another that its filter hides (``_not_given``)."""
    if not layer.isModified():
        return False
    return (file_state(layer), _deleted(layer)) if _counted_table(layer, edited=True) is not None else True


def file_state(layer: Any) -> Optional[tuple]:
    """The file of a filtered GeoPackage layer as it is now, and its filter: what a count of it is kept for. None for a
    layer that is not counted there (``_counted_table``), and for a file whose state cannot be told."""
    table = _counted_table(layer, edited=True)
    return _cache_key(*table) if table is not None else None


def shown_state(layer: Any) -> Optional[tuple]:
    """The file a GeoPackage layer is counted in as it is now, filtered (``file_state``) or a whole table of
    ``APPROX_FROM`` rows or more (``_whole_table``): a number kept for another state of it may be wrong. None for any
    other layer, whose own count is not asked (a request to a service, or to a database), and for a file that is not
    there."""
    try:
        if (layer.subsetString() or '').strip():
            return file_state(layer)
        large = _is_geopackage(layer) and (_known(layer.featureCount()) or 0) >= APPROX_FROM
        table = table_of(layer) if large else None
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None
    return None if table is None else _cache_key(*table, '')


def was_read(layer: Any, budget: float) -> bool:
    """Whether a filtered GeoPackage layer was read for its file as it is now, within ``budget`` seconds or more,
    whatever that gave: a number (``counted_before``), or none in that time. Its edits do not matter, the file does not
    hold them."""
    key = file_state(layer)
    return key is not None and (key in _CACHE or _SPENT.get(key, -1.0) >= budget)


# {what was counted, for its file as it is: the longest budget a count that gave nothing had}
_SPENT: 'OrderedDict[tuple, float]' = OrderedDict()
_NOT_TRIED = object()  # no time to read anything: nothing to remember
DELETED_BUDGET = 0.25  # seconds to look in the file for the features the edits of a layer delete
DELETED_MOST = 50_000  # of them, past which they are not looked for
DELETED_KEPT = 32
# {(the file as it is and the filter, the ids the edits delete): how many of them the file does not give}
_DELETED: 'OrderedDict[tuple, int]' = OrderedDict()
_NOT_TOLD: 'OrderedDict[tuple, float]' = OrderedDict()  # {the file as it is and the filter: when to try again}


def _count_rows(path: str, table: str, index: int, budget: float) -> Any:
    """``SELECT COUNT(*)`` of a table of the GeoPackage at ``path``, read only, stopped past ``budget`` seconds; None
    then or on an error, ``_NOT_TRIED`` without a budget. The number ``gpkg_ogr_contents`` holds for this table, a
    ``_Held``, from ``APPROX_FROM``, as QGIS reads it (GDAL keeps it right), and under it when the count fails."""
    if budget <= 0:
        return _NOT_TRIED
    deadline, held = _clock() + budget, None
    if not table:
        table = _table_name(path, index)
        if not table:
            return None
    try:
        # Not waited for when another connection locks the file (timeout 0), as for the reading of a subset.
        with closing(sqlite3.connect(f"file:{pathname2url(path)}?mode=ro", uri=True, timeout=0)) as database:
            # COUNT(*) is one step of SQLite that a progress handler cannot cut: the statement is interrupted from
            # another thread once the budget is spent.
            timer = threading.Timer(max(deadline - _clock(), 0.0), database.interrupt)
            timer.daemon = True
            timer.start()
            try:
                held = _held_count(database, table)
                if held is not None and held >= APPROX_FROM:
                    return _Held(held)
                row = _count_of(database, table, deadline)
            finally:
                timer.cancel()
                timer.join()  # before the connection is closed: an interrupt of a closed one raises
    except (sqlite3.Error, OSError, ValueError):
        # Interrupted past the budget, locked, no such table, not a database; a path the OS refuses (pathname2url on
        # Windows)
        return None if held is None else _Held(held)
    return row[0] if row and isinstance(row[0], int) else None


# Functions GDAL and SpatiaLite add to SQLite, in lower case, that a view of a GeoPackage may call for its columns. None
# that aggregates (ST_Union, ST_Collect, Extent…): without a GROUP BY such a view is one row, and SQLite, told that the
# function is a plain one, would count those of its table.
_PLAIN_FUNCTIONS = frozenset((
    'st_area', 'st_length', 'st_perimeter', 'st_x', 'st_y', 'st_z', 'st_m', 'st_minx', 'st_maxx', 'st_miny', 'st_maxy',
    'st_centroid', 'st_pointonsurface', 'st_envelope', 'st_boundary', 'st_convexhull', 'st_buffer', 'st_simplify',
    'st_transform', 'st_makevalid', 'st_isvalid', 'st_isempty', 'st_geometrytype', 'st_srid', 'st_npoints',
    'st_numgeometries', 'st_startpoint', 'st_endpoint', 'st_distance', 'st_astext', 'st_geomfromtext'))
_NO_FUNCTION = re.compile(r'no such function: (\w+)$')


def _not_here(*_arguments: Any) -> None:
    raise ValueError("a function of GDAL")


def _count_of(database: Any, table: str, deadline: float) -> Any:
    """The row of ``SELECT COUNT(*)`` of ``table``. A view that calls a function GDAL adds to SQLite (« ST_Area(geom) AS
    area ») is refused by sqlite3, which does not know it: that function is given (``_PLAIN_FUNCTIONS``), and fails if it
    is called. For a column alone, which a count does not read, SQLite does not call it: that count is exact. When the
    rows depend on it (WHERE, DISTINCT), or when this SQLite computes the column all the same (GROUP BY; LIMIT and UNION
    ALL before 3.42), it is called: an error, so no number."""
    # A table name cannot be a bound parameter: it is quoted, its own quotes doubled.
    query, given = 'SELECT COUNT(*) FROM "%s"' % table.replace('"', '""'), set()  # nosec B608 - quoted identifier
    while True:
        if _clock() >= deadline:  # the interruption of ``_count_rows`` came between two statements: it is lost
            raise sqlite3.OperationalError('interrupted')
        try:
            return database.execute(query).fetchone()
        except sqlite3.OperationalError as exc:
            missing = _NO_FUNCTION.search(str(exc))
            name = missing.group(1).lower() if missing is not None else ''
            if name not in _PLAIN_FUNCTIONS or name in given:
                raise
            given.add(name)
            database.create_function(name, -1, _not_here)


def _held_count(database: Any, table: str) -> Optional[int]:
    """The number of features ``gpkg_ogr_contents`` holds for ``table``; None without a row for it, or with a NULL one:
    QGIS falls back on its fids then."""
    try:
        row = database.execute("SELECT feature_count FROM gpkg_ogr_contents WHERE table_name = ? COLLATE NOCASE",
                               (table,)).fetchone()
    except sqlite3.OperationalError as exc:
        if 'interrupted' in str(exc):
            raise
        return None  # no such table: a file not written by GDAL
    return _known(row[0]) if row else None


def _table_name(path: str, index: int) -> str:
    """The name of the layer of the GeoPackage at ``path`` that QGIS opens when its source names none."""
    try:
        from osgeo import gdal
    except ImportError:
        return ''
    gdal.PushErrorHandler('CPLQuietErrorHandler')
    dataset = layer = None
    try:
        dataset = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=['GPKG'])
        layer = None if dataset is None else dataset.GetLayer(index)
        return layer.GetName() if layer is not None else ''
    except RuntimeError:  # GDAL exceptions turned on by someone else
        return ''
    finally:
        layer = dataset = None
        gdal.PopErrorHandler()


def _counted_table(layer: Any, edited: bool = False) -> Optional[Tuple[str, str, int, str]]:
    """``(path, table, index, subset)`` of a filtered GeoPackage layer counted here; None for any other, and for one
    being edited unless ``edited`` (its file does not hold its edits)."""
    try:
        subset = (layer.subsetString() or '') if _is_geopackage(layer) else ''
        if not subset.strip() or (layer.isModified() and not edited):
            return None
        path, table, index = source_parts(layer.source())
    except (RuntimeError, AttributeError):
        return None
    if path is None or _QUERY.match(subset) or _NO_NUMBER.search(subset):
        return None
    return path, table, index, subset


def note_trial(trial: Any, count: int) -> None:
    """``count`` features were just read on ``trial``, a private copy of a layer under the filter it is about to get.

    Setting a filter on a GeoPackage layer makes QGIS (3.28 and later) reopen its file, which rewrites the header:
    the file is no longer "as it was", and the count made a moment ago on the copy was read a second time, then a
    third by whoever asked next (2026-11-14: three readings of 60 000 features for one filter). ``adopt_trial``
    gives the count to the layer once the filter is set.
    """
    table = _counted_table(trial)
    if table is None or _known(count) is None:
        return
    _TRIALS[table] = (count, _clock())
    _TRIALS.move_to_end(table)
    while len(_TRIALS) > TRIALS_KEPT:
        _TRIALS.popitem(last=False)


def adopt_trial(layer: Any) -> None:
    """The filter of ``layer`` was just set: a count made on its copy under that very filter within
    ``TRIAL_WINDOW`` seconds is kept for the file as it is now. Nothing is read."""
    table = _counted_table(layer)
    found = _TRIALS.pop(table, None) if table is not None else None
    if found is None or _clock() - found[1] > TRIAL_WINDOW:
        return
    key = _cache_key(*table)
    if key is not None:
        _remember(key, found[0])


def features_to_read(layer: Any, budget: Optional[float] = None) -> int:
    """How many features reading ``layer`` goes through, for a limit on the reads of the main thread.

    The exact count, else ``featureCount()``: a GeoPackage count that left the subset out is the count of the whole
    table, never fewer than the layer shows. -1 when the provider does not know. What PostgreSQL only estimates is an
    ``Estimate`` (the guess of its planner for a filter not read within the budget, and for a view).
    """
    count = exact_feature_count(layer, budget)
    if count is None:
        try:
            count = _at_most(layer)
        except (RuntimeError, AttributeError):
            return -1
        if isinstance(count, int) and count > 0 and estimated_count(layer):
            count = Estimate(count)
    return count if isinstance(count, int) else -1


def _at_most(layer: Any) -> Any:
    """``layer.featureCount()``, the features the edits of a filtered layer delete put back: QGIS takes off one its
    filter hides too, and could say fewer than are shown. -1 when its provider does not know: its edits alone. What has
    no edits says its own count."""
    count, modified = layer.featureCount(), getattr(layer, 'isModified', None)
    if isinstance(count, int) and modified is not None and modified() and (layer.subsetString() or '').strip():
        return -1 if _known(layer.dataProvider().featureCount()) is None else count + len(_deleted(layer))
    return count


def count_up_to(layer: Any, most: int, budget: Optional[float] = None, exact: bool = False) -> int:
    """Whether reading ``layer`` goes through more than ``most`` features, for a reading of the main thread that only
    this count keeps under that limit: a number over ``most`` when it does, -1 when it is not known.

    ``layer.featureCount()`` when it is within ``most`` (``_at_most``): never under the real count, but what PostgreSQL
    only guesses.
    Over it, ``features_to_read``: that of a filtered GeoPackage can be the count of its whole table. ``exact``: the
    number itself serves, a filtered GeoPackage is counted within ``most`` too (``budget``, as for the rest of it).

    That guess was 125 for the 168 099 features of a view: a limit let them all through (25/12/2026). What PostgreSQL
    only estimates (``estimated_count``) is counted by its ids, as far as ``most`` + 1, which says « more than
    ``most`` »; but a table whose ``reltuples`` is over ``most`` already, whose ``Estimate`` is given. ``budget`` does
    not cut that count, and the wait for its first id is not bounded: the reading that follows is longer. A server lost
    meanwhile gives no feature, 0 here as for that reading.
    """
    try:
        if not estimated_count(layer):
            count = -1 if exact else _at_most(layer)
            return count if isinstance(count, int) and 0 <= count <= most else features_to_read(layer, budget)
        told = None if (layer.subsetString() or '').strip() else exact_feature_count(layer)
        if told is not None and told > most:
            return told
        return sum(1 for _feature in layer_features(layer, _ids_only().setLimit(most + 1)))
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return -1


def told_count(layer: Any) -> Optional[int]:
    """The number of features to say of ``layer`` where it is not read for it (a tooltip, the history): that of its
    provider, an ``Estimate`` for the ``reltuples`` of PostgreSQL. None when it is the guess of its planner (a filter,
    a view), or when a GeoPackage may leave its filter out and nothing counted it for its file as it is. A large
    GeoPackage table without a filter is not counted either (``_whole_table``): what QGIS says of it."""
    try:
        if not (layer.subsetString() or '').strip():
            return exact_feature_count(layer) if estimated_count(layer) else _known(layer.featureCount())
        if estimated_count(layer):
            return None
        if _is_geopackage(layer) and not read_by_qgis(layer):
            return counted_before(layer)
        return _known(layer.featureCount())
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile
        return None


def source_parts(source: str) -> Tuple[Optional[str], str, int]:
    """``(path, layer name, layer index)`` of an OGR source; path None when it is not counted here.

    The layer index is the one QGIS opens when the source names no layer. Not counted: a layer of one geometry type
    out of a mixed table (QGIS counts it by reading, the table holds every type) and a path that is no local file.
    """
    parts = source.split('|')
    options = _options(source)
    try:
        index = int(options.get('layerid') or 0)
    except ValueError:
        return None, '', 0
    virtual = parts[0].startswith('/vsimem/')
    if virtual:
        try:
            from osgeo import gdal
            virtual = gdal.VSIStatL(parts[0]) is not None
        except ImportError:
            virtual = False
    if options.get('geometrytype') or not (virtual or _file_times(parts[0]) is not None):
        return None, '', 0
    return parts[0], options.get('layername', ''), index


def _options(source: str) -> dict:
    """The options of an OGR source, after its path: ``layername``, ``layerid``, ``geometrytype``…, their names in
    lower case (QGIS reads them so, QgsOgrProviderMetadata::decodeUri)."""
    options = {}
    for part in source.split('|')[1:]:
        key, _, value = part.partition('=')
        key = key.lower()
        if key == 'subset':  # the last option, and its text may hold "|"
            break
        options[key] = value
    return options


def _cache_key(path: str, table: str, index: int, subset: str) -> Optional[tuple]:
    """The file as it is (time and size of the file and of its write-ahead log) and what is counted in it. An empty log
    says nothing: reading a file left in that mode makes one, and what was just counted was lost."""
    if path.startswith('/vsimem/'):
        return None  # the virtual filesystem supplies no reliable edit timestamp; never reuse a stale count
    times = _file_times(path)
    return None if times is None else (path, times, table, index, subset)


# ``files``: {path: ``_file_times``} during one look at several layers (``one_look``), for the thread that makes it; none
# out of it: asked of the system each time
_look = threading.local()


@contextmanager
def one_look() -> Iterator[None]:
    """One look at several layers: the state of a file is asked of the system once, not
    three times for each of its layers. Ten filtered layers of one file on a slow disk took 220 ms of each half second
    (26/12/2026). A file written during the look is another one at the next look: what was counted meanwhile is kept for
    the state of before, which does not come back."""
    before = getattr(_look, 'files', None)
    _look.files = {} if before is None else before
    try:
        yield
    finally:
        _look.files = before


def _file_times(path: str) -> Optional[tuple]:
    """The time and the size of the file at ``path``, then those of its write-ahead log unless it is empty; None when it
    is no file, or cannot be asked."""
    look = getattr(_look, 'files', None)
    if look is not None and path in look:
        return look[path]
    times: Optional[tuple] = None
    try:
        found = os.stat(path)
        if stat.S_ISREG(found.st_mode):
            times = ((found.st_mtime_ns, found.st_size),)
            try:
                log = os.stat(path + '-wal')
                times += ((log.st_mtime_ns, log.st_size),) if log.st_size else ()
            except OSError:  # none, most often
                pass
    except (OSError, ValueError):  # ValueError: a path no system takes (a null character)
        times = None
    if look is not None:
        look[path] = times
    return times


def _known(count: Any) -> Optional[int]:
    """``count`` when it is a number of features; None for -1 (unknown) and -2 (not counted yet)."""
    return count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None


class Estimate(int):
    """A number of features PostgreSQL estimates (``estimated_count``), said « ≈ » wherever it is written (decision of
    Simon of 23/12/2026). An int: a sum or a difference of it is a plain one, said exact unless marked again.
    ``estimated`` tells it where this module is not imported (``target_matches.left``, loaded alone by its tests)."""

    __slots__ = ()
    estimated = True


class Approximate(Estimate):
    """The features a layer shows, counted, when its filter does not keep exactly what was asked (result_notes.py): said
    « ≈ » too. ``counted``: unlike what PostgreSQL estimates, it can be compared with another count of the layer."""

    __slots__ = ()
    counted = True


def of_result(layer: Any, count: Optional[int]) -> Optional[int]:
    """``count``, that of the features ``layer`` shows, as it is written for the user: ``Approximate`` when a note says
    why its filter is not exactly the one asked (main thread, 2026-12-28)."""
    from .result_notes import result_note
    if count is None or isinstance(count, Estimate) or not result_note(layer):
        return count
    return Approximate(count)


class EstimatedRatio(float):
    """A ratio computed from an ``Estimate``, said « ≈ » as it is (a figure « per » of the panels)."""

    __slots__ = ()
    estimated = True


def count_text(count: Optional[int]) -> str:
    """``12,438``, ``≈ 12,438`` for an ``Estimate``, ``?`` when the count is not known."""
    if count is None or count < 0:
        return "?"
    return "{}{:,}".format("≈\u00a0" if getattr(count, "estimated", False) else "", count)


def _estimate(layer: Any, count: int) -> Optional[int]:
    """``count``, the ``featureCount()`` of a layer whose count PostgreSQL estimates, as an ``Estimate``; None when it
    estimates nothing: ``reltuples`` 0 of a table never analysed (PostgreSQL 13 and before; the planner never guesses
    0 rows), or the edits of the layer added to the -1 or the 0 of its provider (« 2 » for 3 features added to -1)."""
    if count == 0:
        return None
    if layer.isModified():
        provider = layer.dataProvider()
        told = provider.featureCount() if provider is not None else count
        if not isinstance(told, int) or told <= 0:
            return None
    return Estimate(count)


_ESTIMATED = re.compile(r"""\bestimatedmetadata\s*=\s*['"]?(true|1)\b""", re.IGNORECASE)


def _estimated_postgres(layer: Any) -> bool:
    """Whether ``layer`` is a PostgreSQL layer opened with ``estimatedmetadata=true``, in the main thread.

    With a subset, ``featureCount()`` of such a layer is the « Plan Rows » of an ``EXPLAIN`` of the filtered query,
    the guess of the planner, not a ``COUNT(*)`` (QgsPostgresProvider::featureCount): 1 for the 8 zones a spatial
    filter kept in the project of the user (22/12/2026). In a task (``facts_of``) the layer is not read here.
    """
    return ((provider_key_of(layer) or '').lower() == 'postgres' and facts_of(layer) is None
            and bool(_ESTIMATED.search(layer.source() or '')))


# The table of a PostgreSQL source, as QgsDataSourceUri writes it: ``table="schema"."name"``, ``table="name"`` (``\"``
# inside), or unquoted. Its filter, `` sql=``, is written last and may hold any text: the first one is the table
_TABLE = re.compile(r"""(?:^|\s)table=(?:"([^"\\]*(?:\\.[^"\\]*)*)"(\.")?|(\S*))""")


def estimated_count(layer: Any) -> bool:
    """Whether ``layer.featureCount()`` is an estimate of PostgreSQL, in the main thread: that of a table or a view
    opened with ``estimatedmetadata=true``, ``reltuples`` without a filter, the « Plan Rows » of an ``EXPLAIN`` with
    one or for a view. Not that of a layer of a SQL query, a ``count(*)`` (QgsPostgresProvider::featureCount): its
    table, without a schema, is the query between parentheses (mIsQuery). What the panels say « ≈ » (decision of
    Simon of 23/12/2026), never read again for it; nothing for a view without a filter (``may_be_view``).
    ``estimatedmetadata`` is looked for before the table, where QgsDataSourceUri writes it: neither the query nor the
    filter can say it."""
    try:
        if (provider_key_of(layer) or '').lower() != 'postgres' or facts_of(layer) is not None:
            return False
        source = layer.source() or ''
        table = _TABLE.search(source)
        if not _ESTIMATED.search(source[:table.start()] if table else source):
            return False
        if table is None or table.group(2):  # no table told, or one in a schema
            return True
        if table.group(1) is not None:
            return not (table.group(1).startswith('(') and table.group(1).endswith(')'))
        return not table.group(3).startswith('(')  # unquoted: its query stops at its first space
    except (AttributeError, RuntimeError, TypeError):  # a layer deleted meanwhile
        return False


VIEWS_KEPT = 1000  # relations
_VIEWS: 'OrderedDict[tuple, bool]' = OrderedDict()  # {(connection, schema, name): whether it is a view}, once told
_SILENT: Dict[str, float] = {}  # {connection: when it may be asked again: it did not answer, or is being asked}


def may_be_view(layer: Any) -> bool:
    """Whether ``layer`` shows a view of PostgreSQL without a filter, opened with ``estimatedmetadata=true``, or a
    relation its server did not tell from one: its ``featureCount()`` is no number to say.

    PostgreSQL keeps no number of rows for a view: QGIS says the « Plan Rows » of an ``EXPLAIN`` for it, filtered or
    not, the guess of the planner. That guess was 125 for the 168 099 features of a view with a spatial EXISTS
    (QGIS LTR, PostgreSQL 16, 25/12/2026). With a filter it is read within a budget, as a table is. A materialized
    view has its ``reltuples``.
    ``pg_class`` is asked what the relation is by the provider connection of QGIS, on the calling thread, and its answer
    kept for the session. A connection that does not answer is not asked again before ``RETRY_AFTER`` seconds, nor
    while it is being asked (a password window runs the event loop); that of a layer that is not valid never is. What
    this takes is added to ``table_seconds``.
    """
    global _table_seconds
    try:
        if not estimated_count(layer) or (layer.subsetString() or '').strip() or not layer.isValid():
            return False
        uri = layer.dataProvider().uri()
        connection = uri.connectionInfo(False)
        key = (connection, uri.schema(), uri.table())
    except (AttributeError, RuntimeError):  # a layer deleted meanwhile
        return False
    known = _VIEWS.get(key)
    if known is not None:
        return known
    started = _clock()
    if started < _SILENT.get(connection, -math.inf):
        return True
    _SILENT[connection] = math.inf
    found = _is_view(uri)
    now = _clock()
    _table_seconds += now - started
    if found is None:
        _SILENT[connection] = now + RETRY_AFTER
        return True
    _SILENT.pop(connection, None)
    _VIEWS[key] = found
    while len(_VIEWS) > VIEWS_KEPT:
        _VIEWS.popitem(last=False)
    return found


def _is_view(uri: Any) -> Optional[bool]:
    """Whether the relation of ``uri`` is a view, as its server says (False when it is not there any more); None when
    the server does not answer."""
    schema, name = ("'%s'" % part.replace("'", "''") for part in (uri.schema(), uri.table()))
    # Not a cast to regclass: a relation that is gone is no error here, and the oldest servers read it
    where = f"n.nspname = {schema}" if uri.schema() else "pg_catalog.pg_table_is_visible(c.oid)"
    try:
        from qgis.core import QgsProviderRegistry
        connection = QgsProviderRegistry.instance().providerMetadata('postgres').createConnection(uri.uri(False), {})
        rows = connection.executeSql(
            "SELECT c.relkind::text FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE c.relname = {name} AND {where}")  # nosec B608 - quoted texts
        return bool(rows) and str(rows[0][0]) == 'v'
    except Exception as exc:  # no connection (QgsProviderConnectionException): not known
        logger.debug("What the relation %s is was not read: %s", name, exc)
        return None


def _ids_only() -> Any:
    """A request of the ids alone: neither geometry nor attribute travels from the server."""
    from qgis.core import QgsFeatureRequest
    return QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes()


def _read_ids(layer: Any, budget: float) -> Optional[int]:
    """The features ``layer`` shows, its edits included, read as QGIS reads them; None past ``budget``.

    As a GeoPackage read by GDAL: the clock is looked at every ``CLOCK_EVERY`` features, and past the budget there is
    no number rather than the guess of the planner. The wait for the first feature is not bounded.
    """
    if budget <= 0:
        return None
    deadline = _clock() + budget
    count = 0
    try:
        for _feature in layer_features(layer, _ids_only()):
            if count % CLOCK_EVERY == 0 and _clock() > deadline:
                return None
            count += 1
    except (RuntimeError, AttributeError):  # a layer deleted meanwhile, a connection lost
        return None
    return count


def _is_geopackage(layer: Any) -> bool:
    if (provider_key_of(layer) or '').lower() != 'ogr':
        return False
    provider = layer.dataProvider()
    return provider is not None and (provider.storageType() or '').upper() == 'GPKG'


def _read_count(path: str, table: str, index: int, subset: str, budget: float) -> Optional[int]:
    """The features GDAL reads from the layer of ``path`` under ``subset``; None past ``budget`` or on an error.

    In a task, without the lock of SQLite: setting a filter on a layer of the file waits for it, with the interface held
    for the rest of the count (0.34 s of the 0.4 s of 360 000 features in QGIS 4.4, 2026-12-28). QGIS reads its own
    layers so. Nothing found, or no number, is read again with it: another program may have been writing the file."""
    if threading.current_thread() is threading.main_thread():
        return _read_file(path, table, index, subset, budget)
    deadline = _clock() + budget
    return _read_file(path, table, index, subset, budget, open_options=['NOLOCK=YES']) \
        or _read_file(path, table, index, subset, deadline - _clock())


def _read_file(path: str, table: str, index: int, subset: str, budget: float, **options: Any) -> Optional[int]:
    """``_read_count``, the file opened with ``options``."""
    if budget <= 0:
        return None
    try:
        from osgeo import gdal
    except ImportError:
        return None
    deadline = _clock() + budget
    gdal.PushErrorHandler('CPLQuietErrorHandler')  # errors of this thread, read below
    # A locked file is not waited for, on this thread only (GDAL 3.4 has the setting, 3.2 not: 5 s of waiting).
    local_option = getattr(gdal, 'SetThreadLocalConfigOption', None)
    busy = gdal.GetThreadLocalConfigOption('SQLITE_BUSY_TIMEOUT', None) if local_option else None
    if local_option:
        local_option('SQLITE_BUSY_TIMEOUT', '0')
    dataset = layer = feature = None
    try:
        gdal.ErrorReset()
        dataset = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=['GPKG'], **options)
        layer = None if dataset is None else (dataset.GetLayerByName(table) if table else dataset.GetLayer(index))
        if layer is None or layer.SetAttributeFilter(subset) != 0 or _failed(gdal):
            return None
        definition = layer.GetLayerDefn()
        layer.SetIgnoredFields(
            [definition.GetFieldDefn(i).GetName() for i in range(definition.GetFieldCount())]
            + [definition.GetGeomFieldDefn(i).GetName() for i in range(definition.GetGeomFieldCount())]
            + ['OGR_GEOMETRY', 'OGR_STYLE'])
        gdal.ErrorReset()  # a field not ignored only makes the reading longer
        if _by_batches(gdal, layer, subset):
            count = _count_batches(layer, deadline)
            if count is not _FEATURE_BY_FEATURE:
                return None if count is None or _failed(gdal) else count
            layer.ResetReading()
            gdal.ErrorReset()
        count = 0
        feature = layer.GetNextFeature()
        while feature is not None:
            count += 1
            if (count == 1 or count % CLOCK_EVERY == 0) and _clock() > deadline:
                return None
            feature = layer.GetNextFeature()
        return None if _failed(gdal) else count
    except RuntimeError:  # GDAL exceptions turned on by someone else
        logger.debug("Features of %s not counted", table or path, exc_info=True)
        return None
    finally:
        feature = layer = dataset = None
        if local_option:
            local_option('SQLITE_BUSY_TIMEOUT', busy)
        gdal.PopErrorHandler()


_FEATURE_BY_FEATURE = object()  # no batches here after all: read the features


def _by_batches(gdal: Any, layer: Any, subset: str) -> bool:
    """Whether ``subset`` is a plain condition and this GDAL reads it by batches as it reads it by features."""
    if _NOT_PLAIN.search(subset) or not hasattr(layer, 'GetArrowStream'):
        return False
    try:
        return int(gdal.VersionInfo('VERSION_NUM')) >= ARROW_FROM
    except (AttributeError, TypeError, ValueError):
        return False


def _count_batches(layer: Any, deadline: float) -> Any:
    """The features of ``layer`` under its filter, read by batches of ``ARROW_BATCH``; None past ``deadline``,
    ``_FEATURE_BY_FEATURE`` when GDAL gives no batches for this layer."""
    stream = layer.GetArrowStream([f'MAX_FEATURES_IN_BATCH={ARROW_BATCH}'])
    if stream is None:
        return _FEATURE_BY_FEATURE
    count = 0
    while True:
        batch = stream.GetNextRecordBatch()
        if batch is None:
            return count
        count += batch.GetLength()
        if _clock() > deadline:
            return None


def _failed(gdal) -> bool:
    """Whether GDAL failed in this thread since the last ``ErrorReset``."""
    return gdal.GetLastErrorType() >= gdal.CE_Failure
