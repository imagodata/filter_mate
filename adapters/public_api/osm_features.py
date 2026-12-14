# -*- coding: utf-8 -*-
"""OpenStreetMap features for the agent: what carries the tags asked in an area, brought in as layers.

Main thread only, plain dicts out. The query is written by ``core/agent/osm.py`` from tags checked one by one, sent
to an Overpass server the user allowed, and its answer (OpenStreetMap XML) is written in the project's store (the temporary folder of
QGIS), bounded in size and in time and ended by Stop. GDAL reads it in a worker thread and the features that carry one
of the tags are kept in a GeoPackage of that store, one layer per kind of geometry. Each layer made is added to the
project, so undoing the turn of the chat removes it (``adapters/agent/turn_effects.py``).
"""
from __future__ import annotations

import logging
import io
import os
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

from ...core.agent.open_data import KIND_OVERPASS, megabytes, resolve_platform
from ..agent import data_store, source_metadata
from ...core.agent.osm import (
    ATTRIBUTION, GEOMETRIES, LAYER_KINDS, MAX_BYTES, OSM_TYPES, Tag, area_problem, closed_way_is_area,
    HANDOVER_WINDOW_S, SERVERS, SPACING_S, busy_note, busy_refusal, busy_words, columns, cut_problem, default_name,
    failure_words, gdal_config, is_busy, layer_title, matches, next_wait, overpass_query, read_tags, remark_busy,
    remark_problem, retry_after, slow_refusal, status_problem, status_refusal, way_tags,
)
from ...core.agent.elevation import quiet_message
from ..agent.bounded_http import STOPPED as HTTP_STOPPED, TOO_LARGE, TOO_LONG, HttpFailure, fetch, pause
from . import map_coherence
from .operations import running
from .terrain import STOPPED, _Gdal, _area_in_degrees, _attempt, _ended_error, _in_background

logger = logging.getLogger('FilterMate.OsmFeatures')

