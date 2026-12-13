# -*- coding: utf-8 -*-
"""What a WFS service offers: its capabilities, read once, searched in memory.

A catalog can hold thousands of layers (5 MB for the IGN Géoplateforme), so it is kept for the session.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlsplit

from qgis.core import QgsDataSourceUri, QgsVectorLayer
from qgis.PyQt.QtCore import QByteArray, QXmlStreamReader

from ...core.agent.library_products import ADMIN_EXPRESS_2026, ADMIN_EXPRESS_CARTO
from ...core.agent.open_data import extent_note, extent_relation, geographic_bounds
from ..agent.bounded_http import STOPPED, TOO_LONG, HttpFailure, fetch

logger = logging.getLogger(__name__)

MAX_TEXT = 300
MAX_LAYERS = 50_000
MAX_CAPABILITIES = 32 * 1024 * 1024
TIMEOUT_MS = 90_000
TTL_SECONDS = 6 * 3600
_CACHE: Dict[str, Any] = {}


XLINK = "http://www.w3.org/1999/xlink"

# The most zoomed-out scale (denominator) a BD TOPO layer of the IGN Géoplateforme opened by the agent is drawn at. The
# layer downloads what the view holds at each move of the map (restrictToRequestBBOX): zoomed out over Toulouse,
# 406,007 buildings, 82 pages of 5,000 and minutes of server time (measured 2026-11-23). The user changes it in the
# layer properties.
GEOPLATEFORME = "data.geopf.fr"
DRAWN_FROM = {"batiment": 25_000, "troncon_de_route": 100_000}
# QGIS draws a layer only closer than its minimum scale, and a map set to 1:25,000 is at 25000.000000006: the minimum
# is set a hair further out, so that the scale named is drawn.
SCALE_MARGIN = 1.000001
_IGN_WFS = "https://data.geopf.fr/wfs/ows"
_GEOJSON_CAP = 2_000
_GEOJSON_BYTES = 5 * 1024 * 1024
_CRS84 = "urn:ogc:def:crs:OGC::CRS84"
_IGN_GEOJSON = {"BDTOPO_V3:batiment", "BDTOPO_V3:troncon_de_route", ADMIN_EXPRESS_CARTO, ADMIN_EXPRESS_2026}


@dataclass(frozen=True)
class GeoJsonWindow:
    content: bytes
    count: int


def geojson_window(base: str, typename: str, bbox, limit: int) -> Optional[GeoJsonWindow]:
    """One verified WFS 2.0 response for the public IGN products with supported GeoJSON output."""
    bbox = geographic_bounds(bbox)
    if (base != _IGN_WFS or typename not in _IGN_GEOJSON or not bbox
            or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]):
        return None
    ceiling = min(limit, _GEOJSON_CAP)
    query = urlencode({"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": typename,
                       "bbox": ",".join(map(str, bbox)) + "," + _CRS84,
                       "outputFormat": "application/json", "count": ceiling})
    for timeout in (5_000, 8_000):
        try:
            reply = fetch(f"{base}?{query}", max_bytes=_GEOJSON_BYTES, timeout_ms=timeout)
        except HttpFailure as exc:
            if str(exc) == STOPPED:
                raise ValueError(f"{typename}: WFS acquisition canceled") from None
            logger.debug("Bounded GeoJSON response unavailable: %s", exc)
            if str(exc) == TOO_LONG:
                continue
            return None
        if reply.status == 200:
            break
        logger.debug("Bounded GeoJSON response returned status %s", reply.status)
        if reply.status not in (502, 503, 504):
            return None
    else:
        return None
    try:
        payload = json.loads(reply.content)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        return None
    count, returned, features = payload.get("numberMatched"), payload.get("numberReturned"), payload.get("features")
    if (type(count) is not int or not 0 < count <= ceiling or type(returned) is not int or returned != count
            or not isinstance(features, list) or len(features) != count):
        return None
    ids = {row["id"] for row in features if isinstance(row, dict) and row.get("type") == "Feature"
           and isinstance(row.get("id"), str) and row["id"] and isinstance(row.get("geometry"), dict)}
    return GeoJsonWindow(reply.content, count) if len(ids) == count else None


def _local(value) -> str:
    return value.toString() if hasattr(value, "toString") else str(value)


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _place(address: str):
    """Host and port of an address; the port of its scheme, written or not, is no port of its own."""
    parts = urlsplit(address)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise ValueError(address)
    port = parts.port
    return parts.hostname.lower(), None if port in (None, _DEFAULT_PORTS[scheme]) else port


def foreign(address: str, base: str) -> bool:
    """Whether an address of a capabilities document is elsewhere than the service: another host or another port.

    The same host in http for a service in https is not elsewhere: servers behind a proxy say so (the PRG of
    Poland, in the list), and it is the same machine. Another port is another program.
    """
    try:
        return _place(address) != _place(base)
    except ValueError:
        return True


def link(reader) -> str:
    """The link of an element, as QGIS reads it (the attribute written ``xlink:href``) and as XML does (the xlink
    namespace under any prefix): a document where the two differ is refused, it shows one address and hides another.

    Raises:
        ValueError: The two readings differ.
    """
    by_namespace = _local(reader.attributes().value(XLINK, "href"))
    literal = _local(reader.attributes().value("xlink:href"))
    if by_namespace != literal:
        raise ValueError("the service answered with a document whose links cannot be trusted")
    return literal


def _plain(text: str) -> str:
    """Lower case without accents: a search must not depend on them."""
    return "".join(char for char in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(char)).lower()


def parse_capabilities(data: bytes) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The feature types of a capabilities document, and the addresses it says its operations are at.

    Qt's reader does not expand external entities.

    Raises:
        ValueError: A document that is broken or cut: a partial catalog must not be kept.
    """
    reader = QXmlStreamReader(QByteArray(data))
    types: List[Dict[str, Any]] = []
    endpoints: List[str] = []
    current: Optional[Dict[str, Any]] = None
    depth = feature_depth = 0
    corners = None

    local = _local

    while not reader.atEnd() and len(types) < MAX_LAYERS:
        reader.readNext()
        if reader.isStartElement():
            depth += 1
            name = local(reader.name())
            if name in ("Get", "Post"):
                href = link(reader)
                if href:
                    endpoints.append(href)
            if name == "FeatureType":
                current, feature_depth = {"name": "", "title": "", "abstract": "", "crs": ""}, depth
            elif current is not None and depth == feature_depth + 1 and name in ("Name", "Title", "Abstract", "DefaultCRS", "DefaultSRS"):
                text = reader.readElementText(QXmlStreamReader.ReadElementTextBehaviour.SkipChildElements)
                depth -= 1  # the end of this element was read with it
                key = {"Name": "name", "Title": "title", "Abstract": "abstract"}.get(name, "crs")
                current[key] = " ".join(text.split())
            elif current is not None and depth == feature_depth + 1 and name == "WGS84BoundingBox":
                corners = {}
            elif corners is not None and depth == feature_depth + 2 and name in ("LowerCorner", "UpperCorner"):
                text = reader.readElementText(QXmlStreamReader.ReadElementTextBehaviour.SkipChildElements)
                depth -= 1
                try:
                    values = text.split()
                    if len(values) == 2:
                        corners[name] = [float(value) for value in values]
                except ValueError:
                    pass
        elif reader.isEndElement():
            name = local(reader.name())
            if name == "WGS84BoundingBox" and current is not None and corners is not None:
                bbox = geographic_bounds(corners.get("LowerCorner", []) + corners.get("UpperCorner", []))
                if bbox:
                    current.setdefault("bbox", bbox)
                corners = None
            if name == "FeatureType" and current is not None:
                if current["name"]:
                    types.append(current)
                current = None
                corners = None
            depth -= 1
    if reader.hasError() and len(types) < MAX_LAYERS:
        raise ValueError("the service answered with a broken document")
    return types, endpoints


