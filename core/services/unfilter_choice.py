"""Pure decision behind the dock's Unfilter button.

Decides what the button does given the layers currently filtered, whether the
FILTERING panel is open and whether the target layer is filtered. No Qt or QGIS
imports: this module must stay host-free (see tests/test_filtermate_core_is_host_free.py).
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

    LEGACY = "legacy"
    NONE = "none"
    DIRECT = "direct"
    MENU = "menu"


def decide(
    filtering_open: bool,
    target_filtered: bool,
    filtered: Sequence[FilteredLayerRow],
    right_click: bool = False,
) -> UnfilterMode:
    """Choose the Unfilter behaviour.

    Args:
        filtering_open: True when the FILTERING panel is open.
        target_filtered: True when the target layer is currently filtered.
        filtered: Rows of every currently filtered layer.
        right_click: True when the button was right-clicked.

    Returns:
        NONE when nothing is filtered; MENU on right-click; LEGACY when the
        FILTERING panel is open and its target is filtered; DIRECT when exactly
        one layer is filtered; MENU otherwise.
    """
    if not filtered:
        return UnfilterMode.NONE
    if right_click:
        return UnfilterMode.MENU
    if filtering_open and target_filtered:
        return UnfilterMode.LEGACY
    if len(filtered) == 1:
        return UnfilterMode.DIRECT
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