REQUEST_TIMEOUT_MS = 90_000  # the server may think for 60 s, then sends its answer
CHECK_TIMEOUT_MS = 20_000
COUNT_MARGIN_S = 15  # what the answer of a count may take on top of the time the server spends counting
_ORDER = ('polygons', 'lines', 'points')  # added in this order: each one goes by its kind (map_coherence)
_TOP_FIRST = ('points', 'lines', 'polygons')
_FORM = {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/osm3s+xml, application/xml'}
_NOT_WRITTEN = "the features could not be written in the temporary folder of QGIS (is the disk full?)"
_TEMPORARY = "the answer could not be written in the temporary folder of QGIS (is the disk full?)"
MAX_FALLBACKS = 2  # other servers asked when the one named is busy
_EARLY_S = 0.25  # a wait may end this much before its time: the server is asked all the same
_LAST: Dict[str, float] = {}  # when the last request to each server ended (time.monotonic), by its address
_CLOSED = "the project was closed"  # as the store of its data says it


class _Busy(ValueError):
    """A server that answered that it cannot take the request now: what it said, and for how long it asks to be left
    alone (None when it does not say)."""

    def __init__(self, words: str, wait: Optional[float] = None) -> None:
        super().__init__(words)
        self.words, self.wait = words, wait


class _Failed(ValueError):
    """A server that will not give this answer, whatever is waited: it did not answer, took its whole time, answered
    an error or something else. Another server may. ``words`` is what happened, without the name of the server nor
    anything to do about it: what a model reads names every server asked and says what to do once (``osm.busy_refusal``,
    ``osm.slow_refusal``). ``slow``: it could not count or finish in its time, which the area may be the cause of.
    """

    def __init__(self, words: str, slow: bool = False) -> None:
        super().__init__(words)
        self.words, self.slow = words, slow


def _wait(seconds: float) -> None:
    """``pause`` as the tool tells it.

    Raises:
        ValueError: Stopped.
    """
    try:
        pause(seconds)
    except HttpFailure:
        raise ValueError(STOPPED) from None


def _sent(url: str, **request: Any):
    """``fetch`` of a server, never sooner than ``SPACING_S`` after the request before it to the same server.

    Raises:
        HttpFailure: As ``fetch``.
        ValueError: Stopped while waiting for its turn.
    """
    left = SPACING_S - (time.monotonic() - _LAST.get(url, float('-inf')))
    if left > 0:
        _wait(left)
    try:
        return fetch(url, **request)
    finally:
        _LAST[url] = time.monotonic()


def _server(platform: str, extra_domains: str) -> str:
    """The address of an Overpass server the user allowed.

    Raises:
        ValueError: Not a platform of the list, or one of another kind.
    """
    try:
        kind, base = resolve_platform(platform, extra_domains)
    except ValueError:
        raise ValueError(f"{platform!r} is not an OpenStreetMap server of the list") from None
    if kind != KIND_OVERPASS:
        raise ValueError(f"{platform} is not an OpenStreetMap (Overpass) server")
    return base


def _ask(platform: str, url: str, query: str, path: str, store=None) -> None:
    """Send ``query`` to the server and copy its answer to ``path``, a file of ``store`` (the store of the project
    when none is given).

    Raises:
        _Busy: The server cannot take the request now.
        _Failed: It did not answer, took too long, answered an error or something that is not a whole answer.
        ValueError: Stopped, a query refused, an answer too large for the tool or for the server: what another
            server would say too; or an answer that could not be kept (a full disk, the project closed meanwhile).
            The message names the platform as the model did, never its address.
    """
    received = [0]
    unkept: List[str] = []  # why the store did not take a piece of the answer: no fault of the server
    virtual = data_store.is_managed(path)
    # The store the path was made in: once its project is closed it says so, where the store of the project opened
    # since would only fail to write in a folder that is gone ("is the disk full?").
    with ((store or data_store.store_for()).writer(path) if virtual else open(path, 'wb')) as out:
        def keep(chunk: bytes) -> None:
            try:
                (out if virtual else out.write)(chunk)
            except ValueError as exc:  # a full disk, the store past its size, the project closed
                unkept.append(str(exc))
                raise
            received[0] += len(chunk)
        try:
            reply = _sent(url, body=b'data=' + quote(query, safe='').encode('ascii'), headers=_FORM,
                          max_bytes=MAX_BYTES, timeout_ms=REQUEST_TIMEOUT_MS, sink=keep, decompress_freely=True)
        except HttpFailure as exc:
            if unkept:  # before anything else: the request ended on it, and another server changes nothing to it
                raise ValueError(unkept[0]) from None
            if str(exc) == HTTP_STOPPED:
                raise ValueError(STOPPED) from None
            if str(exc) == TOO_LARGE:
                raise ValueError(f"the answer of {platform} weighs more than {megabytes(MAX_BYTES)}: ask for a smaller "
                                 "area, or for fewer tags") from None
            if str(exc) == TOO_LONG:
                raise _Failed(f"had not finished after {REQUEST_TIMEOUT_MS // 1000} s", slow=True) from None
            if 'written to disk' in str(exc) or 'could not be kept' in str(exc):  # no fault of the server
                raise ValueError(_TEMPORARY) from None
            raise _Failed(f"did not answer: {exc}") from None
    _refused(platform, reply)
    with (io.BytesIO(data_store.read_bytes(path)) if virtual else open(path, 'rb')) as stream:
        head = stream.read(600)
        stream.seek(max(0, received[0] - 4000))
        tail = stream.read()
    if b'<osm' not in head:
        raise _Failed("answered with something that is not OpenStreetMap data")
    if remark_busy(tail):  # said in an answer (200) by some servers: busy, not a query too heavy
        raise _Busy("the server answers that it is too busy")
    problem = remark_problem(tail)
    if problem:  # its time or its memory spent on this area: another server has the same limits
        raise ValueError(f"{platform}: {problem}")
    problem = cut_problem(tail)
    if problem:
        raise _Failed(problem)


def _refused(platform: str, reply) -> None:
    """Raise what a status that is not 200 means.

    Raises:
        _Busy: 429, 502, 503, 504.
        ValueError: A query refused (400): every server refuses it.
        _Failed: Any other status (an error of the server, an address that moved).
    """
    if is_busy(reply.status):
        raise _Busy(busy_words(reply.status, retry_after(reply.headers)), retry_after(reply.headers))
    if reply.status == 400:
        raise ValueError(status_refusal(platform, reply.status))
    if status_problem(reply.status):
        raise _Failed(failure_words(platform, reply.status))


def _count(platform: str, url: str, asked, bbox) -> Optional[int]:
    """How many features the server holds with these tags in the area (``out count``: no feature comes back); None when
    it did not say.

    Raises:
        _Busy: The server cannot take the request now.
        _Failed: It could not count in the time allowed (``slow``), or answered an error.
        ValueError: Stopped, or a query refused.
    """
    from ...core.agent.osm import COUNT_TIMEOUT_S, overpass_count_query, parse_count
    try:
        reply = _sent(url, body=b'data=' + quote(overpass_count_query(asked, bbox), safe='').encode('ascii'),
                      headers=_FORM, max_bytes=1024 * 1024, timeout_ms=(COUNT_TIMEOUT_S + COUNT_MARGIN_S) * 1000)
    except HttpFailure as exc:
        if str(exc) == HTTP_STOPPED:
            raise ValueError(STOPPED) from None
        if str(exc) == TOO_LONG:
            raise _Failed(f"could not even count what is there in {COUNT_TIMEOUT_S + COUNT_MARGIN_S} s",
                          slow=True) from None
        return None  # a server that does not answer the count is asked the features, and says what is wrong then
    _refused(platform, reply)  # a busy server, a moved address, a query refused: said now
    if b'"remark"' in reply.content[:2000] and parse_count(reply.content) is None:
        if b'too busy' in reply.content[:2000].lower():
            raise _Busy("the server answers that it is too busy")
        raise _Failed("could not count what is there in the time it allows", slow=True)
    return parse_count(reply.content)


def _fetched(servers: Sequence[Tuple[str, str]], asked, bbox, path: str,
             store=None) -> Tuple[str, str, Dict[str, str], float]:
    """Copy to ``path`` (a file of ``store``) the features asked, from the first of ``servers`` (name, address) that
    gives them.

    A server that is busy is left for the next one; once all are, the wait is done here and they are asked again
    (``core/agent/osm.py``: ``WAITS_S``, ``RETRY_WINDOW_S``), so that a model never has to. One that fails otherwise
    (silent, too slow, an error, an answer that is none) is left for the next one too, and not asked again. The
    features are counted first, once: every server holds the same data. A server whose count said nothing is not
    asked to count again; two servers too slow for the area end the call: a third would be too.

    Returns:
        The name and the address of the server that answered, what each server that could not answer last said (by
        name), and the time waited between the rounds.

    Raises:
        ValueError: Stopped, the project closed meanwhile, too many features, a query refused, an answer that could
            not be kept, or no server that gave the features: the message then names each one asked, how many times,
            and says what to do: a smaller area when they were too slow for this one, else not to ask again.
    """
    from ...core.agent.osm import MAX_FEATURES, area_km2, count_problem
    started = time.monotonic()
    said: Dict[str, str] = {}
    failed: Dict[str, _Failed] = {}
    not_before: Dict[str, float] = {}
    asks: Dict[str, int] = {}
    uncounted = set()  # the servers whose count said nothing
    counted = False
    waited = 0.0
    rounds = 0

    def slow() -> List[str]:
        return [name for name in failed if failed[name].slow]

    while True:
        rounds += 1
        for name, url in servers:
            if name in failed or not_before.get(name, 0.0) - time.monotonic() > _EARLY_S:
                continue
            if len(slow()) >= 2 or (said and time.monotonic() - started > HANDOVER_WINDOW_S):
                break  # the servers before took their whole time: the call ends here
            asks[name] = asks.get(name, 0) + 1
            try:
                if not counted and name not in uncounted:
                    count = _count(name, url, asked, bbox)
                    too_many = count_problem(count, MAX_FEATURES, area_km2(bbox))
                    if too_many:
                        raise ValueError(too_many)
                    counted = count is not None
                    if not counted:
                        uncounted.add(name)
                _ask(name, url, overpass_query(asked, bbox), path, store)
                return name, url, said, waited
            except _Busy as exc:
                said[name] = exc.words
                if exc.wait is not None:
                    not_before[name] = time.monotonic() + exc.wait
            except _Failed as exc:
                failed[name], said[name] = exc, exc.words
        tried = [(name, said[name], asks[name]) for name, _url in servers if name in said]
        if slow() and (len(slow()) >= 2 or len(slow()) == len(tried)):
            raise ValueError(slow_refusal(tried))  # the area is what is wrong: a smaller one is what to ask
        left = [name for name, _url in servers if name not in failed]
        now = time.monotonic()
        wait = next_wait(rounds, now - started, min(max(0.0, not_before.get(name, 0.0) - now) for name in left)) \
            if left else None
        if wait is None:
            raise ValueError(busy_refusal(tried, waited, alone=len(servers) == 1, smaller=bool(slow())))
        # No name here: the name of a server the user added is its address, which may hold a key.
        logger.info("add_osm_features: no server gave the features in round %d, asked again in %.0f s", rounds, wait)
        _wait(wait)
        waited += wait
        if store is not None and data_store.store_for() is not store:
            raise ValueError(_CLOSED)  # nothing more is asked of a server for a project that is gone


def _as_point(shape, kind: str):
    """A point for a feature of any kind: itself, the middle of a line, a point inside an area."""
    if kind == 'points':
        return shape.Clone()
    if kind == 'lines':
        several = shape.GetGeometryName().upper().startswith('MULTI')
        parts = [shape.GetGeometryRef(index) for index in range(shape.GetGeometryCount())] if several else [shape]
        longest = max(parts, key=lambda part: part.Length(), default=None)
        return longest.Value(longest.Length() / 2.0) if longest is not None else None
    return shape.PointOnSurface()


def _quietly(call: Callable[[], Any]) -> Any:
    """What ``call`` returns; None when GDAL raises, which it does once another plugin turned its exceptions on."""
    try:
        return call()
    except RuntimeError:
        return None


def _convert(osm_path: str, config_path: str, gpkg_path: str, tags: Sequence[Tag], geometry: str,
             ended: Callable[[], str]) -> Dict[str, int]:
    """Write to a new GeoPackage the features of an OpenStreetMap file that carry one of ``tags``, one layer per
    kind of geometry; how many of each kind. Worker thread.

    Raises:
        ValueError: A file GDAL cannot read, or cannot read to its end (cut, or no XML): what was read before is
            a part of what was asked, never given as the whole. Or layers that cannot be written.
    """
    # The OSM driver's node index and SQLite geometry index go in the private asset folder, removed with it.
    options = {'CPL_TMPDIR': os.path.dirname(osm_path), 'OSM_MAX_TMPFILE_SIZE': '0'} \
        if data_store.is_managed(osm_path) else {}
    with _Gdal(options=options) as gdal:
        from osgeo import ogr, osr
        source = target = answer = feature = origin = definition = shape = row = out = made = None
        layers: Dict[str, Any] = {}
        pending = False
        try:
            source, failure = _attempt(gdal, lambda: gdal.OpenEx(
                osm_path, gdal.OF_VECTOR, open_options=[f"CONFIG_FILE={config_path}", 'INTERLEAVED_READING=YES']))
            if source is None:
                raise ValueError(f"the answer of the server could not be read: {failure}")
            target = ogr.GetDriverByName('GPKG').CreateDataSource(gpkg_path)
            if target is None:
                raise ValueError("the layers could not be written")
            reference = osr.SpatialReference()
            reference.ImportFromEPSG(4326)
            if hasattr(reference, 'SetAxisMappingStrategy'):
                reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)  # longitude first, as the file gives
            kept = columns(tags)
            written = ['osm_id', 'osm_type'] + kept + ['other_tags']
            shapes = {'points': ogr.wkbPoint, 'lines': ogr.wkbMultiLineString, 'polygons': ogr.wkbMultiPolygon}
            filled: Dict[str, Dict[str, int]] = {}
            counts = {kind: 0 for kind in shapes}

            def layer_of(kind: str):
                if kind not in layers:
                    new = target.CreateLayer(kind, reference, shapes[kind])
                    # The values are written by the place of their column: a column that could not be made would
                    # put every value after it in the wrong one.
                    if new is None or any(new.CreateField(ogr.FieldDefn(name, ogr.OFTString)) for name in written):
                        raise ValueError(_NOT_WRITTEN)
                    layers[kind], filled[kind] = new, {name: 0 for name in kept + ['other_tags']}
                return layers[kind]

            target.StartTransaction()
            pending = True
            read = 0
            while True:
                gdal.ErrorReset()
                try:
                    answer = source.GetNextFeature()
                    # Asked after every feature, not only after the last: GDAL tells that it could not read
                    # further on a call that still gives a feature, then gives those it had read and ends without
                    # a word (2026-11-15: a file broken at its node 29 990 gave 29 990 features and no error at
                    # its end). Measured that day in GDAL 3.4 and 3.12: a whole answer of 150 000 points, of
                    # 130 000 buildings or of shapes that are none (a bow tie, a ring left open) tells no error.
                    failure = gdal.GetLastErrorMsg() if gdal.GetLastErrorType() >= gdal.CE_Failure else ''
                except RuntimeError as exc:  # GDAL raises instead, once another plugin turned its exceptions on
                    failure = str(exc) or 'error'
                if failure:
                    raise ValueError("the answer of the server could not be read to its end: " + quiet_message(failure))
                feature, origin = (answer[0], answer[1]) if isinstance(answer, (list, tuple)) else (answer, None)
                if feature is None:
                    break
                read += 1
                reason = ended() if read % 200 == 0 else ''
                if reason:
                    raise _ended_error(reason)
                kind = LAYER_KINDS.get(origin.GetName() if origin is not None else '')
                shape = feature.GetGeometryRef()
                if kind is None or shape is None:
                    continue
                definition = feature.GetDefnRef()
                values = {name: feature.GetField(name) for name in kept + ['other_tags']
                          if definition.GetFieldIndex(name) >= 0}
                if not matches(tags, values):
                    continue
                if (geometry != 'lines' and kind == 'lines' and origin.GetName() == 'lines'
                        and _is_closed_ring(ogr, shape) and closed_way_is_area(way_tags(values, tags))):
                    # GDAL draws a closed way as an area from a whole key; power=substation, railway=platform or
                    # man_made=wastewater_plant are areas for some values of their key only: said here, by OSM's rules.
                    # Not when lines are asked: a hedge or a wall that closes comes back as the line it is mapped.
                    shape, kind = ogr.ForceToPolygon(shape.Clone()), 'polygons'
                where = 'points' if geometry == 'points' else kind
                if geometry in ('lines', 'polygons') and kind != geometry:
                    continue
                if where == 'points':
                    shape = _quietly(lambda: _as_point(shape, kind))  # no point inside an area that is none
                elif kind == 'lines':
                    shape = ogr.ForceToMultiLineString(shape.Clone())
                elif kind == 'polygons':
                    shape = ogr.ForceToMultiPolygon(shape.Clone())
                if shape is None or shape.IsEmpty():
                    continue  # an area OpenStreetMap holds with a shape that is none: nothing to draw
                out = layer_of(where)
                row = ogr.Feature(out.GetLayerDefn())
                way = feature.GetField('osm_way_id') if definition.GetFieldIndex('osm_way_id') >= 0 else None
                row.SetField(0, str(way or feature.GetField('osm_id') or ''))
                row.SetField(1, 'way' if way else OSM_TYPES.get(origin.GetName(), 'relation'))
                for name, value in values.items():
                    if value not in (None, ''):
                        row.SetField(written.index(name), str(value))
                        filled[where][name] += 1
                row.SetGeometry(shape)
                if out.CreateFeature(row):  # a full disk: a layer shorter than what was counted is not given
                    raise ValueError(_NOT_WRITTEN)
                counts[where] += 1
            if target.CommitTransaction():
                raise ValueError(_NOT_WRITTEN)
            pending = False
            # A column no feature fills says nothing: a layer of buildings keeps no empty column of hospitals. From
            # the last one: taking a column out moves those after it.
            for kind, made in layers.items():
                for position in range(len(written) - 1, 1, -1):
                    name = written[position]
                    if name != 'name' and not filled[kind][name]:
                        reason = ended()
                        if reason:
                            raise _ended_error(reason)
                        _quietly(lambda: made.DeleteField(position))  # a column that stays is only empty
            return counts
        except RuntimeError as exc:  # GDAL with its exceptions on: what is left to raise here is a write
            logger.warning("add_osm_features: %s", quiet_message(str(exc)))
            raise ValueError(_NOT_WRITTEN) from None
        finally:
            if pending:
                _quietly(target.RollbackTransaction)
            # Closed here on every way out, while GDAL is still quiet: the answer and the GeoPackage are removed
            # right after a failure, and a file still held open cannot be removed on Windows. Every name that
            # holds a feature or a layer is let go: a layer keeps its file open.
            answer = feature = origin = definition = shape = row = out = made = None
            layers.clear()
            target = None
            source = None


