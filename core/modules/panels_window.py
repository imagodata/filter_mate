"""The panels window: custom panels side by side in a window of their own, for another screen.

Plain rules, no Qt (ui/layout/panels_window.py shows the window, ui/layout/panels_board.py its page,
ui/layout/section_panels.py moves the panels): which panels make one block (a duo, under one title), how wide each
block is, where the window opens, in which order the widgets of a panel are read (the figures, what chooses, what
shows: the zones of before, that the page keeps as its order), and where the map of the project goes among the blocks
when the user shows it. The page itself is core/modules/window_grid.py. What the window holds is kept with the
layout of the project, under ``window`` (core/modules/panel_layout.py checks it).
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from . import kinds
from . import tabs as dock_tabs

Rect = Tuple[int, int, int, int]  # left, top, width, height
COLUMN_WIDTH = 380  # what a column gets when the window opens the first time
MIN_WIDTH = 480  # the window opened the first time, with one panel
HEIGHT_SHARE = 0.8  # of the height of its screen, the first time
WIDTH_SHARE = 0.9  # at most, of the width of its screen, the first time
FRAME = (8, 40)  # px: a window manager may count the frame of the window, its border and its title, in where it stands
# On its page (the grid), the first time (chosen by Simon on 23/12/2026): 70 % of the screen of QGIS, and never
# narrower than what shows the twelve columns of the page while the screen has them. The window opened 480 px wide
# before, one column of tiles and the words of its banner cut.
GRID_SHARE = 0.7
GRID_LEAST = 1140  # px: the twelve columns of the page (window_grid.WIDE_FROM), its margins and those of the window

# Two ways to show the panels of the window: side by side as in the dock (columns), or every widget of theirs a
# tile on one page of twelve columns (grid: core/modules/window_grid.py). The grid took the place of the zones (in
# each half of a block, the figures first, then what chooses, then what shows): a project that kept zones opens on
# the grid, its widgets in the order of the zones (``half_rows``) and its tiles of the sizes set there.
COLUMNS, ZONES, GRID = "columns", "zones", "grid"
LAYOUTS = (COLUMNS, GRID)
ZONES_FROM = 700  # narrower than this, the page of the window is one column (the zones gave way to the columns)
FIGURES, RAIL, TILES = "figures", "rail", "tiles"  # RAIL: what chooses (in a rail at the left before the blocks)
TILE_WIDTH = 280  # the narrowest a tile is
FIGURE_WIDTH = 200  # the width of a figure, about: a row of cards, as many as fit
FIGURE_MOST_WIDTH = 320  # a few figures share a row, each this wide at most (then from the left): no banner of one
GAP = 12  # between two tiles, two figures
MOST_TILES = 4  # tiles side by side, at most
# What the user sets, with the mouse or the keys, kept with the window (``clean_adjustments``): the order of the
# blocks and their widths; in zones, the order of the widgets in their half, the columns a tile spans, its height.
HEIGHT_STEP = 24  # a tile is made higher or lower by this much
HEIGHT_LIMITS = (48, 1200)
MAX_NAMES = 512
MOST_PIXELS = 10000  # a height or a width read larger is no setting (and a huge integer is never made a float)
# The map of the project in the window (ui/layout/window_map.py), hidden until the user shows it: with one screen,
# the map of QGIS is beside the dock already. In the middle of the blocks, as the mockup has it (chosen by Simon on
# 20/12/2026), in columns as in zones: in the row of the blocks, at a place of its own (``map_cut``).
MAP_LEAST = 240  # the narrowest the map is among the blocks
MAP_SHARE = 0.5  # of the room of the row, the map while the user has not set its width
# The place of the map in the order of the blocks the user gave (``blocks`` of ``clean_adjustments``): no block bears
# this name (a block is named after its panel, « module_… »), and a block back from the dock finds its side again.
MAP = "map"

# A duo is one block (asked on 18/12/2026): the panel above, what is chosen, then the band of the duo, then the panel
# below, what filters; side by side in the order of the tabs of the dock. A block is as wide as what it shows asks:
# a chart, a card or a list of results wider than a list to choose in, or as the user set it.
TOP, BOTTOM = "top", "bottom"
BLOCK_LEAST = 300  # the narrowest width a block asks (short of room, it gives way down to what it needs)
# A width the user sets: a block goes down to what its widgets need, the narrowest a panel of the dock is.
BLOCK_LIMITS = (120, 2400)
BLOCK_STEP = 40  # a block made wider or narrower by the keys
WANTS = {RAIL: 320, FIGURES: 240, TILES: 440}  # the width a widget asks, by its zone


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


def _first_width(area: Rect) -> int:
    """How wide the window opens on its page, on the screen ``area``."""
    return min(area[2], max(int(area[2] * GRID_SHARE), GRID_LEAST))


def _never_sized(width: int, height: int, area: Optional[Rect]) -> bool:
    """The size the window was opened with before 24/12/2026, one column a panel even on its page: nobody chose it, and
    a project kept it for good, its page one column of tiles (25/12/2026). ``area``: the screen it was opened on; None
    when it is gone, whose height cannot be read any more. Only of a window not said ``sized``: a user may choose it."""
    return (area is None or height == int(area[3] * HEIGHT_SHARE)) and (
        width == MIN_WIDTH or width % COLUMN_WIDTH == 0)


def sized_by_user(geometry: Optional[Sequence[int]], sized: Optional[bool], areas: Sequence[Rect]) -> bool:
    """Whether the size the project keeps is one the user gave the window. ``sized``: what the project says of it, None
    in one saved before 26/12/2026: the user did, unless the window has the size it was first opened with
    (``_never_sized``) and still stands there, in the middle of its screen: narrowed by a side, it is not any more, and
    one carried elsewhere may have been narrowed too. That screen gone, nothing tells: nobody did."""
    if geometry is None:
        return False
    if sized is not None:
        return sized
    left, top, width, height = (int(value) for value in geometry[:4])
    home = next((area for area in areas if _holds(area, left + width // 2, top + height // 2)), None)
    return not _never_sized(width, height, home) or home is not None and any(
        abs(at - home[side] - (home[side + 2] - long) // 2) > frame
        for side, (at, long, frame) in enumerate(((left, width, FRAME[0]), (top, height, FRAME[1]))))


def placed(geometry: Optional[Sequence[int]], areas: Sequence[Rect], current: int = 0, columns: int = 1,
           grid: bool = False, sized: bool = False) -> Rect:
    """Where the window opens, whole on one screen. ``areas``: the room each screen gives windows; ``current``: the
    screen of QGIS; ``grid``: it shows its page, not its columns; ``sized``: the user gave it its size, kept as it is.

    * Where it was, on the screen that holds its middle: brought in, and made smaller, so that it is whole there. On
      its page, of the size it was first given before (``_never_sized``): as wide as it opens now, where it stands.
    * That screen gone (another set of screens, a project opened on another computer): on the screen of QGIS, in
      its middle, no larger than it, and as wide as it opens now on its page when nobody sized it, as above.
    * Never opened: in the middle of the screen of QGIS; in columns, a column of ``COLUMN_WIDTH`` per panel; on its
      page, ``GRID_SHARE`` of the width of that screen, ``GRID_LEAST`` at least when the screen has them.
    """
    if not areas:
        if geometry is not None:
            return tuple(int(value) for value in geometry)[:4]  # type: ignore[return-value]
        return 0, 0, GRID_LEAST if grid else max(MIN_WIDTH, COLUMN_WIDTH * max(1, columns)), 600
    fallback = areas[current] if 0 <= current < len(areas) else areas[0]
    if geometry is not None:
        left, top, width, height = (int(value) for value in geometry[:4])
        home = next((area for area in areas if _holds(area, left + width // 2, top + height // 2)), None)
        if home is not None:
            if grid and not sized and _never_sized(width, height, home) and width < _first_width(home):
                left, width = left - (_first_width(home) - width) // 2, _first_width(home)
            width, height = min(width, home[2]), min(height, home[3])
            left = max(home[0], min(left, home[0] + home[2] - width))
            top = max(home[1], min(top, home[1] + home[3] - height))
            return left, top, width, height
        area = fallback
        if grid and not sized and _never_sized(width, height, None):
            width = max(width, _first_width(area))
        width, height = min(width, area[2]), min(height, area[3])
    else:
        area = fallback
        if grid:
            width = _first_width(area)
        else:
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


# --- blocks ------------------------------------------------------------------------------------------------------

def block_key(block: Tuple[str, str]) -> str:
    """The name of a block: that of its upper panel, of its lower one when it has none (core/modules/tabs.Tab.key)."""
    return block[0] or block[1]


def blocks(members: Sequence[str], top: Sequence[str], bottom: Sequence[str], mates: Mapping[str, str],
           order: Sequence[str] = ()) -> List[Tuple[str, str]]:
    """``(upper, lower)`` of each block of the window: a duo whose two panels are in the window is one block; a panel
    whose mate is not here is a block alone ("" for the half it has not). In the order of the tabs of the dock
    (core/modules/tabs.tabs: ``top``, ``bottom`` the custom panels of each stack in the order of the project,
    ``mates`` their duos); the blocks the user moved first, in the order he gave them (``order``: their names). A
    panel neither stack names comes last, alone."""
    here = set(members)
    listed = dock_tabs.tabs([key for key in top if key in here], [key for key in bottom if key in here], mates, here)
    found = [(tab.top, tab.bottom) for tab in listed]
    held = {key for pair in found for key in pair if key}
    found += [(key, "") for key in members if key not in held]
    named = {block_key(pair): pair for pair in found}
    return [named[name] for name in ordered(list(named), order)]


def block_want(zones: Sequence[str]) -> int:
    """The width a block asks for what it shows (``zones``: the zone of each of its widgets): that of the widest, a
    chart, a card or a list of results wider than a list to choose in; with more than two tiles, two side by side."""
    widest = max([WANTS.get(zone, WANTS[RAIL]) for zone in zones] or [BLOCK_LEAST])
    if sum(1 for zone in zones if zone == TILES) > 2:
        widest = 2 * widest + GAP
    return max(BLOCK_LEAST, widest)


def block_width(width: float) -> int:
    """A width the user sets: within ``BLOCK_LIMITS``."""
    return int(max(BLOCK_LIMITS[0], min(BLOCK_LIMITS[1], round(float(width)))))


def block_widths(wants: Sequence[int], room: int, wanted: Sequence[Optional[int]] = (),
                 least: Sequence[int] = ()) -> List[int]:
    """The width of each block in ``room``: as the user set it (``wanted``, None for automatic), else as what it shows
    asks (``wants``); never narrower than what it needs (``least``). What is left of the room goes to the automatic
    ones in proportion to their width, to all of them when the user set every width: the window is filled. Short of
    room, the automatic ones give way in proportion down to what they need, then those the user set (a width set on a
    wide screen, the project opened on a small one); narrower still, the blocks scroll across rather than cut a
    widget."""
    count = len(wants)
    wanted = list(wanted)[:count] + [None] * (count - len(wanted))
    least = [int(width) for width in list(least)[:count]] + [0] * (count - len(least))
    out = [max(least[index], int(wanted[index] or wants[index])) for index in range(count)]
    spare = int(room) - sum(out)
    if spare < 0:
        spare = _give_way(out, least, [index for index in range(count) if not wanted[index]], spare)
        _give_way(out, least, [index for index in range(count) if wanted[index]], spare)
        return out
    growing = [index for index in range(count) if not wanted[index]] or list(range(count))
    weight = sum(out[index] for index in growing)
    if spare == 0 or weight <= 0:
        return out
    given = 0
    for place, index in enumerate(growing):
        share = spare - given if place == len(growing) - 1 else spare * out[index] // weight
        out[index] += share
        given += share
    return out


def _give_way(out: List[int], least: Sequence[int], giving: Sequence[int], spare: int) -> int:
    """The blocks of ``giving`` narrower by ``-spare`` in all, each in proportion to what it has beyond what it needs
    (``least``), never under it: what is still lacking then (0 when they gave enough)."""
    giving = [index for index in giving if out[index] > least[index]]
    slack = sum(out[index] - least[index] for index in giving)
    if spare >= 0 or slack <= 0:
        return spare
    keep, kept = max(0, slack + spare), 0  # what they keep beyond what they need
    for place, index in enumerate(giving):
        extra = keep - kept if place == len(giving) - 1 else keep * (out[index] - least[index]) // slack
        out[index] = least[index] + extra
        kept += extra
    return min(0, slack + spare)


# --- zones ------------------------------------------------------------------------------------------------------

def zone_of(kind: Optional[str]) -> str:
    """Where a widget goes in its half of a block, in zones: a count with the figures; what only shows, or shows and
    picks (a chart, statistics, a card), in a tile; anything that chooses (a list, a range, a spatial filter, an
    unknown kind) with what chooses (``RAIL``: the rail it stood in before the blocks)."""
    if kind == "stat":
        return FIGURES
    found = kinds.get(kind) if kind is not None else None
    if found is not None and found.role in (kinds.SHOWS, kinds.SHOWS_PICKS):
        return TILES
    return RAIL


def half_rows(rows: Sequence[Tuple[str, Optional[str]]], order: Sequence[str] = ()) -> List[Tuple[str, str]]:
    """The widgets of a panel in its half of a block, ``(widget, zone)``: the figures first, what chooses next, what
    shows last, in tiles; each zone in the order the user gave it (``order``, ``ordered``), then in theirs."""
    out: List[Tuple[str, str]] = []
    for zone in (FIGURES, RAIL, TILES):
        out += [(row, zone) for row in ordered([row for row, kind in rows if zone_of(kind) == zone], order)]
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


def kept_order(shown: Sequence[str], kept: Sequence[str]) -> List[str]:
    """The order of the blocks ``shown``, as the user just gave it, with those of the order ``kept`` that are not shown
    (their panels in the dock) where they were: each after the one before it there. A block back from the dock finds
    its place again."""
    out = list(shown)
    previous: Optional[str] = None
    for name in kept:
        if name in shown:
            previous = name
        elif name not in out:
            out.insert(out.index(previous) + 1 if previous is not None else 0, name)
            previous = name
    return out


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


def _number(value: object) -> bool:
    """A whole number of pixels as a layout may hold it: 1 to ``MOST_PIXELS``."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MOST_PIXELS


