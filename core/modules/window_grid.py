"""The page of the panels window: every widget of its panels a tile on a grid of twelve columns.

Plain rules, no Qt: the cells a tile takes, where a tile the user moved or sized goes and what makes room for it, the
first free place for a new one, the page with nothing set (each panel under the one before, or beside it when their
widgets stand on one row: its head, then its widgets, the figures first, then what chooses, then what shows; each as
high as what it holds needs), what the zones of before give it, and the page of a window too narrow for twelve
columns. What the user set is kept with the layout of the project, under ``grid`` of ``window`` (``clean``).

A tile is ``(column, row, columns wide, rows high)``. Its name is the id of a widget, ``MAP`` for the map of the
project, ``head_of(panel)`` for the head of a panel (its name, what it keeps, its actions). Moving a tile never
changes the panel of its widget (core/modules/panel_layout.py: placement is visual), and no tile stands on another:
the one the user holds keeps its place, those it covers go under it, then everything goes up while nothing is in the
way.
"""
from __future__ import annotations

import math
from itertools import combinations_with_replacement, islice
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .panels_window import GAP, HEIGHT_STEP, MAP, MOST_TILES, ZONES_FROM, half_rows

Cell = Tuple[int, int, int, int]  # column, row, columns wide, rows high
Items = Dict[str, Cell]
Size = Tuple[int, int]  # columns wide, rows high
Rect = Tuple[int, int, int, int]  # left, top, width, height, in pixels of the page

COLUMNS = 12
ROW = HEIGHT_STEP  # px: a row of the page, the step a tile of the zones was made higher by
HALF = 6  # the columns of a page narrower than WIDE_FROM
WIDE_FROM = 1100  # px: a page this wide shows its twelve columns
NARROW_FROM = ZONES_FROM  # px: narrower than this, one column (the window showed the columns of the dock before)
MOST_HIGH = 100  # the rows a tile is high at most: the highest tile of the zones
MOST_FITTED = 20  # the rows a tile takes by itself for what it holds, at most: a longer list, a longer record scrolls
FIGURE_BESIDE = 2  # the columns of a figure that stands beside others of its group: together, one low tile
FIGURES_FROM = 1400  # px: on a page narrower than this, a figure needs the columns of one that stands alone
LEAST_NARROW = 2  # the columns a tile takes at least on a page of six
MOST_MAP = 32  # the rows the map is made to end with the tiles beside it, at most
LEAST_PART = 1e-6  # px: less than this is what a division leaves, not a part of a pixel
LOW = 4  # the rows of a kind that shows one line, one figure: made higher, it would only be emptier
MOST_BESIDE = 4  # the panels side by side on a row, at most: as many as heads of their least width
MOST_ITEMS = 2048
MOST_COLUMNS = 48  # the most columns a page kept by a project was laid on
MOST_NUMBER = 1000000  # a number read larger is no cell, a page no wider than this many pixels
HEAD = "head:"  # the name of the head of a panel starts with this; alone, the kind of a head (``size_of``)
ZONE_COLUMN = COLUMNS // MOST_TILES  # the columns of the page a column of the tiles of the zones becomes
# How the tile the user holds came where it is (``settled``): dropped there, kept at its row while it is made larger
# or moved a column by the keys, or new on the page.
DROPPED, KEPT, NEW = "dropped", "kept", "new"
CELL = ("column", "row", "wide", "high")  # the parts of a cell, as the agent names them (``put``)

# The size a tile takes with nothing set, and the least the user gives it: (wide, high), (least wide, least high).
# Heights in whole thirds of the highest (12 rows): tiles side by side end on the same row.
SIZES: Dict[str, Tuple[Size, Size]] = {
    "stat": ((3, 4), (2, 3)),
    "values": ((3, 12), (2, 5)),
    "pick": ((3, 4), (2, 3)),
    "range": ((3, 8), (3, 4)),
    "period": ((3, 4), (3, 3)),
    "spatial": ((4, 8), (3, 5)),
    "cross": ((4, 8), (3, 5)),
    "chart": ((6, 12), (3, 6)),
    "summary": ((4, 8), (3, 4)),
    "record": ((4, 12), (3, 5)),
    "results": ((6, 12), (4, 5)),
}
OTHER: Tuple[Size, Size] = ((4, 8), (3, 4))  # a kind not named above
HEAD_SIZE: Tuple[Size, Size] = ((6, 2), (3, 2))  # with nothing set a head is as wide as its row is free
MAP_SIZE: Tuple[Size, Size] = ((6, 16), (3, 8))


def head_of(panel: str) -> str:
    """The name of the tile that heads ``panel``."""
    return HEAD + panel


def panel_of(name: str) -> str:
    """The panel the tile ``name`` heads; "" for any other tile."""
    return name[len(HEAD):] if name.startswith(HEAD) and len(name) > len(HEAD) else ""


def _sizes(kind: Optional[str]) -> Tuple[Size, Size]:
    if kind == MAP:
        return MAP_SIZE
    if kind == HEAD:
        return HEAD_SIZE
    return SIZES.get(kind or "", OTHER)


def size_of(kind: Optional[str]) -> Size:
    """The columns and the rows a tile takes with nothing set: by the kind of its widget, ``MAP``, ``HEAD``."""
    return _sizes(kind)[0]


def least_of(kind: Optional[str]) -> Size:
    """The least columns and rows the user gives a tile of this kind."""
    return _sizes(kind)[1]


# --- pixels ------------------------------------------------------------------------------------------------------

def _near(value: float) -> int:
    """The nearest whole number, a half going up (``round`` sends it to the even one)."""
    return int(math.floor(value + 0.5))


