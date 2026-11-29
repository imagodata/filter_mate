# -*- coding: utf-8 -*-
"""
Source capability - where the data of a layer lives and what its server can do.

Every vector layer that is not PostgreSQL, SpatiaLite or memory goes through
the OGR backend, which used to know nothing about web services: a WFS layer
was counted on the main thread, sorted client-side, filtered with an
unbounded key list and given "the first integer field" as its key.
:func:`classify` names, from the provider key and the data source string
alone, what FilterMate may do with a source:

- ``locality``: a local file, a database, a web service or a remote file
  (``/vsicurl/``, ``https://.../x.geojson``);
- ``server_filter``: the filter language the server applies (OGC Filter
  for WFS, CQL2 for OGC API Features, an SQL WHERE for ArcGIS Feature
  Services, the provider's SQL for files and databases);
- ``values``: RAW pixel values or a RENDERED image (WMS, XYZ / TMS tiles
  through GDAL ``<GDAL_WMS>``): a rendered raster is never analysed;
- ``network_cost``: HIGH when a feature count or a read goes over the
  network (never on the main thread);
- ``key_list_limit``: the longest key list FilterMate sends to the source
  (a web service gets ``IN (...)`` in a URL / request body);
- ``in_list_max``: the most literals one ``IN (...)`` may hold (Oracle:
  1000, ORA-01795), longer lists are split into ORed lists.

This is a PURE PYTHON module with NO QGIS dependencies: the QGIS provider
keys are compared in lower case (QGIS names them ``'WFS'``, ``'OAPIF'``,
``'arcgisfeatureserver'``, checked in QGIS 3.44).
"""
import math
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from .layer_facts import provider_key_of, source_of


class Locality(Enum):
    """Where the data of a layer lives."""

    LOCAL_FILE = "local_file"
    DATABASE = "database"
    REMOTE_SERVICE = "remote_service"
    REMOTE_FILE = "remote_file"


class ServerFilter(Enum):
    """Filter language applied by the data source itself."""

    NONE = "none"                  # evaluated by QGIS (memory, delimited text, rendered rasters)
    OGC_FILTER = "ogc_filter"      # WFS: QGIS translates the subset to an OGC Filter
    CQL2 = "cql2"                  # OGC API Features
    SQL_WHERE = "sql_where"        # ArcGIS Feature Service ``where=``
    PROVIDER_SQL = "provider_sql"  # OGR SQL / SQLite / the database's SQL


class ValueKind(Enum):
    """What the pixels of a raster are."""

    RAW = "raw"
    RENDERED = "rendered"


class NetworkCost(Enum):
    """Cost of a feature count / read: HIGH ones never run on the main thread."""

    LOW = "low"
    HIGH = "high"


# Longest key list sent to a web service (``"gml_id" IN (...)`` becomes an OGC
# Filter / CQL2 text / where= in every request): beyond it the filter is refused.
REMOTE_KEY_LIST_LIMIT = 500
# ORA-01795: maximum number of expressions in a list is 1000.
ORACLE_IN_LIST_MAX = 1000
# The exact filter of a web service lists the keys of its features, and QGIS writes that list in the address of
# every request (GET). A server stops reading an address at a length of its own: 8 KB for most (Apache, nginx,
# Tomcat, Jetty), and nothing tells it beforehand. Read on a real WFS (IGN Géoplateforme, 2026-11-15): 25 keys are
# taken, about 100 are refused. Past REMOTE_REQUEST_BYTES a list of keys is not sent
# (APP.OPTIONS.REMOTE_MATERIALIZATION.max_request_bytes): a WFS is cut by the extent of the source instead.
REMOTE_REQUEST_BYTES = 8000
# What one key weighs in that address, without its field name and its value (added as they are percent-encoded),
# and the rest of the address (service, type, paging, CRS). Measured in QGIS 3.44 on a local WFS 2.0 (2026-11-15):
# 187 bytes a key of four digits in a field of two letters, 262 bytes for the rest. A layer that only asks the
# rectangle of the map (``restrictToRequestBBOX``, as the layers the agent adds) joins that rectangle to the list,
# and QGIS then writes every element with its namespaces: 301 bytes a key, 765 for the rest. The rest is counted
# larger than measured: the address and the type of a real service are longer than those of a local one.
REQUEST_BYTES_PER_KEY = 181
REQUEST_FIXED_BYTES = 500
REQUEST_BYTES_PER_KEY_BY_RECTANGLE = 295
REQUEST_FIXED_BYTES_BY_RECTANGLE = 1000
# Web services whose subset takes a filter by extent, with no key to list: a WFS, whose subset is a QGIS
# expression that QGIS writes as an OGC filter in each request (``intersects_bbox`` as ``<fes:BBOX>``: read in the
# requests of QGIS 3.22, 3.44 and 4.3 on 2026-11-15). Not OGC API Features nor ArcGIS: what they are sent for
# such an expression was not read.
EXTENT_SUBSET_PROVIDERS = ('wfs',)