def _names(value: object) -> List[str]:
    """Names of widgets or of blocks, each once."""
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(name for name in value[:MAX_NAMES] if isinstance(name, str) and 0 < len(name) <= 256))


def clean_adjustments(value: object) -> Dict[str, object]:
    """What the user set over the automatic layout, well formed: ``blocks`` (the order of the blocks, by their names,
    and the place of the map among them, ``MAP``), ``widths`` (``{block: a width within BLOCK_LIMITS}``), and in zones
    ``order`` (widgets named once), ``tiles`` (``{widget: {"span": 2 to MOST_TILES, "height": whole steps}}``). A part
    that is wrong, or says the automatic, is left out (the width of the rail of before the blocks with it, the place of
    the map among no block); the widgets the project no longer has go when they are pruned (``pruned``)."""
    out: Dict[str, object] = {}
    if not isinstance(value, dict):
        return out
    for name in ("blocks", "order"):
        names = _names(value.get(name))
        if names and not (name == "blocks" and names == [MAP]):
            out[name] = names
    widths = value.get("widths")
    if isinstance(widths, dict):
        sized = {name: block_width(width) for name, width in list(widths.items())[:MAX_NAMES]
                 if isinstance(name, str) and 0 < len(name) <= 256 and _number(width)}
        if sized:
            out["widths"] = sized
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
    return out


