# -*- coding: utf-8 -*-
"""OpenStreetMap features the agent can bring in: what is asked of an Overpass server, and how its answer is read.

Pure, no QGIS, no network. A model names tags (``amenity=hospital``, ``building``) and an area; the query sent to the
server is written here, from tags checked one by one, so that nothing of a model is ever a piece of a query language.
The answer is OpenStreetMap XML, read by the OSM driver of GDAL with a configuration written here too: the keys asked
become columns, and a feature is kept when one of the tags asked is on it.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

MAX_TAGS = 10
MAX_AREA_KM2 = 10_000.0  # 100 km by 100 km: the hospitals of a region; the size of the answer bounds the rest
MAX_BYTES = 64 * 1024 * 1024
SERVER_TIMEOUT_S = 60  # what the server may spend on the query
COUNT_TIMEOUT_S = 40  # what it may spend on counting: past it the area is too large to be asked
# Most features one request brings in: an answer weighs the nodes of every way too, and MAX_BYTES stops it near here for
# buildings (the buildings of a commune of 100,000 are asked in parts: a district at a time).
MAX_FEATURES = 50_000
ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
GEOMETRIES = ("as_mapped", "points", "lines", "polygons")
# The layers of the OSM driver of GDAL, and the kind of layer each one fills here.
LAYER_KINDS = {"points": "points", "lines": "lines", "multilinestrings": "lines", "multipolygons": "polygons"}
OSM_TYPES = {"points": "node", "lines": "way", "multilinestrings": "relation"}
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_:.-]{0,59}")
# A value goes between double quotes in the query: no quote, no backslash, nothing that does not print.
_VALUE = re.compile(r"[^\"\\\x00-\x1f\x7f]{1,80}")
# A closed way is an area when it carries one of these keys (the list of GDAL, less the keys the table below decides
# value by value: GDAL ranks a way of its keys as an area whatever the value, a natural=tree_row or an
# aeroway=taxiway that closes included). The keys asked are added, but those of what is drawn as a line even when it
# closes (a roundabout, a fence, a ring road): for these the rules of OpenStreetMap decide, tag by tag, in
# ``closed_way_is_area``.
_AREA_KEYS = ("amenity", "boundary", "building", "craft", "geological", "historic", "landuse", "leisure", "military",
              "office", "place", "shop", "sport", "tourism", "highway=platform", "public_transport=platform")
_LINE_KEYS = frozenset({"highway", "waterway", "railway", "barrier", "aerialway", "route", "power", "man_made",
                        "name", "ref", "bridge", "tunnel", "oneway", "surface", "maxspeed", "lanes"})
# "A closed way is an area": the table of the wiki (Key:area) and of osmtogeojson (polygon-features), by key. Every
# value makes an area; or only the values of a list (a closed highway=residential is a loop of street, a
# highway=services a car park); or every value but those of a list (a closed natural=cliff is a line).
_AREA_ANY = frozenset({"building", "landuse", "amenity", "leisure", "area", "boundary", "place", "shop", "tourism",
                       "historic", "public_transport", "office", "building:part", "military", "ruins", "area:highway",
                       "craft", "golf", "indoor"})
_AREA_ONLY = {
    "highway": frozenset({"services", "rest_area", "escape", "elevator"}),
    "waterway": frozenset({"riverbank", "dock", "boatyard", "dam"}),
    "barrier": frozenset({"city_wall", "ditch", "hedge", "retaining_wall", "wall", "spikes"}),
    "railway": frozenset({"station", "turntable", "roundhouse", "platform"}),
    "power": frozenset({"plant", "substation", "generator", "transformer"}),
}
_AREA_BUT = {
    "natural": frozenset({"coastline", "cliff", "ridge", "arete", "tree_row"}),
    "man_made": frozenset({"cutline", "embankment", "pipeline"}),
    "aeroway": frozenset({"taxiway"}),
}
# The columns every layer made has, which a key asked cannot be.
OWN_COLUMNS = ("osm_id", "osm_type", "other_tags")
# Names a column of a key cannot take, whatever their case: a GeoPackage tells no column from another by its
# case. 2026-11-15: the key OSM_ID replaced the identifier of every feature, Other_Tags lost its column, and with
# GDAL 3.4 the layer could not be opened at all (duplicate column name).
_RESERVED = frozenset(OWN_COLUMNS + ("osm_way_id", "fid", "ogc_fid", "geom", "geometry"))
_GDAL_LAYERS = ("points", "lines", "multipolygons", "multilinestrings", "other_relations")
_METRES_PER_DEGREE = 111_320.0


@dataclass(frozen=True)
class OverpassServer:
    """One Overpass server of the list: who runs it, and what the user should know before ticking it."""

    id: str
    title: str
    url: str
    note: str


# Checked to answer without an account when they were added (2026-11-15). They are run by volunteers, for people at
# their keyboard: a query at a time, bounded in size and in time. The first is the one a call names by default:
# measured that day on the hospitals of Lyon, it answered in 2 s each time, while the main server answered busy
# (502, 429) twice out of three and in 28 s the third.
SERVERS: Tuple[OverpassServer, ...] = (
    OverpassServer("overpass_fr", "OpenStreetMap, Overpass (openstreetmap.fr)",
                   "https://overpass.openstreetmap.fr/api/interpreter",
                   "Worldwide: roads, buildings, shops, hospitals, land use... by tags. Run by OpenStreetMap France, "
                   "volunteers: no heavy use"),
    OverpassServer("overpass_de", "OpenStreetMap, Overpass (overpass-api.de)", "https://overpass-api.de/api/interpreter",
                   "Worldwide, the same data, the main server. Run by volunteers: no heavy use; often busy"),
)
DEFAULT_SERVER = SERVERS[0].id


@dataclass(frozen=True)
class Tag:
    """One tag asked: a key, and a value or "" for any value."""

    key: str
    value: str = ""

    @property
    def column(self) -> str:
        """The name of its column in the layers made: GDAL writes ``addr:street`` as ``addr_street``."""
        return self.key.replace(":", "_")

    def shown(self) -> str:
        return f"{self.key}={self.value}" if self.value else self.key


def read_tags(tags: object) -> List[Tag]:
    """The tags a model gave, checked: ``[{"key": "amenity", "value": "hospital"}, {"key": "building"}]``.

    Raises:
        ValueError: None, too many, or one that is not a key and a value OpenStreetMap could hold.
    """
    if not isinstance(tags, (list, tuple)) or not tags:
        raise ValueError('tags is a list such as [{"key": "amenity", "value": "hospital"}]')
    if len(tags) > MAX_TAGS:
        raise ValueError(f"{MAX_TAGS} tags at most")
    read: List[Tag] = []
    for item in tags:
        key = item.get("key") if isinstance(item, Mapping) else None
        value = item.get("value", "") if isinstance(item, Mapping) else None
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError("a key is written as OpenStreetMap writes it, in letters, digits and : _ . - (amenity, "
                             "building, addr:street)")
        if key.replace(":", "_").casefold() in _RESERVED:
            raise ValueError(f"{key} is the name of a column every layer has: it cannot be a key asked")
        if value is None:
            value = ""
        if not isinstance(value, str) or (value and not _VALUE.fullmatch(value)) or value.strip() != value:
            raise ValueError(f"the value of {key} is a plain text of 80 characters at most, without a quote nor a "
                             "backslash; leave it empty for any value")
        tag = Tag(key, value)
        if tag not in read:
            read.append(tag)
    taken = {"name": "name"}  # column, whatever its case -> the key that makes it
    for tag in read:
        column = tag.column.casefold()
        if taken.setdefault(column, tag.key) != tag.key:
            raise ValueError(f"{taken[column]} and {tag.key} would share a column (as addr:street and addr_street, "
                             "or Building and building): ask for one")
    return read


def closed_way_is_area(tags: Mapping[str, str]) -> bool:
    """Whether a closed way with these tags (all of them, by key) is an area, by the rules OpenStreetMap writes.

    ``area=no`` makes a line of it whatever else it carries, and ``area=yes`` an area; otherwise one tag of the table
    (``_AREA_ANY``, ``_AREA_ONLY``, ``_AREA_BUT``) is enough, and a value of ``no`` (``building=no``) counts for
    nothing. GDAL reads the whole key or nothing, so a way whose key is only an area for some values (``power``,
    ``railway``, ``man_made``) is left a line by it, and is turned into an area from this.
    """
    if tags.get("area") == "no":
        return False
    for key, value in tags.items():
        if value in (None, "", "no"):
            continue
        if key in _AREA_ANY:
            return True
        if key in _AREA_ONLY and value in _AREA_ONLY[key]:
            return True
        if key in _AREA_BUT and value not in _AREA_BUT[key]:
            return True
    return False


_HSTORE = re.compile(r'"((?:[^"\\]|\\.)*)"\s*=>\s*"((?:[^"\\]|\\.)*)"')
_UNESCAPE = re.compile(r"\\(.)")


def way_tags(values: Mapping[str, Optional[str]], asked: Sequence[Tag]) -> Dict[str, str]:
    """Every tag of a feature read, by key: the columns of the keys asked, and the ``other_tags`` GDAL keeps the rest
    in (``"power"=>"substation","area"=>"no"``)."""
    found: Dict[str, str] = {}
    for key, value in _HSTORE.findall(values.get("other_tags") or ""):
        found[_UNESCAPE.sub(r"\1", key)] = _UNESCAPE.sub(r"\1", value)
    for tag in asked:
        value = values.get(tag.column)
        if value not in (None, ""):
            found[tag.key] = value
    return found


def area_km2(bbox: Sequence[float]) -> float:
    """The surface of ``[west, south, east, north]`` in square kilometres, on the ground at its middle latitude."""
    west, south, east, north = bbox
    middle = math.radians((south + north) / 2.0)
    width = (east - west) * _METRES_PER_DEGREE * max(math.cos(middle), 0.01)
    return width * (north - south) * _METRES_PER_DEGREE / 1e6


def area_problem(bbox: Sequence[float]) -> str:
    """Why this area is too large to ask an Overpass server for; "" when it is not."""
    surface = area_km2(bbox)
    if surface > MAX_AREA_KM2:
        return (f"this area covers {surface:,.0f} km2, {MAX_AREA_KM2:,.0f} at most: ask for a smaller one (a town, a "
                "district), or for a layer of a WFS service for a whole region")
    return ""


def overpass_query(tags: Sequence[Tag], bbox: Sequence[float], timeout: int = SERVER_TIMEOUT_S,
                   max_bytes: int = MAX_BYTES) -> str:
    """The query for the nodes, ways and relations that carry one of ``tags`` in ``[west, south, east, north]``.

    The nodes of the ways come with them, and everything in the order of an OpenStreetMap file (nodes, ways,
    relations): GDAL builds no line nor area from a way read before its nodes (2026-11-15: 0 area for the hospitals of
    Lyon in the order Overpass gives by default).
    """
    west, south, east, north = (float(value) for value in bbox)
    box = f"({south:.7f},{west:.7f},{north:.7f},{east:.7f})"
    lines = [f'  nwr["{tag.key}"="{tag.value}"]{box};' if tag.value else f'  nwr["{tag.key}"]{box};' for tag in tags]
    return (f"[out:xml][timeout:{int(timeout)}][maxsize:{int(max_bytes)}];\n(\n" + "\n".join(lines)
            + "\n);\n(._;>;);\nout body;\n")


def overpass_count_query(tags: Sequence[Tag], bbox: Sequence[float], timeout: int = COUNT_TIMEOUT_S) -> str:
    """The query that counts what ``overpass_query`` would answer (``out count``: no feature comes back).

    2026-11-29: a metropolis of buildings was asked of Overpass whole and ended on its time limit; the count is one small
    answer, and the same reasoning as for a web service decides before any download: few features come, many do not.
    """
    west, south, east, north = (float(value) for value in bbox)
    box = f"({south:.7f},{west:.7f},{north:.7f},{east:.7f})"
    lines = [f'  nwr["{tag.key}"="{tag.value}"]{box};' if tag.value else f'  nwr["{tag.key}"]{box};' for tag in tags]
    return f"[out:json][timeout:{int(timeout)}];\n(\n" + "\n".join(lines) + "\n);\nout count;\n"


def parse_count(content: bytes) -> Optional[int]:
    """The total an ``out count`` answer holds (nodes, ways and relations that carry the tags); None when it holds none
    (an error page, a remark of the server, something else)."""
    import json
    try:
        elements = json.loads(content.decode("utf-8", "replace")).get("elements") or []
        for element in elements:
            if isinstance(element, dict) and element.get("type") == "count":
                tags = element.get("tags") or {}
                total = int(tags.get("total", -1))
                return total if total >= 0 else None
    except (ValueError, AttributeError, TypeError):
        return None
    return None


def count_problem(count: Optional[int], limit: int, surface: float) -> str:
    """Why a count past ``limit`` stops the request before it is sent; "" when it can go. ``surface`` in km2."""
    if count is None or count <= limit:
        return ""
    return (f"OpenStreetMap holds {count:,} features with these tags in this area ({surface:,.0f} km2): the agent brings "
            f"in {limit:,} at most in one go, and a server answering more does not finish in time. Nothing was asked of "
            "it. Ask a smaller area (a district), or fewer tags; for a whole city or region the layer of a WFS service "
            "stays on its service, cut to the area, and is filtered there.")


def gdal_config(tags: Sequence[Tag]) -> str:
    """The configuration of the OSM driver of GDAL for these tags: each key asked is a column of every layer, the
    other tags stay together in ``other_tags``.

    GDAL turns a closed way into an area from a whole key. A key that is an area for some values only
    (``power=substation``, not ``power=line``; ``natural=wood``, not ``natural=tree_row``) is left to
    ``closed_way_is_area``, read from the tags of the feature: no ``key=value`` is added to the list, GDAL 3.4.1 honours
    those of its own list (``highway=platform``) but loses them all as soon as a key has two values listed
    (2026-11-18: ``power=substation,power=plant`` left even ``highway=platform`` a line).

    Written without a ``[general]`` section, which GDAL 3.4 does not know and GDAL 3.12 does not need.
    """
    keys = list(dict.fromkeys(["name"] + [tag.key for tag in tags]))
    # A key asked that the table knows is decided by ``closed_way_is_area`` (a value at a time); one it does not know
    # (healthcare) is an area as a whole, as the keys of GDAL are.
    known_keys = _LINE_KEYS | _AREA_ANY | frozenset(_AREA_ONLY) | frozenset(_AREA_BUT) | frozenset(_AREA_KEYS)
    areas = list(_AREA_KEYS) + [tag.key for tag in tags if tag.key not in known_keys]
    text = [f"closed_ways_are_polygons={','.join(dict.fromkeys(areas))}", "attribute_name_laundering=yes"]
    for layer in _GDAL_LAYERS:
        text += [f"[{layer}]", "osm_id=yes"]
        if layer == "multipolygons":
            text.append("osm_way_id=yes")
        text += [f"attributes={','.join(keys)}", f"other_tags={'no' if layer == 'other_relations' else 'yes'}"]
    return "\n".join(text) + "\n"


def columns(tags: Sequence[Tag]) -> List[str]:
    """The columns the keys asked make, ``name`` first."""
    return list(dict.fromkeys(["name"] + [tag.column for tag in tags]))


def matches(tags: Sequence[Tag], values: Mapping[str, Optional[str]]) -> bool:
    """Whether a feature read (its values by column) carries one of the tags asked.

    An answer holds more than what was asked: the nodes of a way come with their own tags (a door, a traffic light),
    and they carry none of these.
    """
    for tag in tags:
        value = values.get(tag.column)
        if value is not None and value != "" and (not tag.value or value == tag.value):
            return True
    return False


_REMARK = re.compile(rb"<remark>\s*(.*?)\s*</remark>", re.DOTALL)


def remark_problem(tail: bytes) -> str:
    """Why the server stopped before its answer was whole, from the end of what it sent; "" when it did not.

    An Overpass server answers 200 and ends its document with a remark when a query ran out of time or of memory:
    the features before it are only a part of what was asked.
    """
    found = _REMARK.search(tail or b"")
    if not found:
        return ""
    said = found.group(1).decode("utf-8", "replace").lower()
    if "timed out" in said or "timeout" in said:
        return "the server ran out of time on this query: ask for a smaller area, or for fewer tags"
    if "memory" in said or "maxsize" in said:
        return "the answer would be too large for the server: ask for a smaller area, or for fewer tags"
    return "the server stopped before its answer was whole: ask for a smaller area, or try again later"


def cut_problem(tail: bytes) -> str:
    """Why an answer is not a whole OpenStreetMap document, from its end; "" when it is one."""
    return "" if b"</osm>" in (tail or b"") else "the answer was cut before its end"


def remark_busy(tail: bytes) -> bool:
    """Whether the remark that ends an answer says a server too busy to take the request, and not a query too heavy
    for it ("Dispatcher_Client::request_read_and_idx::timeout. The server is probably too busy to handle your
    request"): another server, or the same one a moment later, may answer."""
    found = _REMARK.search(tail or b"")
    said = found.group(1).decode("utf-8", "replace").lower() if found else ""
    return "too busy" in said or "dispatcher_client" in said


REDIRECTS = (301, 302, 303, 307, 308)
ANOTHER = "ask another OpenStreetMap server of the list when one is enabled, or try again in a minute"
# A server that answers one of these is busy, not wrong: the same request passes a moment later, or on another server.
# 2026-12-14: a model that read "busy" asked again at once, eight times in one request (429 four times from one
# server, 502 three times from the other), each time reading its whole conversation again. The waiting is done here,
# by the tool, and what a model reads at the end says not to ask again.
BUSY_STATUSES = (429, 502, 503, 504)
# What is waited before each new round of requests once every server asked was busy; a server that says how long it
# wants to be left alone (Retry-After) is not asked before that.
WAITS_S = (5, 15, 30)
# No new round starts once this much time has passed since the first request: a call ends, busy servers or not (the
# wait of an MCP client counts it, filtermate_api/mcp/server.py).
RETRY_WINDOW_S = 75
# Between the end of a request to a server and the next one sent to it: these servers are run by volunteers, and
# they answer 429 to requests that follow each other at once (a count, then the features, then the next call).
SPACING_S = 2.0
# A server is not handed the request of another one once this much time has passed in a call. It bounds when the
# last server starts, not when it ends: that one may still count and answer in its own time. Two servers too slow
# for an area end a call before that (``slow_refusal``): the area is what is wrong, not the servers.
HANDOVER_WINDOW_S = 150
NOT_AGAIN = ("Do not call add_osm_features again in this request: tell the user that the OpenStreetMap servers could "
             "not answer right now, and that the same request can be sent again in a few minutes")


def is_busy(status: int) -> bool:
    """Whether an HTTP status says a server that works but cannot take the request now."""
    return status in BUSY_STATUSES


def retry_after(headers: Mapping[str, str]) -> Optional[float]:
    """For how many seconds a server asks to be left alone (``Retry-After``, names in lower case); None when it
    does not say, or says a date."""
    text = str(headers.get("retry-after") or "").strip()
    return float(text) if re.fullmatch(r"\d{1,6}", text) else None


def next_wait(rounds_done: int, elapsed_s: float, soonest_s: float = 0.0) -> Optional[float]:
    """How long to wait before asking again once ``rounds_done`` rounds found every server busy; None when it is time
    to give up.

    Args:
        rounds_done: The rounds of requests made so far (1 after the first).
        elapsed_s: The time since the first request.
        soonest_s: In how long the first server that asked to be left alone can be asked again (0 when one can now).
    """
    if rounds_done < 1 or rounds_done > len(WAITS_S):
        return None
    wait = max(float(WAITS_S[rounds_done - 1]), float(soonest_s))
    return wait if elapsed_s + wait <= RETRY_WINDOW_S else None


def _tried(tried: Sequence[Tuple[str, str, int]]) -> str:
    return "; ".join(f"{name}, asked {'once' if times <= 1 else f'{times} times'}: {words}"
                     for name, words, times in tried)


def busy_refusal(tried: Sequence[Tuple[str, str, int]], waited_s: float, alone: bool = False,
                 smaller: bool = False) -> str:
    """What a model reads once no server gave the features: what each one said, and not to ask again.

    Args:
        tried: Each server asked with what it last said ("the server is busy (502)", "did not answer") and how many
            times it was asked, in the order they were asked.
        waited_s: The time waited between the rounds.
        alone: No other server could be asked: said, with where another one is enabled.
        smaller: One of them could not count or finish in its time: a smaller area may pass where this one did not.
    """
    waiting = f" after {waited_s:.0f} s of waiting" if f"{waited_s:.0f}" != "0" else ""
    other = ("" if not alone else
             " (one OpenStreetMap server could be asked: when another one is enabled in the Sources tab, the chat asks "
             "it in its place)")
    less = " A smaller area, or fewer tags, is lighter for these servers." if smaller else ""
    return f"{_tried(tried)}. Nothing was added{waiting}. {NOT_AGAIN}{other}.{less}"


def slow_refusal(tried: Sequence[Tuple[str, str, int]]) -> str:
    """What a model reads once the servers asked could not count or finish in their time: the area is what is wrong,
    and asking a smaller one is what to do (never the same request again)."""
    them = "it" if len(tried) == 1 else "them"
    return (f"{_tried(tried)}. Nothing was added: the area is too large for {them} in the time allowed. Ask a smaller "
            "area (a district, one commune), or fewer tags")


def busy_words(status: int, wait: Optional[float] = None) -> str:
    """What a busy server said, with for how long it asks to be left alone when that is longer than a call waits."""
    words = status_problem(status)
    if wait is not None and wait > RETRY_WINDOW_S:
        words += f"; it asks to be left alone for {max(1, round(wait / 60))} min"
    return words


def failure_words(platform: str, status: int) -> str:
    """What a status that is neither 200 nor busy means, for a message that names several servers: the address of a
    server the user added is corrected in the Sources tab, that of a server of the list is not the user's to
    correct."""
    words = status_problem(status)
    if status in REDIRECTS and platform not in {server.id for server in SERVERS}:
        words += "; it is corrected in the Sources tab"
    return words


def busy_note(named: str, answered: str, said: Mapping[str, str], waited_s: float) -> str:
    """What the answer of the tool says of the servers that could not answer on the way (what each one last said,
    by name); "" when the server named answered at once."""
    after = f" after {waited_s:.0f} s of waiting" if waited_s > 0 else ""
    if answered != named and named in said:
        return f"{named}: {said[named]}; {answered} answered in its place{after}. "
    if answered in said and after:
        return f"{answered} was busy at first: it answered{after}. "
    return ""


def status_problem(status: int) -> str:
    """What an HTTP status of an Overpass server means; "" for 200."""
    if status == 200:
        return ""
    if status in REDIRECTS:
        return (f"the server sends the request to another address ({status}), which is not followed: its address "
                "has changed")
    if status == 400:
        return "the server refused the query (400)"
    if status == 429:
        return "the server answers that it got too many requests (429)"
    if status in (502, 503, 504):
        return f"the server is busy ({status})"
    return f"the server answered with an error ({status})"


def status_refusal(platform: str, status: int) -> str:
    """What a model reads of a status that is not 200: the problem, then what can be done about it.

    Asking another server changes nothing to a query refused (400). The address of a server of the list cannot be
    corrected by the user: when it has moved, the other one is asked; one the user added is corrected in the
    Sources tab.
    """
    problem = f"{platform}: {status_problem(status)}"
    if status == 400:
        return problem
    if status in REDIRECTS and platform not in {server.id for server in SERVERS}:
        return f"{problem}; it is corrected in the Sources tab"
    return f"{problem}; {ANOTHER}"


def layer_title(name: str, kind: str, several: bool) -> str:
    """The name of a layer made: the one given, with its kind when a request makes several."""
    return f"{name} ({kind})" if several else name


def default_name(tags: Sequence[Tag]) -> str:
    """The name of what was asked, when the user gave none: its tags."""
    return ("OSM " + ", ".join(tag.shown() for tag in tags[:3]) + ("..." if len(tags) > 3 else ""))[:120]


def summary(counts: Mapping[str, int]) -> Dict[str, int]:
    """The features kept by kind, the kinds with none left out."""
    return {kind: count for kind, count in counts.items() if count}
