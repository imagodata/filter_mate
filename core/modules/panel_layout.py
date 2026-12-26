"""Project-owned visual placement. Moving a row never changes its functional owner."""
from __future__ import annotations

import copy
import json
from typing import Any, Container, Dict, Iterable, Mapping, Optional, Sequence, Tuple

VERSION = 1
MAX_ITEMS = 512
MAX_TEXT = 256
MAX_PIXELS = 1000000  # a coordinate or a width of the panels window
_EXPLORING_KINDS = ("vector", "raster", "point_cloud")


class LayoutError(ValueError):
    """An invalid or unsupported visual layout."""


def _names(value: Any) -> list:
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(item for item in value[:MAX_ITEMS]
                             if isinstance(item, str) and 0 < len(item) <= MAX_TEXT))


def empty() -> dict:
    return {"rails": {"top": [], "bottom": []}, "panels": [], "rows": {}}


def clean(value: Any) -> dict:
    """Keep well-formed placements, unknown names included, at most once per group."""
    out = empty()
    if not isinstance(value, dict):
        return out
    rails = value.get("rails", {})
    seen = set()
    for zone in ("top", "bottom"):
        names = _names(rails.get(zone)) if isinstance(rails, dict) else []
        out["rails"][zone] = [name for name in names if name not in seen]
        seen.update(out["rails"][zone])
    panels = value.get("panels", [])
    seen = set()
    for group in panels[:MAX_ITEMS] if isinstance(panels, list) else []:
        names = [name for name in _names(group) if name not in seen]
        if names:
            out["panels"].append(names)
            seen.update(names)
    rows = value.get("rows", {})
    seen = set()
    if isinstance(rows, dict):
        for host, names in list(rows.items())[:MAX_ITEMS]:
            if not isinstance(host, str) or not 0 < len(host) <= MAX_TEXT:
                continue
            out["rows"][host] = [name for name in _names(names) if name not in seen]
            seen.update(out["rows"][host])
    exploring = value.get("exploring")
    if isinstance(exploring, dict):
        out["exploring"] = {}
        for kind, settings in exploring.items():
            if kind in _EXPLORING_KINDS and isinstance(settings, dict):
                entry = {"order": _names(settings.get("order"))}
                for key in ("hidden", "shortcuts"):
                    if key in settings:
                        entry[key] = _names(settings[key])
                out["exploring"][kind] = entry
    groups = value.get("groups")
    if isinstance(groups, dict):
        out["groups"] = {kind: _names(groups[kind]) for kind in _EXPLORING_KINDS if kind in groups}
    window = _window(value.get("window"), {name for names in out["panels"] for name in names})
    if window is not None:
        out["window"] = window
    return out


def _pixels(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int) or abs(value) > MAX_PIXELS:
        return None
    return value


def _window(value: Any, in_panels: set) -> Optional[dict]:
    """The panels window (core/modules/panels_window.py): the panels it holds in their order, not one that is in a
    panel of QGIS too; the width of each column (none when they cannot be told apart); where it stands, sized
    by the user or not, maximized or full screen; in columns or on its page (the grid), and the tiles of that page; its
    map shown or not, and its width. None when there is nothing of it to read."""
    if not isinstance(value, dict):
        return None
    raw = value.get("members")
    names = [name for name in raw[:MAX_ITEMS]] if isinstance(raw, (list, tuple)) else []
    sizes = value.get("sizes")
    widths = [_pixels(size) for size in sizes] if isinstance(sizes, (list, tuple)) and len(sizes) == len(names) else []
    members, kept = [], []
    for index, name in enumerate(names):
        if isinstance(name, str) and 0 < len(name) <= MAX_TEXT and name not in members and name not in in_panels:
            members.append(name)
            kept.append(widths[index] if widths else None)
    out = {"members": members, "sizes": kept if kept and all(size is not None and size >= 0 for size in kept) else []}
    geometry = value.get("geometry")
    if isinstance(geometry, (list, tuple)) and len(geometry) == 4:
        rect = [_pixels(item) for item in geometry]
        if all(item is not None for item in rect) and rect[2] > 0 and rect[3] > 0:
            out["geometry"] = rect
            if isinstance(value.get("sized"), bool):  # by the user or not; absent: by a version that did not say
                out["sized"] = value["sized"]
    for flag in ("maximized", "full_screen"):
        out[flag] = value.get(flag) is True
    from .panels_window import clean_adjustments, clean_map, layout_of
    if value.get("layout") in ("columns", "zones", "grid"):  # the grid when absent, and for zones (a project of before)
        out["layout"] = layout_of(value["layout"])
    zones = clean_adjustments(value.get("zones"))
    if zones:  # the order and the widths of the blocks; what the user set in zones, that the page starts from
        out["zones"] = zones
    from .window_grid import clean as clean_grid
    grid = clean_grid(value.get("grid"))
    if grid:  # the tiles of the page as the user set them; none: laid out by itself
        out["grid"] = grid
    map_state = clean_map(value.get("map"))
    if map_state:  # hidden when absent: a project of before the map, or one where the user never showed it
        out["map"] = map_state
    return out


