# -*- coding: utf-8 -*-
"""The filter of a raster of one band in the words of a panel: ``"@1" >= 3.0 AND "@1" <= 8.0``, in a zone drawn on the
map (``map_zone.py``) or everywhere.

A raster has no subset string: FilterMate keeps a selection of its pixels (``RasterSelection``) and draws the others as
NoData. A panel writes, finds back and takes away its conditions as text, on any layer: this module turns one into the
other, both ways, without QGIS.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, List, Optional, Tuple

from ..agent.widgets import conjuncts, joined
from . import map_zone
from .widget_types import NOTHING

try:
    from ...filtermate_core.domain.raster_filter_criteria import RasterSelection, RasterSelectionMode
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.raster_filter_criteria import RasterSelection, RasterSelectionMode

# What stands for a selection no condition can say (clicked objects, a zone of EXPLORING, an expression, a slope): the
# panel sees that something filters the raster, and leaves it alone.
OTHER = '"@" IS NOT NULL'
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_BOUND = re.compile(rf'^"@(\d+)" (>=|<=) ({_NUMBER})$')
_AMONG = re.compile(rf'^"@(\d+)" IN \(({_NUMBER}(?:, {_NUMBER})*)\)$')


def band_field(band: int) -> str:
    """The name of a band in a widget and in a condition, as the raster calculator writes it after the layer."""
    return f"@{int(band)}"


def band_of(field: Any) -> int:
    """The band of a widget; 0 for a text that names none."""
    found = re.match(r"^@([1-9]\d*)$", field) if isinstance(field, str) else None
    return int(found.group(1)) if found else 0


def _number(text: str) -> Any:
    """Whole as it is written: « 3 » and « 3.0 » stay two texts, that of the widget is found again in a project."""
    return int(text) if re.match(r"^[-+]?\d+$", text) else float(text)


def _written(value: Any) -> str:
    return str(value) if isinstance(value, int) else repr(float(value))


def selection(text: str) -> Optional[RasterSelection]:
    """The pixels that the conditions of ``text`` keep, crossed; None for a text that is not made of them, or that names
    two bands."""
    bands, lows, highs, kept, nothing, zones = set(), [], [], None, False, []
    for part in conjuncts(text):
        zone = map_zone.shape_of(part)
        if zone:
            zones.append(zone)
            continue
        bound, among = _BOUND.match(part), _AMONG.match(part)
        if bound is not None:
            bands.add(int(bound.group(1)))
            (lows if bound.group(2) == ">=" else highs).append(_number(bound.group(3)))
        elif among is not None:
            bands.add(int(among.group(1)))
            values = {float(value) for value in among.group(2).split(", ")}
            kept = values if kept is None else kept & values
        elif part == NOTHING:
            nothing = True
        else:
            return None
    if len(bands) > 1 or 0 in bands or not (bands or nothing or zones):
        return None
    band = next(iter(bands), 1)
    low, high = max(lows, default=None), min(highs, default=None)
    if kept is not None:
        kept = {value for value in kept if (low is None or value >= low) and (high is None or value <= high)}
        if any(not value.is_integer() for value in kept):
            return None  # the classes of a raster are whole numbers
    if nothing or kept is not None or (low is not None and high is not None and low > high):
        classes = frozenset() if nothing or not kept else frozenset(int(value) for value in kept)
        return RasterSelection(band=band, mode=RasterSelectionMode.CLASSES, classes=classes, zones=tuple(zones))
    return RasterSelection(band=band, minimum=low, maximum=high, zones=tuple(zones))


def keeps_none(chosen: RasterSelection) -> bool:
    """A choice of none of the classes: no pixel to keep, in a zone or not."""
    return chosen.mode is RasterSelectionMode.CLASSES and not chosen.classes


def text(chosen: Optional[RasterSelection]) -> str:
    """What ``chosen`` asks, in the words of a widget; ``OTHER`` when they cannot say it, "" for no selection."""
    if chosen is None:
        return ""
    if chosen.segments or chosen.seeds or chosen.objects or chosen.derivative.is_terrain \
            or chosen.mode is RasterSelectionMode.EXPRESSION:
        return OTHER
    name, parts = f'"{band_field(chosen.band)}"', []
    if chosen.mode is RasterSelectionMode.CLASSES:
        codes = ", ".join(str(code) for code in sorted(chosen.classes))
        parts.append(f"{name} IN ({codes})" if codes else NOTHING)
    if chosen.minimum is not None:
        parts.append(f"{name} >= {_written(chosen.minimum)}")
    if chosen.maximum is not None:
        parts.append(f"{name} <= {_written(chosen.maximum)}")
    return joined(parts + [map_zone.condition(zone) for zone in chosen.zones])


def bins(values: Any, low: float, high: float, count: int) -> List[int]:
    """How many of ``values`` (sorted numbers, a numpy array) fall in each of ``count`` equal steps from ``low`` to
    ``high``; those outside, that a coarser reading did not see, go to the step at that end."""
    import numpy as np
    if not len(values) or not high > low:
        return [0] * count
    edges = np.linspace(low, high, count + 1)
    cuts = np.searchsorted(values, edges[1:-1], side="left")
    return [int(number) for number in np.diff(np.concatenate(([0], cuts, [len(values)])))]


def within(values: Any, low: Optional[float] = None, high: Optional[float] = None) -> int:
    """How many of ``values`` (sorted) are from ``low`` to ``high``, both kept; None is no bound."""
    import numpy as np
    first = 0 if low is None else int(np.searchsorted(values, low, side="left"))
    last = len(values) if high is None else int(np.searchsorted(values, high, side="right"))
    return max(0, last - first)


def holding(values: Any, chosen: Optional[RasterSelection]) -> Any:
    """Which of ``values`` (a numpy array) ``chosen`` keeps by their value, wherever they are: an array of booleans; all
    of them for no selection."""
    import numpy as np
    kept = np.ones(len(values), dtype=bool)
    if chosen is None:
        return kept
    if chosen.mode is RasterSelectionMode.CLASSES:
        return np.isin(values, sorted(chosen.classes))
    if chosen.minimum is not None:
        kept &= values >= chosen.minimum
    if chosen.maximum is not None:
        kept &= values <= chosen.maximum
    return kept


def classes(values: Any, codes: Iterable[float]) -> dict:
    """``{code: how many of the sorted ``values`` are it}``."""
    return {code: within(values, code, code) for code in codes}


def area_text(square_metres: Optional[float]) -> Tuple[str, str]:
    """An area and its unit, as short as it stays exact enough: ("9232", "m²"), ("5.5", "ha"), ("12.4", "km²"). The
    number is written with a point: the caller puts it in the language of QGIS."""
    if square_metres is None or not math.isfinite(square_metres):
        return "", ""
    size = abs(square_metres)
    for limit, unit, places in ((10_000, "m²", 0 if size >= 10 else 1), (1_000_000, "ha", 1)):
        if round(size, places) < limit:
            return f"{square_metres / (1 if unit == 'm²' else 10_000):.{places}f}", unit
    return f"{square_metres / 1_000_000:.{1 if size < 1e9 else 0}f}", "km²"


MOST_OVER = 4  # a bar this many times the next one is cut: the pixels of the ground would leave the roofs no bar


def cut(counts: List[int]) -> Tuple[List[int], List[int]]:
    """The bars to draw, and the places of those cut: up to three bars far above all the others (the ground of a raster
    of heights, the sea) are drawn a little above them, for these to be seen."""
    ranked = sorted((count for count in counts if count), reverse=True)
    for over in range(1, min(4, len(ranked))):
        if ranked[over - 1] > MOST_OVER * ranked[over]:
            most = int(MOST_OVER * ranked[over])
            return [min(count, most) for count in counts], [index for index, count in enumerate(counts) if count > most]
    return list(counts), []