def catalog(base: str, *, timeout_ms: int = TIMEOUT_MS) -> List[Dict[str, Any]]:
    """The layers of the service at ``base``, from memory when it was read recently.

    Raises:
        ValueError: The service does not answer, is no WFS, or sends its requests to another host.
    """
    cached = _CACHE.get(base)
    if cached is not None and time.time() - cached[0] < TTL_SECONDS:
        return cached[1]
    separator = "&" if "?" in base else "?"
    try:
        reply = fetch(f"{base}{separator}SERVICE=WFS&VERSION=2.0.0&REQUEST=GetCapabilities",
                      max_bytes=MAX_CAPABILITIES, timeout_ms=timeout_ms)
    except HttpFailure as exc:
        raise ValueError(f"the service did not answer: {exc}") from None
    if reply.status != 200:
        raise ValueError(f"the service answered with an error ({reply.status})")
    types, endpoints = parse_capabilities(reply.content)
    if not types:
        raise ValueError("this address is not a WFS service, or it offers no layer")
    # QGIS sends its requests where the capabilities say: not to another machine or port than the one the
    # user allowed. This reads the document the plugin was given: QGIS asks for the capabilities again by itself,
    # and its WFS provider has no switch to hold its requests to the address of the service, as the WMS one has
    # (image_catalog.source_parameters). A service that answers QGIS another document than this one is not caught.
    if any(foreign(address, base) for address in endpoints):
        raise ValueError("this service sends its requests to another host, which is not followed")
    _CACHE[base] = (time.time(), types)
    return types