def _pixels(value: object) -> float:
    """A length in pixels a page may have: nothing for what is negative or no number, ``MOST_NUMBER`` at most."""
    try:
        length = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if not 0.0 <= length <= MOST_NUMBER:  # negative, endless, or no number at all
        return float(MOST_NUMBER) if length > 0.0 else 0.0
    return length


def pitch(width: float, columns: int = COLUMNS, gap: int = GAP) -> float:
    """The width of a column of a page ``width`` wide, with the gap after it. A page of twelve columns is one
    ``columns_for`` shows them on: narrower, its tiles are a pixel wide and no longer ``gap`` apart."""
    return (_pixels(width) + gap) / max(1, int(columns)) or 1.0


def rect_of(cell: Cell, width: float, columns: int = COLUMNS, gap: int = GAP) -> Rect:
    """Where a tile stands on a page ``width`` wide: its cells, less the gap at its right and under it. The last
    column ends at the edge of the page, whatever its width; tiles one under the other that end at the same column end
    at the same pixel, a gap before the next one. So a tile may be a pixel wider in one column than in another: what it
    holds is not given that pixel (``spare_of``)."""
    x, y, wide, high = cell
    step = pitch(width, columns, gap)
    left = math.ceil(x * step - LEAST_PART)
    right = math.ceil((x + wide) * step - LEAST_PART) - gap
    return left, y * ROW, max(1, right - left), max(1, high * ROW - gap)


def spare_of(cell: Cell, width: float, columns: int = COLUMNS, gap: int = GAP) -> int:
    """The pixel (1, or 0) a tile has in its column and would not have in every other: it stays empty at the right of
    what the tile holds. The rows a tile needs come from the width of what it holds (a text on one line or two) and its
    column from its rows (``_under_step``): a pixel more in one column than in another could send it from one to the
    other without end."""
    across = math.floor(cell[2] * pitch(width, columns, gap) + LEAST_PART) - gap
    return max(0, rect_of(cell, width, columns, gap)[2] - max(1, across))


def rows_for(pixels: object, gap: int = GAP) -> int:
    """The rows a tile takes to be ``pixels`` high at least."""
    return max(1, min(MOST_HIGH, int(math.ceil((_pixels(pixels) + gap) / ROW))))


def fitted_rows(kind: Optional[str], pixels: object, grows: bool = False, scrolls: bool = True) -> int:
    """The rows a tile takes with nothing set, for the ``pixels`` it needs to show what it holds whole.

    What draws larger in a higher tile (``grows``: a pie, a histogram) takes the rows of its kind, and more when it
    needs more. Anything else takes the rows it needs and no more: a list of three values is not as high as one of
    ten, a drop-down list is one line. Beyond ``MOST_FITTED`` rows it scrolls in its tile, unless it never does
    (``scrolls``: a figure is shown whole)."""
    rows = rows_for(pixels)
    if grows:
        return max(size_of(kind)[1], rows)
    return min(rows, MOST_FITTED) if scrolls else rows


def figure_columns(width: float) -> int:
    """The columns of a figure that stands beside others of its group, on a page ``width`` wide: fewer than alone
    when that is room enough for « 1 212 of 9 702 » and for its name."""
    return FIGURE_BESIDE if width >= FIGURES_FROM else size_of("stat")[0]


def rows_of(items: Mapping[str, Cell]) -> int:
    """The rows of the page: down to the foot of its lowest tile."""
    return max((cell[1] + cell[3] for cell in items.values()), default=0)


def page_height(items: Mapping[str, Cell], gap: int = GAP) -> int:
    """The height of the page, in pixels."""
    return max(0, rows_of(items) * ROW - gap)


def cell_at(left: float, top: float, width: float, columns: int = COLUMNS, gap: int = GAP) -> Tuple[int, int]:
    """The column and the row the corner of a tile dragged to ``left``, ``top`` of the page is nearest to."""
    return (max(0, min(columns - 1, _near(_pixels(left) / pitch(width, columns, gap)))),
            max(0, _near(_pixels(top) / ROW)))


def span_at(wide: float, high: float, width: float, columns: int = COLUMNS, gap: int = GAP) -> Size:
    """The columns and the rows of a tile dragged to ``wide`` by ``high`` pixels: the nearest whole ones."""
    return (max(1, min(columns, _near((_pixels(wide) + gap) / pitch(width, columns, gap)))),
            max(1, min(MOST_HIGH, _near((_pixels(high) + gap) / ROW))))


def columns_for(width: float) -> int:
    """The columns a page ``width`` wide shows: twelve, six in a narrow window, one in a very narrow one."""
    if width >= WIDE_FROM:
        return COLUMNS
    return HALF if width >= NARROW_FROM else 1


# --- no tile on another ------------------------------------------------------------------------------------------

def overlap(one: Cell, other: Cell) -> bool:
    """Whether two tiles share a cell."""
    return (one[0] < other[0] + other[2] and other[0] < one[0] + one[2]
            and one[1] < other[1] + other[3] and other[1] < one[1] + one[3])


def _within(cell: Cell, columns: int) -> Cell:
    """``cell`` on the page: as wide as it at most, its left moved in when it goes past the right edge."""
    x, y, wide, high = cell
    wide = max(1, min(int(wide), columns))
    return max(0, min(int(x), columns - wide)), max(0, int(y)), wide, max(1, min(int(high), MOST_HIGH))


def reading(items: Mapping[str, Cell]) -> List[str]:
    """The tiles as the page is read: from the top, each row from the left."""
    return sorted(items, key=lambda name: (items[name][1], items[name][0], name))