# Providers whose subset string is a QGIS expression (a backslash is an escape in its literals).
QGIS_EXPRESSION_SUBSET_PROVIDERS = ('memory', 'delimitedtext', 'wfs', 'oapif', 'sensorthings')
# Providers whose subset cannot list QGIS feature ids: on a virtual layer without a uid column,
# "fid IN (1, 2)" and "$id IN (1, 2)" are accepted and keep 0 feature (QGIS 3.44 and 4.2).
NO_FEATURE_ID_SUBSET_PROVIDERS = ('virtual',)

# Vector web services (QGIS provider keys, lower case) and their filter language.
REMOTE_VECTOR_SERVICES = {
    'wfs': ServerFilter.OGC_FILTER,
    'oapif': ServerFilter.CQL2,
    'arcgisfeatureserver': ServerFilter.SQL_WHERE,
    'sensorthings': ServerFilter.NONE,
    'vectortile': ServerFilter.NONE,
    'arcgisvectortileservice': ServerFilter.NONE,
    'xyzvectortiles': ServerFilter.NONE,
}
# Raster web services: what their pixels are.
REMOTE_RASTER_SERVICES = {
    'wms': ValueKind.RENDERED,              # WMS, WMTS and XYZ tiles
    'arcgismapserver': ValueKind.RENDERED,
    'wcs': ValueKind.RAW,
}
REMOTE_SERVICE_PROVIDERS = frozenset(REMOTE_VECTOR_SERVICES) | frozenset(REMOTE_RASTER_SERVICES)
# Databases reached over the network that FilterMate has no backend for (OGR path).
NETWORK_DATABASES = ('mssql', 'oracle', 'hana', 'db2')
LOCAL_DATABASES = ('postgres', 'postgresraster')

# GDAL virtual file systems that read over the network.
_REMOTE_VSI = ('/vsicurl/', '/vsicurl?', '/vsis3/', '/vsiaz/', '/vsiadls/', '/vsigs/', '/vsioss/',
               '/vsiswift/', '/vsiwebhdfs/', '/vsihttp')
_URL_SCHEMES = ('http://', 'https://', 'ftp://')


@dataclass(frozen=True)
class SourceCapability:
    """What FilterMate may do with the data source of one layer."""

    provider_key: str
    locality: Locality
    server_filter: ServerFilter
    values: ValueKind = ValueKind.RAW
    network_cost: NetworkCost = NetworkCost.LOW
    key_list_limit: Optional[int] = None
    in_list_max: Optional[int] = None

    @property
    def is_remote(self) -> bool:
        """A web service or a remote file."""
        return self.locality in (Locality.REMOTE_SERVICE, Locality.REMOTE_FILE)

    @property
    def is_remote_service(self) -> bool:
        """A web service (WFS, OGC API Features, ArcGIS, WMS...)."""
        return self.locality is Locality.REMOTE_SERVICE

    @property
    def is_local(self) -> bool:
        """A local file (or a memory / virtual layer)."""
        return self.locality is Locality.LOCAL_FILE

    @property
    def counts_cheaply(self) -> bool:
        """Whether featureCount() may run on the main thread."""
        return self.network_cost is NetworkCost.LOW

    @property
    def has_raw_values(self) -> bool:
        """Whether raster pixels are values (False for a rendered image)."""
        return self.values is ValueKind.RAW

    @property
    def subset_is_qgis_expression(self) -> bool:
        """Whether the subset string is a QGIS expression (memory, delimited text, WFS, OGC API Features)."""
        return self.provider_key in QGIS_EXPRESSION_SUBSET_PROVIDERS

    @property
    def lists_feature_ids(self) -> bool:
        """Whether a subset may list QGIS feature ids (``fid IN`` / ``$id IN``).

        Not on a web service (its feature ids mean nothing to the server) nor a
        virtual layer (the list keeps 0 feature without an error).
        """
        return not self.is_remote_service and self.provider_key not in NO_FEATURE_ID_SUBSET_PROVIDERS

    @property
    def takes_extent_subset(self) -> bool:
        """Whether the server can be asked for what meets an extent (``extent_subset``), with no key listed."""
        return self.is_remote_service and self.provider_key in EXTENT_SUBSET_PROVIDERS

    @property
    def requires_server_translation(self) -> bool:
        """Whether an attribute predicate needs a validated server dialect."""
        return self.is_remote_service or (
            self.locality is Locality.DATABASE and self.network_cost is NetworkCost.HIGH)