def scoped_service(base: str, typename: str) -> str:
    """Use a smaller capabilities document for the tested public IGN products."""
    if base == _IGN_WFS and typename in _IGN_GEOJSON:
        return f"{base}?" + urlencode({"namespace": typename.split(":", 1)[0]})
    return base


def canonical_service(base: str, typename: str) -> str:
    return _IGN_WFS if base == scoped_service(_IGN_WFS, typename) else base


def _feature_type(base: str, typename: str):
    scoped = scoped_service(base, typename)
    offers = catalog(scoped, timeout_ms=12_000) if scoped != base else catalog(base)
    return next((row for row in offers if row["name"] == typename), None)


def declared_bounds(base: str, typename: str):
    return (_feature_type(base, typename) or {}).get("bbox")


def search(base: str, query: str, limit: int) -> List[Dict[str, Any]]:
    """Layers matching every word of ``query``, those with the words in their name or title first."""
    words = [word for word in _plain(query).split() if word]
    scored = []
    for item in catalog(base):
        title = _plain(f"{item['name']} {item['title']}")
        text = f"{title} {_plain(item['abstract'])}"
        if all(word in text for word in words):
            scored.append((-sum(word in title for word in words), item["name"], item))
    scored.sort(key=lambda entry: entry[:2])
    return [_dataset(item) for _score, _name, item in scored[:limit]]


def _dataset(item):
    return {"id": item["name"], "title": item["title"][:MAX_TEXT], "publisher": "",
            "description": item["abstract"][:MAX_TEXT], "page": "",
            "resources": [{"title": item["title"][:MAX_TEXT], "format": "wfs", "typename": item["name"]}],
            **({"metadata": {"bbox": item["bbox"]}} if item.get("bbox") else {})}


def inspect(base: str, typename: str, zone) -> Dict[str, Any]:
    """Check one exact WFS resource on a user-specified extent before acquisition."""
    requested = zone.degrees()
    item = _feature_type(base, typename)
    if item is None:
        raise ValueError("An area check needs the exact WFS layer identifier from search_open_data.")
    dataset = _dataset(item)
    metadata = dataset.setdefault("metadata", {})
    metadata.update(requested_bbox=requested, extent_relation=extent_relation(metadata.get("bbox"), requested))
    observed = _inspect_features(base, typename, open_layer(base, typename, ""), zone, requested)
    observed["checked_at"] = datetime.now(timezone.utc).isoformat()
    observed["declared_bounds_note"] = extent_note(metadata)
    dataset["availability"] = observed
    return dataset


def count_scope(rect, crs):
    return {"crs": crs.authid(), "bbox": [rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()]}


def _inspect_features(base, typename, layer, zone, requested):
    from ..qgis import service_area

    if not layer.isValid():
        return {"status": "unverified", "note": "QGIS could not open this WFS resource."}
    rect = zone.rect_in(layer.crs())
    if layer.crs().authid() == 'EPSG:4326' and (window := geojson_window(base, typename, requested, _GEOJSON_CAP)):
        from ..qgis.stream_copy import geojson_snapshot

        try:
            snapshot = geojson_snapshot(window, layer.name(), rect, layer.crs(), layer.wkbType())
        except (ValueError, RuntimeError, OSError):
            logger.debug("QGIS could not verify the bounded WFS response", exc_info=True)
        else:
            count = snapshot.featureCount()
            return {"status": "response_verified" if count else "empty_in_scope", "encoding": "geojson",
                    "server_count": window.count,
                    "count_scope": {"crs": "EPSG:4326", "bbox": requested},
                    "outside_count": window.count - count, "features_read": count,
                    "note": ("QGIS read the complete bounded WFS response and counted the features whose bounds overlap "
                             "the requested area. The publisher's coverage is recorded separately.")}
    counted = service_area.count(layer, rect, seconds=8)
    if counted.reason == "canceled":
        raise ValueError("WFS area check canceled")
    result = ({"server_count": counted.count, "count_scope": count_scope(rect, layer.crs())}
              if counted.count is not None else {})
    if counted.count == 0:
        return dict(result, status="empty_reported", note="The WFS provider reported zero features for the requested bounds.")
    try:
        sample = service_area.read(layer, rect, max_features=1, seconds=8, wait=12)
    except ValueError as exc:
        if str(exc).endswith("canceled"):
            raise
        sample = None
    if sample is not None and any(feature.hasGeometry() and feature.geometry().boundingBox().intersects(rect)
                                  for feature in sample.features):
        return dict(result, status="sample_readable", features_read=1,
                    note="QGIS read a feature whose bounds overlap the requested area. The sample leaves full coverage unverified.")
    return dict(result, status="unverified", note="QGIS could not verify a readable feature in the requested bounds.")