def pruned(adjustments: Dict[str, object], known: Sequence[str],
           panels: Optional[Sequence[str]] = None) -> Dict[str, object]:
    """``adjustments`` without the widgets that are not in ``known`` (removed from the project), nor the blocks of
    the panels that are not in ``panels`` (None: the panels are not known yet, their blocks are kept)."""
    names = set(known)
    out = dict(adjustments)
    if panels is not None:
        listed = set(panels) | {MAP}
        out = forgotten(out, [name for name in (*out.get("blocks", ()), *out.get("widths", {}))  # type: ignore
                              if name not in listed])
    if "order" in out:
        out["order"] = [name for name in out["order"] if name in names]  # type: ignore[union-attr]
        if not out["order"]:
            del out["order"]
    if "tiles" in out:
        out["tiles"] = {name: sizes for name, sizes in out["tiles"].items() if name in names}  # type: ignore
        if not out["tiles"]:
            del out["tiles"]
    return out


def followed(adjustments: Dict[str, object], moved: Dict[str, str]) -> Dict[str, object]:
    """``adjustments`` with what the zones kept of the widgets ``moved`` to another panel (``{id before: id now}``,
    core/modules/model.renamed_rows) under their new ids: their sizes, their place in the order. What was kept
    under a new id before (a widget deleted) is not inherited."""
    if not moved:
        return dict(adjustments)
    targets = set(moved.values())
    out = dict(adjustments)
    if isinstance(out.get("order"), list):
        order = [name for name in out["order"] if name not in targets]  # type: ignore[union-attr]
        out["order"] = [moved.get(name, name) for name in order]
    if isinstance(out.get("tiles"), dict):
        tiles = {name: sizes for name, sizes in out["tiles"].items() if name not in targets}  # type: ignore
        out["tiles"] = {moved.get(name, name): sizes for name, sizes in tiles.items()}
    return out


