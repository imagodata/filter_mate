"""The panels window: custom panels side by side in a window of their own, for another screen.

Plain rules, no Qt (ui/layout/panels_window.py shows the window, ui/layout/panels_zones.py its zones,
ui/layout/section_panels.py moves the panels): the widths its columns get back, where it opens, in zones where each
widget of its panels goes, and where the map of the project goes when the user shows it. What it holds is kept with
the layout of the project, under ``window`` (core/modules/panel_layout.py checks it).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from . import kinds

Rect = Tuple[int, int, int, int]  # left, top, width, height
COLUMN_WIDTH = 380  # what a column gets when the window opens the first time
MIN_WIDTH = 480  # the window opened the first time, with one panel
HEIGHT_SHARE = 0.8  # of the height of its screen, the first time
WIDTH_SHARE = 0.9  # at most, of the width of its screen, the first time

# Two ways to lay its panels out: side by side as in the dock (columns), or every widget of every panel by what it
# does (zones): the figures in a row at the top, what chooses in a rail at the left, what shows in tiles.
COLUMNS, ZONES = "columns", "zones"
LAYOUTS = (COLUMNS, ZONES)
ZONES_FROM = 700  # narrower than this, the window shows its columns
FIGURES, RAIL, TILES = "figures", "rail", "tiles"
TILE_WIDTH = 280  # the narrowest a tile is: two columns beside the rail in a window 900 px wide
FIGURE_WIDTH = 200  # the width of a figure, about: a row of cards, as many as fit
FIGURE_MOST_WIDTH = 320  # a few figures share the row, each this wide at most (then from the left): no banner of one
GAP = 12  # between two tiles, two figures
MOST_TILES = 4  # tiles side by side, at most
# What the user sets in zones, with the mouse or the keys, kept with the window (``clean_adjustments``): the order
# of the widgets in their zone, the columns a tile spans, its height, the width of the rail.
RAIL_LIMITS = (220, 480)
HEIGHT_STEP = 24  # a tile is made higher or lower by this much
HEIGHT_LIMITS = (48, 1200)
MAX_NAMES = 512
MOST_PIXELS = 10000  # a height or a width read larger is no setting (and a huge integer is never made a float)
# The map of the project in the window (ui/layout/window_map.py), hidden until the user shows it: with one screen,
# the map of QGIS is beside the dock already. Between the rail and the tiles in zones, at the right of the columns.
MAP_LEAST = 240  # the narrowest the map is beside the tiles or the columns
MAP_TILES = 320  # the tiles beside the map while the user has not set its width: one column of them
MAP_SHARE = 0.5  # of the room beside the columns, the map while the user has not set its width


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


def on_its_screen(geometry: Optional[Sequence[int]], areas: Sequence[Rect]) -> bool:
    """Whether the window opens on the screen it stood on (``placed`` keeps it there): False when that screen is gone
    and it opens on the screen of QGIS, where it is a window as any other, neither maximized nor full screen."""
    if geometry is None or not areas:
        return geometry is not None
    left, top, width, height = (int(value) for value in geometry[:4])
    return any(_holds(area, left + width // 2, top + height // 2) for area in areas)


# --- zones ------------------------------------------------------------------------------------------------------

def zone_of(kind: Optional[str]) -> str:
    """Where a widget goes in zones: a count in the row of figures; what only shows, or shows and picks (a chart,
    statistics), in a tile; anything that chooses (a list, a range, a spatial filter, an unknown kind) in the rail."""
    if kind == "stat":
        return FIGURES
    found = kinds.get(kind) if kind is not None else None
    if found is not None and found.role in (kinds.SHOWS, kinds.SHOWS_PICKS):
        return TILES
    return RAIL


def arrange(panels: Sequence[Tuple[str, Sequence[Tuple[str, Optional[str]]]]],
            order: Sequence[str] = ()) -> Dict[str, list]:
    """Every widget of ``panels`` (``(panel, [(widget, kind)])``, in the order of the window, each panel its widgets
    in their order) in its zone, in that order. The rail is grouped by panel: ``(panel, [widget])``, a group for a
    panel that has something to choose with, or has no widget at all (it offers to add one there). The figures and
    the tiles are ``(panel, widget)``. A zone with nothing in it is empty: it is not shown.

    ``order``: the order the user gave widgets in their zone (``ordered``); the filters of the rail stay in the
    group of their panel."""
    out: Dict[str, list] = {FIGURES: [], RAIL: [], TILES: []}
    for panel, rows in panels:
        chooses = []
        for row, kind in rows:
            zone = zone_of(kind)
            if zone == RAIL:
                chooses.append(row)
            else:
                out[zone].append((panel, row))
        if chooses or not rows:
            out[RAIL].append((panel, ordered(chooses, order)))
    for zone in (FIGURES, TILES):
        panel_of = {row: panel for panel, row in out[zone]}
        out[zone] = [(panel_of[row], row) for row in ordered(list(panel_of), order)]
    return out


def ordered(rows: Sequence[str], order: Sequence[str]) -> List[str]:
    """``rows`` in the order the user gave them (``order``); those it does not name after them, as they come: a new
    widget arrives at the end of its zone."""
    rank = {name: index for index, name in enumerate(order)}
    return sorted((row for row in rows if row in rank), key=rank.__getitem__) + [row for row in rows
                                                                                if row not in rank]


def moved(rows: Sequence[str], row: str, index: int) -> List[str]:
    """``rows`` with ``row`` put at ``index`` (among the others: the place it is dropped at)."""
    rest = [name for name in rows if name != row]
    index = max(0, min(int(index), len(rest)))
    return rest[:index] + [row] + rest[index:]


def reordered(order: Sequence[str], zone_rows: Sequence[str]) -> List[str]:
    """The order kept for the window once the widgets of one zone are in the order ``zone_rows``."""
    return [name for name in order if name not in zone_rows] + list(zone_rows)


def flow(spans: Sequence[int], columns: int) -> List[Tuple[int, int, int]]:
    """Where the tiles go in ``columns``: ``(row, column, span)`` each, one after the other from the left; a tile
    that does not fit in what is left of a row starts the next one. A span larger than the columns is shown as wide
    as the window (the span kept is not changed)."""
    columns = max(1, int(columns))
    places, row, column = [], 0, 0
    for span in spans:
        span = max(1, min(int(span or 1), columns))
        if column + span > columns:
            row, column = row + 1, 0
        places.append((row, column, span))
        column += span
    return places


def span_of(width: float, column: float, columns: int, gap: int = GAP) -> int:
    """The columns a tile dragged to ``width`` pixels spans: the nearest whole number of ``column`` wide columns,
    one to ``columns``."""
    return max(1, min(int(columns), round((float(width) + gap) / (float(column) + gap))))


def stepped(height: float, minimum: int = 0) -> int:
    """A height set by the user: whole steps of ``HEIGHT_STEP``, within ``HEIGHT_LIMITS``, never under ``minimum``
    (what the tile needs)."""
    steps = round(float(height) / HEIGHT_STEP) * HEIGHT_STEP
    return int(max(HEIGHT_LIMITS[0], minimum, min(HEIGHT_LIMITS[1], steps)))


def rail_width(width: float) -> int:
    return int(max(RAIL_LIMITS[0], min(RAIL_LIMITS[1], round(float(width)))))


def _number(value: object) -> bool:
    """A whole number of pixels as a layout may hold it: 1 to ``MOST_PIXELS``."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MOST_PIXELS


