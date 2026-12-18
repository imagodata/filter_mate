# -*- coding: utf-8 -*-
"""A section of a point cloud, shown by a widget of a panel: the points of a strip that crosses it from west to east,
seen from the south; independent of QGIS and Qt.

It shows, and chooses nothing: the classes of the panel say which points are drawn in their colour.
"""
from __future__ import annotations

import math
from typing import Any, Dict, NamedTuple, Optional, Sequence, Tuple

CLOUD_CUT = "cloud_cut"
FIELD = "Z"  # what a section draws: every cloud has it
WIDTH, NARROWEST, WIDEST = 2.0, 0.1, 50.0  # of the strip, in metres
STEPS = 100  # places of the strip between the north and the south
MOST_POINTS = 6000  # read for a section: more would not show in a card
LOWEST_SPAN = 5.0  # metres drawn over the height of the card at least: a flat ground stays flat
FAR = 2.0  # times the heights of nearly every point: beyond, the few others are left out of the card


class Line(NamedTuple):
    """From west to east, in the coordinates of the cloud."""

    west: float
    east: float
    north: float

    @property
    def length(self) -> float:
        return self.east - self.west


def _number(value: Any, least: float, most: float, default: float) -> float:
    known = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return min(most, max(least, float(value))) if known else default


def make_cloud_cut(entry: Dict[str, Any], *, at: Any = 0.5, width: Any = WIDTH, **_args: Any) -> Dict[str, Any]:
    return clean_cloud_cut(dict(entry, at=at, width=width), entry)


def clean_cloud_cut(stored: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    return dict(entry, field=FIELD, at=_number(stored.get("at"), 0.0, 1.0, 0.5),
                width=_number(stored.get("width"), NARROWEST, WIDEST, WIDTH))


def summary_cloud_cut(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"at": row["at"], "width_metres": row["width"]}


def line(box: Sequence[float], at: float) -> Optional[Line]:
    """The section of ``box`` (west, south, east, north) at ``at``, 0 at its north and 1 at its south; None for a box
    without a width."""
    west, south, east, north = box
    if not (east > west and north >= south):
        return None
    return Line(west, east, north - min(1.0, max(0.0, at)) * (north - south))


def at_of(box: Sequence[float], north: float) -> float:
    """Where a section that passes at ``north`` is in ``box``: what ``line`` reads back."""
    _west, south, _east, top = box
    return min(1.0, max(0.0, (top - north) / (top - south))) if top > south else 0.5


def spacing(length: float, width: float, most: int = MOST_POINTS) -> float:
    """How far apart the points of a strip of ``length`` by ``width`` are when it holds ``most`` of them: what is
    asked of the reader, that gives every point of a short strip and thins a long one."""
    return math.sqrt(max(0.0, length * width) / max(1, most))


def heights(lowest: float, highest: float, low: Optional[float] = None, high: Optional[float] = None
            ) -> Tuple[float, float]:
    """The elevations drawn at the bottom and at the top of the card: those of every point, unless a few of them stand
    far from the others (a bird, a point of noise under the ground), which would flatten what is drawn.

    Args:
        low, high: The elevations that hold nearly every point between them.
    """
    if low is not None and high is not None and highest - lowest > FAR * max(LOWEST_SPAN, high - low):
        lowest, highest = low, high
    return lowest, lowest + max(LOWEST_SPAN, highest - lowest)
