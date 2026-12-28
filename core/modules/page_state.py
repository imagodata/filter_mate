# -*- coding: utf-8 -*-
"""The dashboard page of the panels window as the agent sets it, keeps it under a name and takes it back
(set_module, ``dashboard``). Independent of QGIS and Qt.

What « Placement ▸ Dashboard » and « Edit the page » set by hand, the agent asks here in the words the page keeps: a
tile is a column, a row, columns wide and rows high (core/modules/window_grid.py), the map is one of them. The page
arranges its tiles itself, none on another and none with room above it: what was asked and what it gives are compared
(``missed``), never taken for the same.

A state (``SectionPanels.places``) says where the custom panels are and how the window shows them::

    {"page": [keys of the panels of the window], "apart": [[keys of a panel of QGIS], ...], "layout": "grid",
     "grid": {...}, "zones": {...}, "map": {...}, "tab": "dashboard", "saved": {name: page}}

A panel in neither is in the dock. ``taken_back`` is the Undo of a turn, and its Redo: what still stands as the turn
left it goes back, what the user moved since stays where they put it. A page under a name is the same without what is
apart nor the tab in view (``PAGE_PARTS``), kept in an entry of its own of the project (adapters/modules/pages_store.py):
the page has one arrangement at a time, and core/domain/layout_presets.py arranges the whole dock. It follows the
panels as the page of the window does (``forgotten``, ``followed``).
"""
from __future__ import annotations

import json
import unicodedata
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import model, window_grid as grid
from .errors import WidgetError
from .panels_window import MAP, clean_adjustments, clean_map, followed as zones_followed, forgotten as zones_forgotten, \
    layout_of

VERSION = 1
MAX_PAGES, MAX_NAME = 12, 24  # the pages a project keeps under a name; their names as long as that of a panel
PAGE_PARTS = ("page", "layout", "grid", "zones", "map")
PAGE, APART, DOCK = "page", "apart", "dock"
DASHBOARD, RELATIONS = "dashboard", "relations"  # the tabs of the window (ui/layout/panels_window.py)
NAMING = ("use", "forget", "rename", "save")  # what is asked of a page by its name
ASKED = ("on", "tiles", MAP, "show", *NAMING)
# The most each part of a cell can be: the page has twelve columns, a tile stops at MOST_HIGH rows
_MOST = {"column": grid.COLUMNS - 1, "row": 1000, "wide": grid.COLUMNS, "high": grid.MOST_HIGH}
_LEAST = {"column": 0, "row": 0, "wide": 1, "high": 1}

ASK_ONE = "dashboard takes " + ", ".join(ASKED) + ": give one at least."
NAME_REFUSED = "dashboard.{key} takes the name of a page: a text on one line, {most} characters at most."
CELL_REFUSED = ("a tile takes column (0 to 11), row (from 0), wide (1 to 12 columns) and high (1 to 100 rows, of "
                "{pixels} pixels), whole numbers, one at least: {name} does not.")
PAGES_FULL = "A project keeps {most} dashboard pages at most: save under one of these names to replace it: {names}."


# --- what the agent asks -------------------------------------------------------------------------------------------

def _whole(value: Any) -> Any:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _tile_of(name: Any, modules: Sequence[Mapping[str, Any]]) -> str:
    """The tile of the page the agent names: a widget (m1.w2), a panel for its head (m1), the map."""
    if name == MAP:
        return MAP
    for module in modules:
        if name == module["id"]:
            return grid.head_of(model.section_key(module["id"]))
        if any(name == row["id"] for row in model.widget_rows(module["rows"])):
            return name
    raise WidgetError(f"No tile {name!r}: tiles are named by the id of a widget (m1.w2), of a panel for its head (m1), "
                      f"or {MAP}.")


def _name_of(key: str, value: Any) -> str:
    """The name of a page as it is kept: the model reads it again, on one line (a space of any width is a space).

    Raises:
        WidgetError: ``NAME_REFUSED``.
    """
    name = "".join(" " if unicodedata.category(char) == "Zs" else char for char in value).strip() \
        if isinstance(value, str) else ""
    if not _is_name(name):
        raise WidgetError(NAME_REFUSED.format(key=key, most=MAX_NAME))
    return name


def _is_name(name: Any) -> bool:
    return isinstance(name, str) and 0 < len(name) <= MAX_NAME and name.isprintable()


def told_tile(name: str) -> str:
    """The tile ``name`` of the page as the agent names it (``_tile_of``)."""
    return grid.panel_of(name)[len("module_"):] or name