def clean_adjustments(value: object) -> Dict[str, object]:
    """What the user set in zones, well formed: ``order`` (widgets named once), ``tiles`` (``{widget: {"span": 2 to
    MOST_TILES, "height": whole steps}}``), ``rail`` (a width within ``RAIL_LIMITS``). A part that is wrong, or says
    the automatic, is left out; the widgets the project no longer has go when they are pruned (``pruned``)."""
    out: Dict[str, object] = {}
    if not isinstance(value, dict):
        return out
    raw = value.get("order")
    if isinstance(raw, (list, tuple)):
        names = list(dict.fromkeys(name for name in raw[:MAX_NAMES] if isinstance(name, str) and 0 < len(name) <= 256))
        if names:
            out["order"] = names
    tiles = value.get("tiles")
    if isinstance(tiles, dict):
        kept: Dict[str, Dict[str, int]] = {}
        for name, sizes in list(tiles.items())[:MAX_NAMES]:
            if not (isinstance(name, str) and 0 < len(name) <= 256 and isinstance(sizes, dict)):
                continue
            entry = {}
            span = sizes.get("span")
            if _number(span) and 1 < span <= MOST_TILES:
                entry["span"] = span
            height = sizes.get("height")
            if _number(height):
                entry["height"] = stepped(height)
            if entry:
                kept[name] = entry
        if kept:
            out["tiles"] = kept
    rail = value.get("rail")
    if _number(rail):
        out["rail"] = rail_width(rail)
    return out