def _is_closed_ring(ogr, shape) -> bool:
    """Whether ``shape`` is a line of four points or more that ends where it starts: a closed way."""
    if ogr.GT_Flatten(shape.GetGeometryType()) != ogr.wkbLineString:
        return False
    count = shape.GetPointCount()
    return count >= 4 and shape.GetPoint_2D(0) == shape.GetPoint_2D(count - 1)


def _add(path: str, kind: str, title: str, source):
    """The layer ``kind`` of the GeoPackage at ``path``, added to the project where its kind goes in the tree, in a
    colour of its own (``map_coherence.settle``); ``(layer, what was done)``, ``(None, '')`` when it cannot be
    opened."""
    from qgis.core import QgsVectorLayer
    layer = QgsVectorLayer(f"{path}|layername={kind}", title, 'ogr')
    if not layer.isValid():
        return None, ''
    metadata = layer.metadata()
    metadata.setRights([ATTRIBUTION])
    layer.setMetadata(metadata)
    source_metadata.keep_acquisition(layer, source)
    return layer, map_coherence.settle(layer)


def add_osm_features(platform: str, tags: List[Dict[str, Any]], extent_wkt: str = '', crs: str = '',
                     geometry: str = 'as_mapped', name: str = '', extra_domains: str = '',
                     area: Any = None, fallbacks: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Add the OpenStreetMap features that carry one of ``tags`` in an area, read from an Overpass server the user
    allowed.

    The area is the work area of the agent (``work_area.resolve``): ``area`` (a layer, a box in degrees or a WKT, read in
    EPSG:4326 when it says no CRS and its numbers are degrees on a projected map), else ``extent_wkt`` in ``crs``, else
    the data of the project, else the visible map.

    ``geometry``: ``as_mapped`` makes a layer per kind of geometry OpenStreetMap holds them in (points, lines,
    polygons); ``points`` makes one layer of points (a point inside each area, the middle of each line): to count, to
    measure distances, for a heatmap; ``lines`` or ``polygons`` keeps that kind alone. The layers are kept in a
    GeoPackage of the project's store (the temporary folder of QGIS), in longitude and latitude, each with ``osm_id``, ``osm_type``, ``name``, a column
    per key asked, and the other tags together.

    A busy server (429, 502, 503, 504) is not an answer to give back: the request is sent to the next of
    ``fallbacks`` (other Overpass servers the user allowed, by name), and once all are busy they are asked again
    after a wait, for about a minute. ``platform`` of the answer is the server that gave the features.

    Raises:
        ValueError: Not an OpenStreetMap server, tags or an area that cannot be read, an area too large, a server
            that does not answer or stops short, no feature with these tags, stopped; the message says which.
    """
    url = _server(platform, extra_domains)
    servers = [(platform, url)]
    for other in fallbacks or ():
        try:
            address = _server(other, extra_domains)
        except ValueError:
            continue  # a name that is no Overpass server changes nothing to the request
        if address not in [known for _name, known in servers] and other not in [name for name, _known in servers]:
            servers.append((other, address))
    del servers[1 + MAX_FALLBACKS:]
    asked = read_tags(tags)
    if geometry not in GEOMETRIES:
        raise ValueError(f"geometry is one of {', '.join(GEOMETRIES)}")
    bbox = _area_in_degrees(extent_wkt, crs, area)
    problem = area_problem(bbox)
    if problem:
        raise ValueError(problem)
    answer = config = path = ''
    kept = False
    made: List[Dict[str, Any]] = []
    unwritten = _TEMPORARY  # what a full disk is said as: by the folder that could not be written
    try:
        with running('add_osm_features'):
            # Count first, as for a web service: few features come, many are never asked (2026-11-29).
            # One store to the end: a project closed while a server was waited for is said as such, and the layers of
            # what was asked in it are not added to the one opened since.
            store = data_store.store_for()
            answer = store.new_path('answer.osm')
            answered, url, busy, waited = _fetched(servers, asked, bbox, answer, store)
            config = store.new_path('osmconf.ini')
            with store.writer(config) as write:
                write(gdal_config(asked).encode('utf-8'))
            unwritten = _NOT_WRITTEN
            path = store.new_path('openstreetmap.gpkg')
            counts = _in_background('add_osm_features',
                                    lambda ended: _convert(answer, config, path, asked, geometry, ended))
        found = [kind for kind in _ORDER if counts.get(kind)]
        if not found:
            only = '' if geometry in ('as_mapped', 'points') else f" as {geometry}"
            # Another server than the one named answered: said, a server of one region holds nothing elsewhere.
            other = busy_note(platform, answered, busy, waited).strip() if answered != platform else ''
            raise ValueError(f"no feature with these tags in this area{only}: check the key and the value as "
                             "OpenStreetMap writes them (amenity=hospital, building, highway=primary), or ask for a "
                             "larger area" + (f" ({other.rstrip('.')})" if other else ''))
        title = (name or '').strip()[:180] or default_name(asked)
        source = source_metadata.acquired({
            'platform': next((server.id for server in SERVERS if server.url == url), 'openstreetmap'),
            'id': 'openstreetmap', 'title': 'OpenStreetMap', 'publisher': ATTRIBUTION, 'service': KIND_OVERPASS,
            'format': 'GeoPackage', 'page': 'https://www.openstreetmap.org/copyright',
            'metadata': {'requested_bbox': list(bbox), 'licence': 'Open Database License 1.0',
                         'licence_reference': 'https://opendatacommons.org/licenses/odbl/1-0/'},
        })
        for kind in found:
            layer, arranged = _add(path, kind, layer_title(title, kind, len(found) > 1), source)
            if layer is None:
                raise ValueError("the features were read but QGIS cannot open the layer written")
            made.append({'layer_id': layer.id(), 'name': layer.name(), 'geometry': kind,
                         'feature_count': counts[kind], 'arranged': arranged,
                         'fields': [field.name() for field in layer.fields() if field.name() != 'fid']})
        kept = True
    except OSError:
        raise ValueError(unwritten) from None
    finally:
        for temporary in (answer, config):
            if temporary:
                data_store.discard(temporary)
        if path and not kept:
            _forget(path, made)
    made.sort(key=lambda row: _TOP_FIRST.index(row['geometry']))  # as the layer tree shows them, top first
    # The features of one kind are counted with their own layer: points, lines and polygons are not added up (a
    # building is one polygon, a road is many lines), so a total goes only with a single layer.
    total = made[0]['feature_count'] if len(made) == 1 else None
    return {'platform': answered, 'tags': [tag.shown() for tag in asked], 'layers': made, 'feature_count': total,
            'counts': ', '.join(f"{row['feature_count']} {row['geometry']}" for row in made),
            'crs_authid': 'EPSG:4326', 'attribution': ATTRIBUTION, 'requested_bbox': list(bbox),
            'note': busy_note(platform, answered, busy, waited)
                    + (f"area: {getattr(bbox, 'words', '')}; " if getattr(bbox, 'words', '') else '')
                    + ("data of OpenStreetMap as its contributors mapped it: complete in some places, sparse in others; "
                     "say so before a count is taken as a census")}


def _forget(folder: str, made: Sequence[Dict[str, Any]]) -> None:
    """Take back what a call that failed midway left: the layers already added, then their file."""
    from qgis.core import QgsProject
    for row in made:
        QgsProject.instance().removeMapLayer(row['layer_id'])
    data_store.discard(folder)


def check_osm(platform: str, extra_domains: str = '') -> Dict[str, Any]:
    """Ask an Overpass server the user allowed for nothing at all (the Test of the Sources tab).

    Raises:
        ValueError: Not an OpenStreetMap server, or it did not answer as one.
    """
    url = _server(platform, extra_domains)
    with running('check_osm'):
        try:
            reply = _sent(url, body=b'data=' + quote('[out:xml][timeout:5];node(id:1);out ids;', safe='').encode('ascii'),
                          headers=_FORM, max_bytes=1024 * 1024, timeout_ms=CHECK_TIMEOUT_MS)
        except HttpFailure as exc:
            raise ValueError(f"{platform} did not answer: {exc}") from None
    problem = status_problem(reply.status)
    if problem:
        raise ValueError(f"{platform}: {problem}")
    if b'<osm' not in reply.content[:600]:
        raise ValueError(f"{platform} answers, but not as an Overpass server")
    return {'platform': platform, 'status': reply.status}