def asked(value: Any, modules: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """``dashboard`` of set_module, checked before anything is changed: its tiles under the names of the page.

    Raises:
        WidgetError: What is not of ``ASKED`` or not what it must be, named.
    """
    given = {key: said for key, said in value.items() if said is not None} if isinstance(value, dict) else {}
    if not given or set(given) - set(ASKED):
        raise WidgetError(ASK_ONE)
    for key in ("on", MAP):
        if key in given and not isinstance(given[key], bool):
            raise WidgetError(f"dashboard.{key} is true or false.")
    if "show" in given and given["show"] not in (DASHBOARD, RELATIONS):
        raise WidgetError(f"dashboard.show is {DASHBOARD} or {RELATIONS}, the tabs of the panels window.")
    for key in ("use", "forget", "save"):
        if key in given:
            given[key] = _name_of(key, given[key])
    if "rename" in given:
        if not isinstance(given["rename"], dict) or len(given["rename"]) != 1:
            raise WidgetError("dashboard.rename is an object: {\"the name it has\": \"the new one\"}.")
        given["rename"] = {_name_of("rename", old): _name_of("rename", new) for old, new in given["rename"].items()}
    if "tiles" in given:
        if not isinstance(given["tiles"], dict) or not given["tiles"]:
            raise WidgetError("dashboard.tiles is an object: {\"m1.w2\": {\"column\": 0, \"row\": 2, \"wide\": 6, "
                              "\"high\": 10}}.")
        tiles = {}
        for name, cell in given["tiles"].items():
            cell = {part: _whole(number) for part, number in cell.items()} if isinstance(cell, dict) else {}
            if not cell or any(part not in grid.CELL or isinstance(number, bool) or not isinstance(number, int)
                               or not _LEAST[part] <= number <= _MOST[part] for part, number in cell.items()):
                raise WidgetError(CELL_REFUSED.format(name=name, pixels=grid.ROW))
            tiles[_tile_of(name, modules)] = cell
        given["tiles"] = tiles
    return given


def missed(wanted: Mapping[str, Mapping[str, int]], cells: Mapping[str, grid.Cell]) -> List[str]:
    """What the page gives otherwise than ``wanted`` asked, of the tiles it shows: « m1.w2 (row 0 asked, 2) »."""
    out = []
    for name, cell in wanted.items():
        if name not in cells:
            continue
        got = dict(zip(grid.CELL, cells[name]))
        parts = [f"{part} {number} asked, {got[part]}" for part, number in cell.items() if got[part] != number]
        if parts:
            out.append(f"{told_tile(name)} ({'; '.join(parts)})")
    return out


# --- pages under a name --------------------------------------------------------------------------------------------

def _named(pages: Iterable[str], name: str) -> Optional[str]:
    return next((kept for kept in pages if kept.casefold() == name.casefold()), None)


def kept_name(pages: Iterable[str], name: str) -> str:
    """The name of the page kept under ``name``, whatever its case.

    Raises:
        WidgetError: None is, with the names there are.
    """
    kept = _named(pages, name)
    if kept is None:
        raise WidgetError(f"No dashboard page is kept under {name!r} in this project: " + (
            ", ".join(pages) + "." if pages else "it keeps none."))
    return kept


def with_page(pages: Mapping[str, Dict[str, Any]], name: str, state: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """``pages`` with the page of ``state`` under ``name``, in the place of the one of that name.

    Raises:
        WidgetError: ``PAGES_FULL``.
    """
    kept = _named(pages, name)
    if kept is None and len(pages) >= MAX_PAGES:
        raise WidgetError(PAGES_FULL.format(most=MAX_PAGES, names=", ".join(pages)))
    page = {part: state[part] for part in PAGE_PARTS if part in state}
    if kept is None:
        return {**pages, name: page}
    return {name if other == kept else other: page if other == kept else value for other, value in pages.items()}


def kept_as_asked(pages: Mapping[str, Dict[str, Any]], wanted: Mapping[str, Any], state: Mapping[str, Any]
                  ) -> Tuple[Dict[str, Dict[str, Any]], str]:
    """``(pages, the name the page saved replaced, "" for none)`` once ``forget``, ``rename`` then ``save`` of ``wanted``
    (``asked``) are done, the page of ``state`` being the one saved.

    Raises:
        WidgetError: A page that is not kept, a name another page has, ``PAGES_FULL``.
    """
    out = dict(pages)
    if "forget" in wanted:
        out.pop(kept_name(out, wanted["forget"]))
    for old, new in wanted.get("rename", {}).items():
        kept, there = kept_name(out, old), _named(out, new)
        if there not in (None, kept):
            raise WidgetError(f"A dashboard page is kept under {there!r} already.")
        out = {new if name == kept else name: page for name, page in out.items()}
    if "save" not in wanted:
        return out, ""
    return with_page(out, wanted["save"], state), _named(out, wanted["save"]) or ""


def forgotten(pages: Mapping[str, Dict[str, Any]], keys: Collection[str], rows: Collection[str] = ()
              ) -> Dict[str, Dict[str, Any]]:
    """``pages`` without the panels ``keys`` nor the widgets ``rows``, deleted, or made anew under the name of one
    deleted, which inherits no tile (``SectionPanels.forget_panels``)."""
    gone = set(rows) | {grid.head_of(key) for key in keys}
    owners = tuple(key[len("module_"):] + "." for key in keys)  # the widgets of a panel bear its id

    def left(page: Dict[str, Any]) -> Dict[str, Any]:
        tiles = grid.read(page["grid"])
        lost = [name for name in tiles if name in gone or name.startswith(owners)]
        return {**page, "page": [key for key in page["page"] if key not in keys],
                "grid": grid.written({name: cell for name, cell in tiles.items() if name not in lost}),
                "zones": zones_forgotten(page["zones"], list(keys), [*rows, *lost])}
    return {name: left(page) for name, page in pages.items()}


def followed(pages: Mapping[str, Dict[str, Any]], moved: Mapping[str, str]) -> Dict[str, Dict[str, Any]]:
    """``pages`` with the tiles of the widgets ``moved`` to another panel (``{id before: id now}``) under their new ids,
    as the page of the window (``SectionPanels.follow_rows``): what was kept under one of these is not inherited."""
    def under(page: Dict[str, Any]) -> Dict[str, Any]:
        tiles = {name: cell for name, cell in grid.read(page["grid"]).items() if name not in moved.values()}
        for old, new in moved.items():
            tiles = grid.renamed(tiles, old, new)
        return {**page, "grid": grid.written(tiles), "zones": zones_followed(page["zones"], dict(moved))}
    return {name: under(page) for name, page in pages.items()}


def recalled(now: Mapping[str, Any], page: Mapping[str, Any], present: Collection[str]) -> Dict[str, Any]:
    """The state once the page kept is shown in the place of the one of ``now``, its tab in view: its panels the project
    still has (``present``), out of the panel of QGIS they were in; those of the page of now go back to the dock."""
    members = [key for key in page["page"] if key in present]
    apart = [[key for key in group if key not in members] for group in now["apart"]]
    return {**now, **page, "tab": DASHBOARD, "page": members, "apart": [group for group in apart if group]}


def _clean_page(value: Any) -> Dict[str, Any]:
    value = value if isinstance(value, dict) else {}
    members = value.get("page") if isinstance(value.get("page"), list) else []
    return {"page": list(dict.fromkeys(key for key in members[:model.MAX_MODULES] if isinstance(key, str))),
            "layout": layout_of(value.get("layout")), "grid": grid.clean(value.get("grid")),
            "zones": clean_adjustments(value.get("zones")), "map": clean_map(value.get("map"))}


def read_pages(text: Any) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """``({name: page}, the version of the entry)`` as the project keeps them (``dump_pages``); what cannot be read is
    left out."""
    try:
        value = json.loads(text) if isinstance(text, str) and text else {}
    except ValueError:
        value = {}
    version = value.get("version") if isinstance(value, dict) else None
    if not isinstance(version, int) or isinstance(version, bool):
        return {}, 0
    pages = value.get("pages") if version <= VERSION and isinstance(value.get("pages"), dict) else {}
    return {name: _clean_page(page) for name, page in list(pages.items())[:MAX_PAGES]
            if _is_name(name)}, version


def dump_pages(pages: Mapping[str, Dict[str, Any]]) -> str:
    return json.dumps({"version": VERSION, "pages": dict(pages)}, ensure_ascii=False)


# --- a turn taken back ---------------------------------------------------------------------------------------------

def place_of(state: Mapping[str, Any], key: str) -> str:
    """Where the panel ``key`` is: on the page, in a panel of QGIS, else in the dock (one gone is in none: it comes
    back there)."""
    if key in state["page"]:
        return PAGE
    return APART if any(key in group for group in state["apart"]) else DOCK


def _put(state: Dict[str, Any], key: str, wanted: Mapping[str, Any]) -> None:
    """``key`` where it is in ``wanted``: at its rank on the page, with those of its group that are apart."""
    state["page"] = [other for other in state["page"] if other != key]
    state["apart"] = [group for group in ([other for other in group if other != key] for group in state["apart"])
                      if group]
    if key in wanted["page"]:
        before = wanted["page"][:wanted["page"].index(key)]
        rank = max((state["page"].index(other) + 1 for other in before if other in state["page"]), default=0)
        state["page"].insert(rank, key)
        return
    mates = next((group for group in wanted["apart"] if key in group), None)
    if mates is None:
        return
    group = next((group for group in state["apart"] if any(mate in group for mate in mates)), None)
    if group is None:
        state["apart"].append([key])
    else:
        before = mates[:mates.index(key)]
        group.insert(max((group.index(other) + 1 for other in before if other in group), default=0), key)


def _tiles_back(now: Any, left: Any, wanted: Any) -> Optional[Dict[str, Any]]:
    """The tiles of the page as ``wanted`` has them, with those come since; None when the user set some since the turn
    ``left`` them. A widget made or removed since moves the others by itself, not the user: those the two pages have
    are compared, with nothing else on them. A page that was to arrange itself again keeps no tile: with some come
    since, which the user may have placed, it stays as it is."""
    here, was, to = (grid.read(value) for value in (now, left, wanted))
    both = set(here) & set(was)
    if bool(here) != bool(was) or grid.pruned(here, both) != grid.pruned(was, both):
        return None
    since = {name: cell for name, cell in here.items() if name not in was and name not in to}
    if since and not to:
        return None
    return grid.written(grid.settled({**to, **since})) if to else {}


def taken_back(now: Mapping[str, Any], changes: Iterable[Tuple[Mapping[str, Any], Mapping[str, Any]]],
               stayed: Collection[str] = ()) -> Tuple[Dict[str, Any], List[str], bool]:
    """The state once ``changes`` are undone, or made again.

    Args:
        now: The state as it is.
        changes: ``(as the turn left it, as wanted)`` of each change, the first one to take back first.
        stayed: The panels left as the user has them, whatever they made of them: they stay where they are too, and
            are said already.

    Returns:
        (the state, the panels that stay where the user put them since, whether something of the page does).
    """
    state = {**now, "page": list(now["page"]), "apart": [list(group) for group in now["apart"]],
             "saved": dict(now.get("saved") or {})}
    moved: List[str] = []
    page_left = False
    for left, wanted in changes:
        as_left = state["page"] == left["page"]
        keys = [key for where in (wanted, left) for key in (*where["page"], *(k for g in where["apart"] for k in g))]
        for key in dict.fromkeys(keys):
            was, to, here = (place_of(place, key) for place in (left, wanted, state))
            if was == to or here == to or key in stayed:
                continue
            if here == was:
                _put(state, key, wanted)
            elif key not in moved:
                moved.append(key)
        if as_left and set(state["page"]) == set(wanted["page"]):
            state["page"] = list(wanted["page"])  # its order too: another page was shown in its place
        if left["grid"] != wanted["grid"] and state["grid"] != wanted["grid"]:
            tiles = _tiles_back(state["grid"], left["grid"], wanted["grid"])
            page_left = page_left or tiles is None
            state["grid"] = state["grid"] if tiles is None else tiles
        for part in ("layout", "zones", "map"):
            if left[part] != wanted[part] and state[part] != wanted[part]:
                if state[part] == left[part]:
                    state[part] = wanted[part]
                else:
                    page_left = True
        if state["tab"] == left["tab"]:  # another one in view since is no part of the page: nothing is said of it
            state["tab"] = wanted["tab"]
        was_saved, to_save = left.get("saved") or {}, wanted.get("saved") or {}
        for name in dict.fromkeys((*was_saved, *to_save)):
            was, to, here = was_saved.get(name), to_save.get(name), state["saved"].get(name)
            if was == to or here == to:
                continue
            if here != was:
                page_left = True
            elif to is None:
                del state["saved"][name]
            else:
                state["saved"][name] = to
        if set(state["saved"]) == set(to_save):
            state["saved"] = {name: state["saved"][name] for name in to_save}  # in the order they were kept
    return state, moved, page_left
