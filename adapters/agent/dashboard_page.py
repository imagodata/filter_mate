# -*- coding: utf-8 -*-
"""``dashboard`` of set_module: a panel sent to the dashboard page of the panels window or brought back, the tiles of
that page placed and sized, its map, the map of the relations in its place, the page kept under a name
(core/modules/page_state.py).

What the user does by « Placement ▸ Dashboard » and « Edit the page », through the same window
(``SectionPanels``, ui/layout/section_panels.py). What cannot be done there now is told, never failed nor passed over:
the rest of the call is done, and the answer says the page as it is (``told``)."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...core.modules import duos, model, page_state, relations_map, window_grid as grid
from ...core.modules.errors import WidgetError
from ...core.modules.panels_window import COLUMNS as IN_COLUMNS, GRID, MAP
from ..modules import pages_store

logger = logging.getLogger("FilterMate.agent")

NO_WINDOW = "The panels window cannot open here: the dashboard page is as it was."
STAYS = ("{names} stays in the dock: the panels window cannot open here, or the dock would be left without a section.")
IN_WINDOW = "{names} stays where it is: the dock did not take it back."
MATE_STAYS = "It opens with {title} ({id}), which stays in the dock."
EMPTY = "No panel is on the dashboard page: there is no window to show, no map, no tile and no page to keep."
UNPLACED = "No tile was placed: the page does not show its tiles now."
IN_COLUMNS_NOW = "A panel of the window holds a widget of FilterMate itself, which shows in columns only."
NOT_SHOWN = "The panels window is closed with the dock: this shows once the dock is open again."
PAGE_AGAIN = "The panels window showed columns: it shows its page again."
COLUMNS_KEPT = "The panels window shows its panels in columns, as the user chose; it shows its page once tiles are set."
NO_TILE = "Not on the page, so not placed: {names} (its panel is in the dock, or the map is hidden)."
ELSEWHERE = ("The page arranges its tiles itself, none on another and none with room above it; not as asked: {tiles}.")
NARROW = "The panels window is too narrow for its twelve columns: it shows these tiles in {columns} until it is widened."
NO_MAP = "QGIS could not make the map of the panels window: it is not shown."
GONE = "Of the panels of this page, {count} left the project."
REPLACED = "The page {name!r} kept before was replaced."
NOT_SAVED = "The pages kept under a name are as they were: the project refused to write them."
NEWER = "The pages of this project were kept by a newer FilterMate: this version neither reads nor changes them."


def _panels(dock: Any) -> Any:
    panels = getattr(dock, "_fm_panels", None)
    return panels if callable(getattr(type(panels), "put_places", None)) else None


def shown(dock: Any) -> Tuple[str, ...]:
    """The ids of the custom panels on the page."""
    panels = _panels(dock)
    return tuple(key[len("module_"):] for key in panels.windowed()) if panels is not None else ()


def told(dock: Any, tiles: bool = True, relations: bool = False) -> Dict[str, Any]:
    """The page as it is, for the model: its panels, its map shown or not, with ``tiles`` its tiles as ``[column, row,
    columns wide, rows high]`` in the order they are read, the pages kept under a name; what the map of the relations
    shows, asked for (``relations``) or in view in its place. {} with nothing to say of it."""
    panels, saved = _panels(dock), list(pages_store.read_pages())
    out: Dict[str, Any] = {"saved": saved} if saved else {}
    if panels is None:
        return out
    places = panels.places()
    if places["page"] and places["tab"] == page_state.RELATIONS:
        out["show"], relations = page_state.RELATIONS, True
    if relations:
        out["relations"] = _relations(dock)
    if not places["page"]:
        return out
    out.update(panels=list(shown(dock)), map=bool(places["map"].get("shown")))
    cells = panels.page_cells()
    if cells is None:
        return dict(out, layout=IN_COLUMNS)
    return dict(out, tiles={page_state.told_tile(name): list(cells[name]) for name in grid.reading(cells)}) \
        if tiles else out


def _relations(dock: Any) -> Dict[str, Any]:
    """What the tab Relations draws (ui/layout/relations_view.py ``read_project``), in facts."""
    from ...ui.layout.relations_view import read_project
    try:
        found = read_project(dock)
        return relations_map.facts(*found[:2]) if found is not None else {}
    except Exception:  # noqa: BLE001 - the page is set by now: it never fails the call
        logger.warning("The relations of the panels were not read", exc_info=True)
        return {"unread": True}


def checked(value: Any, modules: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """``dashboard`` as the page takes it, checked before anything is changed.

    Raises:
        WidgetError: What is asked is no option of the page, or a page of a name the project does not keep, or one more
            than it keeps.
    """
    wanted, pages = page_state.asked(value, modules), pages_store.read_pages()
    if set(wanted) & set(page_state.NAMING) and not pages_store.writable():
        raise WidgetError(NEWER)
    if "use" in wanted:
        page = pages[page_state.kept_name(pages, wanted["use"])]
        if not {model.section_key(module["id"]) for module in modules} & set(page["page"]):
            raise WidgetError(f"The panels of the page {wanted['use']!r} all left the project.")
    page_state.kept_as_asked(pages, wanted, {})
    return wanted


def _use(panels: Any, modules: Sequence[Mapping[str, Any]], name: str) -> List[str]:
    if not panels.windowed() and not panels.can_open_window():
        return [NO_WINDOW]
    pages = pages_store.read_pages()
    page = pages[page_state.kept_name(pages, name)]
    titles = {model.section_key(module["id"]): f"{module['title']} ({module['id']})" for module in modules}
    left = panels.put_places(page_state.recalled(panels.places(), page, titles))
    gone = sum(1 for key in page["page"] if key not in titles)
    return ([STAYS.format(names=", ".join(titles[key] for key in left))] if left else []) + (
        [GONE.format(count=gone)] if gone else []) + (
        [NO_MAP] if page["map"].get("shown") and panels.windowed() and not _map_shown(panels) else [])


def _map_shown(panels: Any) -> bool:
    return bool(panels.places()["map"].get("shown"))


def _on(panels: Any, modules: Sequence[Mapping[str, Any]], module_id: str, on: bool) -> List[str]:
    by_id = {module["id"]: module for module in modules}
    if not panels.put_on_page(model.section_key(module_id), on):
        return [(STAYS if on else IN_WINDOW).format(names=f"{by_id[module_id]['title']} ({module_id})")]
    if not on:
        return []
    mate = by_id.get(duos.both_ways(model.duos(modules)).get(module_id))
    away = mate is not None and not panels.in_window(model.section_key(mate["id"]))
    return [MATE_STAYS.format(title=mate["title"], id=mate["id"])] if away else []


def _place(panels: Any, tiles: Mapping[str, Mapping[str, int]]) -> List[str]:
    before = panels.places()["layout"]
    panels.set_page(layout=GRID)
    if not panels.page_in_view():
        if before != GRID:
            panels.set_page(layout=before)
        return [UNPLACED] + ([IN_COLUMNS_NOW] if panels.window_in_view() else [])
    panels.set_page(tiles=tiles)
    cells = panels.page_cells() or {}
    absent = [page_state.told_tile(name) for name in tiles if name not in cells]
    elsewhere = page_state.missed(tiles, cells)
    columns = panels.page_columns()
    return ([PAGE_AGAIN] if before != GRID else []) + (
        [NO_TILE.format(names=", ".join(absent))] if absent else []) + (
        [ELSEWHERE.format(tiles=", ".join(elsewhere))] if elsewhere else []) + (
        [NARROW.format(columns=columns)] if columns < grid.COLUMNS else [])


def set_page(dock: Any, modules: Sequence[Mapping[str, Any]], module_id: str, wanted: Mapping[str, Any]) -> List[str]:
    """What ``wanted`` (``checked``) asks of the page, for the panel ``module_id``: the page recalled, the panel put on it
    or taken off, the map, the tiles, the tab in view, then the pages forgotten, renamed and kept. The words for the
    model of what is not as asked."""
    panels = _panels(dock)
    if panels is None:
        return [NO_WINDOW]
    said = _use(panels, modules, wanted["use"]) if "use" in wanted else []
    if "on" in wanted:
        said += _on(panels, modules, module_id, wanted["on"])
    if panels.windowed():
        said += _shown_as(panels, wanted)
    elif set(wanted) & {MAP, "tiles", "show", "save"}:
        said.append(EMPTY)
        wanted = {key: value for key, value in wanted.items() if key != "save"}
    if not set(wanted) & {"forget", "rename", "save"}:
        return said
    pages, replaced = page_state.kept_as_asked(pages_store.read_pages(), wanted, panels.places())
    if not pages_store.write_pages(pages):
        return said + [NOT_SAVED]
    return said + ([REPLACED.format(name=replaced)] if replaced else [])


def _shown_as(panels: Any, wanted: Mapping[str, Any]) -> List[str]:
    """The map, the tiles and the tab ``wanted`` asks of a page that holds a panel."""
    said: List[str] = []
    if MAP in wanted:
        panels.set_page(map_shown=wanted[MAP])
        if _map_shown(panels) is not wanted[MAP]:
            said.append(NO_MAP)
    if "tiles" in wanted:
        said += _place(panels, wanted["tiles"])
    elif wanted.get("on") and panels.places()["layout"] == IN_COLUMNS:
        said.append(COLUMNS_KEPT)
    if "show" in wanted:
        panels.set_page(tab=wanted["show"])
    asked = wanted.get("on") or set(wanted) & {"use", MAP, "tiles", "show"}
    return said + ([NOT_SHOWN] if asked and not panels.window_in_view() else [])


def state(dock: Any) -> Optional[Dict[str, Any]]:
    """Where the panels are, the page and the pages kept, as a turn of the agent keeps them before and after its calls
    (``turn_effects``); None without a dock that has them."""
    panels = _panels(dock)
    return None if panels is None else dict(panels.places(), saved=pages_store.read_pages())


def put_back(dock: Any, wanted: Mapping[str, Any]) -> bool:
    """The state ``wanted`` (``page_state.taken_back``): whether every panel went where it says, the page shows as it
    says and the pages are kept."""
    panels = _panels(dock)
    if panels is None:
        return False
    now, left = panels.places(), []
    if any(now[part] != wanted[part] for part in now):
        left = panels.put_places(dict(wanted))
        now = panels.places()
    there = not left and all(now[part] == wanted[part] for part in ("page", "layout")) and (
        bool(now["map"].get("shown")) == bool(wanted["map"].get("shown")))
    saved = pages_store.read_pages()
    kept = saved == wanted["saved"] and list(saved) == list(wanted["saved"])
    return (kept or pages_store.write_pages(dict(wanted["saved"]))) and there