_IN_LIST = re.compile(r"\bIN\s*\(((?:[^()']|'(?:[^']|'')*')*)\)", re.IGNORECASE)
_LITERAL = re.compile(r"'((?:[^']|'')*)'|(-?\d+(?:\.\d+)?)")


def key_literals_in(subset: Optional[str]) -> list:
    """The values of the ``IN (...)`` lists of ``subset``: the keys a previous filter sends with a new list."""
    values = []
    for group in _IN_LIST.findall(subset or ''):
        for text, number in _LITERAL.findall(group):
            values.append(text.replace("''", "'") if text or not number else number)
    return values


def asks_by_rectangle(source: Any) -> bool:
    """Whether a WFS layer only asks its server the rectangle of the map (``restrictToRequestBBOX='1'``)."""
    return bool(re.search(r"restrictToRequestBBOX\s*=\s*['\"]?1\b", str(source or ''), re.IGNORECASE))


def key_list_request_bytes(field: str, literals, by_rectangle: bool = False) -> int:
    """About how long the address of a request is with these keys of ``field`` in its filter, in bytes.

    For the decision to send the list or not (``REMOTE_REQUEST_BYTES``). ``by_rectangle``: the layer joins the
    rectangle of the map to its filter (``asks_by_rectangle``), the longer of the two forms QGIS writes.
    """
    from urllib.parse import quote
    name = len(quote(str(field or ''), safe=''))
    each = REQUEST_BYTES_PER_KEY_BY_RECTANGLE if by_rectangle else REQUEST_BYTES_PER_KEY
    fixed = REQUEST_FIXED_BYTES_BY_RECTANGLE if by_rectangle else REQUEST_FIXED_BYTES
    return fixed + sum(each + name + len(quote(str(literal), safe='')) for literal in literals)


def key_list_fits(field: str, literals, limit: Optional[int] = None, by_rectangle: bool = False) -> bool:
    """Whether a list of keys fits in the address of a request a server reads (``limit`` bytes, 8000 by default)."""
    try:
        bound = int(limit) if limit else REMOTE_REQUEST_BYTES
    except (TypeError, ValueError):
        bound = REMOTE_REQUEST_BYTES
    return key_list_request_bytes(field, literals, by_rectangle) <= max(1, bound)


def _coordinate(value: float) -> str:
    """A coordinate as WKT reads it: plain decimals (never an exponent), nine of them at most."""
    text = f"{float(value):.9f}".rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def extent_expression(x_min: float, y_min: float, x_max: float, y_max: float) -> Optional[str]:
    """The one way a filter by extent is written; None for a rectangle that is not finite or is inverted.

    Returns:
        ``intersects_bbox($geometry, geom_from_wkt('POLYGON((...))'))``, the ring going from the lower left corner
        counter-clockwise and closed, which is the only shape ``extent_of_wkt`` reads back.
    """
    try:
        bounds = [float(value) for value in (x_min, y_min, x_max, y_max)]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(value) for value in bounds) or bounds[0] > bounds[2] or bounds[1] > bounds[3]:
        return None
    # A source of one point, or a straight horizontal or vertical line, has an extent of no area: sent as it is, an
    # envelope of no area is read differently by each server (empty, point test, error). A billionth of the
    # coordinates around it, never less than what the WKT writes (nine decimals).
    margin = max(1e-9, 1e-9 * max(abs(value) for value in bounds))
    if bounds[2] - bounds[0] < margin:
        bounds[0], bounds[2] = bounds[0] - margin, bounds[2] + margin
    if bounds[3] - bounds[1] < margin:
        bounds[1], bounds[3] = bounds[1] - margin, bounds[3] + margin
    left, bottom, right, top = (_coordinate(value) for value in bounds)
    ring = f"{left} {bottom}, {right} {bottom}, {right} {top}, {left} {top}, {left} {bottom}"
    return f"intersects_bbox($geometry, geom_from_wkt('POLYGON(({ring}))'))"