def pruned(adjustments: Dict[str, object], known: Sequence[str]) -> Dict[str, object]:
    """``adjustments`` without the widgets that are not in ``known`` (removed from the project)."""
    names = set(known)
    out = dict(adjustments)
    if "order" in out:
        out["order"] = [name for name in out["order"] if name in names]  # type: ignore[union-attr]
        if not out["order"]:
            del out["order"]
    if "tiles" in out:
        out["tiles"] = {name: sizes for name, sizes in out["tiles"].items() if name in names}  # type: ignore
        if not out["tiles"]:
            del out["tiles"]
    return out


def columns_for(width: int, minimum: int, gap: int = GAP, most: int = 0) -> int:
    """How many of ``minimum`` wide, ``gap`` apart, fit in ``width``: one at least, ``most`` at most (0: no limit)."""
    count = max(1, (max(0, int(width)) + gap) // (minimum + gap))
    return min(count, most) if most > 0 else count


def tile_columns(width: int) -> int:
    """The columns of the tiles in ``width``: one to ``MOST_TILES``, each ``TILE_WIDTH`` at least."""
    return columns_for(width, TILE_WIDTH, GAP, MOST_TILES)


def figure_columns(width: int) -> int:
    """The columns of the row of figures in ``width``: cards of about ``FIGURE_WIDTH``, from the left; more figures
    than that, the row wraps."""
    return columns_for(width, FIGURE_WIDTH, GAP)


def layout_of(value: object) -> str:
    """The layout a project keeps for the window; zones when it says none (a project of the first window)."""
    return value if value in LAYOUTS else ZONES


def use_zones(layout: str, editing: bool, width: int) -> bool:
    """Whether the window shows zones: chosen, no layout session on its panels (their rows are edited in columns, as
    in the dock), and wide enough."""
    return layout_of(layout) == ZONES and not editing and width >= ZONES_FROM


# --- the map ----------------------------------------------------------------------------------------------------

def map_beside(room: int, tiles: bool) -> bool:
    """Whether the map goes beside the tiles in zones, in ``room`` (the width at the right of the rail, less the
    handles): when both fit at their narrowest. Narrower, it goes over the tiles; with no tile, beside the rail."""
    return not tiles or int(room) >= MAP_LEAST + TILE_WIDTH


def map_beside_columns(room: int) -> bool:
    """Whether the map shows at the right of the columns, in ``room`` (the width of the window, less the handle): when
    it fits beside a column at its first width. Narrower, it hides: the columns scroll across already."""
    return int(room) >= MAP_LEAST + COLUMN_WIDTH


def map_split(room: int, wanted: Optional[int], automatic: int, least: int) -> Tuple[int, int]:
    """The width of the map and of what is beside it (the tiles, the columns) in ``room``: as wide as the user set it
    (``wanted``), else ``automatic``; never narrower than ``MAP_LEAST``, nor so wide that the other is narrower than
    ``least``. A room too narrow for both goes to the map first."""
    room = max(0, int(room))
    width = int(wanted) if wanted else int(automatic)
    width = max(min(width, room - int(least)), min(MAP_LEAST, room))
    return width, room - width


def clean_map(value: object) -> Dict[str, object]:
    """The map of the window as the layout of a project keeps it, well formed: ``shown`` when the user showed it
    (hidden when the layout says nothing, as a project of before the map), ``width`` when the user gave it one from
    its handle. Empty: hidden, its width automatic."""
    out: Dict[str, object] = {}
    if not isinstance(value, dict):
        return out
    if value.get("shown") is True:
        out["shown"] = True
    width = value.get("width")
    if _number(width):
        out["width"] = width
    return out
