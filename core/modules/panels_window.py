"""The panels window: custom panels side by side in a window of their own, for another screen.

Plain rules, no Qt (ui/layout/panels_window.py shows the window, ui/layout/section_panels.py moves the panels): the
widths its columns get back, and where it opens. What it holds is kept with the layout of the project, under
``window`` (core/modules/panel_layout.py checks it).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

Rect = Tuple[int, int, int, int]  # left, top, width, height
COLUMN_WIDTH = 380  # what a column gets when the window opens the first time
MIN_WIDTH = 480  # the window opened the first time, with one panel
HEIGHT_SHARE = 0.8  # of the height of its screen, the first time
WIDTH_SHARE = 0.9  # at most, of the width of its screen, the first time


def column_sizes(members: Sequence[str], saved_members: Sequence[str], saved_sizes: Sequence[int]) -> List[int]:
    """The widths of the columns of ``members``: the one each had when ``saved``; a panel the window did not hold
    then gets the mean of those. Empty when no width is known: the window shares its width equally."""
    known: Dict[str, int] = {name: int(size) for name, size in zip(saved_members, saved_sizes)
                             if isinstance(size, int) and not isinstance(size, bool) and size > 0}
    if not known or len(saved_members) != len(saved_sizes):
        return []
    mean = max(1, round(sum(known.values()) / len(known)))
    return [known.get(name, mean) for name in members]


def _holds(area: Rect, x: int, y: int) -> bool:
    return area[0] <= x < area[0] + area[2] and area[1] <= y < area[1] + area[3]


def placed(geometry: Optional[Sequence[int]], areas: Sequence[Rect], current: int = 0, columns: int = 1) -> Rect:
    """Where the window opens, whole on one screen. ``areas``: the room each screen gives windows; ``current``: the
    screen of QGIS.

    * Where it was, on the screen that holds its middle: brought in, and made smaller, so that it is whole there.
    * That screen gone (another set of screens, a project opened on another computer): on the screen of QGIS, in
      its middle, no larger than it.
    * Never opened: a column of ``COLUMN_WIDTH`` per panel, in the middle of the screen of QGIS.
    """
    if not areas:
        if geometry is not None:
            return tuple(int(value) for value in geometry)[:4]  # type: ignore[return-value]
        return 0, 0, max(MIN_WIDTH, COLUMN_WIDTH * max(1, columns)), 600
    fallback = areas[current] if 0 <= current < len(areas) else areas[0]
    if geometry is not None:
        left, top, width, height = (int(value) for value in geometry[:4])
        home = next((area for area in areas if _holds(area, left + width // 2, top + height // 2)), None)
        if home is not None:
            width, height = min(width, home[2]), min(height, home[3])
            left = max(home[0], min(left, home[0] + home[2] - width))
            top = max(home[1], min(top, home[1] + home[3] - height))
            return left, top, width, height
        area = fallback
        width, height = min(width, area[2]), min(height, area[3])
    else:
        area = fallback
        width = min(int(area[2] * WIDTH_SHARE), max(MIN_WIDTH, COLUMN_WIDTH * max(1, columns)))
        height = int(area[3] * HEIGHT_SHARE)
    return area[0] + (area[2] - width) // 2, area[1] + (area[3] - height) // 2, width, height
