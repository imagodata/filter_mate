"""Pure decision behind the dock's Unfilter button.

Decides what the button does given the active layer and the layers currently
filtered. No Qt or QGIS imports: this module must stay host-free (see tests/test_filtermate_core_is_host_free.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, List, Sequence


@dataclass(frozen=True)
class FilteredLayerRow:
    """One filtered layer as shown to the user.

    Attributes:
        layer_id: QGIS id of the layer.
        name: Display name of the layer.
        subset: Current subset string (filter expression) of the layer.
        derived: True when the layer reads a derived (clipped) source instead of a
            subset string: a raster or a point cloud.
    """

    layer_id: str
    name: str
    subset: str
    derived: bool


class UnfilterMode(str, Enum):
    """What the Unfilter button should do."""

    NONE = "none"
    ACTIVE = "active"
    MENU = "menu"


def decide(active_id: str, filtered: Sequence[FilteredLayerRow], right_click: bool = False) -> UnfilterMode:
    """Choose the Unfilter behaviour (asked on 17/12/2026: the active layer, the others by a right click).

    Args:
        active_id: The active layer; "" for none.
        filtered: Rows of every currently filtered layer.
        right_click: True when the button was right-clicked.

    Returns:
        NONE when nothing is filtered; ACTIVE when the active layer is filtered: it alone is unfiltered; MENU on a
        right click, and when only other layers are filtered: the user says which.
    """
    if not filtered:
        return UnfilterMode.NONE
    if not right_click and any(row.layer_id == active_id for row in filtered):
        return UnfilterMode.ACTIVE
    return UnfilterMode.MENU


def last_turn_rows(
    filtered: Sequence[FilteredLayerRow],
    last_turn_ids: Iterable[str],
) -> List[FilteredLayerRow]:
    """Keep the filtered rows whose layer was touched in the last turn.

    Args:
        filtered: Rows of every currently filtered layer.
        last_turn_ids: Layer ids touched during the last turn.

    Returns:
        The rows of ``filtered`` whose ``layer_id`` is in ``last_turn_ids``,
        in the order of ``filtered``.
    """
    wanted = set(last_turn_ids)
    return [row for row in filtered if row.layer_id in wanted]
