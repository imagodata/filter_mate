# -*- coding: utf-8 -*-
"""The role of a custom panel, read in its widgets; independent of QGIS and Qt.

Decided on 21/12/2026 (docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md, § 1): a
panel is not only « above » or « below », its widgets say what it is for, and the dock follows.

- ``EXPLORE``: it chooses features (a list, values, a range, a period, a chart, a spatial filter with no layer ticked
  yet), or the user put it above FILTERING, in the place of EXPLORING;
- ``FILTER``: it holds a spatial filter with layers ticked, which filters them by itself;
- ``READ``: it only shows (figures, the features left, the values of a zone).

The project keeps its format: ``place`` and ``duo`` are what the user chose, and a version that knows no role reads
them as before. What changes is what the dock makes of them. A panel that filters by itself does not open with
FILTERING under it, whatever ``duo`` says (``explorers``): FILTERING there was a second filter under the first, and
the Filter button ran it instead of the widgets of the panel (seen by Simon on 21/12/2026). Such a panel opens alone,
on the whole height. The link stays written, and holds again once no layer is ticked.

The margin of buttons of a duo stands in one of its halves, the one that explores (``margin``).
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

from . import kinds, model
from .choosers import PERIOD, PICK
from .duos import FILTERING
from .widget_types import CHART, RANGE, VALUES

EXPLORE, FILTER, READ = "explore", "filter", "read"
ROLES = (EXPLORE, FILTER, READ)
# The widgets a choice is made in. Not the features left nor the card of one (they show what the others chose), nor
# what was chosen on the map with the margin (``kinds.hidden``): it comes and goes, and a role does not.
CHOOSING = (PICK, VALUES, RANGE, PERIOD, CHART)


def _spatial(row: Dict[str, Any]) -> bool:
    kind = kinds.get(row.get("kind"))
    return kind is not None and kind.role in (kinds.CROSS, kinds.SPATIAL)


def _rows(module: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [row for row in module.get("rows") or () if isinstance(row, dict)]


def filters(module: Dict[str, Any]) -> bool:
    """Whether a panel filters other layers by itself: one of its spatial filters has a layer ticked.

    A filter turned off counts too: its button turns it on and off, and the panel would change its place in the dock
    at each click.
    """
    return any(_spatial(row) and bool(row.get("targets")) for row in _rows(module))


def chooses(module: Dict[str, Any]) -> bool:
    """Whether a widget of the panel chooses features: one of ``CHOOSING``, or a spatial filter that filters no
    layer yet, which is its list of features and nothing more."""
    return any(row.get("kind") in CHOOSING or _spatial(row) and not row.get("targets") for row in _rows(module))


def picks(module: Dict[str, Any]) -> bool:
    """Whether features are chosen in the panel, for the buttons of the margin: a widget of ``CHOOSING``, or a
    spatial filter, layers ticked or not. Its list of features is where « Choose on the map » writes
    (``PanelActions._start_of``), and ticking a layer does not move the margin away from it."""
    return any(row.get("kind") in CHOOSING or _spatial(row) for row in _rows(module))


def role(module: Dict[str, Any]) -> str:
    """The role of a panel: ``FILTER`` as soon as it filters by itself, ``EXPLORE`` when it chooses or stands above
    FILTERING by the choice of the user, ``READ`` otherwise."""
    if filters(module):
        return FILTER
    if chooses(module) or module.get("place") == "top" and module.get("duo") == FILTERING:
        return EXPLORE
    return READ


def own(modules: Sequence[Dict[str, Any]]) -> List[str]:
    """The panels that filter by themselves: FILTERING does not show under them."""
    return [module["id"] for module in modules if filters(module)]


def explorers(modules: Sequence[Dict[str, Any]]) -> List[str]:
    """The panels that open with FILTERING under them, in the place of EXPLORING: those the project links to it
    (``model.explorers``) but the ones that filter by themselves."""
    alone = set(own(modules))
    return [name for name in model.explorers(modules) if name not in alone]


def margin(upper: Dict[str, Any], lower: Dict[str, Any]) -> str:
    """The panel of a duo in which the margin of buttons stands: the half that explores, never both.

    The upper one, as before the roles, unless features are chosen in the lower one alone (``picks``): figures or
    results above the list that chooses. The buttons act for both panels wherever they stand (``PanelActions``).

    Args:
        upper: The panel of the upper stack.
        lower: The panel that opens with it.

    Returns:
        The id of the panel that holds the margin.
    """
    return lower["id"] if picks(lower) and not picks(upper) else upper["id"]