_EXTENT_IN_SUBSET = re.compile(r"intersects_bbox\(\$geometry, geom_from_wkt\('POLYGON\(\([^()']*\)\)'\)\)")


def extent_subset_in(subset: Optional[str]) -> str:
    """The filter by extent ``extent_expression`` wrote that ``subset`` holds, as it is written there; '' if none."""
    match = _EXTENT_IN_SUBSET.search(subset or '')
    return match.group(0) if match else ''


def split_extent_subset(subset: Optional[str]) -> tuple:
    """``(rest, bounds, clean)``: ``subset`` without the filters by extent a cross filter put on a web service layer.

    That filter only exists for the server (``intersects_bbox`` is no SQL: a GeoPackage fails to read it, silently
    giving no feature). ``bounds`` is the ``(x_min, y_min, x_max, y_max)`` they keep together (their intersection), in the
    CRS of the layer, None when the subset holds none; ``clean`` is True when every one could be taken out by itself:
    each is a term of the filter joined to the others by AND (parentheses and nested ANDs as ``combine_subset`` writes
    them), never under an OR or a NOT, and written as ``extent_expression`` writes it. Otherwise ``rest`` is the subset
    untouched and ``clean`` False (a subset without any extent is clean, with ``bounds`` None).
    """
    text = (subset or '').strip()
    if not extent_subset_in(text):
        return text, None, True
    terms = _and_terms(text)
    kept, boxes = [], []
    for term in terms:
        bare = _unwrap(term)
        found = _EXTENT_IN_SUBSET.fullmatch(bare)
        if found:
            literal = re.search(r"geom_from_wkt\('([^']*)'\)", bare)
            bounds = extent_of_wkt(literal.group(1)) if literal else None
            if bounds is None:
                return text, None, False
            boxes.append(bounds)
        else:
            kept.append(term)
    rest = " AND ".join(kept)
    depths = [depth for _index, _char, depth in _scan(rest)]
    if not boxes or extent_subset_in(rest) or (depths and (min(depths) < 0 or depths[-1] != 0)):
        return text, None, False
    left, bottom = max(box[0] for box in boxes), max(box[1] for box in boxes)
    right, top = min(box[2] for box in boxes), min(box[3] for box in boxes)
    if left > right or bottom > top:
        right, top = left, bottom  # the extents do not meet: a rectangle with no area, which nothing meets
    return rest, (left, bottom, right, top), True


def _scan(text: str):
    """``(index, char, depth)`` of every character of ``text`` outside quotes: ``depth`` the parentheses open."""
    depth, quote = 0, ''
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ''
            continue
        if char in '\'"':
            quote = char
            continue
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
        yield index, char, depth


def _wrapped(text: str) -> bool:
    """Whether one pair of parentheses holds the whole of ``text``."""
    if not (text.startswith('(') and text.endswith(')')):
        return False
    return all(depth > 0 for index, _char, depth in _scan(text[:-1]))


def _unwrap(text: str) -> str:
    text = text.strip()
    while _wrapped(text):
        text = text[1:-1].strip()
    return text


def _and_terms(text: str) -> list:
    """The terms of ``text`` joined by AND at its top level, parentheses opened where they hold an AND."""
    text = _unwrap(text)
    cuts, previous = [], 0
    top_or = False
    for index, char, depth in _scan(text):
        if depth == 0 and char in 'aAoO' and (index == 0 or text[index - 1].isspace() or text[index - 1] == ')'):
            word = re.match(r"(AND|OR)(?=[\s(])", text[index:], re.IGNORECASE)
            if word and word.group(1).upper() == 'OR':
                top_or = True
            elif word:
                cuts.append((index, index + 3))
    if top_or:
        return [f"({text})"]  # an OR at the top level: A OR B AND C is not a list of terms, and its parentheses stay
    if not cuts:
        return [text]
    parts, start = [], 0
    for begin, end in cuts:
        parts.append(text[start:begin].strip())
        start = end
    parts.append(text[start:].strip())
    terms = []
    for part in parts:
        terms.extend(_and_terms(part) if part else [])
    return terms