def by_panel(items: Mapping[str, Cell], owners: Optional[Mapping[str, str]] = None) -> List[str]:
    """The tiles as the page is read when panels stand side by side: each head as the page is read, then the tiles
    under it. A tile is under the nearest head above its columns, or under that of its own panel (``owners``: the
    panel of each widget) when it is nearer still: a head may be narrower than what it heads. One with no head above it
    (the map at the top right, what stands under it) is read with the head that starts last before it. The same as
    ``reading`` when every head has its rows for itself."""
    owners = owners or {}
    heads = [name for name in reading(items) if panel_of(name)]
    under: Dict[str, List[str]] = {"": [], **{head: [] for head in heads}}
    for name in reading(items):
        if panel_of(name):
            continue
        x, y, wide, _high = items[name]
        above = [head for head in heads if items[head][1] <= y]
        over = [head for head in above if items[head][0] < x + wide and x < items[head][0] + items[head][2]]
        low = max((items[head][1] for head in over or above), default=0)
        nearest = [head for head in over or above if items[head][1] == low]
        own = head_of(owners.get(name, ""))
        if own in above and (own in nearest or items[own][1] > low):
            nearest = [own]
        under[nearest[0] if nearest else ""].append(name)
    return under[""] + [name for head in heads for name in (head, *under[head])]


def settled(items: Mapping[str, Cell], first: Optional[str] = None, columns: int = COLUMNS,
            how: str = DROPPED) -> Items:
    """``items`` with no tile on another, none past the edges of the page, and none with room above it.

    Every tile, as the page is read, goes up to the lowest tile above its columns; among tiles one on another, the
    one read first stays above. ``first`` is the tile the user holds: it keeps its columns and its size. The tiles
    that start at its row or under it are set down after it, as the page is read. Of those that start above its
    row, by ``how`` it came there: ``DROPPED``, those it covers and was dropped on the upper half of go under it
    (dropped on the lower half of a tile, it goes under that tile); ``KEPT``, all those it covers do, and it keeps
    its row (a tile made larger stays where it is); ``NEW``, none does (a new tile takes the place of no tile that
    started above it). Two other tiles one above the other stay so.
    """
    columns = max(1, int(columns))
    cells = {name: _within(cell, columns) for name, cell in items.items()}
    held = cells.get(first) if first is not None else None

    def rank(name: str) -> Tuple[int, int, int, str]:
        x, y, _wide, high = cells[name]
        if held is None:
            return 0, y, x, name
        if name == first:
            return 1, 0, 0, name
        if y >= held[1]:
            return 2, y, x, name
        if how == NEW or not overlap(cells[name], held):
            return 0, y, x, name
        return (2 if how == KEPT or 2 * (held[1] - y) < high else 0), y, x, name

    floor = [0] * columns  # in each column, the foot of the lowest tile set down so far
    out: Items = {}
    for name in sorted(cells, key=rank):
        x, _y, wide, high = cells[name]
        y = max(floor[x:x + wide])
        out[name] = (x, y, wide, high)
        floor[x:x + wide] = [y + high] * wide
    return out


def moved(items: Mapping[str, Cell], name: str, column: int, row: int, columns: int = COLUMNS,
          how: str = DROPPED) -> Items:
    """The page once the tile ``name`` has its corner at ``column``, ``row``. Dropped there (``how``): on the upper
    half of a tile it takes its place, on its lower half or under it it goes after it."""
    columns = max(1, int(columns))
    page = settled(items, None, columns)
    if name not in page:
        return page
    _x, _y, wide, high = page[name]
    page[name] = (max(0, min(int(column), columns - wide)), max(0, int(row)), wide, high)
    return settled(page, name, columns, how)


def sized(items: Mapping[str, Cell], name: str, wide: int, high: int, least: Size = (1, 1),
          columns: int = COLUMNS) -> Items:
    """The page once the tile ``name`` is ``wide`` by ``high``, never under ``least`` nor past the limits of the
    page: its corner stays, unless the least it is given goes past the right edge of the page."""
    columns = max(1, int(columns))
    page = settled(items, None, columns)
    if name not in page:
        return page
    x, y, _wide, _high = page[name]
    least_wide = min(columns, max(1, int(least[0])))
    wide = max(least_wide, min(int(wide), columns - x))  # up to the right edge of the page, never under the least
    page[name] = _within((x, y, wide, max(int(high), int(least[1]), 1)), columns)
    return settled(page, name, columns, KEPT)


def put(items: Mapping[str, Cell], name: str, asked: Mapping[str, int], least: Size = (1, 1),
        columns: int = COLUMNS) -> Items:
    """The page once the tile ``name`` has the parts of a cell ``asked`` names (``CELL``), the others as they are: its
    corner and its size at once, as the agent gives them. Moved then sized, it would take a place of its old size, and
    push there what its new one leaves alone. Made wider than what is at its right without a column asked, it goes to
    the left."""
    columns = max(1, int(columns))
    page = settled(items, None, columns)
    if name not in page:
        return page
    x, y, wide, high = (asked.get(part, was) for part, was in zip(CELL, page[name]))
    if "column" not in asked:
        x = max(0, min(x, columns - max(int(wide), int(least[0]))))
    if (x, y) == page[name][:2]:
        return sized(page, name, wide, high, least, columns)
    page[name] = _within((x, y, max(int(wide), int(least[0])), max(int(high), int(least[1]))), columns)
    return settled(page, name, columns, DROPPED)