def forgotten(adjustments: Dict[str, object], panels: Sequence[str], rows: Sequence[str] = ()) -> Dict[str, object]:
    """``adjustments`` without the place and the width of the blocks named by ``panels``, nor the tile and the place
    of the widgets ``rows``: deleted, or made anew under the name of one deleted (core/modules/model gives the first
    free one), they start at the automatic layout."""
    gone, dropped = set(panels), set(rows)
    out = dict(adjustments)
    if dropped:
        out = pruned(out, [name for name in (*out.get("order", ()), *out.get("tiles", {}))  # type: ignore[misc]
                           if name not in dropped])
    if "blocks" in out:
        out["blocks"] = [name for name in out["blocks"] if name not in gone]  # type: ignore[union-attr]
        if out["blocks"] in ([], [MAP]):  # the place of the map among no block: the automatic one
            del out["blocks"]
    if "widths" in out:
        out["widths"] = {name: width for name, width in out["widths"].items() if name not in gone}  # type: ignore
        if not out["widths"]:
            del out["widths"]
    return out


def columns_for(width: int, minimum: int, gap: int = GAP, most: int = 0) -> int:
    """How many of ``minimum`` wide, ``gap`` apart, fit in ``width``: one at least, ``most`` at most (0: no limit)."""
    count = max(1, (max(0, int(width)) + gap) // (minimum + gap))
    return min(count, most) if most > 0 else count


def figure_columns(width: int) -> int:
    """The columns of the row of figures in ``width``: cards of about ``FIGURE_WIDTH``, from the left; more figures
    than that, the row wraps."""
    return columns_for(width, FIGURE_WIDTH, GAP)


def tile_columns(width: int) -> int:
    """The columns of the tiles in ``width``: one to ``MOST_TILES``, each ``TILE_WIDTH`` at least."""
    return columns_for(width, TILE_WIDTH, GAP, MOST_TILES)


def layout_of(value: object) -> str:
    """The layout a project keeps for the window: the grid unless it says columns (a project that kept zones, or of
    the first window, which said none)."""
    return COLUMNS if value == COLUMNS else GRID


def use_grid(layout: object, editing: bool) -> bool:
    """Whether the window shows its page: chosen, and no layout session on its panels (their rows are edited in
    columns, as in the dock). As narrow as it is: the page has fewer columns then (window_grid.columns_for)."""
    return layout_of(layout) == GRID and not editing


# --- the map ----------------------------------------------------------------------------------------------------

def map_cut(names: Sequence[str], order: Sequence[str] = ()) -> int:
    """How many of the blocks ``names`` (in their order, ``blocks``) stand at the left of the map: those before it in
    the order the user gave (``order``, the map in it once he moved a block beside it); else the first half, the middle
    block with them, ``ceil(n / 2)``: a block alone, then the map. A block that was never ordered comes after it."""
    if MAP not in order:
        return (len(names) + 1) // 2
    rank = {name: index for index, name in enumerate(order)}
    return sum(1 for name in names if rank.get(name, rank[MAP]) < rank[MAP])


def with_map(names: Sequence[str], order: Sequence[str] = ()) -> List[str]:
    """The row of the window: the blocks ``names`` with the map at its place among them (``map_cut``)."""
    cut = map_cut(names, order)
    return [*names[:cut], MAP, *names[cut:]]


def map_beside_columns(room: int) -> bool:
    """Whether the map shows among the blocks, in columns as in zones, in ``room`` (the width of the window, less a
    handle): when it fits beside a column at its first width. Narrower, it hides: the blocks scroll across already."""
    return int(room) >= MAP_LEAST + COLUMN_WIDTH


def map_split(room: int, wanted: Optional[int], automatic: int, least: int) -> Tuple[int, int]:
    """The width of the map and of what is beside it (the blocks) in ``room``: as wide as the user set it
    (``wanted``), else ``automatic`` (half the room); never narrower than ``MAP_LEAST``, nor so wide that the blocks
    are narrower than ``least``, what they need side by side: in the middle of them, the map gives way first, so that
    both sides show whole (the room of the window less half of it no longer held them: decided on 20/12/2026). A room
    too narrow for both goes to the map first: the blocks scroll across."""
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
