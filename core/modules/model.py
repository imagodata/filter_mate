"""Custom tabs kept as versioned project data; independent of QGIS, Qt and the chat.

Readers tolerate damaged known entries and preserve unknown row kinds verbatim.
Edits return independent copies and refuse invalid descriptions or exceeded limits.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from . import choosers, kinds, margin_tools
from .cross import fingerprint
from .duos import FILTERING
from .icons import ICONS, shown_name
from .map_choice import MAP_CHOICE
from .map_zone import MAP_ZONE
from .spatial import CUSTOM
from .widget_types import MAX_TITLE as MAX_ROW_TITLE, chart_format, pick_criterion

if __package__ == "modules":  # standalone evaluation imports core/ as its root
    from agent.widgets import conjuncts
else:
    from ..agent.widgets import conjuncts

VERSION = 2
# Written on a project of more than 8 panels only. The versions that stopped at 8 read the first ones and wrote those
# alone with the next change: told the format is newer, they leave the panels as they are.
FIRST_VERSION, FIRST_MAX = 1, 8
# The panels have no limit for the user (asked on 16/12/2026): each stack scrolls and its rail lists those that do not
# fit. MAX_MODULES only keeps a damaged project from filling the dock without end.
MAX_MODULES, MAX_ROWS, MAX_TITLE = 100, 12, 24
# px a widget is given beyond its own height in a layout session (``height``: core/modules/row_shape.py).
MOST_ROW_HEIGHT = 320
PLACES = ("top", "bottom")
# « groups »: each widget in a card of its own, titled, that folds; « rows »: the widgets alone, one under the other.
LAYOUTS = ("rows", "groups")
DEFAULT_LAYOUT = "groups"
DEFAULT_ICON = "filter_multi.png"


# The button of a row when nobody chose its icon: what the widget does. A row always stores an icon, the one of its
# kind by default, so two filters of a panel, or its three charts, had the same button.
ROW_PICTURES = {"range": "widget_range.svg", "values": "widget_values.svg"}
CHART_PICTURES = {"bars": "chart_bars.svg", "columns": "chart_columns.svg", "histogram": "chart_histogram.svg",
                  "pie": "chart_pie.svg"}


def row_icon(row: Dict[str, Any]) -> str:
    """The picture of the button of a row: the icon chosen for it, else one that says what its widget does.

    Left at the icon of its kind, a range shows a slider, a list of values a list to tick, a chart its shape
    (bars, columns, histogram, pie). An icon picked in the grid, other than the one of the kind, is kept.
    """
    kind = kinds.get(row.get("kind"))
    chosen = row.get("icon")
    if kind is None:
        return chosen if chosen in ICONS else DEFAULT_ICON
    if chosen in ICONS and chosen != kind.icon:
        return chosen
    if kind.name == "chart":
        return CHART_PICTURES.get(chart_format(row) or "bars", kind.icon)
    return ROW_PICTURES.get(kind.name, kind.icon)


def icon_to_store(row: Dict[str, Any], name: str) -> str:
    """The icon ``row`` stores when ``name`` is picked for its button.

    The picture its widget has by itself gives it back the icon of its kind, so it follows the widget again (a chart
    made a pie shows a pie); any other is kept as it is.
    """
    kind = kinds.get(row.get("kind"))
    if kind is not None and shown_name(name) == shown_name(row_icon(dict(row, icon=kind.icon))):
        return kind.icon
    return name


class ModuleError(ValueError):
    """An invalid tab edit; its explanation can be returned to the calling tool."""


def widget_rows(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The rows a panel shows as widgets: all but the choices made on the map (``kinds.Kind.hidden``)."""
    return [row for row in rows if not kinds.hidden(row.get("kind"))]


def shared_cards(rows: Sequence[Dict[str, Any]]) -> List[Tuple[str, List[str]]]:
    """``[(name of the card, [row ids])]``: the widgets that stand in one card, one after the other in the panel
    (``card`` of a row: « Choose » and its two lists, « In figures » and its four numbers)."""
    found: List[Tuple[str, List[str]]] = []
    last = ""
    for row in rows:
        card = row.get("card") or ""
        if card and card == last:
            found[-1][1].append(row["id"])
        elif card:
            found.append((card, [row["id"]]))
        last = card
    return found


def card_title(name: Any) -> str:
    """The title a card shows: ``name``, or "" for a code that only says which widgets go together (« a », « c »,
    « 2 »: what an agent writes when it has nothing to call the card). The widgets stay together either way. A short
    name that says something stays (« A7 », « Q1 », « 100 », one letter of another alphabet)."""
    name = name.strip() if isinstance(name, str) else ""
    return "" if re.fullmatch(r"[A-Za-z]|\d{0,2}", name) else name