def stepped(items: Mapping[str, Cell], name: str, across: int = 0, down: int = 0, columns: int = COLUMNS) -> Items:
    """The page once the tile ``name`` is moved by the keys: a column to the left or to the right (``across``), at
    its row, and what it covers there goes under it; or before the tile above its columns, after the one under them
    (``down``). Nothing above, nothing under: as it is."""
    columns = max(1, int(columns))
    page = settled(items, None, columns)
    if name not in page or not (across or down):
        return page
    x, y, wide, high = page[name]
    if across:
        return moved(page, name, x + (1 if across > 0 else -1), y, columns, KEPT)
    beside = [cell for other, cell in page.items() if other != name and cell[0] < x + wide and x < cell[0] + cell[2]]
    if down > 0:
        below = [cell for cell in beside if cell[1] >= y + high]
        if not below:
            return page
        nearest = min(below, key=lambda cell: (cell[1], cell[0]))
        return moved(page, name, x, nearest[1] + nearest[3], columns)
    above = [cell for cell in beside if cell[1] + cell[3] <= y]
    if not above:
        return page
    nearest = max(above, key=lambda cell: (cell[1] + cell[3], -cell[0]))
    return moved(page, name, x, nearest[1], columns)


# --- a new tile --------------------------------------------------------------------------------------------------

class _Taken:
    """The cells taken on a page, row by row: a bit for each column."""

    def __init__(self, columns: int, items: Mapping[str, Cell]) -> None:
        self.columns = columns
        self.rows: Dict[int, int] = {}
        for x, y, wide, high in items.values():
            mask = ((1 << wide) - 1) << x
            for row in range(y, y + high):
                self.rows[row] = self.rows.get(row, 0) | mask

    def free(self, x: int, y: int, wide: int, high: int) -> bool:
        mask = ((1 << wide) - 1) << x
        return not any(self.rows.get(row, 0) & mask for row in range(y, y + high))

    def place(self, wide: int, high: int, column: int, row: int, stop: int) -> Optional[Tuple[int, int]]:
        """The first place free for ``wide`` by ``high`` that starts on the rows ``row`` to ``stop``, read from
        ``column`` of ``row``: the rest of that row, then the rows under it from their left. None: they have none."""
        start = max(0, column)
        for y in range(max(0, row), stop):
            for x in range(start, self.columns - wide + 1):
                if self.free(x, y, wide, high):
                    return x, y
            start = 0
        return None


def added(items: Mapping[str, Cell], name: str, size: Size, after: Iterable[str] = (),
          columns: int = COLUMNS) -> Items:
    """The page with a new tile ``name`` of ``size``, after the tiles ``after`` (those of its panel): at the first
    free place beside the last of them as the page is read, when it stays among them there; else under them, at
    their left, and what starts there or lower goes under it (the head of the next panel, its widgets), not a tile
    that started above (the map, a tall tile beside). Under everything when the page has none of them."""
    columns = max(1, int(columns))
    rest = settled({other: cell for other, cell in items.items() if other != name}, None, columns)
    mates = {other: rest[other] for other in after if other in rest}
    wide, high = max(1, min(int(size[0]), columns)), max(1, min(int(size[1]), MOST_HIGH))
    if not mates:
        return settled({**rest, name: (0, rows_of(rest), wide, high)}, None, columns)
    x, y, last_wide, last_high = mates[reading(mates)[-1]]
    place = _Taken(columns, rest).place(wide, high, x + last_wide, y, y + last_high)
    if place is not None:
        page = settled({**rest, name: (*place, wide, high)}, None, columns)
        if page[name][1] >= min(cell[1] for cell in mates.values()):  # not gone up above its panel
            return page
    left = min(min(cell[0] for cell in mates.values()), columns - wide)
    return settled({**rest, name: (left, rows_of(mates), wide, high)}, name, columns, NEW)


# --- the page with nothing set -----------------------------------------------------------------------------------

def _soonest(floor: Sequence[int], wide: int, last: Tuple[int, int]) -> Tuple[int, int]:
    """``(row, column)`` where a tile ``wide`` lands the soonest after ``last``, the place of the tile set down
    just before it, as the page is read: on the lowest tile above its columns (``floor``: the foot of the lowest
    tile of each column), never in a gap left before ``last``. The order of the tiles is the order they are read."""
    best: Optional[Tuple[int, int]] = None
    for x in range(len(floor) - wide + 1):
        place = (max(floor[x:x + wide]), x)
        if place > last and (best is None or place < best):
            best = place
    return best if best is not None else (max(floor), 0)


def _stands(floor: Sequence[int], stood: Optional[Mapping[str, Cell]], name: str, wide: int, last: Tuple[int, int],
            soonest: Tuple[int, int]) -> Optional[Tuple[int, int]]:
    """``(row, column)`` of the tile ``name`` in the column it ``stood`` in the last time: it stays there while that
    is no more than ``LOW`` rows lower than the ``soonest`` it could land (25/12/2026: a list that had one line more
    sent the chart beside it to the other side of the page, at a click in a filter). None: it goes where it lands."""
    cell = (stood or {}).get(name)
    if cell is None or cell[2] != wide or cell[0] + wide > len(floor):
        return None
    there = (max(floor[cell[0]:cell[0] + wide]), cell[0])
    return there if last < there and there[0] - soonest[0] <= LOW else None


