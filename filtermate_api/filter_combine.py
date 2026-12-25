# -*- coding: utf-8 -*-
"""A new condition combined with the filter a layer already has, as the dock combines its filters.

Mirrors ``filtermate_core.domain.cross_filter.combine_subset`` (the API does not import the core): each side in
parentheses, so a clause of the previous filter never binds to the new one.
"""
from __future__ import annotations

from typing import Optional, Tuple

try:
    from ..filtermate_core.domain.source_capability import extent_expression, split_extent_subset
except ImportError:
    try:
        from filtermate_core.domain.source_capability import extent_expression, split_extent_subset
    except ImportError:  # the API on its own, without the core: no cut by extent to keep

        def split_extent_subset(subset):
            return (subset or "").strip(), None, True

        def extent_expression(*_bounds):
            return None

OPERATORS = ("AND", "OR", "AND NOT")


def combined(previous: Optional[str], new: str, operator: Optional[str], area: str = "") -> Tuple[str, str]:
    """The expression to apply, and the filter it replaces (empty when it keeps or extends it).

    The cut by extent of a web service layer (``intersects_bbox``, the work area the agent added it over, or a cross
    filter) is not a filter of the user: it stays whatever the operator, and is not told as replaced. ``area``: the cut of
    that work area (:func:`work_area`), for a filter whose text does not hold it any more (a cross filter writes over it):
    what replaces that filter, or widens it, is asked in the area, never of the whole service. A filter that is replaced
    leaves nothing then, the extent of a cross filter included, which is told.

    ``operator`` None replaces the previous filter; AND narrows it, OR widens it, AND NOT takes the new
    condition out of it. Without a previous filter the new condition applies alone, and AND NOT takes it
    out of the whole layer: ``NOT (new)`` (2026-11-12: it applied the condition, the opposite). An empty
    new condition leaves the previous filter as it is under an operator (it gave ``(previous) AND ()``).
    """
    rest, bounds, clean = split_extent_subset(previous)
    clip = extent_expression(*bounds) if bounds is not None and clean else None
    asked = (operator or "").strip().upper()
    if area and not asked:
        applied = f"({new.strip()}) AND {area}" if (new or "").strip() else area
        kept = clean and (bounds is None or bounds == split_extent_subset(area)[1])
        return applied, rest if kept else (previous or "").strip()
    if area and asked == "OR" and not clip:
        if not clean:  # the area is a part of that filter already, under an OR: what is added is asked in it
            return _combined(previous, f"({new}) AND {area}" if (new or "").strip() else "", operator)
        clip = area
    if clip:
        applied, replaced = _combined(rest, new, operator)
        return (f"({applied}) AND {clip}" if applied else clip), replaced
    return _combined(previous, new, operator)


def _combined(previous: Optional[str], new: str, operator: Optional[str]) -> Tuple[str, str]:
    previous = (previous or "").strip()
    new = (new or "").strip()
    if not operator:
        return new, previous
    op = operator.strip().upper()
    if op not in OPERATORS:
        raise ValueError(f"operator must be one of {', '.join(OPERATORS)}")
    if not new:
        return previous, ""
    if not previous:
        # On its own lines: a trailing comment of ``new`` would hide the parenthesis
        return (f"NOT (\n{new}\n)" if op == "AND NOT" else new), ""
    if op == "AND NOT":
        return f"({previous}) AND NOT ({new})", ""
    return f"({previous}) {op} ({new})", ""


def work_area(accessor, layer_name: str) -> str:
    """The cut of the work area of a web service layer, '' when it has none (or for an accessor that knows none)."""
    from .accessors import FilterRejected
    read = getattr(accessor, "work_area_cut", None)
    try:
        found = read(layer_name) if read is not None else ""
    except FilterRejected:  # a busy QGIS is said as such: without its area, the filter would be asked of the whole service
        return ""
    return found if isinstance(found, str) else ""


def current_filter(accessor, layer_name: str) -> str:
    """The subset string the layer shows now: read on the layer, else what FilterMate applied."""
    from .accessors import FilterRejected
    from .accessors.main_thread import QGISBusy
    try:
        details = accessor.describe_layer(layer_name)
    except (FilterRejected, QGISBusy):
        details = None
    if details is not None:
        return details.subset or ""
    return (accessor.get_active_filters() or {}).get(layer_name, "")