def _copy(value):
    # JSON's encoder/decoder can copy deeper JSON trees than Python's recursive deepcopy. Unknown row data must
    # survive as long as it is readable JSON, even when it contains more nested dictionaries than today's kinds.
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ModuleError("Panels must contain finite JSON data.") from exc


def _module_id(value):
    if not isinstance(value, str) or re.fullmatch(r"m[1-9][0-9]*", value) is None:
        raise ModuleError("A module id must be m followed by a positive integer.")
    return value


def _title(value):
    if not isinstance(value, str) or not value.strip():
        raise ModuleError("A panel needs a nonempty title.")
    return value.strip()[:MAX_TITLE]


def _place(value):
    if value not in PLACES:
        raise ModuleError("place must be top or bottom.")
    return value


def _layout(value):
    if value not in LAYOUTS:
        raise ModuleError("layout must be rows or groups.")
    return value


def layout_of(module) -> str:
    """How a panel shows its widgets (``LAYOUTS``): in cards unless it was told otherwise."""
    value = module.get("layout", DEFAULT_LAYOUT)
    return value if value in LAYOUTS else DEFAULT_LAYOUT


def _presentation(module, strict=False):
    """``layout``, always written: the versions before 16/12/2026 read a panel without it as plain rows."""
    if strict:
        _layout(module.get("layout", DEFAULT_LAYOUT))
    return {"layout": layout_of(module)}


def _auto(module, strict=False):
    """``auto``: the panel filters by itself when a choice changes. Kept only when true, as ``layout`` only when it
    is not the default: a panel that never asked for it is written as before, and a version that does not know the
    key reads the panel without it (``_read_module`` keeps the keys it knows)."""
    value = module.get("auto", False)
    if strict and not isinstance(value, bool):
        raise ModuleError("auto must be true or false.")
    return {"auto": True} if value is True else {}


def _zoom(module, strict=False):
    """``zoom``: after a pass that changed its layers, the map goes to the choice of its last spatial filter. Kept
    only when true, as ``auto``: a panel that never asked for it is written as before, and a version that does not
    know the key reads the panel without it."""
    value = module.get("zoom", False)
    if strict and not isinstance(value, bool):
        raise ModuleError("zoom must be true or false.")
    return {"zoom": True} if value is True else {}


def _margin(module, strict=False):
    """``margin``: the buttons of the margin of the panel the user showed or hid (``core/modules/margin_tools.py``).
    Kept only when the user chose: a panel that never did is written as before, and a version that does not know the
    key reads the panel without it."""
    try:
        value = margin_tools.clean(module.get("margin"), strict=strict)
    except margin_tools.MarginError as exc:
        raise ModuleError(str(exc)) from None
    return {"margin": value} if value else {}


def _duo(module, strict=False):
    """``duo``: the panel of the upper stack this one, of the lower stack, opens with (``duos``). Written on the lower
    one alone, so that the two never disagree; a version that does not know the key reads both panels without it. A
    panel of the upper stack says « filtering » when it opens with FILTERING (``explorers``)."""
    value = module.get("duo")
    if value in (None, ""):
        return {}
    if value == FILTERING:
        return {"duo": value} if module.get("place") == "top" else {}
    if not isinstance(value, str) or re.fullmatch(r"m[1-9][0-9]*", value) is None or value == module.get("id"):
        if strict:
            raise ModuleError("duo must be the id of another panel.")
        return {}
    return {"duo": value}


def _icon(value):
    if value not in ICONS:
        raise ModuleError("Choose an existing plugin icon filename.")
    return value