_EXTENT_WKT = re.compile(r"\s*POLYGON\s*\(\(([^()]*)\)\)\s*\Z", re.IGNORECASE)
_PLAIN_NUMBER = re.compile(r"-?\d+(?:\.\d+)?\Z")


def extent_of_wkt(wkt: Any) -> Optional[tuple]:
    """The ``(x_min, y_min, x_max, y_max)`` of the rectangle ``extent_expression`` wrote; None for anything else.

    The validated server dialect lets a function call through for this one shape only: a closed ring of five
    points with plain decimal coordinates, going round an axis-aligned rectangle from its lower left corner.
    """
    if not isinstance(wkt, str) or len(wkt) > 512:
        return None
    match = _EXTENT_WKT.match(wkt)
    if match is None:
        return None
    points = []
    for pair in match.group(1).split(','):
        numbers = pair.split()
        if len(numbers) != 2 or not all(_PLAIN_NUMBER.match(number) for number in numbers):
            return None
        points.append((float(numbers[0]), float(numbers[1])))
    if len(points) != 5:
        return None
    (left, bottom), second, (right, top), fourth, last = points
    if second != (right, bottom) or fourth != (left, top) or last != (left, bottom) or left > right or bottom > top:
        return None
    return left, bottom, right, top


def extent_subset(capability: 'SourceCapability', x_min: float, y_min: float, x_max: float,
                  y_max: float) -> Optional[str]:
    """The subset that keeps what meets an extent, in the CRS of the layer; None when the service takes none.

    Where the matching features of a web service cannot be listed (more than ``REMOTE_KEY_LIST_LIMIT`` of them, or
    no stable key), the layer is cut by the extent of the source instead: the server answers what meets the
    rectangle, however many features that is. A feature inside the rectangle and outside the source itself stays.

    Returns:
        The expression of ``extent_expression``, or None for a service that takes no such subset or a rectangle
        that is not finite.
    """
    if not getattr(capability, 'takes_extent_subset', False):
        return None
    return extent_expression(x_min, y_min, x_max, y_max)


def _is_remote_path(text: str) -> bool:
    lower = text.strip().strip('"').strip("'").lower()
    return lower.startswith(_URL_SCHEMES) or any(prefix in lower for prefix in _REMOTE_VSI)


def _delimited_text_url(source: str) -> str:
    """The file URL of a delimited text source (``file:///x.csv?delimiter=...``)."""
    return source.split('?', 1)[0]