def _under_step(floor: Sequence[int], starts: Sequence[int], last: Tuple[int, int], place: Tuple[int, int],
                size: Size, after: int, deep: int = LOW) -> Optional[Tuple[int, int]]:
    """Where a tile of ``size`` goes instead of ``place`` (``_soonest``) when it would stand a step lower than the
    tile at its left (``starts``: the row the lowest tile of each column starts at) and leave a hole under that one:
    at the left of the page, under what is there (audit of 23/12/2026: a chart beside a short list, half the page
    empty under the list). None: it stays. So does a tile beside one that starts on its row, one whose hole is no
    deeper than ``deep`` rows (twice as many for a tile that stood there: ``_stands``), one the next tile stands beside (``after``: its columns, 0 for none), and one that would
    go more than ``LOW`` rows lower, or before ``last``."""
    (y, x), (wide, high) = place, size
    if not x or starts[x - 1] >= y or y + high - max(floor[:x]) <= deep:
        return None
    if 0 < after <= max(x, len(floor) - x - wide):  # at its right, or in the hole
        return None
    under = (max(floor[:wide]), 0)
    return under if last < under and under[0] - y <= LOW else None


def _shares(widths: Sequence[int], room: int) -> List[List[Tuple[int, int]]]:
    """How ``room`` columns go to the heads of panels side by side whose widgets take ``widths``: ``(column, columns
    wide)`` of each, the columns left shared between them, the most even way first; the last one ends at the edge."""
    spare = room - sum(widths)
    cuts = combinations_with_replacement(range(spare + 1), len(widths) - 1)
    ways = [[after - before for before, after in zip((0, *cut), (*cut, spare))] for cut in cuts]
    out = []
    for more in sorted(ways, key=lambda way: (sum(part * part for part in way), way)):
        wide = [least + part for least, part in zip(widths, more)]
        out.append([(sum(wide[:index]), wide[index]) for index in range(len(wide))])
    return out