def _position(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ModuleError("position must be an integer greater than or equal to zero.")
    return value


def _row(value, module_id):
    if not isinstance(value, dict):
        raise ModuleError("A row must be an object.")
    row_id, name = value.get("id"), value.get("kind")
    if not isinstance(row_id, str) or re.fullmatch(re.escape(module_id) + r"\.w[1-9][0-9]*", row_id) is None:
        raise ModuleError("A row id must belong to its module (for example m1.w1).")
    if not isinstance(name, str) or not name:
        raise ModuleError("A row needs a kind.")
    kind = kinds.get(name)
    if kind is None:
        return _copy(value)
    if not isinstance(value.get("layer_id", ""), str):
        raise ModuleError("layer_id must be a string.")
    base = {"id": row_id, "kind": name, "layer_id": value.get("layer_id", ""),
            "layer_name": str(value.get("layer_name") or ""), "title": str(value.get("title") or "")[:MAX_ROW_TITLE],
            "field": str(value.get("field") or "")}
    cleaned = kind.clean(_copy(value), base)
    if cleaned is None:
        raise ModuleError(f"Invalid {name} row {row_id}.")
    # Nothing in a panel turns a list, a range, a chart or a count on again (``kinds.switched``): one stored off, by a
    # version that had a button for it, chooses nothing instead, and filters no more than before.
    cleaned["on"] = not kinds.switched(name) or bool(value.get("on", True))
    if cleaned["on"] and not value.get("on", True):
        _choose_nothing(cleaned)
    cleaned["icon"] = value.get("icon") if value.get("icon") in ICONS else kind.icon
    if value.get("collapsed") is True:
        cleaned["collapsed"] = True
    height = value.get("height")
    if isinstance(height, int) and not isinstance(height, bool) and 0 < height <= MOST_ROW_HEIGHT:
        cleaned["height"] = height  # given in a layout session: it only shows the widget taller
    if isinstance(value.get("show_title"), bool):
        cleaned["show_title"] = value["show_title"]  # a row stored without it shows its name, as before 08/12/2026
    card = value.get("card")
    if isinstance(card, str) and card.strip() and not kinds.hidden(name):
        cleaned["card"] = card.strip()[:MAX_ROW_TITLE]
    return _copy(cleaned)


def left_prints(left) -> Optional[List[str]]:
    """What a spatial pass left on a layer (``left`` of ``applied``): the fingerprints of its conditions, in order.

    The text itself was kept before 10/12/2026 (a list of thousands of ids, rewritten at every save and parsed
    twice a second): it is read the same, cut at its ANDs. None when there is nothing to read.
    """
    if isinstance(left, str):
        return [fingerprint(part) for part in conjuncts(left)] or None
    if isinstance(left, list) and left and all(isinstance(part, str) and re.fullmatch(r"[0-9a-f]{16}", part)
                                               for part in left):
        return list(left)
    return None


def _applied(value):
    if not isinstance(value, dict):
        return {}
    return {layer_id: {"print": stamp["print"], "conditions": list(stamp["conditions"]),
                       **({"spatial": True} if stamp.get("spatial") is True else {}),
                       **({"base": stamp["base"]} if isinstance(stamp.get("base"), str) else {}),
                       **({"left": left_prints(stamp.get("left"))} if left_prints(stamp.get("left")) else {})}
            for layer_id, stamp in value.items()
            if isinstance(layer_id, str) and layer_id and isinstance(stamp, dict)
            and isinstance(stamp.get("print"), str) and isinstance(stamp.get("conditions"), list)
            and all(isinstance(part, str) for part in stamp["conditions"])}


def _read_rows(value, module_id):
    """The widgets and the hidden rows of a panel, and the rows left out: those that cannot be read, and those there
    is no room for."""
    rows, hidden, left, seen = [], [], [], set()
    for candidate in value.get("rows", []) if isinstance(value.get("rows", []), list) else []:
        try:
            row = _row(candidate, module_id)
        except (ModuleError, RecursionError):
            left.append(candidate)
            continue
        kept = hidden if kinds.hidden(row["kind"]) else rows
        if row["id"] in seen:
            continue
        if len(kept) < MAX_ROWS:
            kept.append(row)
            seen.add(row["id"])
        else:
            left.append(candidate)
    return rows, hidden, left


def _read_module(value):
    if not isinstance(value, dict):
        raise ModuleError("A module must be an object.")
    module_id = _module_id(value.get("id"))
    title = _title(value.get("title"))
    rows, hidden, _left = _read_rows(value, module_id)
    return {"id": module_id, "title": title, "place": value.get("place") if value.get("place") in PLACES else "bottom",
            "icon": value.get("icon") if value.get("icon") in ICONS else DEFAULT_ICON,
            "rows": rows + hidden, "applied": _applied(value.get("applied")), **_applied_settings(value),
            **_presentation(value), **_auto(value), **_zoom(value), **_margin(value), **_duo(value),
            **_dashboard(value)}


def _applied_settings(module):
    stamp = module.get("applied_settings")
    return {"applied_settings": stamp} if isinstance(stamp, str) and re.fullmatch(r"[0-9a-f]{16}", stamp) else {}


def _dashboard(module):
    """``dashboard``: the fingerprint of the widgets of the dashboard of AGENT this panel was made of when a project of
    5.1 opened (core/modules/dashboard.py): the same widgets found in the project again are this panel's, whatever
    was done with it since. Written only on such a panel; a copy of it is another panel, without it."""
    stamp = module.get("dashboard")
    return {"dashboard": stamp} if isinstance(stamp, str) and re.fullmatch(r"[0-9a-f]{16}", stamp) else {}


def _invalid_constant(value):
    raise ValueError(f"Not a JSON number: {value}")


def parse(text: str) -> Tuple[List[Dict[str, Any]], int]:
    """Return readable tabs and their format version; an unrecognized newer format is left uninterpreted."""
    try:
        value = json.loads(text, parse_constant=_invalid_constant) if text else None
    except (ValueError, TypeError, RecursionError):
        return [], 0
    if not isinstance(value, dict):
        return [], 0
    version = value.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return [], 0
    if version > VERSION:
        return [], version
    if not isinstance(value.get("modules"), list):
        return [], 0
    modules, seen = [], set()
    for candidate in value["modules"]:
        try:
            module = _read_module(candidate)
        except (ModuleError, RecursionError):
            continue
        if module["id"] not in seen:
            modules.append(module)
            seen.add(module["id"])
        if len(modules) == MAX_MODULES:
            break
    return modules, version


def unread(text: str) -> Tuple[List[Any], Dict[str, List[Any]]]:
    """What ``parse`` leaves out of the entry ``text`` although it is there, as it is written: the panels it cannot
    read or has no room for, and ``{panel id: rows}`` of the rows of the others. A write keeps them."""
    if not 0 < parse(text)[1] <= VERSION:
        return [], {}
    panels, rows, seen = [], {}, set()
    for candidate in json.loads(text, parse_constant=_invalid_constant).get("modules") or []:
        try:
            module = _read_module(candidate)
        except (ModuleError, RecursionError):
            panels.append(candidate)
            continue
        if module["id"] in seen:
            continue
        if len(seen) == MAX_MODULES:
            panels.append(candidate)
            continue
        seen.add(module["id"])
        left = _read_rows(candidate, module["id"])[2]
        if left:
            rows[module["id"]] = left
    return panels, rows


def stored_modules(modules: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The panels as the project holds them, ``modules`` unchanged: a list of several keeps its choice where a version
    that reads one at most does not see it (``choosers.stored_pick``); ``parse`` gives them back as they were."""
    return [dict(module, rows=[choosers.stored_pick(row) if isinstance(row, dict) else row
                               for row in module["rows"]])
            if isinstance(module, dict) and isinstance(module.get("rows"), list) else module for module in modules]


def dumps(modules: Sequence[Dict[str, Any]]) -> str:
    """Serialize descriptions deterministically without changing them."""
    try:
        version = VERSION if len(modules) > FIRST_MAX else FIRST_VERSION
        return json.dumps({"version": version, "modules": stored_modules(modules)}, ensure_ascii=False,
                          sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ModuleError("Panels must contain finite JSON data.") from exc


def make_module(modules, title: str, place: str = "bottom", icon: str = DEFAULT_ICON, layout: str = DEFAULT_LAYOUT,
                auto: bool = False, zoom: bool = False, retired: Iterable[str] = ()) -> Dict[str, Any]:
    """A new panel, with the first id free: none of ``retired``, those of the panels that left the project
    (``adapters/modules/store.py``). An Undo can bring one back, and it would find its id taken."""
    if len(modules) >= MAX_MODULES:
        raise ModuleError(f"There are already {MAX_MODULES} panels.")
    taken = {module["id"] for module in modules}.union(retired)
    number = 1
    while f"m{number}" in taken:
        number += 1
    return {"id": f"m{number}", "title": _title(title), "place": _place(place), "icon": _icon(icon),
            "rows": [], "applied": {}, **_presentation({"layout": layout}, strict=True),
            **_auto({"auto": auto}, strict=True), **_zoom({"zoom": zoom}, strict=True)}


def copy_module(modules, module_id: str, title: str, place=None, icon=None, order=(), retired: Iterable[str] = ()
                ) -> Dict[str, Any]:
    """Copy a tab's controls with fresh IDs, without claiming its filters or history.

    ``order``: the ids of its rows as the tab shows them (a session may have moved them); the others follow,
    as they were made. ``retired``: as ``make_module``.
    """
    source = modules[_index(modules, module_id)]
    copied = make_module(modules, title, source["place"] if place is None else place,
                         source["icon"] if icon is None else icon, layout_of(source),
                         source.get("auto", False), source.get("zoom", False), retired)
    copied.update(_margin(source))
    rank = {row_id: index for index, row_id in enumerate(order)}
    for row in sorted(widget_rows(source["rows"]), key=lambda row: rank.get(row["id"], len(rank))):
        candidate = _copy(row)
        candidate["id"] = new_row_id(copied)
        candidate.pop("applied_pick", None)  # the choice a chart applied filters the layers of its panel only
        copied["rows"].append(candidate)
    return with_module([], copied)[0]


def _index(modules, module_id):
    for index, module in enumerate(modules):
        if module["id"] == module_id:
            return index
    raise ModuleError(f"No module {module_id!r} in this project.")


def with_module(modules, module) -> List[Dict[str, Any]]:
    """Add or replace a validated tab, retaining its position when it already exists."""
    if not isinstance(module, dict):
        raise ModuleError("A module must be an object.")
    module_id = _module_id(module.get("id"))
    existing = any(item["id"] == module_id for item in modules)
    if not existing and len(modules) >= MAX_MODULES:
        raise ModuleError(f"There are already {MAX_MODULES} panels.")
    rows = module.get("rows", [])
    if not isinstance(rows, list) or len([row for row in rows if not isinstance(row, dict)
                                          or not kinds.hidden(row.get("kind"))]) > MAX_ROWS:
        raise ModuleError(f"A panel can hold at most {MAX_ROWS} rows.")
    cleaned = {"id": module_id, "title": _title(module.get("title")),
               "place": _place(module.get("place", "bottom")), "icon": _icon(module.get("icon", DEFAULT_ICON)),
               "rows": [_row(row, module_id) for row in rows], "applied": _applied(module.get("applied")),
               **_applied_settings(module), **_presentation(module, strict=True), **_auto(module, strict=True),
               **_zoom(module, strict=True), **_margin(module, strict=True), **_duo(module, strict=True),
               **_dashboard(module)}
    if len({row["id"] for row in cleaned["rows"]}) != len(rows):
        raise ModuleError("Row ids must be unique within a panel.")
    result = _copy(list(modules))
    if existing:
        result[_index(result, module_id)] = cleaned
    else:
        result.append(cleaned)
    return result


def without_module(modules, module_id: str) -> List[Dict[str, Any]]:
    result = _copy(list(modules))
    del result[_index(result, module_id)]
    return settled(result)


def duos(modules: Sequence[Dict[str, Any]]) -> Dict[str, str]:
    """``{id of the upper panel: id of the lower one}``: the panels that open together.

    A duo is one panel of each stack, and a panel is in one duo at most. A link that no longer holds (its panel went,
    or both are in the same stack) is no duo: ``settled`` takes it out when the panels are saved.
    """
    places = {module["id"]: module["place"] for module in modules}
    found: Dict[str, str] = {}
    for module in modules:
        upper = module.get("duo")
        if module["place"] == "bottom" and places.get(upper) == "top":
            found.setdefault(upper, module["id"])
    return found


def explorers(modules: Sequence[Dict[str, Any]]) -> List[str]:
    """The panels of the upper stack that open with FILTERING, in the place of EXPLORING."""
    return [module["id"] for module in modules if module["place"] == "top" and module.get("duo") == FILTERING]


def mate(modules: Sequence[Dict[str, Any]], module_id: str) -> str:
    """The id of the panel that opens with ``module_id``, "" for none."""
    found = duos(modules)
    return found.get(module_id) or next((upper for upper, lower in found.items() if lower == module_id), "")


def with_duo(modules: Sequence[Dict[str, Any]], module_id: str, mate_id: str = "") -> List[Dict[str, Any]]:
    """Make ``module_id`` and ``mate_id`` open together; with no ``mate_id``, ``module_id`` opens alone again.

    Each leaves the duo it was in. ``mate_id`` may be FILTERING for a panel of the upper stack (``explorers``).

    Raises:
        ModuleError: A panel the project does not have, or two panels of the same stack.
    """
    result = _copy(list(modules))
    pair = [result[_index(result, name)] for name in (module_id, mate_id) if name and name != FILTERING]
    if mate_id == FILTERING and pair[0]["place"] != "top":
        raise ModuleError("Only a panel of the upper stack opens with FILTERING.")
    if len(pair) == 2 and pair[0]["place"] == pair[1]["place"]:
        raise ModuleError("Two panels open together when one is in the upper stack and the other in the lower one.")
    names = {module["id"] for module in pair}
    for module in result:
        if module["id"] in names or module.get("duo") in names:
            module.pop("duo", None)
    if len(pair) == 2:
        lower, upper = sorted(pair, key=lambda module: module["place"])  # bottom, top
        lower["duo"] = upper["id"]
    elif mate_id == FILTERING:
        pair[0]["duo"] = FILTERING
    return result


def settled(modules: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The panels without the links that make no duo (``duos``): kept, one would hold again for another panel that takes
    the id of the one that went."""
    held, above = duos(modules), explorers(modules)
    return _without_lone_zones(
        [module if "duo" not in module or held.get(module["duo"]) == module["id"] or module["id"] in above
         else {key: value for key, value in module.items() if key != "duo"} for module in modules])


def _without_lone_zones(modules: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The zone a panel keeps for a raster goes with the last widget of its duo that reads this raster: no card would
    show it any more, and Filter would still cut the raster by it.

    A widget reads the raster of a zone when it has its id or its name: a layer found again by its name keeps its zone.
    """
    mates = duos(modules)
    mates.update({lower: upper for upper, lower in list(mates.items())})
    rows_of = {module["id"]: module["rows"] for module in modules}
    result = []
    for module in modules:
        read = [row for name in (module["id"], mates.get(module["id"])) for row in rows_of.get(name, ())
                if row.get("kind") != MAP_ZONE]
        ids = {row.get("layer_id") for row in read} - {None, ""}
        names = {row.get("layer_name") for row in read} - {None, ""}
        kept = [row for row in module["rows"] if row.get("kind") != MAP_ZONE
                or row.get("layer_id") in ids or row.get("layer_name") in names]
        result.append(module if len(kept) == len(module["rows"]) else dict(module, rows=kept))
    return result


def changed_module(modules, module_id: str, title=None, place=None, icon=None, position=None, layout=None,
                   auto=None, zoom=None, margin=None) -> List[Dict[str, Any]]:
    result = _copy(list(modules))
    index = _index(result, module_id)
    module = result[index]
    for key, value, clean in (("title", title, _title), ("place", place, _place), ("icon", icon, _icon)):
        if value is not None:
            module[key] = clean(value)
    if layout is not None:
        module.pop("layout", None)
        module.update(_presentation({"layout": _layout(layout)}, strict=True))
    if auto is not None:
        module.pop("auto", None)
        module.update(_auto({"auto": auto}, strict=True))
    if zoom is not None:
        module.pop("zoom", None)
        module.update(_zoom({"zoom": zoom}, strict=True))
    if margin is not None:
        module.pop("margin", None)
        module.update(_margin({"margin": margin}, strict=True))
    if position is not None:
        position = _position(position)
        result.insert(min(position, len(result) - 1), result.pop(index))
    return settled(result) if place is not None else result


def new_row_id(module: Dict[str, Any]) -> str:
    module_id = _module_id(module.get("id"))
    taken = {row["id"] for row in module.get("rows", [])}
    number = 1
    while f"{module_id}.w{number}" in taken:
        number += 1
    return f"{module_id}.w{number}"


def with_row(modules, module_id: str, row: Dict[str, Any], position: Optional[int] = None) -> List[Dict[str, Any]]:
    result = _copy(list(modules))
    module = result[_index(result, module_id)]
    rows = module["rows"]
    row_id = row.get("id") if isinstance(row, dict) else None
    index = next((index for index, saved in enumerate(rows) if saved["id"] == row_id), len(rows))
    cleaned = _row(row, module_id)
    if index == len(rows) and not kinds.hidden(cleaned["kind"]) and len(widget_rows(rows)) >= MAX_ROWS:
        raise ModuleError(f"A panel can hold at most {MAX_ROWS} rows.")
    if index < len(rows):
        rows.pop(index)
    rows.insert(min(_position(position) if position is not None else index, len(rows)), cleaned)
    rows.sort(key=lambda row: kinds.hidden(row["kind"]))  # what no widget shows comes last: positions are of widgets
    return result


def find_row(modules, row_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    for module in modules:
        for row in module["rows"]:
            if row["id"] == row_id:
                copied = _copy(module)
                return copied, next(item for item in copied["rows"] if item["id"] == row_id)
    raise ModuleError(f"No row {row_id!r} in this project.")


# What the control of a row changes outside an editing session (its choice), and what only shows the row.
_CHOICE_KEYS = ("on", "low", "high", "chosen", "name", "preset", "wkt", "area", "likeness", "rejected", "near")
# « One · Several » of a list to choose from is clicked in the widget, as a choice: Undo gives it back with what was
# chosen. The mode of a spatial filter is set in its form, part of its definition.
_CHOICE_MODE = {choosers.PICK: ("mode", "expression")}

# The object of a « Clicked object » too (``clicked_object.SHOWN``): a click outlines it, nothing is chosen; and what a
# search of « Similar objects » found (``similar_objects.SHOWN``)
_SHOWN_KEYS = ("title", "show_title", "collapsed", "icon", "card", "sort", "descending", "lines", "quantity", "at",
               "engine", "object_wkt", "object_area", "object_at", "found", "searched_from", "height",
               # what the other view of the results, or of a card, keeps beside the row (``choosers.OTHER_VIEW``)
               "other_view")


def choice_keys(row: Dict[str, Any]) -> Tuple[str, ...]:
    """What ``row`` chooses: ``_CHOICE_KEYS``, and the mode of a list to choose from."""
    return _CHOICE_KEYS + _CHOICE_MODE.get(row.get("kind"), ())


def shows_only(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
    """Whether ``new`` differs from ``old`` in what only shows the row (its title, the place of a handle, a segment):
    nothing is chosen then, and nothing waits for Filter."""
    return ({key: value for key, value in old.items() if key not in _SHOWN_KEYS}
            == {key: value for key, value in new.items() if key not in _SHOWN_KEYS})


def with_choices(module: Dict[str, Any], rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """A copy of ``module`` whose rows take back the choices of ``rows``, its rows as an earlier step applied them.

    Only a row of the same definition: a row added, removed or edited since keeps what it holds, and what only shows
    a row (its title, folded or not) stays as it is now.
    """
    # The layers to filter of a spatial filter are ticked in its row, outside an editing session too: a step gives
    # them back with the choice. Left as ticked since, Undo of a pass a tick asked for kept the row on the layers it
    # no longer filtered, and the next choice filtered them again (review of 20/12/2026).
    handed = _CHOICE_KEYS + ("targets",)
    # What the results and the card of a feature each have of their own: the same widget, shown otherwise
    views = ("kind",) + tuple(dict.fromkeys(name for names in choosers.OWN.values() for name in names))

    def definition(row, turned=False):
        left = handed + _CHOICE_MODE.get(row.get("kind"), ()) + _SHOWN_KEYS + (views if turned else ())
        return {key: value for key, value in row.items() if key not in left}

    earlier = {row.get("id"): row for row in rows if isinstance(row, dict)}
    result = _copy(module)
    for index, row in enumerate(result["rows"]):
        old = earlier.get(row["id"])
        # The results made a card since the step, or a card the results (« List · Card », ``choosers.switched``): the
        # row takes its choice back all the same, as the view it is now. Told apart as a row edited, a panel that
        # filters by itself kept every choice of the step undone, while its layers went back (review of 21/12/2026).
        turned = old is not None and old.get("kind") != row.get("kind") and choosers.same_choice(old, row)
        if old is not None and definition(old, turned) == definition(row, turned):
            given = handed + _CHOICE_MODE.get(row.get("kind"), ())
            choice = {key: _copy(old[key]) for key in given if key in old}
            result["rows"][index] = dict({key: value for key, value in row.items() if key not in given},
                                         **choice)
    return result


def neutral(module: Dict[str, Any]) -> Dict[str, Any]:
    """A copy of ``module`` whose rows choose nothing (« Reset all »): every value of a list ticked (none ticked keeps
    no feature), a range over the whole field, no feature of a spatial filter, no bar of a chart, no period.

    Only the choices change: what shows a row, a row turned off, the expression of a custom spatial choice (part of
    the definition of its row, as for ``with_choices``) and a row of an unknown kind stay as they are.
    """
    result = _copy(module)
    for row in result["rows"]:
        _choose_nothing(row)
    return result


def _choose_nothing(row: Dict[str, Any]) -> None:
    name = row.get("kind")
    if name == "range" and "minimum" in row and "maximum" in row:
        row.update(low=row["minimum"], high=row["maximum"])
    elif name == "values" and isinstance(row.get("values"), list):
        row["chosen"] = list(row["values"])
    elif name == MAP_CHOICE or name == "spatial" and row.get("mode") != CUSTOM:
        row["chosen"] = []
    elif name == MAP_ZONE:
        row.update(wkt="", area=None)
    elif name == "chart":
        row.pop("applied_pick", None)
    elif name in choosers.CHOOSE_ONE:
        row["chosen"] = []
        row.pop("name", None)
        if "expression" in row:  # typed in a list to choose from (« Expression »), as a choice
            row["expression"] = ""
    elif name == choosers.PERIOD:
        row.update(low=None, high=None)
        row.pop("preset", None)


def keyed(rows: Sequence[Dict[str, Any]]) -> FrozenSet[str]:
    """The ids of the rows that have a button in the margin of their panel, to turn them on and off.

    Asked on 16/12/2026: the buttons are for settings that depend on one another, as those of FILTERING. Here, the
    spatial filters of a panel that holds nothing else, each starting from what the one above it left. A panel with a
    chart, a list, a range or a count has none, and takes the whole width. A spatial filter turned off keeps its
    button wherever it is: nothing else would turn it on.
    """
    known = [row for row in rows if kinds.get(row.get("kind")) is not None]
    able = [row for row in known if kinds.switched(row["kind"])]
    series = len(able) > 1 and len(able) == len(known)
    return frozenset(row["id"] for row in able if series or not row.get("on", True))


def with_applied_picks(module: Dict[str, Any], charts: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """A copy of ``module`` whose charts take the choice each applied in ``charts`` (``applied_pick``, none when the
    chart there has none): what a pass, an Undo, a Redo or an Unfilter left on their layers.

    Only a chart whose condition is the same (``widget_types.pick_criterion``): one edited since keeps what it holds.
    """
    earlier = {row.get("id"): row for row in charts if isinstance(row, dict)}
    result = _copy(module)
    for index, row in enumerate(result["rows"]):
        old = earlier.get(row["id"])
        if row.get("kind") == "chart" and old is not None and pick_criterion(old) == pick_criterion(row):
            row = {key: value for key, value in row.items() if key != "applied_pick"}
            if old.get("applied_pick"):
                row["applied_pick"] = _copy(old["applied_pick"])
            result["rows"][index] = row
    return result


def replaced_row(modules, row: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not isinstance(row, dict):
        raise ModuleError("A row must be an object.")
    module, _ = find_row(modules, row.get("id"))
    return with_row(modules, module["id"], row)


def without_row(modules, row_id: str) -> List[Dict[str, Any]]:
    module, _ = find_row(modules, row_id)
    result = _copy(list(modules))
    rows = result[_index(result, module["id"])]["rows"]
    rows[:] = [row for row in rows if row["id"] != row_id]
    return result


def moved_row(modules, row_id: str, target_id: str, position: int) -> List[Dict[str, Any]]:
    """Move a complete row, retaining applied ownership until each tab is filtered again."""
    source, row = find_row(modules, row_id)
    target = modules[_index(modules, target_id)]
    if source["id"] != target_id:
        if len(widget_rows(target["rows"])) >= MAX_ROWS:
            raise ModuleError(f"A panel can hold at most {MAX_ROWS} rows.")
        kind = kinds.get(row.get("kind"))
        if kind is not None and kind.role == kinds.FIELD and any(
                kinds.get(other.get("kind")) is not None and kinds.get(other["kind"]).role == kinds.FIELD
                and (other.get("layer_id"), other.get("field")) == (row.get("layer_id"), row.get("field"))
                for other in target["rows"]):
            raise ModuleError("A row of this panel already filters this field of this layer.")
        row["id"] = new_row_id(target)
    return with_row(without_row(modules, row_id), target_id, row, position)


def renamed_rows(before, after) -> Dict[str, str]:
    """The widgets that went to another panel between two states of the panels, ``{id before: id after}``: a row
    that is no longer under its id, and the same row, all but its id, under an id that was not there (``moved_row``
    gives it one of its new panel). What the user set for the widget out of the panels follows it by this: its tile
    on the page of the panels window. Rows that are the same but for their ids are not told apart: none of them is
    followed."""
    def rows_of(modules) -> Dict[str, Dict[str, Any]]:
        found = {}
        for module in modules if isinstance(modules, (list, tuple)) else ():
            rows = module.get("rows") if isinstance(module, dict) else None
            for row in rows if isinstance(rows, (list, tuple)) else ():
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    found[row["id"]] = {name: value for name, value in row.items() if name != "id"}
        return found

    old, new = rows_of(before), rows_of(after)
    gone = {row_id: row for row_id, row in old.items() if row_id not in new}
    came = {row_id: row for row_id, row in new.items() if row_id not in old}
    out = {}
    for row_id, row in gone.items():
        same = [name for name, other in came.items() if other == row]
        if len(same) == 1 and sum(1 for other in gone.values() if other == row) == 1:
            out[row_id] = same[0]
    return out


def section_key(module_id: str) -> str:
    return "module_" + _module_id(module_id)


def history_key(module_id: str) -> str:
    return "filtermate_module:" + _module_id(module_id)