def classify(provider_key: str, source: str, is_raster: bool = False) -> SourceCapability:
    """Capability of a data source from its QGIS provider key and source string.

    Args:
        provider_key: ``layer.providerType()`` (any case).
        source: ``layer.source()``.
        is_raster: True for a raster layer (a GDAL source that is a service).

    Returns:
        SourceCapability: never None; an unknown provider is a local source
        filtered by QGIS.
    """
    key = provider_key.strip().lower() if isinstance(provider_key, str) else ''
    text = source if isinstance(source, str) else ''
    stripped = text.lstrip().strip('"').strip("'")
    upper = stripped.upper()

    if key in REMOTE_VECTOR_SERVICES:
        return SourceCapability(key, Locality.REMOTE_SERVICE, REMOTE_VECTOR_SERVICES[key],
                                network_cost=NetworkCost.HIGH, key_list_limit=REMOTE_KEY_LIST_LIMIT)
    if key in REMOTE_RASTER_SERVICES:
        return SourceCapability(key, Locality.REMOTE_SERVICE, ServerFilter.NONE,
                                values=REMOTE_RASTER_SERVICES[key], network_cost=NetworkCost.HIGH)
    if key in LOCAL_DATABASES:
        return SourceCapability(key, Locality.DATABASE, ServerFilter.PROVIDER_SQL)
    if key in NETWORK_DATABASES:
        return SourceCapability(key, Locality.DATABASE, ServerFilter.PROVIDER_SQL, network_cost=NetworkCost.HIGH,
                                in_list_max=ORACLE_IN_LIST_MAX if key == 'oracle' else None)

    if key == 'gdal' or (is_raster and key not in ('virtualraster',)):
        # GDAL rasters: a WMS / tile service (rendered), a WCS (values) or a remote file.
        if upper.startswith('WMS:') or '<GDAL_WMS>' in upper:
            return SourceCapability(key, Locality.REMOTE_SERVICE, ServerFilter.NONE,
                                    values=ValueKind.RENDERED, network_cost=NetworkCost.HIGH)
        if upper.startswith('WCS:') or '<WCS_GDAL>' in upper:
            return SourceCapability(key, Locality.REMOTE_SERVICE, ServerFilter.NONE, network_cost=NetworkCost.HIGH)
        if _is_remote_path(text):
            return SourceCapability(key, Locality.REMOTE_FILE, ServerFilter.NONE, network_cost=NetworkCost.HIGH)
        return SourceCapability(key, Locality.LOCAL_FILE, ServerFilter.NONE)

    if key == 'ogr':
        # GDAL vector drivers opened by connection string.
        if upper.startswith('WFS:'):
            return SourceCapability(key, Locality.REMOTE_SERVICE, ServerFilter.OGC_FILTER,
                                    network_cost=NetworkCost.HIGH, key_list_limit=REMOTE_KEY_LIST_LIMIT)
        if upper.startswith('OAPIF:'):
            return SourceCapability(key, Locality.REMOTE_SERVICE, ServerFilter.CQL2,
                                    network_cost=NetworkCost.HIGH, key_list_limit=REMOTE_KEY_LIST_LIMIT)
        if upper.startswith('PG:'):
            return SourceCapability(key, Locality.DATABASE, ServerFilter.PROVIDER_SQL)
        if upper.startswith(('MSSQL:', 'OCI:')):
            return SourceCapability(key, Locality.DATABASE, ServerFilter.PROVIDER_SQL, network_cost=NetworkCost.HIGH,
                                    in_list_max=ORACLE_IN_LIST_MAX if upper.startswith('OCI:') else None)
        if _is_remote_path(text.split('|', 1)[0]):
            return SourceCapability(key, Locality.REMOTE_FILE, ServerFilter.PROVIDER_SQL, network_cost=NetworkCost.HIGH)
        return SourceCapability(key, Locality.LOCAL_FILE, ServerFilter.PROVIDER_SQL)

    if key == 'delimitedtext':
        if _is_remote_path(_delimited_text_url(text)):
            return SourceCapability(key, Locality.REMOTE_FILE, ServerFilter.NONE, network_cost=NetworkCost.HIGH)
        return SourceCapability(key, Locality.LOCAL_FILE, ServerFilter.NONE)

    if key in ('spatialite', 'virtual'):
        return SourceCapability(key, Locality.LOCAL_FILE, ServerFilter.PROVIDER_SQL)

    if key in ('memory', 'virtualraster', 'gpx', 'mdal', 'copc', 'ept', 'pdal', 'vpc', 'grass', 'grassraster'):
        return SourceCapability(key, Locality.LOCAL_FILE, ServerFilter.NONE)

    if _is_remote_path(text):
        return SourceCapability(key, Locality.REMOTE_FILE, ServerFilter.NONE, network_cost=NetworkCost.HIGH)
    return SourceCapability(key, Locality.LOCAL_FILE, ServerFilter.NONE)


def classify_layer(layer: Any, is_raster: bool = False) -> SourceCapability:
    """:func:`classify` on any object with ``providerType()`` and ``source()`` (duck-typed).

    Without QGIS (or for a deleted layer) the source is an empty string. In the worker of a
    task the two are those read when the task was created (:mod:`.layer_facts`): the layer
    lives in the main thread.
    """
    try:
        provider_key = provider_key_of(layer)
    except (AttributeError, RuntimeError):
        provider_key = ''
    try:
        source = source_of(layer)
    except (AttributeError, RuntimeError):
        source = ''
    return classify(provider_key if isinstance(provider_key, str) else '',
                    source if isinstance(source, str) else '', is_raster)
