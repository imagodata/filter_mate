# -*- coding: utf-8 -*-
"""Open data platforms: which ones may be asked, how to ask them, and what they answer. Pure, no network.

A query written by a model leaves the machine, and a resource URL it picks is then read by QGIS, so
only platforms the user allowed are reachable, and the answers are reduced to what a layer needs.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import threading
from calendar import monthrange
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from . import notes
from .basemaps import BASEMAPS
from .bathymetry import BATHYMETRY_WMS
from .elevation import SOURCES as ELEVATION_SOURCES
from .osm import SERVERS as OVERPASS_SERVERS
from .population import SOURCES as POPULATION_SOURCES

KIND_DATAGOUV = "datagouv"
KIND_OPENDATASOFT = "opendatasoft"
KIND_CKAN = "ckan"
KIND_WFS = "wfs"
REQUEST_WFS_LAYER = "@request_layer"
WFS_LAYER_ID_REQUIRED = "An area check needs the exact WFS layer identifier from search_open_data."
_REQUEST_WFS_TYPENAME = re.compile(r"(?<![\w:/@=.?\\-])[A-Za-z_][\w.-]*:[A-Za-z_][\w.-]*(?![\w:/@=\\-])")
KIND_STAC = "stac"
KIND_XYZ = "xyz"  # a web basemap: tiles drawn by a server, never searched nor read as data
# Image services: their layers are searched as those of a WFS, and shown as a basemap is (drawn by the server).
KIND_WMS = "wms"
KIND_WMTS = "wmts"
SERVICE_KINDS = (KIND_WFS, KIND_WMS, KIND_WMTS)
FILE_CATALOGUE_KINDS = (KIND_DATAGOUV, KIND_OPENDATASOFT, KIND_CKAN)
# A geocoder: the name of a place for where it is. It answers GeoJSON points, as the Géoplateforme, the Base
# Adresse Nationale and Photon do; it holds no layer.
KIND_GEOCODER = "geocoder"
# What holds no data to search nor to read: ticked alone, these open neither search_open_data nor the web to add_layer.
# A database connection kept by QGIS: no platform of the web, its tables are listed and added by tools of their own.
KIND_DATABASE = "database"
KIND_WEB_SEARCH = 'web_search'  # finds candidate source sites, never reads their datasets or authorizes their domains
# An elevation model: tiles of one square degree, of which add_elevation reads the part an area needs. Nothing
# is searched in it, and a model never writes one of its addresses.
KIND_ELEVATION = "elevation"
# An Overpass server: the features of OpenStreetMap that carry given tags in an area, asked by add_osm_features
# with a query the plugin writes. It lists no dataset, and no file of it is given to add_layer.
KIND_OVERPASS = "overpass"
# A population grid: people per pixel, of which add_population reads the part an area needs, summed by blocks.
# Nothing is searched in it, and a model never writes its address.
KIND_POPULATION = "population"
KIND_GRID_DOWNLOAD = "grid_download"
NO_DATA_KINDS = (KIND_XYZ, KIND_GEOCODER, KIND_DATABASE, KIND_ELEVATION, KIND_OVERPASS, KIND_POPULATION, KIND_WEB_SEARCH,
                 KIND_GRID_DOWNLOAD)
# What only shows images or places: ticked alone, these do not open the web to add_layer (a WMS is searched, though).
NO_FILE_KINDS = tuple(kind for kind in NO_DATA_KINDS if kind != KIND_GRID_DOWNLOAD) + (KIND_WMS, KIND_WMTS)
KINDS = (KIND_DATAGOUV, KIND_OPENDATASOFT, KIND_CKAN, KIND_WFS, KIND_STAC, KIND_XYZ, KIND_WMS, KIND_WMTS, KIND_GEOCODER,
         KIND_OVERPASS)

# Built in: name -> (kind, host). The user adds others in the configuration (APP.OPTIONS.AGENT.open_data_domains).
PLATFORMS: Dict[str, Tuple[str, str]] = {
    "datagouv": (KIND_DATAGOUV, "www.data.gouv.fr"),
    "opendatasoft": (KIND_OPENDATASOFT, "data.opendatasoft.com"),
    "ign_wfs": (KIND_WFS, "data.geopf.fr/wfs/ows"),
    "ign_wmts": (KIND_WMTS, "data.geopf.fr/wmts"),
    "ign_wms": (KIND_WMS, "data.geopf.fr/wms-r"),
    # Géorisques (BRGM for the Ministry of Ecology): one MapServer for both. The WMS draws the flood areas, the
    # regulatory zones of the risk plans, the potential flood envelopes; the WFS has their perimeters and lists.
    "georisques_wms": (KIND_WMS, "mapsref.brgm.fr/wxs/georisques/risques"),
    "georisques_wfs": (KIND_WFS, "mapsref.brgm.fr/wxs/georisques/risques"),
    "ign_geocoder": (KIND_GEOCODER, "data.geopf.fr/geocodage/search"),
    "photon": (KIND_GEOCODER, "photon.komoot.io/api"),
    "earth_search": (KIND_STAC, "earth-search.aws.element84.com/v1"),
    "copernicus_dataspace": (KIND_STAC, "stac.dataspace.copernicus.eu/v1"),
    "ibge_br": (KIND_WFS, "geoservicos.ibge.gov.br/geoserver/wfs"),
    "prg_pl": (KIND_WFS, "mapy.geoportal.gov.pl/wss/service/PZGIK/PRG/WFS/AdministrativeBoundaries"),
    "bkg_de": (KIND_WFS, "sgx.geodatenzentrum.de/wfs_vg250"),
    "pdok_admin_nl": (KIND_WFS, "service.pdok.nl/kadaster/brk-bestuurlijke-gebieden/wfs/v1_0"),
    "pdok_cbs_nl": (KIND_WFS, "service.pdok.nl/cbs/wijkenbuurten/2025/wfs/v1_0"),
    "ign_es": (KIND_WFS, "www.ign.es/wfs-inspire/unidades-administrativas"),
    "scb_se": (KIND_WFS, "geodata.scb.se/geoserver/stat/wfs"),
    "grb_be": (KIND_WFS, "geo.api.vlaanderen.be/GRB/wfs"),
    "ign_ar": (KIND_WFS, "wms.ign.gob.ar/geoserver/ows"),
    "census_us": (KIND_WMS, "tigerweb.geo.census.gov/arcgis/services/TIGERweb/tigerWMS_Current/MapServer/WMSServer"),
    "data_gov_uk": (KIND_CKAN, "ckan.publishing.service.gov.uk"),
    "open_canada": (KIND_CKAN, "open.canada.ca/data"),
    "data_gov_au": (KIND_CKAN, "data.gov.au/data"),
    "govdata_de": (KIND_CKAN, "ckan.govdata.de"),
    "dati_gov_it": (KIND_CKAN, "dati.gov.it/opendata"),
    "data_overheid_nl": (KIND_CKAN, "data.overheid.nl/data"),
    "data_gov_ie": (KIND_CKAN, "data.gov.ie"),
    "geospatial_jp": (KIND_CKAN, "www.geospatial.jp/ckan"),
}
PLATFORMS.update({key: (KIND_WMS, url) for key, _title, url, _note in BATHYMETRY_WMS})
PLATFORMS["gmrt_bathymetry"] = (KIND_GRID_DOWNLOAD, "https://www.gmrt.org/services/GridServer")
PLATFORMS.update({basemap.id: (KIND_XYZ, basemap.url) for basemap in BASEMAPS})
PLATFORMS.update({source.id: (KIND_ELEVATION, source.base) for source in ELEVATION_SOURCES})
PLATFORMS.update({server.id: (KIND_OVERPASS, server.url) for server in OVERPASS_SERVERS})
PLATFORMS.update({source.id: (KIND_POPULATION, source.base) for source in POPULATION_SOURCES})
# What add_layer can open from a URL (a service needs a provider URI, which a model does not get to write).
GEO_FORMATS = frozenset({
    "geojson", "gpkg", "geopackage", "shp", "shapefile", "zip", "kml", "gml", "csv", "fgb", "flatgeobuf",
    "tif", "tiff", "geotiff", "cog",
})
LOCAL_FORMATS = frozenset({"csv", "fgb", "geojson", "gml", "gpkg", "gpx", "json", "kml", "las", "laz", "parquet", "shp",
                           "tif", "tiff", "xlsx"})
# A point cloud is opened by its own providers, from a local file only (a .copc.laz is read as it is, a .las or a
# .laz is indexed by QGIS beside the file).
POINT_CLOUD_FORMATS = frozenset({"las", "laz"})
# What a link serves, when its address ends with the name of a format instead of a file name (``exports/shp``,
# ``download?format=shp``) or only its content type tells: the extension GDAL knows it by. A shapefile comes zipped.
_FORMAT_WORDS = {
    "geojson": "geojson", "json": "json", "gpkg": "gpkg", "geopackage": "gpkg", "shp": "zip", "shapefile": "zip",
    "zip": "zip", "kml": "kml", "gml": "gml", "csv": "csv", "fgb": "fgb", "flatgeobuf": "fgb", "tif": "tif",
    "tiff": "tif", "geotiff": "tif", "cog": "tif",
}
_CONTENT_TYPES = {
    "application/zip": "zip", "application/x-zip-compressed": "zip", "application/x-zip": "zip", "text/csv": "csv",
    "application/geo+json": "geojson",
    "application/vnd.geo+json": "geojson", "application/json": "geojson", "application/geopackage+sqlite3": "gpkg",
    "application/vnd.google-earth.kml+xml": "kml", "application/gml+xml": "gml", "image/tiff": "tif",
}
_EXPORT_WORDS = ("download", "export", "exports", "file")
_WEB_PAGES = ("text/html", "application/xhtml+xml")
# The text formats a server may give compressed whole (name.json.gz): GDAL reads them through /vsigzip/.
GZIP_FORMATS = frozenset({"json", "geojson", "csv", "gml", "kml"})
# Formats GDAL reads by parts: worth leaving on a server that gives parts, whatever their size.
_READ_BY_PARTS = frozenset({"fgb", "gpkg", "shp", "tif", "tiff", "zip"})
# A .json or a .csv next to the data is often its metadata (datapackage.json): they come last.
_ARCHIVE_VECTORS = ("shp", "gpkg", "fgb", "geojson", "kml", "gml", "json", "csv")
_ARCHIVE_RASTERS = ("tif", "tiff")
_SENT_NAME = re.compile(r"""filename\*?\s*=\s*(?:[\w-]+'[^']*')?"?([^";]+)""", re.IGNORECASE)
# Formats a resource is named by while its address ends with a format word (an Opendatasoft export listed as json).
_VAGUE_FORMATS = ("", "json")
_UNSAFE_IN_NAME = re.compile(r"[^A-Za-z0-9._-]+")
_PLAIN_MEMBER = re.compile(r"[\w .()+/-]+")
_WINDOWS_DEVICE = re.compile(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", re.IGNORECASE)
_BYTE_COUNT = re.compile(r"[0-9]{1,15}")
MAX_NAME = 60
MAX_SOURCE = 2000
_LAYER_NAME_SUFFIX = re.compile(r"\|layername=[\w .-]+$")
_DRIVER_PREFIX = re.compile(r"^[A-Za-z0-9_]+:")
_DAY = re.compile(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
MAX_RESULTS = 20
MAX_TEXT = 300
_LOOPBACK = ("localhost", "127.0.0.1", "::1")
# A name Python, Qt and curl all ask for as it is written. Python resolves an international name in IDNA 2003, Qt 6
# in IDNA 2008, curl as it was built, and Qt decodes a name in percent-encoding: the name checked would not be the one read.
_PLAIN_HOST = re.compile(r"[a-z0-9._-]+")
_NOT_PLAIN_HOST = ("this server name is not plain ASCII letters, digits and hyphens: write an international name in its "
                   "ASCII form (xn--...)")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")  # the gateway reaches the IPv4 address of the last 32 bits
_LOCAL_NAT64 = ipaddress.ip_network("64:ff9b:1::/48")  # a gateway of the local network, which places the IPv4 itself


DATA_PREFIXES = ("elevation-", "population-", "osm-")


def sweep_empty_data_dirs(root: str) -> int:
    """Remove the empty elevation-*/population-*/osm-* folders under ``root``; returns how many went.

    Downloads that failed are removed by their tool; what succeeded may be read by a project saved long ago,
    so only empty folders go here, when a new download starts (audit of 2026-11-24: never cleaned, and an age
    would break saved projects). Pure (unit tests read it).
    """
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return 0
    gone = 0
    for name in names:
        if not name.startswith(DATA_PREFIXES):
            continue
        path = os.path.join(root, name)
        try:
            if os.path.isdir(path) and not os.listdir(path):
                os.rmdir(path)
                gone += 1
        except OSError:
            pass
    return gone


def parse_extra_domains(text: str) -> Dict[str, Tuple[str, str]]:
    """``host``, ``host:kind`` or ``http://127.0.0.1:8000:kind`` entries, comma separated, as platforms."""
    platforms: Dict[str, Tuple[str, str]] = {}
    for raw in (text or "").split(","):
        item = raw.strip()
        if not item:
            continue
        kind = KIND_OPENDATASOFT
        tail = item.rsplit(":", 1)[-1] if ":" in item else ""
        if tail.isalpha():
            if tail.lower() not in KINDS:
                continue  # a typo must not become part of the address
            kind, item = tail.lower(), item[:-len(tail) - 1]
        platforms[item.lower()] = (kind, item)
    return platforms


def platforms_available(extra: str = "") -> Dict[str, Tuple[str, str]]:
    merged = dict(PLATFORMS)
    merged.update(parse_extra_domains(extra))
    return merged


def base_url(host: str) -> str:
    """``https://host``; an explicit ``http://`` is only accepted for this machine (tests, a local mirror)."""
    if "://" in host:
        parts = urlsplit(host)
        if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in _LOOPBACK):
            return host.rstrip("/")
        raise ValueError(f"a platform address must be https: {host!r}")
    return "https://" + host.rstrip("/")


def resolve_platform(name: str, extra: str = "") -> Tuple[str, str]:
    """``(kind, base url)`` of a platform the user allowed.

    Raises:
        ValueError: Not in the list; the message says how to add one.
    """
    platforms = platforms_available(extra)
    key = (name or "").strip().lower()
    for candidate in (key, key.replace("https://", "").replace("http://", "").rstrip("/")):
        if candidate in platforms:
            kind, host = platforms[candidate]
            return kind, base_url(host)
    listed = sorted(key for key, (kind, _) in platforms.items() if kind not in NO_DATA_KINDS)
    raise ValueError(f"{name!r} is not an allowed open data platform. Allowed: {', '.join(listed)}. "
                     "The user can add one in the FilterMate configuration (AGENT > open_data_domains).")


def search_url(kind: str, base: str, query: str, limit: int) -> str:
    limit = max(1, min(int(limit), MAX_RESULTS))
    q = quote(query, safe="")
    if kind == KIND_DATAGOUV:
        return f"{base}/api/1/datasets/?q={q}&page_size={limit}"
    if kind == KIND_OPENDATASOFT:
        literal = quote('"' + query.replace("\\", "").replace('"', "") + '"', safe="")
        return f"{base}/api/explore/v2.1/catalog/datasets?where={literal}&limit={limit}"
    if kind == KIND_CKAN:
        return f"{base}/api/3/action/package_search?q={q}&rows={limit}"
    raise ValueError(f"unknown platform kind {kind!r}")


def request_wfs_typename(text: str) -> str:
    """Lookup a uniquely named WFS layer in the current request, retaining its spelling and case."""
    candidates = set()
    for match in _REQUEST_WFS_TYPENAME.finditer(text):
        value = match.group()
        following = text[match.end():match.end() + 1]
        # A period at the end of a bare word is sentence punctuation. A quote can delimit a name ending in a period.
        candidates.add(value.rstrip(".") if not following or following.isspace() else value)
    if len(candidates) != 1:
        raise ValueError("@request_layer needs exactly one namespaced WFS layer ID in the current request, "
                         "for example namespace:layer. Otherwise give the exact ID in query.")
    return candidates.pop()


def wfs_identifier_error(query: str, request_text: str) -> str:
    """Point to the user's identifier after the catalogue rejected a different one."""
    try:
        expected = request_wfs_typename(request_text)
    except ValueError:
        return WFS_LAYER_ID_REQUIRED
    if query in (expected, REQUEST_WFS_LAYER):
        return WFS_LAYER_ID_REQUIRED
    return (f'{WFS_LAYER_ID_REQUIRED} Retry with query "{REQUEST_WFS_LAYER}" to use the exact qualified layer '
            'identifier in the current request without transcribing it.')


def request_wfs_correction(query: str, request_text: str) -> str:
    """Recover a transcription error from one qualified ID the user actually supplied."""
    try:
        expected = request_wfs_typename(request_text)
    except ValueError:
        return ""
    if query in (expected, REQUEST_WFS_LAYER):
        return ""
    written = query.strip().strip('"\'`').casefold()
    if written.startswith("@"):
        written = written[1:]
    named = expected.casefold()
    if written == named:
        return expected
    if len(written) != len(named):
        return ""
    differences = [index for index, (left, right) in enumerate(zip(written, named)) if left != right]
    if len(differences) == 1:
        index, = differences
        if {written[index], named[index]} in ({"o", "0"}, {"i", "1"}):
            return expected
    if len(differences) == 2:
        first, second = differences
        pair = written[first:second + 1]
        if second == first + 1 and pair.isalpha() and pair[::-1] == named[first:second + 1]:
            return expected
    return ""


def _text(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text[:MAX_TEXT]


def _link(value: Any) -> str:
    """A URL from an answer, kept only when it is plain."""
    text = str(value or "")
    return text if len(text) <= MAX_SOURCE and not any(char.isspace() for char in text) else ""


def _dicts(value: Any) -> List[Dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _link_format(url: str) -> str:
    """The format the address of a resource ends with: ``exports/geojson``, ``communes.gpkg``."""
    try:
        last = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].lower()
    except ValueError:
        return ""
    return last if last in GEO_FORMATS else last.rsplit(".", 1)[-1] if "." in last else ""


def _geo_resources(items: Any) -> List[Dict[str, str]]:
    resources = []
    for item in _dicts(items):
        url = _link(item.get("url"))
        # Some portals give the EU vocabulary URI (.../file-type/SHP) for the format.
        fmt = str(item.get("format") or "").strip().rstrip("/").rsplit("/", 1)[-1].lower().lstrip(".")
        if fmt in _VAGUE_FORMATS:  # data.gouv.fr lists the GeoJSON export of a harvested portal as "json"
            fmt = _link_format(url) or fmt
        if not url.startswith("https://") or fmt not in GEO_FORMATS:
            continue
        resources.append({"title": _text(item.get("title") or item.get("name") or fmt), "format": fmt, "url": url})
    return resources[:10]


def geographic_bounds(bbox):
    if not isinstance(bbox, (list, tuple)) or len(bbox) not in (4, 6):
        return None
    horizontal = list(bbox[:2]) + list(bbox[len(bbox) // 2:len(bbox) // 2 + 2])
    if (all(type(value) in (int, float) for value in horizontal)
            and -180 <= horizontal[0] <= 180 and -180 <= horizontal[2] <= 180
            and -90 <= horizontal[1] <= horizontal[3] <= 90):
        return horizontal
    return None


def extent_relation(declared, requested):
    """Compare approximate catalogue bounds in WGS84, including wrapped longitudes."""
    from .projections import covers_bounds

    declared, requested = geographic_bounds(declared), geographic_bounds(requested)
    if declared is None or requested is None:
        return "unknown"
    if covers_bounds(declared, requested):
        return "within"

    def intervals(bbox):
        west, _, east, _ = bbox
        return [(west, east)] if west <= east else [(west, 180), (-180, east)]

    if (max(declared[1], requested[1]) <= min(declared[3], requested[3])
            and any(max(a, c) <= min(b, d) for a, b in intervals(declared) for c, d in intervals(requested))):
        return "partial"
    return "outside"


EXTENT_NOTES = {
    "within": "The requested area fits within the declared catalogue bounds.",
    "partial": "Part of the requested area lies outside the declared catalogue bounds.",
    "outside": "The requested area lies outside the declared catalogue bounds.",
    "unknown": "The catalogue bounds could not be established for the requested area.",
}
FOOTPRINT_NOTES = {
    "within": "The scene footprint covers the search area.",
    "partial": "The scene footprint covers only part of the search area.",
    "outside": "The scene footprint lies outside the search area.",
}
GLOBAL_BOUNDS_NOTE = "The catalogue declares global bounds. Coverage of the requested area is unverified."
RASTER_GRID_NOTES = {
    "within": "The loaded raster bounds contain the requested area.",
    "partial": "The loaded raster bounds cover only part of the requested area.",
    "outside": "The loaded raster bounds lie outside the requested area.",
    "unknown": "The loaded raster bounds could not be compared with the requested area.",
}
RASTER_RESOLUTION_NOTE = "The loaded pixel size differs from the catalogue resolution."


def global_bounds(bbox):
    return geographic_bounds(bbox) == [-180, -90, 180, 90]


def extent_note(metadata):
    footprint = metadata.get("footprint_relation")
    if isinstance(footprint, str) and footprint in FOOTPRINT_NOTES:
        return FOOTPRINT_NOTES[footprint]
    relation = metadata.get("extent_relation")
    if relation == "within" and global_bounds(metadata.get("bbox")):
        return GLOBAL_BOUNDS_NOTE
    return EXTENT_NOTES.get(relation, "") if isinstance(relation, str) else ""


def wfs_bounds_counts(observation: Mapping[str, Any]) -> Dict[str, int]:
    """Counts from a complete GeoJSON response checked against the requested bounds locally."""
    if (observation.get("mode") != "copy" or observation.get("encoding") != "geojson"
            or observation.get("area_filter_applied") is not True):
        return {}
    received, outside, copied = (observation.get(key) for key in ("server_count", "outside_count", "copied_count"))
    if not all(type(count) is int and count >= 0 for count in (received, outside, copied)) or outside > received:
        return {}
    return {"within_requested_bounds": received - outside, "copied_within_bounds": copied,
            "excluded_outside_bounds": outside, "received_before_bounds_check": received}


def wfs_copy_assessment(observation: Mapping[str, Any]) -> str:
    """Explain what the observed counts prove about the copy at acquisition."""
    if observation.get("mode") != "copy":
        return ""
    reported, copied = observation.get("server_count"), observation.get("copied_count")
    if not all(type(count) is int and count >= 0 for count in (reported, copied)):
        return ""
    complete = observation.get("copy_complete")
    if scope := wfs_bounds_counts(observation):
        expected = scope["within_requested_bounds"]
        text = (f"The local check found {expected} features within the requested bounds and the copy retained {copied}. "
                f"The full WFS response contained {reported} features before the local bounds check, "
                f"including {scope['excluded_outside_bounds']} outside the requested bounds and excluded locally.")
    else:
        text = f"The WFS announced {reported} features. The local copy held {copied} features at acquisition."
        expected = reported
    if difference := abs(expected - copied):
        text += f" The difference between the expected and copied counts was {difference}."
        if not scope:
            text += " The cause of the count difference and its effect on geographic coverage remain unverified."
    if complete is False:
        return f"The acquisition reported an incomplete copy. {text}"
    if copied != expected:
        return f"Coverage of the request is unverified because the counts do not reconcile. {text}"
    if observation.get("area_filter_applied") is False:
        return f"The requested area filter was unconfirmed at acquisition. {text}"
    if complete is True:
        return f"The copy was verified complete for the acquisition request. {text}"
    return text


def sources_with_copy_assessments(sources: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Make the acquisition assessment visible alongside its evidence in Agent tool results."""
    result = []
    for source in sources:
        observation = source.get("vector_observation")
        assessment = (wfs_copy_assessment(observation)
                      if source.get("service") == KIND_WFS and isinstance(observation, dict) else "")
        if not assessment:
            result.append(source)
            continue
        # Put the interpreted acquisition evidence before the raw observations and catalogue bounds.
        report: Dict[str, Any] = {"copy_assessment": assessment}
        if scoped := wfs_bounds_counts(observation):
            report["copy_counts"] = scoped
        report.update((key, value) for key, value in source.items() if key not in report)
        result.append(report)
    return result


_MAX_DECLARED_PERIODS = 24


def _metadata(licence=None, updated=None, start=None, end=None, bbox=None, resolution=None, requested_bbox=None,
              *, temporal_coverage=None):
    fields = {key: _text(value) for key, value in (("licence", licence), ("updated", updated),
                                                  ("start", start), ("end", end)) if isinstance(value, str)}
    if isinstance(temporal_coverage, list) and temporal_coverage:
        fields.pop("start", None)
        fields.pop("end", None)
        # Bound the records sent to the model. An unread or malformed period remains unknown.
        periods = [{key: _text(period[key]) for key in ("start", "end") if isinstance(period.get(key), str)}
                   if isinstance(period, dict) else {} for period in temporal_coverage[:_MAX_DECLARED_PERIODS]]
        if len(temporal_coverage) > _MAX_DECLARED_PERIODS:
            periods.append({})
        if len(periods) == 1:
            fields.update(periods[0])
        else:
            fields["temporal_coverage"] = periods
    horizontal = geographic_bounds(bbox)
    if horizontal:
        fields["bbox"] = horizontal
    requested = geographic_bounds(requested_bbox)
    if requested:
        fields["requested_bbox"] = requested
        fields["extent_relation"] = extent_relation(horizontal, requested)
    if type(resolution) in (int, float) and 0 < resolution < 100_000:
        fields["resolution_metres"] = resolution
    return {key: value for key, value in fields.items() if value}


def parse_results(kind: str, payload: Any, base: str) -> List[Dict[str, Any]]:
    """Datasets of an answer, with the resources a layer can be made of. Anything odd is left out."""
    try:
        return _parse_results(kind, payload, base)
    except (AttributeError, TypeError, RecursionError):
        return []


def catalogue_year_search(lookup, *, query: str, platform: str, fallback: Mapping[str, Any]) -> Dict[str, Any]:
    """Use identical keywords in both catalogues. A failed lookup returns None."""
    year = fallback["year"]
    secondary = fallback["platform"]
    year_term = f"{year:04d}"
    if not re.search(rf"\b{year_term}\b", query):
        query = f"{query} {year_term}"

    def examine(portal):
        result = lookup(portal, query)
        if result is None:
            return [], {"status": "unavailable", "note": (
                "The catalogue search failed. Whether it has the requested year remains unknown.")}
        rows, periods = _catalogue_year_rows(result["datasets"], portal, year)
        summary = _catalogue_year_summary(rows)
        if periods:
            summary["returned_periods"] = periods
        return rows, summary

    primary_rows, primary_summary = examine(platform)
    alternative = {"platform": secondary, "status": "not_needed"}
    secondary_rows = []
    if primary_summary["status"] != "declared_year":
        secondary_rows, summary = examine(secondary)
        alternative = {"platform": secondary, **summary}

    rows = sorted(primary_rows + secondary_rows, key=lambda row: row["year_status"] != "declared_year")
    return {"platform": platform, "query": query, "requested_year": year, "primary": primary_summary,
            "fallback": alternative, "count": len(rows), "datasets": rows}


def catalogue_year_findings(result: Any) -> List[str]:
    """Statements supported by the returned pages, independent of catalogue text or update dates."""
    if not isinstance(result, dict) or type(result.get("requested_year")) is not int:
        return []
    year = result["requested_year"]
    descriptions = {
        "declared_year": f"The returned results include a dataset whose declared period is in {year}.",
        "year_unverified": f"The returned dates do not establish whether the results include a dataset for {year}.",
        "no_match_in_results": f"In the returned results, no dataset is dated {year}. The rest of the catalogue is unknown.",
        "unavailable": f"The catalogue was unavailable. Whether it has a dataset for {year} is unknown.",
        "not_needed": "The fallback catalogue was not searched.",
    }
    fallback = result.get("fallback")
    names = (result.get("platform"), fallback.get("platform") if isinstance(fallback, dict) else None)
    lines = []
    statuses = set()
    for portal, summary in zip(names, (result.get("primary"), fallback)):
        if not isinstance(portal, str) or not re.fullmatch(r"[\w.-]{1,200}", portal) or not isinstance(summary, dict):
            return []
        status = summary.get("status")
        if not isinstance(status, str) or status not in descriptions:
            return []
        statuses.add(status)
        dates = summary.get("returned_periods")
        declared = [value for value in (dates if isinstance(dates, list) else ())
                    if isinstance(value, str) and re.fullmatch(r"\d{1,4}(?:–\d{1,4})?", value)]
        label = "Periods declared in the returned results" if len(declared) <= 5 else "Examples of declared periods"
        periods = f" {label}: {', '.join(declared[:5])}." if declared else ""
        lines.append(f"{portal}: {descriptions[status]}{periods}")
    if "unavailable" in statuses and "declared_year" not in statuses:
        lines.append(f"These searches did not confirm a match for {year}. {notes.KEEP_UNCERTAIN}")
    return lines


def _checked_dataset(result: Any) -> Dict[str, Any]:
    rows = result.get("datasets") if isinstance(result, dict) else None
    return rows[0] if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) else {}


def wfs_availability_findings(result: Any) -> List[str]:
    """Keep the advertised count, the read and its coverage distinct in a WFS availability answer."""
    row = _checked_dataset(result)
    evidence = row.get("availability")
    resources = row.get("resources")
    if not isinstance(evidence, dict) or not isinstance(resources, list) or not any(
            isinstance(resource, dict) and resource.get("format") == "wfs" for resource in resources):
        return []
    status = evidence.get("status")
    lines = []
    identifier = row.get("id")
    if result.get("query_corrected_from") and isinstance(identifier, str) and _REQUEST_WFS_TYPENAME.fullmatch(identifier):
        lines.append(f"Exact layer identifier checked from the current request: {identifier}.")
    if type(count := evidence.get("server_count")) is int and count >= 0:
        lines.append(f"Features reported by the WFS service: {count}.")
    if type(count := evidence.get("features_read")) is int and count >= 0:
        lines.append(f"Features read by QGIS within the requested area: {count}.")
    if type(count := evidence.get("outside_count")) is int and count > 0:
        lines.append(f"Features in the response that QGIS found outside the area: {count}.")
    if status == "sample_readable":
        lines.append("QGIS read a sample in the requested area. The check did not measure what portion of the area "
                     "contains data. Full coverage of the area remains unverified.")
    return lines


def file_availability_findings(result: Any) -> List[str]:
    """Describe a file's observed sample and bounds without assuming coverage between features or pixels."""
    evidence = _checked_dataset(result).get("availability")
    if not isinstance(evidence, dict) or evidence.get("status") != "sample_readable":
        return []
    lines = []
    for key, unit in (("features_read", "vector feature"), ("pixels_read", "raster pixel")):
        if type(count := evidence.get(key)) is int and count > 0:
            plural = "s" if count != 1 else ""
            lines.append(f"Sample read by QGIS within the requested area: {count} {unit}{plural}.")
    if evidence.get("bounds_relation") == "partial":
        lines.append("The file bounds cover only part of the requested area.")
    if lines:
        lines.append("This sample establishes a readable result in the area. The total number of features or pixels "
                     "in the area and data completeness remain unknown.")
    return lines


def wfs_acquisition_findings(result: Any) -> List[str]:
    """Report a completed WFS acquisition using only the service result."""
    if not isinstance(result, dict) or not result.get("layer_id") or result.get("existing"):
        return []
    mode = result.get("mode")
    if mode == "stream":
        return ["QGIS added the WFS layer as a live service stream."]
    if mode == "copy":
        lines = ["QGIS added a local copy of the WFS layer."]
        observation = result.get("vector_observation")
        if isinstance(observation, dict) and (assessment := wfs_copy_assessment(observation)):
            lines.append(assessment)
        return lines
    return []


def layer_wfs_copy_findings(result: Any) -> List[str]:
    """Use acquisition observations from a layer whose description names one WFS source."""
    records = result.get("source_records") if isinstance(result, dict) else None
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return []
    source = records[0]
    observation = source.get("vector_observation")
    if source.get("service") == KIND_WFS and isinstance(observation, dict) and (assessment := wfs_copy_assessment(observation)):
        return [f"Observed at WFS acquisition: {assessment}"]
    return []


def _period_day(value: str, *, end: bool) -> date:
    # DCAT accepts year and month precision. Use the calendar limits for comparison only.
    if match := re.fullmatch(r"([0-9]{4})(?:-([0-9]{2}))?", value):
        year = int(match[1])
        month = int(match[2]) if match[2] else (12 if end else 1)
        return date(year, month, monthrange(year, month)[1] if end else 1)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).date()


def _catalogue_year_rows(rows, platform: str, year: int) -> Tuple[List[Dict[str, Any]], List[str]]:
    results = []
    periods = set()
    for row in rows:
        metadata = row.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        coverage = metadata.get("temporal_coverage")
        if not isinstance(coverage, list) or not coverage:
            coverage = [metadata]
        statuses = set()
        for period in coverage:
            try:
                start = _period_day(period["start"], end=False)
                end = _period_day(period["end"], end=True)
            except (KeyError, TypeError, ValueError):
                statuses.add("year_unverified")
                continue
            if start > end:
                statuses.add("year_unverified")
                continue
            periods.add(str(start.year) if start.year == end.year else f"{start.year}–{end.year}")
            if start.year == end.year == year:
                statuses.add("declared_year")
            elif year < start.year or end.year < year:
                statuses.add("outside_requested_year")
            else:
                statuses.add("year_unverified")
        status = statuses.pop() if len(statuses) == 1 else "year_unverified"
        results.append({**row, "platform": platform, "year_status": status})
    return results, sorted(periods)


def _catalogue_year_summary(rows) -> Dict[str, Any]:
    confirmed = sum(row["year_status"] == "declared_year" for row in rows)
    unknown = sum(row["year_status"] == "year_unverified" for row in rows)
    status = "declared_year" if confirmed else "year_unverified" if unknown else "no_match_in_results"
    summary = {"status": status, "count": len(rows), "declared_year_count": confirmed, "unverified_count": unknown,
               "scope": "returned_results"}
    if status == "no_match_in_results":
        summary["note"] = "No returned result has the requested year. Availability across the entire catalogue is unknown."
    return summary


def _parse_results(kind: str, payload: Any, base: str) -> List[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    found: List[Dict[str, Any]] = []
    if kind == KIND_DATAGOUV:
        for item in _dicts(payload.get("data")):
            organization = item.get("organization") if isinstance(item.get("organization"), dict) else {}
            temporal = item.get("temporal_coverage")
            temporal = temporal if isinstance(temporal, dict) else {}
            found.append({
                "id": _text(item.get("id")), "title": _text(item.get("title")),
                "publisher": _text(organization.get("name")), "description": _text(item.get("description")),
                "page": _link(item.get("page")), "resources": _geo_resources(item.get("resources")),
                "metadata": _metadata(item.get("license"), item.get("last_modified"), temporal.get("start"), temporal.get("end"))})
    elif kind == KIND_OPENDATASOFT:
        for item in _dicts(payload.get("results")):
            if not item.get("dataset_id"):
                continue
            metas = item.get("metas") if isinstance(item.get("metas"), dict) else {}
            metas = metas.get("default") if isinstance(metas.get("default"), dict) else {}
            dataset_id = _text(item["dataset_id"])
            exports = f"{base}/api/explore/v2.1/catalog/datasets/{quote(dataset_id, safe='')}/exports/"
            # The platform exports GeoJSON for any dataset: only one with a geometry makes a map layer.
            features = item.get("features") if isinstance(item.get("features"), list) else []
            formats = ("geojson", "csv") if "geo" in features else ("csv",)
            found.append({
                "id": dataset_id, "title": _text(metas.get("title")), "publisher": _text(metas.get("publisher")),
                "description": _text(metas.get("description")), "page": f"{base}/explore/dataset/{quote(dataset_id, safe='')}/",
                "resources": [{"title": _text(metas.get("title")) + f" ({fmt})", "format": fmt, "url": exports + fmt}
                              for fmt in formats] if base.startswith("https://") else [],
                "has_geometry": "geo" in features, "metadata": _metadata(metas.get("license"), metas.get("modified"))})
    elif kind == KIND_CKAN:
        result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
        for item in _dicts(result.get("results")):
            organization = item.get("organization") if isinstance(item.get("organization"), dict) else {}
            name = _text(item.get("name"))
            found.append({
                "id": name, "title": _text(item.get("title")), "publisher": _text(organization.get("title")),
                "description": _text(item.get("notes")), "page": f"{base}/dataset/{quote(name, safe='')}" if name else "",
                "resources": _geo_resources(item.get("resources")),
                "metadata": _ckan_metadata(item)})
    return found[:MAX_RESULTS]


def _ckan_metadata(item):
    coverage = item.get("temporal_coverage")
    start, end = item.get("temporal_start"), item.get("temporal_end")
    if not (coverage or start or end):
        extras = {row["key"]: row.get("value") for row in _dicts(item.get("extras"))
                  if row.get("key") in ("temporal_start", "temporal_end")}
        start, end = extras.get("temporal_start"), extras.get("temporal_end")
    return _metadata(item.get("license_title") or item.get("license_id"), item.get("metadata_modified"),
                     start, end, temporal_coverage=coverage)


def source_problem(source: str, allow_remote: bool) -> str:
    """Why a layer source written by a model cannot be opened; "" when it can.

    Only two shapes exist: a plain local data file, and a plain public https URL. A string QGIS or GDAL would
    interpret otherwise can reach a database, a share or any host (``PG:``, ``/vsicurl/``, UNC paths, ``<GDAL_WMS>``,
    ``|subset=``, provider URIs).
    """
    source = source or ""
    if len(source) > MAX_SOURCE or any(ord(char) < 32 for char in source):
        return "this source cannot be read"
    if source.lower().startswith("https://"):
        if not allow_remote:
            return "layers are not read over the network: the user did not allow open data platforms in the agent settings"
        return _url_problem(source)
    path = _LAYER_NAME_SUFFIX.sub("", source)
    if path.lower().startswith(("http://", "ftp://", "file:")) or "://" in path:
        return "only a local file or an https URL can be added"
    # A share of another machine, however its two first slashes lean: Windows reads /\\host\\share as a share too.
    shared = len(path) > 1 and path[0] in "\\/" and path[1] in "\\/"
    if shared or path.lower().startswith("/vsi") or any(char in path for char in '|<>?*"=&%'):
        return "only a plain local file can be added"
    if _DRIVER_PREFIX.match(path) and not _WINDOWS_DRIVE.match(path):
        return "only a plain local file can be added"
    if path.rsplit(".", 1)[-1].lower() not in LOCAL_FORMATS or "." not in path:
        return f"this file type cannot be added: {', '.join(sorted(LOCAL_FORMATS))}"
    return ""


def _url_problem(url: str) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "this URL cannot be read"
    host = (parts.hostname or "").lower().rstrip(".")  # "localhost." is localhost
    if not host or parts.username or parts.password or port not in (None, 443) or any(char in url for char in " |<>\\"):
        return "this URL cannot be read"
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan")) or "." not in host.strip("[]"):
        return "only a public address can be read"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:  # 127.1, 0x7f.0.0.1: a real name ends with letters
        if not _PLAIN_HOST.fullmatch(host):
            return _NOT_PLAIN_HOST
        return "" if host.rsplit(".", 1)[-1].isalpha() else "only a public address can be read"
    return "" if _public(address) else "only a public address can be read"


def _public(address: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> bool:
    """Whether ``address`` is on the internet, the IPv4 address an IPv6 one carries (mapped, NAT64, 6to4) too.

    Python takes 64:ff9b::a00:1 for global: through a NAT64 gateway, it is 10.0.0.1 (audit of 13/11/2026).
    """
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.version == 4:
        return address.is_global
    if address in _LOCAL_NAT64:
        return False
    carried = address.sixtofour or (ipaddress.IPv4Address(int(address) & 0xFFFFFFFF) if address in _NAT64 else None)
    return address.is_global and (carried is None or carried.is_global)


RESOLVE_TIMEOUT_S = 3.0  # a name a resolver cannot answer for in this time is not read


def resolved_problem(url: str, resolve: Optional[Callable[..., Any]] = None,
                     timeout: float = RESOLVE_TIMEOUT_S, checked: Optional[Dict[str, str]] = None) -> str:
    """Why ``url`` cannot be read once its name is resolved; "" when every address of it is public.

    _url_problem judges the name only: a public name that resolves to 127.0.0.1, to the local network or to the
    metadata of a cloud (169.254.169.254) passed (audit of 12/11/2026). Called just before a request to a server
    a model or a portal named, never for one the user chose (a connector, a WFS of the settings, an open data
    platform of the list). The name is resolved again by the request itself, so a server that answers another
    address meanwhile (rebinding) is not stopped: this closes the plain case. The resolution runs in a thread of its
    own, ``timeout`` at most, so a slow resolver never holds QGIS long, and once per name in a tool call.

    Args:
        url: An address _url_problem already accepted.
        resolve: socket.getaddrinfo, or a stand-in for the tests.
        timeout: Seconds to wait for the resolver.
        checked: What the names already resolved in this tool call answered, filled here. It lives as long as the
            call: a longer memory would give a server more time to answer another address.
    """
    try:
        host = (urlsplit(url).hostname or "").strip("[]")
    except ValueError:
        return "this URL cannot be read"
    if not host:
        return "this URL cannot be read"
    try:
        ipaddress.ip_address(host)
        return ""  # an address, not a name: _url_problem judged it
    except ValueError:
        pass
    if checked is not None and host in checked:
        return checked[host]
    problem = _resolved_problem(host, resolve, timeout)
    if checked is not None:
        checked[host] = problem
    return problem


def _resolved_problem(host: str, resolve: Optional[Callable[..., Any]], timeout: float) -> str:
    found: Dict[str, Any] = {}

    def work() -> None:
        try:
            found["infos"] = (resolve or socket.getaddrinfo)(host, None)
        except (OSError, UnicodeError) as exc:
            found["error"] = exc

    worker = threading.Thread(target=work, name="FilterMate resolve", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return "the address of this server could not be checked in time"
    if "error" in found:
        return ""  # a name nobody knows: the request says so in its own words
    for info in found.get("infos") or ():
        try:
            address = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        except (ValueError, IndexError, TypeError):
            return "only a public address can be read"
        if not _public(address):
            return "only a public address can be read"
    return ""


@dataclass(frozen=True)
class RemoteFile:
    """What a server says of a file before it is read."""
    name: str  # for a copy on this machine: plain characters, and the extension GDAL knows the format by
    by_parts: bool  # the server gives parts of the file: GDAL can read it where it is
    size: int  # in bytes, -1 when the server does not say


def megabytes(size: int) -> str:
    return f"{size / 1048576:.1f} MB" if size < 10 * 1048576 else f"{size / 1048576:.0f} MB"


def _plain_name(text: str) -> str:
    """A file name with nothing a path or a provider URI would read."""
    return _UNSAFE_IN_NAME.sub("_", text).strip("._-")


def _last_part(text: str) -> str:
    return unquote(text).replace("\\", "/").rsplit("/", 1)[-1]


def is_web_page(headers: Mapping[str, str]) -> bool:
    return str(headers.get("content-type") or "").split(";", 1)[0].strip().lower() in _WEB_PAGES


def remote_file(url: str, status: int, headers: Mapping[str, str]) -> RemoteFile:
    """What the answer to a request for the first byte of ``url`` tells of the file.

    Its format is the extension of the name the server gives it (``Content-Disposition``), else of its address,
    else the format its address or its content type names: an export link has no file name.

    Raises:
        ValueError: The answer is an error or a web page; the message can be shown.
    """
    if status != 416 and not 200 <= status < 300:  # 416: an empty file, or a server that takes no range
        raise ValueError(f"its server answered with an error ({status})")
    content_type = str(headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if status != 416 and is_web_page(headers):  # a 416 comes with the error page of the server
        raise ValueError("this link is a web page, not a data file")
    parts = urlsplit(url)
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    sent = _SENT_NAME.search(str(headers.get("content-disposition") or ""))
    names = [_last_part(sent.group(1))] if sent else []
    names.append(_last_part(last))
    stem, extension = "", ""
    for name in names:  # the extension is read before the name is made plain: 市区町村.zip is a zip
        base, dot, tail = name.rpartition(".")
        inner, inner_dot, inner_extension = base.rpartition(".")
        if dot and tail.lower() == "gz" and inner_dot and inner_extension.lower() in GZIP_FORMATS:
            # A text format compressed whole (the cadastre of Etalab: cadastre-31555-parcelles.json.gz): it keeps
            # both extensions, GDAL reads it through /vsigzip/ (project_control._local_source).
            stem, extension = _plain_name(inner), inner_extension.lower() + ".gz"
            break
        if dot and tail.lower() in LOCAL_FORMATS | {"zip"}:
            stem, extension = _plain_name(base), tail.lower()
            break
    if not extension:
        query = {key.lower(): values for key, values in parse_qs(parts.query).items()}
        asked = (query.get("format") or [""])[0]
        extension = (_FORMAT_WORDS.get(last.lower()) or _FORMAT_WORDS.get(asked.lower())
                     or _CONTENT_TYPES.get(content_type, ""))
        stem = _plain_name(names[0].rpartition(".")[0] or names[0])
        if stem.lower() in _FORMAT_WORDS or stem.lower() in _EXPORT_WORDS:  # says the format, not what it is
            stem = ""
    stem = stem[:MAX_NAME].strip("._-")
    if not stem or _WINDOWS_DEVICE.fullmatch(stem.split(".", 1)[0]):
        stem = "layer"
    by_parts = status == 206
    if by_parts:  # "bytes 0-0/1234"
        told = str(headers.get("content-range") or "").rsplit("/", 1)[-1].strip()
    else:
        told = str(headers.get("content-length") or "").strip() if status != 416 else ""
    return RemoteFile(stem + ("." + extension if extension else ""), by_parts,
                      int(told) if _BYTE_COUNT.fullmatch(told) else -1)


MAX_PLACES = 10
# How wide a place found as a point is shown, in degrees, by what it is: a house, a street, a town, a region.
_PLACE_HALF_WIDTH = {"housenumber": 0.002, "house": 0.002, "street": 0.005, "locality": 0.01, "district": 0.02,
                     "municipality": 0.05, "city": 0.05, "town": 0.03, "village": 0.02, "county": 0.5, "state": 1.5,
                     "country": 5.0}


def geocode_url(base: str, query: str, limit: int) -> str:
    """Where a geocoder is asked: ``q`` and ``limit``, as the Géoplateforme, the BAN and Photon read them."""
    base = base.split("#", 1)[0]  # what follows a # is never sent: the question would be lost in it
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}q={quote(query, safe='')}&limit={max(1, min(int(limit), MAX_PLACES))}"


def _box_wkt(west: float, south: float, east: float, north: float) -> str:
    return (f"POLYGON(({west:.6f} {south:.6f}, {east:.6f} {south:.6f}, {east:.6f} {north:.6f}, "
            f"{west:.6f} {north:.6f}, {west:.6f} {south:.6f}))")


def parse_places(payload: Any) -> List[Dict[str, Any]]:
    """Places of the GeoJSON a geocoder answers: name, what it is, where, and the extent to zoom to (EPSG:4326).

    A place its geocoder gives an extent for (Photon: west, north, east, south) keeps it; a point gets a box whose
    width follows what the place is. What is not a point in degrees is left out.
    """
    places: List[Dict[str, Any]] = []
    features = payload.get("features") if isinstance(payload, dict) else None
    for feature in features if isinstance(features, list) else []:
        if not isinstance(feature, dict):
            continue
        properties = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
        geometry = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
        point = geometry.get("coordinates")
        if geometry.get("type") != "Point" or not isinstance(point, list) or len(point) < 2:
            continue
        try:
            longitude, latitude = float(point[0]), float(point[1])
        except (TypeError, ValueError, OverflowError):  # a number of 400 digits is no coordinate
            continue
        if not (-180.0 <= longitude <= 180.0 and -90.0 <= latitude <= 90.0):  # NaN is in no range
            continue
        texts = {key: " ".join(str(value).split()) for key, value in properties.items()
                 if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip()}
        what = texts.get("type", texts.get("osm_value", ""))[:40]
        around = [texts[key] for key in ("postcode", "city", "county", "state", "country")
                  if key in texts and texts[key] != texts.get("name")]
        label = texts.get("label") or ", ".join(([texts["name"]] if "name" in texts else []) + around)
        if not label:
            continue  # a point with no name tells the user nothing
        if "context" in texts and "label" in texts:
            label = f"{label} ({texts['context']})"
        extent = properties.get("extent")
        try:
            west, north, east, south = (float(value) for value in extent) if isinstance(extent, list) else ()
            west, east, south, north = min(west, east), max(west, east), min(south, north), max(south, north)
            # The extent of the place itself: around its point, on the globe (NaN fails every comparison).
            if not (-180.0 <= west <= longitude <= east <= 180.0 and -90.0 <= south <= latitude <= north <= 90.0):
                raise ValueError("not the extent of this point")
            box = _box_wkt(west, south, east, north)
        except (TypeError, ValueError, OverflowError):
            half = _PLACE_HALF_WIDTH.get(what, 0.01)
            box = _box_wkt(longitude - half, latitude - half, longitude + half, latitude + half)
        places.append({"name": (texts.get("name") or label)[:120], "label": label[:200], "kind": what,
                       "longitude": round(longitude, 6), "latitude": round(latitude, 6), "extent_wkt": box})
        if len(places) >= MAX_PLACES:
            break
    return places


def is_point_cloud(source: str) -> bool:
    """Whether the address or the path names a point cloud file (``.las``, ``.laz``, ``.copc.laz``)."""
    path = urlsplit(source).path if source.lower().startswith("https://") else _LAYER_NAME_SUFFIX.sub("", source)
    return path.lower().rsplit(".", 1)[-1] in POINT_CLOUD_FORMATS


def reads_in_place(url: str, kind: str, found: RemoteFile) -> bool:
    """Whether GDAL reads the file where it is: its server gives parts of it, and its address says what it is.

    Anything else is downloaded first: an export made on request has no size and cannot be read by parts, and a
    text format (GeoJSON, CSV, KML) is read whole anyway.
    """
    return found.by_parts and (kind == "raster" or urlsplit(url).path.lower().rsplit(".", 1)[-1] in _READ_BY_PARTS)


def gdal_source(url: str) -> str:
    """How GDAL reads a public URL where it is. Built here, never written by a model."""
    return ("/vsizip//vsicurl/" if urlsplit(url).path.lower().endswith(".zip") else "/vsicurl/") + url


def archive_member(names: Sequence[str], kind: str) -> str:
    """The data file of a zip archive a layer is made of, a shapefile first; "" when none can be named.

    The names come from the archive, and the one returned ends in a source QGIS interprets: only plain ones.
    """
    for extension in _ARCHIVE_RASTERS if kind == "raster" else _ARCHIVE_VECTORS:
        for name in names:
            folders = name.split("/")
            if (name.lower().endswith("." + extension) and _PLAIN_MEMBER.fullmatch(name)
                    and not any(part.startswith((".", "__MACOSX")) or not part for part in folders)):
                return name
    return ""


# The addresses whose redirections are held, each with what says where one may lead (``redirects_held``).
_HELD: List[Tuple[str, Callable[[str], bool]]] = []


@contextmanager
def redirects_held(url: str, allowed: Callable[[str], bool]):
    """While it is open, a redirection of ``url`` is followed only to an address ``allowed`` accepts."""
    _HELD.append((url, allowed))
    try:
        yield
    finally:
        _HELD.pop()


def follow_redirects(url: str, head: Callable[[str], Tuple[int, str]], max_hops: int = 4) -> str:
    """The URL a resource really ends at, each hop held to the rules of the first.

    Raises:
        ValueError: A hop leaves public https, or there are too many.
    """
    first = url
    for _ in range(max_hops):
        status, location = head(url)
        if not 300 <= status < 400:
            return url
        url = urljoin(url, location)
        problem = source_problem(url, True) if url.lower().startswith("https://") else "it redirects to an address in clear"
        if problem:
            raise ValueError(f"this link cannot be followed: {problem}")
        if any(held == first and not allowed(url) for held, allowed in _HELD):
            # The host alone: the address it leads to may be a signed link, which gives access to what it reads.
            raise ValueError(f"this link redirects to a site the user has not agreed to yet ({urlsplit(url).hostname}), "
                             "so it was not followed: make the same call again, with the same address, and the user "
                             "is asked about that site")
    raise ValueError("this link redirects too many times")


def valid_day(text: str) -> bool:
    return not text or _DAY.fullmatch(text) is not None


def stac_search_body(collections: List[str], bbox: List[float], start: str, end: str, max_cloud: float,
                     limit: int) -> Dict[str, Any]:
    """Request the newest scenes first, optionally below a cloud cover limit."""
    body: Dict[str, Any] = {"bbox": bbox, "limit": max(1, min(int(limit), MAX_RESULTS)),
                            "sortby": [{"field": "properties.datetime", "direction": "desc"}]}
    if collections:
        body["collections"] = collections
    if start or end:
        body["datetime"] = f"{start or '..'}T00:00:00Z/{end or '..'}T23:59:59Z".replace("..T00:00:00Z", "..").replace(
            "..T23:59:59Z", "..")
    if max_cloud < 100:
        body["query"] = {"eo:cloud_cover": {"lte": max_cloud}}
    return body


def stac_coverage_rank(metadata):
    """Order candidates by evidence of coverage, preserving catalogue order within each rank."""
    footprint_rank = {"within": 0, "partial": 2, "outside": 4}.get(metadata.get("footprint_relation"))
    if footprint_rank is not None:
        return footprint_rank
    bounds = metadata.get("extent_relation")
    if global_bounds(metadata.get("bbox")):
        return 3
    return {"within": 1, "partial": 2, "outside": 4}.get(bounds, 3)


def parse_stac_items(payload: Any, *, assess_footprint=None, include_catalogue_only=False) -> List[Dict[str, Any]]:
    """Parse accepted HTTPS GeoTIFFs and optionally keep metadata for other identified scenes."""
    try:
        return _parse_stac_items(payload, assess_footprint, include_catalogue_only)
    except (AttributeError, TypeError, RecursionError):
        return []


def raster_metadata(value):
    """Declarations for one raster asset. A declared offset need not match the stored pixel values."""
    if not isinstance(value, dict):
        return {}
    fields = {key: value[key] for key in ("scale", "offset", "nodata", "spatial_resolution")
              if type(value.get(key)) in (int, float) and -1e20 < value[key] < 1e20}
    if type(value.get("offset_applied")) is bool:
        fields["offset_applied"] = value["offset_applied"]
    return fields


def stac_footprint(value):
    """Read a bounded Polygon or MultiPolygon in WGS84, with rings split at the antimeridian."""
    if not isinstance(value, dict):
        return None
    kind, coordinates = value.get("type"), value.get("coordinates")
    if kind not in ("Polygon", "MultiPolygon") or not isinstance(coordinates, list) or not coordinates:
        return None
    source = [coordinates] if kind == "Polygon" else coordinates
    polygons, remaining = [], 4096
    for polygon in source:
        if not isinstance(polygon, list) or not polygon:
            return None
        rings = []
        for ring in polygon:
            if not isinstance(ring, list) or not 4 <= len(ring) <= remaining:
                return None
            remaining -= len(ring)
            positions = []
            for position in ring:
                if not isinstance(position, list) or len(position) not in (2, 3):
                    return None
                x, y = position[:2]
                if type(x) not in (int, float) or type(y) not in (int, float) or not (-180 <= x <= 180 and -90 <= y <= 90):
                    return None
                if positions and abs(x - positions[-1][0]) > 180:
                    return None
                positions.append((x, y))
            if positions[0] != positions[-1]:
                return None
            rings.append(positions)
        polygons.append(rings)
    return polygons


def _parse_stac_items(payload: Any, assess_footprint, include_catalogue_only) -> List[Dict[str, Any]]:
    scenes = []
    for item in _dicts(payload.get("features") if isinstance(payload, dict) else None):
        properties = item.get("properties") if isinstance(item.get("properties"), dict) else {}
        assets = item.get("assets") if isinstance(item.get("assets"), dict) else {}
        images = []
        for key in ("visual", "red", "green", "blue", "nir", "scl"):
            asset = assets.get(key) if isinstance(assets.get(key), dict) else {}
            href = _link(asset.get("href"))
            if href.startswith("https://") and "image/tiff" in str(asset.get("type", "")):
                image = {"title": _text(asset.get("title") or key), "format": key, "url": href}
                bands = _dicts(asset.get("raster:bands"))
                if key in ("red", "green", "blue", "nir"):
                    metadata = raster_metadata({**(bands[0] if len(bands) == 1 else {}),
                                                "offset_applied": properties.get("earthsearch:boa_offset_applied")})
                    if metadata:
                        image["raster"] = metadata
                images.append(image)
        identifier = _text(item.get("id"))
        if not images and not (include_catalogue_only and identifier and isinstance(item.get("id"), str)):
            continue
        links = _dicts(item.get("links"))
        page = next((_link(row.get("href")) for row in links if row.get("rel") in ("canonical", "self")
                     and _link(row.get("href")).startswith("https://")), "")
        metadata = _metadata(properties.get("license"), properties.get("updated"),
                             properties.get("start_datetime") or properties.get("datetime"),
                             properties.get("end_datetime"), item.get("bbox"), properties.get("gsd"))
        if assess_footprint is not None:
            metadata["footprint_relation"] = assess_footprint(stac_footprint(item.get("geometry")))
        collection = _text(item.get("collection"))
        cloud = properties.get("eo:cloud_cover")
        cloud = cloud if type(cloud) in (float, int) and 0 <= cloud <= 100 else "?"
        scenes.append({"id": identifier, "title": identifier, "publisher": collection, "collection_id": collection,
                       "description": f"{_text(properties.get('datetime'))} · cloud cover {cloud} %",
                       "page": page, "resources": images, "metadata": metadata})
        if len(scenes) == MAX_RESULTS:
            break
    return scenes


SHOWN_URL = 600


def display_source(source: str) -> str:
    """What the user reads before accepting: the host first, then the address, whole.

    An address too long to show whole says how much of it is not shown: what would leave with the request is never
    cut in silence (a path or a query can carry data out).
    """
    if source.lower().startswith("https://"):
        parts = urlsplit(source)
        rest = parts.path + (f"?{parts.query}" if parts.query else "")
        if len(rest) > SHOWN_URL:
            rest = f"{rest[:SHOWN_URL]}...\n({len(rest) - SHOWN_URL} more characters are not shown)"
        return f"{parts.hostname}\n{parts.scheme}://{parts.netloc}{rest}"
    return source[:300]
