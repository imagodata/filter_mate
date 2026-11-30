# -*- coding: utf-8 -*-
"""The work area of the agent: which part of the world a request is about, and what a web service layer becomes in it.

Plain Python (no QGIS). Every tool that takes an area (a service layer added, a local copy, the elevation, the
population, OpenStreetMap, the imagery) reads it the same way, one cascade (decided with the user, 2026-11-29):

1. the area the request names: a layer of the project, an extent given as WKT or as a box (a place is looked up with
   ``find_place`` first, its extent is then given);
2. else the extent of the data of the project (what its layers hold, not the world a web service covers);
3. else what the map shows.

The tool says which one it took (``describe``), so that the user can correct it. The area bounds what is asked of a
web service: the server is asked how many features it holds in it (``numberMatched`` / ``resultType=hits``), then
``decide`` says what the layer becomes: a copy in the temporary files of the project when there are few, a layer on
the service cut to the area when there are many.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Optional, Sequence, Tuple

# The rungs of the cascade, in order.
GIVEN, PROJECT, VIEW = "given", "project", "view"
CASCADE = (GIVEN, PROJECT, VIEW)

# What a layer added from a service becomes, from the number of features it holds in the area.
COPY, STREAM, UNKNOWN = "copy", "stream", "unknown"
# More than this many features in the area: the layer stays on its service (APP.OPTIONS.STREAM_COPY.auto_features).
# Chosen so that the copy of an area costs a few requests (two pages of 5,000 on a Géoplateforme) and the layer stays
# fast to filter and to measure: a commune holds some hundreds to some thousands of parcels or buildings, a region
# hundreds of thousands.
DEFAULT_AUTO_FEATURES = 10_000
# The longest a copy asked by the chat waits for its service, in seconds (the dock keeps its own, longer, bound).
DEFAULT_CHAT_SECONDS = 120.0

_WORDS = {"view": VIEW, "map": VIEW, "visible map": VIEW, "canvas": VIEW,
          "project": PROJECT, "layers": PROJECT, "project layers": PROJECT}
_NUMBER = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
_SEP = r"(?:\s*[,;]\s*|\s+)"  # one way to part two numbers: a comma, a semicolon, or spaces (never both, or it backtracks)
_BOX = re.compile(rf"\s*\[?\s*({_NUMBER}){_SEP}({_NUMBER}){_SEP}({_NUMBER}){_SEP}({_NUMBER})\s*\]?\s*\Z")
_WKT = re.compile(r"\s*(?:SRID=\d+;)?\s*(?:MULTI)?(?:POLYGON|POINT|LINESTRING|GEOMETRYCOLLECTION)\b", re.IGNORECASE)
_EWKT = re.compile(r"\s*SRID=(\d+);(.*)\Z", re.IGNORECASE | re.DOTALL)


def parse_area(text: Any) -> Tuple[str, Any]:
    """``(kind, value)`` of what the request wrote for an area.

    ``kind`` is ``empty`` (nothing: the cascade decides), ``word`` (value ``project`` or ``view``), ``box``
    (value ``(west, south, east, north)``, in degrees when the numbers allow it), ``wkt`` (value ``(wkt, authid)``;
    the authid of an ``SRID=n;`` prefix, else ``''``) or ``name`` (value the text: a layer of the project).
    """
    if isinstance(text, (list, tuple)):
        numbers = [item for item in text if isinstance(item, (int, float)) and not isinstance(item, bool)]
        if len(numbers) == 4 and len(text) == 4 and all(math.isfinite(float(item)) for item in numbers):
            return "box", tuple(float(item) for item in numbers)
        return "name", ""
    if text and not isinstance(text, (str, list, tuple)):
        return "name", str(text)[:200]  # a number or a mapping is no area: said as a name no layer has
    value = text.strip() if isinstance(text, str) else ""
    if not value:
        return "empty", None
    word = _WORDS.get(value.lower())
    if word:
        return "word", word
    box = _BOX.match(value)
    if box:
        numbers = tuple(float(item) for item in box.groups())
        if all(math.isfinite(item) for item in numbers):
            return "box", numbers
    if _WKT.match(value):
        prefix = _EWKT.match(value)
        return "wkt", ((prefix.group(2).strip(), f"EPSG:{prefix.group(1)}") if prefix else (value, ""))
    if value.startswith("[") and value.endswith("]"):
        try:
            return parse_area(json.loads(value))
        except (ValueError, RecursionError):
            pass
    return "name", value


def reads_as_degrees(west: float, south: float, east: float, north: float) -> bool:
    """Whether a rectangle is one of longitudes and latitudes, as find_place answers and as a box is written."""
    return -180.0 <= west <= east <= 180.0 and -90.0 <= south <= north <= 90.0  # NaN fails every comparison


def wkt_crs(named: str, bounds: Tuple[float, float, float, float], map_valid: bool, map_geographic: bool) -> str:
    """The CRS a WKT of the request is read in: its authid, or ``""`` for the CRS of the map.

    ``named`` (an ``SRID=n;`` prefix, the ``crs`` of the call) is never guessed over. With none, a WKT whose numbers
    are longitudes and latitudes is read in degrees when the map is projected or has no CRS yet: the extent of
    find_place, which a map in Lambert 93 or in Web Mercator would otherwise take for a few metres near its origin.
    A WKT in the units of a projected map (the view of map_context) is far out of that range.
    """
    if (named or "").strip():
        return named.strip()
    if (not map_valid or not map_geographic) and reads_as_degrees(*bounds):
        return "EPSG:4326"
    return ""


# What the user chose in the panel (the chip under the line), kept with the project: nothing (the cascade decides),
# a rung of it, or one layer of the project by its id.
CHOSEN_AUTO, CHOSEN_PROJECT, CHOSEN_VIEW, CHOSEN_LAYER = "", PROJECT, VIEW, "layer"


def parse_choice(text: Any) -> Tuple[str, str]:
    """``(kind, value)`` of the area the user chose in the panel: ``("", "")`` when none (or unreadable), ``("project", "")``,
    ``("view", "")`` or ``("layer", id)``; ``text`` is what ``choice_text`` wrote."""
    value = text.strip() if isinstance(text, str) else ""
    if value in (CHOSEN_PROJECT, CHOSEN_VIEW):
        return value, ""
    if value.startswith(CHOSEN_LAYER + ":") and len(value) > len(CHOSEN_LAYER) + 1 and len(value) < 300:
        return CHOSEN_LAYER, value[len(CHOSEN_LAYER) + 1:]
    return CHOSEN_AUTO, ""


def choice_text(kind: str, value: str = "") -> str:
    """What is kept in the project for the choice (``parse_choice`` reads it back)."""
    return f"{CHOSEN_LAYER}:{value}" if kind == CHOSEN_LAYER and value else (
        kind if kind in (CHOSEN_PROJECT, CHOSEN_VIEW) else CHOSEN_AUTO)


def describe(kind: str, name: str = "") -> str:
    """The words that say which rung of the cascade was taken, as a tool tells the user and the model."""
    if kind == GIVEN:
        return f"the extent of {name}" if name else "the area given"
    if kind == PROJECT:
        return f"the extent of the data of the project ({name})" if name else "the extent of the data of the project"
    return "the visible map"


def first_available(candidates: Sequence[Tuple[str, Any]]) -> Tuple[str, Any]:
    """The first candidate of the cascade that has a value: ``candidates`` is ``[(kind, value or None)]`` in any order
    (the order of ``CASCADE`` decides). ``('', None)`` when none has one."""
    by_kind = {kind: value for kind, value in candidates if value is not None}
    for kind in CASCADE:
        if kind in by_kind:
            return kind, by_kind[kind]
    return "", None


def decide(count: Optional[int], auto_features: int = DEFAULT_AUTO_FEATURES, max_features: int = 200_000) -> str:
    """What a layer of a service becomes in the area, from the features the server says it holds there.

    ``COPY`` up to ``auto_features`` (never past ``max_features``, the most a copy may hold), ``STREAM`` above, and
    ``UNKNOWN`` when the server did not say: the layer then stays on its service, bounded to the area, and the answer
    says it could not be counted.
    """
    if count is None or count < 0:
        return UNKNOWN
    return COPY if count <= max(0, min(int(auto_features), int(max_features))) else STREAM


def _number(value: int) -> str:
    return f"{value:,}".replace(",", "\u202f")


def zone_words(name: str, mode: str, count: Optional[int], area: str, limit: int) -> str:
    """One sentence for the answer of a tool: what the layer is now, over which area, and why."""
    shown = _number(count) if isinstance(count, int) and count >= 0 else "an unknown number of"
    if mode == COPY:
        return (f"'{name}': {shown} features in {area}: a copy in the temporary files of the project (tools read it, "
                "filters and statistics are fast; local_copy with action back puts the service again).")
    if mode == STREAM:
        return (f"'{name}': {shown} features in {area}, over the {_number(limit)} copied at once: the layer stays on its "
                "service, cut to that area. Filter it (apply_filter) or narrow the area, then local_copy it to analyse "
                "it.")
    return (f"'{name}': the service did not say how many features it holds in {area}: the layer stays on its service, "
            "cut to that area; local_copy it to analyse it.")
