"""Project-owned visual placement. Moving a row never changes its functional owner."""
from __future__ import annotations

import copy
import json
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

VERSION = 1
MAX_ITEMS = 512
MAX_TEXT = 256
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
