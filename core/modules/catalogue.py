# -*- coding: utf-8 -*-
"""The catalogue of the widgets the editor offers: one entry for the kinds that do the same thing but for an option.

Asked on 21/12/2026 (docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md, § 5). The
editor listed fourteen kinds, flat, some of them twice under near names. The project keeps its kinds, and a version
that knows nothing of this reads it as before; only what the editor shows is merged:

- a range of numbers and a period are one entry, and the field says which: numbers, or days;
- the results and the card of a feature are one, shown as a list or as a card;
- a figure and the statistics of a field are one, a figure or its table;
- a list to choose from and values to tick are one, « Choose », a list or values (lot 5,
  docs/superpowers/specs/2026-12-22-widget-choisir-une-plusieurs-design.md): the list chooses one or several in the
  widget itself; values to tick keep their counts, side by side when they are few, and the classes of a raster or a
  cloud.

Pure: no Qt, no QGIS. The words of the entries are those of the editor (``ui/dialogs/module_editor.py``).
"""
from __future__ import annotations

from typing import Tuple

from .choosers import PERIOD, PICK, RECORD, RESULTS
from .clicked_object import CLICKED_OBJECT
from .cloud_cut import CLOUD_CUT
from .similar_objects import SIMILAR_OBJECTS
from .spatial import SPATIAL
from .widget_types import CHART, RANGE, STAT, SUMMARY, VALUES
from .zone_values import ZONE_VALUES

# (the entry, named after the kind it starts with; the kinds it stands for), in the order of the editor
ENTRIES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (RANGE, (RANGE, PERIOD)),
    (PICK, (PICK, VALUES)),
    (RESULTS, (RESULTS, RECORD)),
    (SPATIAL, (SPATIAL,)),
    (STAT, (STAT, SUMMARY)),
    (CHART, (CHART,)),
    (ZONE_VALUES, (ZONE_VALUES,)),
    (CLOUD_CUT, (CLOUD_CUT,)),
    (CLICKED_OBJECT, (CLICKED_OBJECT,)),
    (SIMILAR_OBJECTS, (SIMILAR_OBJECTS,)),
)
BY_FIELD = (RANGE,)  # the field says which kind of the entry the widget is: nothing to choose


def entries() -> Tuple[str, ...]:
    """The entries, in the order the editor lists them."""
    return tuple(name for name, _kinds in ENTRIES)


def members(entry: str) -> Tuple[str, ...]:
    """The kinds an entry stands for, the one it starts with first; none for a name that is not an entry."""
    return next((kinds for name, kinds in ENTRIES if name == entry), ())


def entry_of(kind: str) -> str:
    """The entry that stands for ``kind``; "" for a kind the editor does not offer (``cross``, a choice on the
    map)."""
    return next((name for name, kinds in ENTRIES if kind in kinds), "")


def by_field(entry: str) -> bool:
    """Whether the field chosen says which kind of the entry the widget is (``for_field``)."""
    return entry in BY_FIELD


def variants(entry: str) -> Tuple[str, ...]:
    """The kinds the user chooses between once the entry is picked: a list or a card, a figure or its table, a list or
    values. None for an entry of one kind, or one whose field decides."""
    kinds = members(entry)
    return kinds if len(kinds) > 1 and not by_field(entry) else ()


def for_field(entry: str, days: bool) -> str:
    """The kind of an entry whose field decides: a period for a field of days, a range of numbers otherwise."""
    return PERIOD if entry == RANGE and days else entry
