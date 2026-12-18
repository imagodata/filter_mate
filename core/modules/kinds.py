# -*- coding: utf-8 -*-
"""Widget kind descriptors, independent of Qt and of the agent's dashboard store."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from .errors import WidgetError  # noqa: F401 - public compatibility export
from . import widget_types as builtin

SHOWS, FIELD, CROSS, SPATIAL, ACTION = "shows", "field", "cross", "spatial", "action"
# Shows its layer, and filters it with the choice Filtrer applied (a chart): a field condition, but not the one row
# that filters its field (a chart and a list of values of one field add their conditions).
SHOWS_PICKS = "shows_picks"
FILTERS = (FIELD, SHOWS_PICKS)  # the roles whose condition a pass writes into the filter of their layer


@dataclass(frozen=True)
class Kind:
    """The behavior and schema of a row; summaries contain its type-specific fields."""

    name: str
    role: str
    icon: str
    make: Callable[..., Dict[str, Any]]
    clean: Callable[[Dict[str, Any], Dict[str, Any]], Optional[Dict[str, Any]]]
    summary: Callable[[Dict[str, Any], bool], Dict[str, Any]]
    condition: Optional[Callable[[Dict[str, Any], builtin.Quote, builtin.Quote], str]] = None
    schema: Mapping[str, Any] = field(default_factory=dict)
    dashboard: bool = False
    hidden: bool = False  # a choice the panel keeps without a widget of its own: no card, no place among its rows


_KINDS: Dict[str, Kind] = {}


def register(kind: Kind) -> None:
    """Register a name once, with one of the known roles."""
    if not isinstance(kind.name, str) or not kind.name or kind.name in _KINDS:
        raise ValueError(f"Invalid or already registered widget kind: {kind.name!r}")
    if kind.role not in (SHOWS, FIELD, SHOWS_PICKS, CROSS, SPATIAL, ACTION):
        raise ValueError(f"Unknown widget role: {kind.role!r}")
    _KINDS[kind.name] = kind


def get(name: str) -> Optional[Kind]:
    """Find a descriptor; malformed or unknown stored names have no descriptor."""
    return _KINDS.get(name) if isinstance(name, str) else None


def named_when_new(name: Any) -> bool:
    """Whether a new widget of this kind shows its name above it until told otherwise: a chart, a range, a list of
    values say nothing of their field by themselves (14/12/2026; off before for every new widget). A row stored
    without ``show_title`` still shows its name, as before 08/12/2026 (model._row)."""
    return name in (builtin.CHART, builtin.RANGE, builtin.VALUES, "pick", "period", "record", "results")


def shows_only(name: Any) -> bool:
    """Whether a widget only shows figures (a count, statistics): nothing to filter with, nothing to pick."""
    kind = get(name)
    return kind is not None and kind.role == SHOWS


def filters(name: Any) -> bool:
    """Whether a widget can change the filter of a layer: what it chooses, not a count nor statistics."""
    kind = get(name)
    return kind is not None and (kind.role in (CROSS, SPATIAL) or kind.role in FILTERS and kind.condition is not None)


def switched(name: Any) -> bool:
    """Whether a widget can be turned off and keep its settings: a spatial filter, whose source, relation and targets
    are worth keeping for another day. A list, a range or a chart chooses something or nothing: a button to turn it on
    is of no use (asked on 16/12/2026)."""
    kind = get(name)
    return kind is None or kind.role in (CROSS, SPATIAL, ACTION)


def hidden(name: Any) -> bool:
    kind = get(name)
    return kind is not None and kind.hidden


def names(dashboard: Optional[bool] = None) -> Tuple[str, ...]:
    """Names in registration order, optionally restricted to dashboard or tab-only types; not the hidden ones."""
    return tuple(name for name, kind in _KINDS.items()
                 if not kind.hidden and (dashboard is None or kind.dashboard == dashboard))


for _name, _role, _icon in (
    ("range", FIELD, "filter.png"), ("values", FIELD, "filter.png"),
    ("stat", SHOWS, "identify_alt.png"), ("chart", SHOWS_PICKS, "identify_alt.png"),
):
    register(Kind(
        _name, _role, _icon, getattr(builtin, f"make_{_name}"), getattr(builtin, f"clean_{_name}"),
        getattr(builtin, f"summary_{_name}"), condition=getattr(builtin, f"condition_{_name}", None),
        schema=({"aggregate": {"type": "string", "enum": list(builtin.PANEL_AGGREGATES), "default": "count"}}
                if _name == "stat" else {"field": {"type": "string", "maxLength": 200}}),
        dashboard=True,
    ))

from . import choosers  # noqa: E402
from .map_choice import (  # noqa: E402
    MAP_CHOICE, clean_map_choice, condition_map_choice, make_map_choice, summary_map_choice,
)
from .map_zone import MAP_ZONE, clean_map_zone, condition_map_zone, make_map_zone, summary_map_zone  # noqa: E402
from .zone_values import ZONE_VALUES, clean_zone_values, make_zone_values, summary_zone_values  # noqa: E402
from .cloud_cut import CLOUD_CUT, clean_cloud_cut, make_cloud_cut, summary_cloud_cut  # noqa: E402
from .clicked_object import (  # noqa: E402
    CLICKED_OBJECT, ENGINES, clean_clicked_object, make_clicked_object, summary_clicked_object,
)
from .similar_objects import (  # noqa: E402
    LEAST, MOST, NEAR, SIMILAR_OBJECTS, clean_similar_objects, make_similar_objects, summary_similar_objects,
)
from .spatial import clean_spatial, convert_cross, make_converted_cross, make_spatial, summary_spatial  # noqa: E402

# Several statistics of one field, as the Statistical Summary panel of QGIS: a custom panel only (no dashboard of 5.1
# holds one). A version that does not know it keeps the row as it is (model._row).
register(Kind(builtin.SUMMARY, SHOWS, "identify_alt.png", builtin.make_summary, builtin.clean_summary,
              builtin.summary_summary,
              schema={"statistics": {"type": "array", "items": {"type": "string", "enum": list(builtin.STATISTICS)}}}))

# A spatial list of 5.1.5 is kept as a reader only: it opens, and is made, as a spatial filter.
register(Kind("cross", CROSS, "layers.png", make_converted_cross, convert_cross, summary_spatial))
register(Kind("spatial", SPATIAL, "layers.png", make_spatial, clean_spatial, summary_spatial))
# The widgets of a duo: a list to choose a feature from, a period, the card of a feature, the features left. A version
# that does not know them keeps the rows as they are (model._row).
for _name, _role, _icon, _condition in (
    (choosers.PICK, FIELD, "filter.png", choosers.condition_one),
    (choosers.PERIOD, FIELD, "filter.png", choosers.condition_period),
    (choosers.RECORD, SHOWS_PICKS, "identify_alt.png", choosers.condition_one),
    (choosers.RESULTS, SHOWS_PICKS, "identify_alt.png", choosers.condition_one),
):
    register(Kind(_name, _role, _icon, getattr(choosers, f"make_{_name}"), getattr(choosers, f"clean_{_name}"),
                  getattr(choosers, f"summary_{_name}"), condition=_condition))
# The figures of a raster in the zone drawn for its panel; a custom panel only, as the statistics.
register(Kind(ZONE_VALUES, SHOWS, "identify_alt.png", make_zone_values, clean_zone_values, summary_zone_values,
              schema={"above": {"type": "number"}}))

# A section of a point cloud: its points along a strip, seen from the side.
register(Kind(CLOUD_CUT, SHOWS, "identify_alt.png", make_cloud_cut, clean_cloud_cut, summary_cloud_cut))

# The object last clicked in an orthophoto, outlined by SAM 2.1 or by its colour.
register(Kind(CLICKED_OBJECT, SHOWS, "identify_alt.png", make_clicked_object, clean_clicked_object,
              summary_clicked_object, schema={"engine": {"type": "string", "enum": list(ENGINES)}}))

# The objects of an orthophoto like the one clicked: the user keeps or rejects each.
register(Kind(SIMILAR_OBJECTS, SHOWS, "identify_alt.png", make_similar_objects, clean_similar_objects,
              summary_similar_objects, schema={"likeness": {"type": "integer", "minimum": LEAST, "maximum": MOST},
                                               "near": {"type": "integer", "enum": [0, *NEAR]}}))

# What was chosen on the map with the margin of a panel: it adds its condition to those of the widgets, as a chart.
register(Kind(MAP_CHOICE, SHOWS_PICKS, "select_black.png", make_map_choice, clean_map_choice, summary_map_choice,
              condition=condition_map_choice, hidden=True))
register(Kind(MAP_ZONE, SHOWS_PICKS, "select_black.png", make_map_zone, clean_map_zone, summary_map_zone,
              condition=condition_map_zone, hidden=True))
