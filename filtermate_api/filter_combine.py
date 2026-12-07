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


def combined(previous: Optional[str], new: str, operator: Optional[str]) -> Tuple[str, str]:
    """The expression to apply, and the filter it replaces (empty when it keeps or extends it).

    The cut by extent of a web service layer (``intersects_bbox``, the work area the agent added it over, or a cross
    filter) is not a filter of the user: it stays whatever the operator, and is not told as replaced.

    ``operator`` None replaces the previous filter; AND narrows it, OR widens it, AND NOT takes the new
    condition out of it. Without a previous filter the new condition applies alone, and AND NOT takes it
    out of the whole layer: ``NOT (new)`` (2026-11-12: it applied the condition, the opposite). An empty
    new condition leaves the previous filter as it is under an operator (it gave ``(previous) AND ()``).
    """
    rest, bounds, clean = split_extent_subset(previous)
    clip = extent_expression(*bounds) if bounds is not None and clean else None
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
