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


# --- « Role ▸ » in the menu of a panel (lot 3 of the proposal of 21/12/2026) ---------------------------------------------
#
# Chosen, a role writes ``place`` and ``duo`` as the gestures it replaces did (« Open with FILTERING », « Opens with ▸
# No other panel »), or nothing. FILTER is never written: it comes from the layers ticked in a spatial filter, so its
# entry is checked or greyed with what to do in the panel.

ABOVE, ALONE, STAY = "above", "alone", ""  # what choosing a role does: above FILTERING, alone, nothing
# Why a role cannot be chosen, said in its greyed entry
UNTICK, NO_ROW = "untick", "no_row"  # EXPLORE
NO_SPATIAL, NO_TARGETS = "no_spatial", "no_targets"  # FILTER
FILTERS, CHOOSES = "filters", "chooses"  # READ


def _explore(modules: Sequence[Dict[str, Any]], module: Dict[str, Any], current: str, filtering: bool):
    if current == FILTER:
        return STAY, UNTICK  # FILTER wins over what it chooses (``role``): its layers ticked, it opens alone
    if current == EXPLORE:
        return STAY, ""  # it explores: where it opens is « Placement ▸ » (the checked entry does nothing)
    return (STAY, NO_ROW) if not filtering else (ABOVE, "")


def _filter(module: Dict[str, Any], current: str):
    if current == FILTER:
        return STAY, ""
    return STAY, NO_TARGETS if any(_spatial(row) for row in _rows(module)) else NO_SPATIAL


def _read(module: Dict[str, Any], current: str):
    if current == READ:
        return STAY, ""
    if current == FILTER:
        return STAY, FILTERS
    # A widget that chooses keeps it an explorer; else only the link above FILTERING did, which choosing READ undoes
    return (STAY, CHOOSES) if chooses(module) else (ALONE, "")


def offers(modules: Sequence[Dict[str, Any]], module_id: str, filtering: bool = True) -> List[tuple]:
    """What « Role ▸ » offers for the panel ``module_id``: ``[(role, what choosing it does, why it cannot be
    chosen)]`` for the three roles, in their order. The role of the panel (``role``) is the one checked.

    - EXPLORE makes a panel that only reads explore: it goes above FILTERING, in the place of EXPLORING (``ABOVE``),
      moved to the upper stack when it was in the lower one, out of the duo it was in. Checked, for a panel that
      explores, it does nothing: where such a panel opens is « Placement ▸ » (review of lot 3: a checked entry that
      moved a panel, or did nothing in a duo without a word). Greyed for a panel that filters by itself (``UNTICK``),
      and, where FILTERING cannot stand under a panel (``filtering`` False: FILTERING turned off, or a dock without
      its row of tabs), for one that only reads (``NO_ROW``).
    - FILTER is checked for a panel that filters by itself, greyed otherwise: tick the layers of its spatial filter
      (``NO_TARGETS``), or add one (``NO_SPATIAL``).
    - READ takes the panel away from FILTERING (``ALONE``) when that link alone made it explore. Greyed when it
      filters (``FILTERS``) or one of its widgets chooses (``CHOOSES``).

    Args:
        modules: The panels of the project.
        module_id: The panel whose menu is shown.
        filtering: Whether FILTERING can open under a panel in this dock.

    Returns:
        Three ``(role, does, why)``: ``does`` one of ``ABOVE``, ``ALONE``, ``STAY``; ``why`` "" when it can be chosen.
    """
    module = next(item for item in modules if item["id"] == module_id)
    current = role(module)
    return [(EXPLORE, *_explore(modules, module, current, filtering)), (FILTER, *_filter(module, current)),
            (READ, *_read(module, current))]


# --- « Placement ▸ »: where a panel opens (lot 3 of the proposal of 21/12/2026, § 2) ------------------------------------
#
# The same four forms as the drawn thumbnails of the page « + »: alone on the whole height, above FILTERING, in a duo,
# in the panels window. Chosen, a placement writes what « Opens with ▸ », the removed « Open with FILTERING » or « Open
# in the panels window » write; the duo of a panel alone is made by the dialog of its other half.

DUO, WINDOW = "duo", "window"
PLACEMENTS = (ALONE, ABOVE, DUO, WINDOW)
IN_WINDOW = "in_window"  # why a placement of the dock cannot be chosen: the panel is in the panels window


def placement(modules: Sequence[Dict[str, Any]], module_id: str, windowed: bool = False) -> str:
    """Where the panel ``module_id`` opens: ``WINDOW`` in the panels window (``windowed``), ``ABOVE`` with FILTERING
    under it (``explorers``: not a panel that filters by itself, whose link sleeps), ``DUO`` with another panel,
    ``ALONE`` otherwise."""
    if windowed:
        return WINDOW
    if module_id in explorers(modules):
        return ABOVE
    return DUO if model.mate(modules, module_id) else ALONE


def placements(modules: Sequence[Dict[str, Any]], module_id: str, filtering: bool = True,
               windowed: bool = False) -> List[tuple]:
    """What « Placement ▸ » offers for the panel ``module_id``: ``[(placement, why it cannot be chosen)]`` in the
    order of ``PLACEMENTS``; ``why`` "" when it can.

    ``ABOVE`` is refused as the « Explore » of ``offers`` is: to a panel that filters by itself (``UNTICK``), and
    where FILTERING cannot stand under a panel (``NO_ROW``). In the panels window, the placements of the dock wait for
    the panel to come back to it (``IN_WINDOW``).
    """
    module = next(item for item in modules if item["id"] == module_id)
    if windowed:
        return [(ALONE, IN_WINDOW), (ABOVE, IN_WINDOW), (DUO, IN_WINDOW), (WINDOW, "")]
    above = UNTICK if filters(module) else "" if filtering else NO_ROW
    return [(ALONE, ""), (ABOVE, above), (DUO, ""), (WINDOW, "")]