def arranged(panels: Sequence[Tuple[str, Sequence[Tuple[str, Optional[str]]]]], with_map: bool = False,
             order: Sequence[str] = (), sizes: Optional[Mapping[str, Size]] = None,
             columns: int = COLUMNS, stood: Optional[Mapping[str, Cell]] = None) -> Items:
    """The page with nothing set, its tiles in the order they are read. ``panels`` are ``(panel, [(widget, kind),
    …])`` in the order of the blocks of the window, the upper panel of a duo before its lower one.

    The map, when it is shown, at the top right. Then each panel under the one before: its head at the left, as
    wide as its row is free; then its widgets as the zones ordered them (the figures, what chooses, what shows:
    ``half_rows``, with the ``order`` the user gave them there), each of the size of its kind (of ``sizes`` for
    those it names), where it lands the soonest after the one before. Beside the map, the widgets of a panel stay
    under its head; those that start lower than it take the whole width, and the map ends with those before. Of a
    head ``sizes`` names, its rows alone are taken (what it holds needs them: a band of criteria under its name).

    Panels that follow each other stand side by side while the widgets of all of them make one row, each under what
    is above its own columns: a band that shows in one, a list that has a line more, moves what is under it and
    nothing else. So what says who stands beside whom, how wide, is what the widgets are and whether they are folded,
    not how high they came: a head is never set beside a widget of a panel it is under, the list or the chart above it
    is made to end with its panel (``footing``), the figures and the drop-down lists of a row are as high as each
    other (``levelled``). Beside the map, what ends above its foot and what goes past it is by the heights.

    A tile that would stand a step lower than the one at its left, over a hole, goes to the left of the page
    (``_under_step``), in a panel alone on its row that gets ``LOW`` rows higher at the most for it (what is higher at
    its right is not come back to, the tiles after it could pile up at the left) and leaves the panels of the next row
    beside each other as they were. What a panel costs is its own: two that hold the same are laid out the same, however
    many there are.

    ``stood``: the same page as it was laid out the last time (``steady``): a tile stays in its column when what is
    beside it is a little higher or lower than it was.
    """
    columns = max(1, int(columns))
    sizes = sizes or {}
    order = [name for name in order if isinstance(name, str)]
    floor = [0] * columns
    lowest = [""] * columns  # in each column, the lowest tile
    out: Items = {}

    def put(name: str, x: int, y: int, wide: int, high: int) -> Tuple[int, int]:
        out[name] = (x, y, wide, high)
        floor[x:x + wide] = [y + high] * wide
        lowest[x:x + wide] = [name] * wide
        return y, x

    def ends(name: str, foot: int) -> None:
        """The tile ``name``, with nothing under it, made to end at the row ``foot``."""
        x, y, wide, high = out[name]
        put(name, x, y, wide, max(high, foot - y))

    def fitted(size: Size) -> Size:
        return max(1, min(int(size[0]), columns)), max(1, min(int(size[1]), MOST_HIGH))

    def rows_of_head(panel: str) -> int:
        return max(least_head[1], fitted(sizes.get(head_of(panel)) or least_head)[1])

    least_head = fitted(least_of(HEAD))
    edge = columns  # the columns beside the map, while there is one beside
    kinds = {widget: kind for _panel, rows in panels for widget, kind in rows}
    widgets = {panel: [(widget, fitted(sizes.get(widget) or size_of(kinds[widget])))
                       for widget, _zone in half_rows(rows, order)] for panel, rows in panels}
    # What may be made higher: the map, and what shows several lines, unless it is folded (as high as a name alone)
    high_ones = {MAP} | {widget for rows in widgets.values() for widget, (_wide, high) in rows
                         if size_of(kinds[widget])[1] > LOW and high > least_head[1]}
    names = [panel for panel, _rows in panels]
    ground = [""] * columns  # in each column, the lowest panel (``MAP``: the map)
    feet: Dict[str, int] = {"": 0}  # the foot of each panel set down
    if with_map:
        wide, high = fitted(size_of(MAP))
        put(MAP, columns - wide, 0, wide, high)
        if columns - wide >= least_head[0]:
            edge = columns - wide
        ground[columns - wide:], feet[MAP] = [MAP] * wide, high

    def under_map() -> None:
        """The page goes on under the map, on its whole width: the map ends with what stands beside it."""
        nonlocal edge
        ends(MAP, min(max(floor[:edge]), MOST_MAP))
        feet[MAP] = floor[edge]
        edge = columns

    def open_under(name: str) -> bool:
        """Whether nothing stands under the tile ``name``, on any of its columns."""
        x, _y, wide, _high = out[name]
        return all(low == name for low in lowest[x:x + wide])

    def set_down(panel: str, left: int, wide: int) -> None:
        """The panel ``panel`` stands on these columns, every tile of it placed."""
        foot = max(floor[left:left + wide])
        ground[left:left + wide], feet[panel] = [panel] * wide, foot
        if not any(widget in high_ones for widget, _size in widgets[panel]):
            levelled(panel, foot)

    def levelled(panel: str, foot: int) -> None:
        """The figures, the drop-down lists of the last row of a panel that has nothing else, as high as each other:
        one with a line more under it (a caption, an error) leaves no step under the row. Not one folded."""
        shown = [widget for widget, size in widgets[panel] if size[1] > least_head[1]]
        row = max((out[widget][1] for widget in shown), default=0)
        for widget in shown:
            if out[widget][1] == row and open_under(widget):
                ends(widget, foot)

    def footing(x: int, wide: int) -> Optional[Dict[str, int]]:
        """What makes a head over these columns start under the panels above them, never beside one of their
        widgets: the tiles to make higher, each to the foot of its own panel; None when the head cannot stand
        there. Asked of every panel above, not of the lowest one alone: which one is lowest is by their heights."""
        higher: Dict[str, int] = {}
        for panel in dict.fromkeys(ground[x:x + wide]):
            over = [column for column in range(x, x + wide) if ground[column] == panel]
            free = [name for name in dict.fromkeys(lowest[column] for column in over)
                    if name in high_ones and open_under(name)]
            if free:
                higher[max(free, key=lambda name: out[name][1] + out[name][3])] = feet[panel]
            elif (any(widget in high_ones for widget, _size in widgets.get(panel, ()))
                  or max(floor[column] for column in over) < feet[panel]):
                return None
        return higher

    def beside(first: int) -> List[Tuple[str, int, int]]:
        """``(panel, column, columns wide)`` of the panels side by side from the one numbered ``first``, what is
        above them made to end with its panel; [] when it stands alone on its row."""
        widths: List[int] = []
        for panel in names[first:]:
            wide = max(least_head[0], sum(size[0] for _widget, size in widgets[panel]))
            if not widgets[panel] or sum(widths) + wide > edge or len(widths) == MOST_BESIDE:
                break
            widths.append(wide)
        while len(widths) > 1:
            for shares in _shares(widths, edge):
                under = [footing(x, wide) for x, wide in shares]
                if None not in under:
                    for name, foot in [item for tiles in under for item in (tiles or {}).items()]:
                        ends(name, foot)
                    return [(panel, x, wide) for panel, (x, wide) in zip(names[first:], shares)]
            widths.pop()
        return []

    def state() -> Tuple[List[int], List[str], List[str], Dict[str, int], Items, int]:
        """All that says where the page is at, to come back to it (``back``)."""
        return floor[:], lowest[:], ground[:], dict(feet), dict(out), edge

    def back(kept: Tuple[List[int], List[str], List[str], Dict[str, int], Items, int]) -> None:
        nonlocal edge
        floor[:], lowest[:], ground[:], were, tiles, edge = kept
        feet.clear()
        feet.update(were)
        out.clear()
        out.update(tiles)

    def row_from(first: int) -> List[Tuple[str, int, int]]:
        """The next row of heads, from the panel numbered ``first``: ``(panel, column, columns wide)`` of each."""
        if edge < columns and max(floor[:edge]) >= floor[edge]:
            under_map()
        return beside(first) or [(names[first], 0, edge)]

    def then(first: int) -> List[Tuple[str, int, int]]:
        """What ``row_from`` would give, nothing of the page changed."""
        kept = state()
        row = row_from(first) if first < len(names) else []
        back(kept)
        return row

    def alone(panel: str, straight: bool) -> bool:
        """A panel on a row of its own: its head, then its widgets under it. Whether one would stand a step lower than
        the tile at its left, over a hole (``_under_step``); ``straight``: it goes to the left of the page."""
        stepped = False
        last = put(head_of(panel), 0, max(floor[:edge]), edge, rows_of_head(panel))
        after = [size[0] for _widget, size in widgets[panel]][1:] + [0]  # the columns of the next tile
        for (widget, (wide, high)), following in zip(widgets[panel], after):
            low = max(floor[:edge])
            if edge < columns and (wide > edge or _soonest(floor[:edge], wide, last)[0] >= max(low, floor[edge])):
                under_map()  # a new row, lower than the map: it takes the whole width
            place = _soonest(floor[:edge], wide, last)
            there = _stands(floor[:edge], stood, widget, wide, last, place)
            place = there or place
            starts = [out[name][1] if name else 0 for name in lowest[:edge]]
            under = _under_step(floor[:edge], starts, last, place, (wide, high), following, 2 * LOW if there else LOW)
            if under is not None and (edge == columns or under[0] < floor[edge]):  # still beside the map
                stepped = True
                place = under if straight else place
            last = put(widget, place[1], place[0], wide, high)
        set_down(panel, 0, edge)
        return stepped

    index = 0
    while index < len(names):
        row = row_from(index)
        index += len(row)
        if len(row) == 1:
            panel, before = row[0][0], state()
            if alone(panel, False):
                plain, foot, following = state(), feet[panel], then(index)
                back(before)
                alone(panel, True)
                if feet[panel] - foot > LOW or then(index) != following:
                    back(plain)
            continue
        for panel, left, wide in row:
            y, high = max(floor[left:left + wide]), rows_of_head(panel)
            put(head_of(panel), left, y, wide, high)
            x = left
            for widget, size in widgets[panel]:
                put(widget, x, y + high, *size)
                x += size[0]
            set_down(panel, left, wide)
    if edge < columns and max(floor[:edge]) > floor[edge]:
        under_map()
    page = settled(out, None, columns)
    read = [name for name in out if name != MAP]
    if with_map:
        read.insert(1 if edge < columns or read else 0, MAP)  # with the first panel
    return {name: page[name] for name in read}