def drawn_from(base: str, typename: str) -> Optional[int]:
    """The most zoomed-out scale a layer of the service is drawn at; None for every scale. Only the BD TOPO of the
    Géoplateforme: a server elsewhere may publish an extract under the same names."""
    namespace, _, table = typename.rpartition(":")
    if (urlsplit(base).hostname or "").lower() != GEOPLATEFORME or not namespace.upper().startswith("BDTOPO"):
        return None
    return DRAWN_FROM.get(table.lower())


def _opened(uri, title: str):
    """``(layer, refused)``: the WFS layer opened, and whether its server refused the paged request QGIS made to read its
    schema (a message of the provider about a natural order or a primary key, or an error of its provider)."""
    from qgis.core import QgsApplication
    from qgis.PyQt.QtCore import Qt
    seen = []

    def noted(message, tag, _level):
        if tag.lower() == "wfs" and ("natural order" in message or "primary key" in message):
            seen.append(True)

    log = QgsApplication.messageLog()
    log.messageReceived.connect(noted, Qt.ConnectionType.DirectConnection)
    try:
        layer = QgsVectorLayer(uri.uri(False), title, "WFS")
    finally:
        try:
            log.messageReceived.disconnect(noted)
        except (TypeError, RuntimeError):
            pass
    errors = []
    try:
        errors = [str(item) for item in layer.dataProvider().errors()] if layer.isValid() else []
    except (RuntimeError, AttributeError):
        pass
    return layer, bool(seen or any("natural order" in text or "primary key" in text for text in errors))


def open_layer(base: str, typename: str, title: str) -> QgsVectorLayer:
    """A layer of the service. The URI is built here, for a name the service really lists.

    Raises:
        ValueError: A layer the service does not offer.
    """
    item = _feature_type(base, typename)
    if item is None:
        raise ValueError(f"the service does not offer {typename!r}: use the id given by search_open_data")
    uri = QgsDataSourceUri()
    uri.setParam("url", scoped_service(base, typename))
    uri.setParam("typename", typename)
    uri.setParam("version", "auto")
    uri.setParam("pagingEnabled", "true")
    uri.setParam("restrictToRequestBBOX", "1")
    # No forceInitialGetFeature: QGIS sends it with no BBOX and the Géoplateforme counts the whole table for it
    # (24-60 s on the BD TOPO roads, past the network timeout). QGIS 4 logs that the 3D BD TOPO has Z values the
    # 2D-typed layer lacks: the lesser harm.
    if item["crs"]:
        uri.setParam("srsname", item["crs"])
    layer, refused = _opened(uri, (title or item["title"] or typename)[:80])
    if refused:
        # 2026-11-29 (IGN Géoplateforme, a table with no primary key): the server answers any STARTINDEX, even 0, by an
        # HTTP 400 "Cannot do natural order without a primary key": a layer opened with paging drew nothing. Without paging
        # the same server gives its features (a request of the map is bounded by what it shows).
        uri.removeParam("pagingEnabled")
        uri.setParam("pagingEnabled", "disabled")
        layer, _refused = _opened(uri, (title or item["title"] or typename)[:80])
    scale = drawn_from(base, typename)
    if scale:
        layer.setScaleBasedVisibility(True)
        layer.setMinimumScale(scale * SCALE_MARGIN)  # QGIS's minimum scale is the most zoomed out one
    return layer