def parse(text: str) -> Tuple[dict, int]:
    try:
        value = json.loads(text) if text else None
    except (ValueError, TypeError, RecursionError):
        return empty(), 0
    if not isinstance(value, dict):
        return empty(), 0
    version = value.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return empty(), 0
    if version > VERSION:
        return empty(), version
    return clean(value), version


def dumps(layout: Mapping[str, Any]) -> str:
    return json.dumps(dict(clean(dict(layout)), version=VERSION), ensure_ascii=False,
                      sort_keys=True, allow_nan=False)


def ordered(saved: Iterable[str], available: Iterable[str]) -> list:
    """Known placements first, new items next in their usual order."""
    usual = _names(list(available))
    remembered = _names(list(saved))
    return [key for key in remembered if key in usual] + [key for key in usual if key not in remembered]


def among(order: Sequence[str], line: Sequence[str], present: Optional[Iterable[str]] = None) -> list:
    """``order``, and each name of ``line`` it lacks after the nearest one that ``line`` has before it."""
    order, kept = list(order), None if present is None else set(present)
    for index, name in enumerate(line):
        if name not in order and (kept is None or name in kept):
            before = next((other for other in reversed(line[:index]) if other in order), None)
            order.insert(0 if before is None else order.index(before) + 1, name)
    return order


def back_in_order(here: Sequence[str], changes: Iterable[Tuple[Sequence[str], Sequence[str]]],
                  present: Sequence[str], kept: Container[str] = ()) -> list:
    """The names ``present`` in the order that changes taken back one after the other, or made again, give them.

    Args:
        here: The order until now.
        changes: ``(was, wanted)`` for each: the order it is taken for having left, and the one it goes to.
        kept: Those left as the user has them: under the freed id of another one, a change may tell where that one was.

    Where the user moved some of them since, they stay as the user put them, whatever the changes before say, and one
    that comes back stands after the one it followed. So does one that a change does not know: made by the user since,
    though under the freed id of another one, or one that stays though the change made it.
    """
    order, moved = list(here), False
    for change in changes:
        was, wanted = ([name for name in line if name not in kept] for line in change)
        known = [name for name in wanted if name in was or name not in order]
        stay = [name for name in order if name not in was or name in wanted]
        moved = moved or [name for name in order if name in was] != [name for name in was if name in order]
        order = among(stay, known) if moved else among(known, stay)
    return among(among([name for name in order if name in present], here, present), present)


def in_turn(line: Sequence[str], names: Sequence[str]) -> list:
    """``line`` with those of ``names`` in their order there, every other one where it stands."""
    turn = iter([name for name in names if name in line])
    return [next(turn) if name in names else name for name in line]


def placements(layout: Mapping[str, Any], owners: Mapping[str, Sequence[str]]) -> Dict[str, list]:
    """Resolve only present hosts/rows. An absent destination sends a row back to its owner."""
    known = {row for names in owners.values() for row in names}
    out = {host: [] for host in owners}
    seen = set()
    for host, names in layout.get("rows", {}).items():
        if host not in out:
            continue
        for name in names:
            if name in known and name not in seen:
                out[host].append(name)
                seen.add(name)
    for host, names in owners.items():
        out[host].extend(name for name in names if name not in seen)
        seen.update(names)
    return out


def moved_row(layout: Mapping[str, Any], row_id: str, host: str, index: int,
              owners: Mapping[str, Sequence[str]]) -> dict:
    if host not in owners or not any(row_id in rows for rows in owners.values()):
        raise LayoutError("The row or its destination is no longer available.")
    out = copy.deepcopy(dict(layout))
    rows = placements(out, owners)
    for names in rows.values():
        if row_id in names:
            names.remove(row_id)
    destination = rows[host]
    destination.insert(max(0, min(index, len(destination))), row_id)
    return _placed(out, rows, owners)