def whole_height(value: object) -> bool:
    """Whether ``value`` is a height in pixels the zones set (``height`` of a tile of ``clean_adjustments``)."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MOST_NUMBER


def zone_sizes(adjustments: Mapping[str, object], kinds_of: Mapping[str, Optional[str]]) -> Dict[str, Size]:
    """The sizes the tiles of the zones give those of the page (``tiles`` of ``clean_adjustments``,
    core/modules/panels_window.py), for the widgets ``kinds_of`` names: a tile that spanned two to four columns of
    its half takes ``ZONE_COLUMN`` columns of the page for each, one with a height set the rows nearest to it; what
    was not set is that of its kind."""
    tiles = adjustments.get("tiles") if isinstance(adjustments, dict) else None
    out: Dict[str, Size] = {}
    if not isinstance(tiles, dict):
        return out
    for name, kept in tiles.items():
        if name not in kinds_of or not isinstance(kept, dict):
            continue
        (wide, high), (least_wide, least_high) = _sizes(kinds_of[name])
        span, height = kept.get("span"), kept.get("height")
        if isinstance(span, int) and not isinstance(span, bool) and 1 < span <= MOST_TILES:
            wide = min(COLUMNS, max(least_wide, span * ZONE_COLUMN))
        if whole_height(height):
            high = max(least_high, min(MOST_HIGH, _near((height + GAP) / ROW)))
        out[name] = (wide, high)
    return out


def from_zones(panels: Sequence[Tuple[str, Sequence[Tuple[str, Optional[str]]]]], adjustments: Mapping[str, object],
               with_map: bool = False) -> Items:
    """The page of a project that kept zones and no grid: laid out as with nothing set, its widgets in the order
    and its tiles of the sizes the user gave them in zones. The widths of the blocks and the place of the map among
    them have nothing to say on a page."""
    kinds_of = {widget: kind for _panel, rows in panels for widget, kind in rows}
    order = adjustments.get("order") if isinstance(adjustments, dict) else None
    return arranged(panels, with_map, order if isinstance(order, (list, tuple)) else (),
                    zone_sizes(adjustments, kinds_of))


# --- a narrow window ---------------------------------------------------------------------------------------------

def steady(lay: Callable[[Optional[Items]], Items], stood: Optional[Items]) -> Items:
    """The page ``lay`` gives (``arranged``, ``flowed``: laid out by itself), its tiles in the columns they ``stood``
    in the last time, when it is the same page: the same tiles, in the same order, as wide. Laid out anew when they
    would make it more than ``LOW`` rows higher."""
    page = lay(None)
    if stood is None or list(stood) != list(page) or any(
            stood[name][2] != cell[2] for name, cell in page.items() if not panel_of(name)):
        return page
    kept = lay(stood)
    return kept if rows_of(kept) - rows_of(page) <= LOW else page


def flowed(items: Mapping[str, Cell], columns: int, names: Optional[Iterable[str]] = None,
           rows: Optional[Mapping[str, int]] = None, stood: Optional[Mapping[str, Cell]] = None) -> Items:
    """The page in a window too narrow for its twelve columns: the tiles in the order the page is read (``names``;
    panel by panel when not given: ``by_panel``), each where it lands the soonest after the one before, as wide as
    its share of the page (the whole row in one column, never less than ``LEAST_NARROW`` columns) and as high as it
    is, or as it asks (``rows``: those of tiles made higher for the page of twelve columns). A head takes its row:
    panels side by side come one under the other. The map at the top right stays there while that leaves a head its
    least width: the heads that start beside it take the columns it leaves. How wide a head is never comes from how
    high it is: what it holds would need other rows at that width, then other columns, and so on. Not kept: the page
    of twelve columns is the one the user sets.

    A page FilterMate laid out (the one that gives ``rows``) has no tile a step lower than the one at its left over a
    hole, panel by panel as in ``arranged``, nor one that changes column for a line more beside it (``stood``); the
    tiles of one the user set land where they did."""
    columns = max(1, int(columns))
    cells = {name: _within(cell, COLUMNS) for name, cell in items.items()}
    named = [name for name in names if name in cells] if names is not None else by_panel(cells)
    named = list(dict.fromkeys([*named, *reading(cells)]))
    floor = [0] * columns
    starts = [0] * columns  # in each column, the row its lowest tile starts at
    out: Items = {}

    def rows_high(name: str) -> int:
        return (rows or {}).get(name, cells[name][3])

    def put(name: str, x: int, y: int, wide: int) -> Tuple[int, int]:
        high = rows_high(name)
        out[name] = (x, y, wide, high)
        floor[x:x + wide], starts[x:x + wide] = [y + high] * wide, [y] * wide
        return y, x

    def share(name: str) -> int:
        return max(min(LEAST_NARROW, columns), min(columns, -(-cells[name][2] * columns // COLUMNS)))

    edge = columns  # the columns beside the map, while there is one beside
    if MAP in cells and cells[MAP][1] == 0 and cells[MAP][0] + cells[MAP][2] == COLUMNS and panel_of(named[0]):
        left = columns - share(MAP)
        if left >= min(columns, least_of(HEAD)[0]):
            put(MAP, left, 0, share(MAP))
            edge = left
    last = (-1, -1)

    def lay(panel: Sequence[str], straight: bool) -> bool:
        """The tiles of a panel, its head first. Whether one would stand a step lower than the tile at its left, over a
        hole (``_under_step``); ``straight``: it goes to the left of the page."""
        nonlocal edge, last
        stepped = False
        for index, name in enumerate(panel):
            if panel_of(name):
                if edge < columns and max(floor[:edge]) >= floor[edge]:
                    edge = columns  # under the map
                last = put(name, 0, max(floor[:edge]), edge)
                continue
            wide = share(name)
            place = _soonest(floor, wide, last)
            there = _stands(floor, stood, name, wide, last, place)
            place = there or place
            following = share(panel[index + 1]) if index + 1 < len(panel) else 0
            under = _under_step(floor, starts, last, place, (wide, rows_high(name)), following,
                                2 * LOW if there else LOW)
            if under is not None:
                stepped = True
                place = under if straight else place
            last = put(name, place[1], place[0], wide)
            if place[1] + wide > edge:
                edge = columns
        return stepped

    def ended() -> int:
        """What the head of the next panel is as wide as: beside the map or under it."""
        return columns if edge == columns or max(floor[:edge]) >= floor[edge] else edge

    panels: List[List[str]] = []
    for name in named:
        if name in out:
            continue
        if not panels or panel_of(name):
            panels.append([])
        panels[-1].append(name)
    for panel in panels:
        before = floor[:], starts[:], edge, last
        if not lay(panel, False) or rows is None:
            continue
        plain, foot, then = {name: out[name] for name in panel}, rows_of({name: out[name] for name in panel}), ended()
        after = floor[:], starts[:], edge, last
        floor[:], starts[:], edge, last = before
        lay(panel, True)
        if rows_of({name: out[name] for name in panel}) - foot > LOW or ended() != then:
            out.update(plain)
            floor[:], starts[:], edge, last = after
    page = settled(out, None, columns)
    return {name: page[name] for name in named}


def shown(items: Mapping[str, Cell], columns: int, names: Optional[Iterable[str]] = None,
          rows: Optional[Mapping[str, int]] = None, stood: Optional[Items] = None) -> Items:
    """The tiles as a page of ``columns`` columns shows them (``columns_for``), in the order they are read; ``stood``:
    as it showed them the last time (``steady``)."""
    if columns < COLUMNS:
        return steady(lambda before: flowed(items, columns, names, rows, before), stood)
    named = [name for name in names if name in items] if names is not None else by_panel(items)
    return {name: items[name] for name in dict.fromkeys([*named, *reading(items)])}


# --- what a project keeps ----------------------------------------------------------------------------------------

def renamed(items: Mapping[str, Cell], old: str, new: str) -> Items:
    """``items`` with the tile ``old`` under the name ``new``: a widget moved to another panel takes a new id
    (core/modules/model.moved_row) and keeps its tile. As it is when ``old`` has no tile or ``new`` has one."""
    if old not in items or new in items or old == new:
        return dict(items)
    return {new if name == old else name: cell for name, cell in items.items()}


def pruned(items: Mapping[str, Cell], known: Iterable[str], columns: int = COLUMNS) -> Items:
    """``items`` without the tiles ``known`` does not name (a widget removed, a panel back in the dock, the map
    hidden); those under them come up."""
    names = set(known)
    return settled({name: cell for name, cell in items.items() if name in names}, None, columns)


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and abs(value) <= MOST_NUMBER


def read(value: object) -> Items:
    """The tiles a project keeps (``{"columns": 12, "items": {name: [column, row, wide, high]}}``), well formed and
    none on another; {} when it keeps none, and the page is laid out as with nothing set. A tile that is wrong is
    left out; tiles kept for another count of columns take the same share of the twelve."""
    if not isinstance(value, dict) or not isinstance(value.get("items"), dict):
        return {}
    kept = value.get("columns", COLUMNS)
    if not isinstance(kept, int) or isinstance(kept, bool) or not 1 <= kept <= MOST_COLUMNS:
        return {}
    cells: Items = {}
    for name, cell in islice(value["items"].items(), MOST_ITEMS):
        if not (isinstance(name, str) and 0 < len(name) <= 256):
            continue
        if not (isinstance(cell, (list, tuple)) and len(cell) == 4 and all(_whole(part) for part in cell)):
            continue
        x, y, wide, high = cell
        if x < 0 or y < 0 or wide < 1 or high < 1 or x >= kept:
            continue
        wide = min(wide, kept - x)
        if kept != COLUMNS:
            left, right = x * COLUMNS // kept, -(-(x + wide) * COLUMNS // kept)
            x, wide = left, max(1, right - left)
        cells[name] = (x, y, wide, min(high, MOST_HIGH))
    return settled(cells)


def written(items: Mapping[str, Cell]) -> Dict[str, object]:
    """What a project keeps of the tiles; {} for none."""
    if not items:
        return {}
    return {"columns": COLUMNS, "items": {name: list(items[name]) for name in sorted(items)}}


def clean(value: object) -> Dict[str, object]:
    """``grid`` of the window as a project may keep it (core/modules/panel_layout.py)."""
    return written(read(value))