def _placed(out: dict, rows: Mapping[str, list], owners: Mapping[str, Sequence[str]]) -> dict:
    """``out`` keeping the rows where ``rows`` places them."""
    # Keep unrecognized future placements, so temporarily absent extensions do not lose their layout.
    known = {row for names in owners.values() for row in names}
    stored = out.setdefault("rows", {})
    for key in stored.keys() - rows.keys():
        # A present row whose old destination disappeared has already returned to its owner.
        # Its stale entry must not win duplicate removal over the new destination.
        stored[key] = [name for name in stored[key] if name not in known]
    for key, names in rows.items():
        stored[key] = names + [name for name in stored.get(key, []) if name not in known]
    return out


def with_line(layout: Mapping[str, Any], host: str, line: Sequence[str],
              owners: Mapping[str, Sequence[str]]) -> dict:
    """``layout`` with the rows it places in ``host`` in the order of ``line``: the same rows, none added or sent away.
    Only the line of ``host`` is kept: the other panels and sections stay as they are stored or not, so a row lent
    for now (``owners`` leaves it out: the source layer at the top of EXPLORING) keeps its place in its own section
    (second review of 26/12/2026: ``moved_row`` stores every line, without those rows).

    Raises:
        LayoutError: ``line`` is not the rows placed there.
    """
    out = copy.deepcopy(dict(layout))
    rows = placements(out, owners)
    if host not in rows or sorted(rows[host]) != sorted(line):
        raise LayoutError("The rows of this panel are no longer those to put in order.")
    known = {row for names in owners.values() for row in names}
    stored = out.setdefault("rows", {})
    # Keep unrecognized future placements, as ``_placed``
    stored[host] = list(line) + [name for name in stored.get(host, []) if name not in known]
    return out


def beside(line: Sequence[str], read: Sequence[str], name: str, rank: int) -> int:
    """Where ``name`` goes in ``line`` without it, to stand at ``rank`` among ``read`` without it: before the nearest
    one read after it that the line holds, else after the nearest one before it. ``read``: the widgets of a panel as
    the agent is told them; ``line``: the rows of the same panel elsewhere (in its project, or as the dock shows them,
    where a row of another panel may stand and one of its own be missing, placed elsewhere by a session)."""
    others = [other for other in read if other != name]
    rest = [other for other in line if other != name]
    rank = max(0, min(rank, len(others)))
    for other in others[rank:]:
        if other in rest:
            return rest.index(other)
    for other in reversed(others[:rank]):
        if other in rest:
            return rest.index(other) + 1
    return 0 if rank == 0 else len(rest)


def stands(now: Sequence[str], left: Sequence[str]) -> bool:
    """Whether the rows a move left as ``left`` stand so in ``now``: not moved by the user since. A row gone, or come
    since, changes nothing to that."""
    return [name for name in now if name in left] == [name for name in left if name in now]


def back_in_line(now: Sequence[str], wanted: Sequence[str]) -> Optional[list]:
    """The rows shown in a panel, ``now``, as a move taken back or made again leaves them: those of ``wanted`` in its
    order, each of the others (made or placed since) after the one it follows now. None when they are so already."""
    line = among([name for name in wanted if name in now], now)
    return None if line == list(now) else line


class History:
    """Undo of visual placement only; criteria and filter histories stay outside."""

    def __init__(self, limit: int = 50):
        self.limit = limit
        self.baseline: Optional[dict] = None
        self.undo_stack: list = []
        self.redo_stack: list = []

    def begin(self, state: dict) -> None:
        self.baseline = copy.deepcopy(state)
        self.undo_stack.clear()
        self.redo_stack.clear()

    def record(self, before: dict, after: dict) -> bool:
        if before == after:
            return False
        self.undo_stack.append(copy.deepcopy(before))
        del self.undo_stack[:-self.limit]
        self.redo_stack.clear()
        return True

    def undo(self, current: dict) -> dict:
        if not self.undo_stack:
            return copy.deepcopy(current)
        self.redo_stack.append(copy.deepcopy(current))
        return self.undo_stack.pop()

    def redo(self, current: dict) -> dict:
        if not self.redo_stack:
            return copy.deepcopy(current)
        self.undo_stack.append(copy.deepcopy(current))
        return self.redo_stack.pop()
