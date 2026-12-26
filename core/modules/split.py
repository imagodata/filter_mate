"""A panel with many widgets, proposed as several panels that work together. Pure: no Qt, no QGIS.

A dock shows about six widgets without scrolling. From ``SPLIT_FROM`` widgets a panel can be cut where the cut costs
nothing: the panels it gives filter the same layers, so a choice in one is read by the counts, the lists and the
charts of the others (each panel adds its conditions to the filter of its layers, ``pass_state``).

Five cuts, tried in this order; the first that is sound (``_sound``) and whose every panel holds at least
``MIN_PART`` widgets is proposed:

- ``layers``: the widgets of layers nothing links (no spatial filter from one to the other) go apart;
- ``roles``: what chooses (zones, values, ranges) stays, what shows (numbers, statistics, charts) goes beside;
- ``figures``: numbers and statistics stay, charts go beside;
- ``filters``: spatial filters stay, the filters of fields go beside;
- ``halves``: equal parts, in the order shown.

A cut never parts the filters of layers a spatial filter links: one pass chains them (a spatial filter reads its
source as the filters before it left it, and « — » empties a layer before filtering it), two panels would not. What
only shows (numbers, statistics, charts) can go beside. A caller that describes its parts (``chosen``) decides alone.

The first part keeps the panel (its id, its title, what it applied); the others are new panels placed after it, with
its place, its icon, its layout and its options. Titles are English messages, as every text of core/modules: a caller
that shows them translates them (``titled``).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import icon_choice, kinds, model
from .apply_plan import _ordered

SPLIT_FROM = 7  # the widgets from which a panel is proposed as several
PANEL_SIZE = 6  # the widgets a dock shows without scrolling
MIN_PART = 2  # a panel of one widget is not worth a place in the dock
LAYERS, ROLES, FIGURES, FILTERS, HALVES, CHOSEN = "layers", "roles", "figures", "filters", "halves", "chosen"

# The title of a new panel, as ``(message, *values)``: the first value is cut for the title to fit (``titled``).
PLAIN_TITLE = "{}"
FIGURES_TITLE, NUMBERS_TITLE, CHARTS_TITLE = "{} · figures", "{} · numbers", "{} · charts"
VALUES_TITLE, NEXT_TITLE = "{} · values", "{} · {}"
# What a cut does, for who proposes it.
REASONS = {
    LAYERS: "One panel per group of layers.",
    ROLES: "The filters in one panel, what they show beside.",
    FIGURES: "The numbers in one panel, the charts beside.",
    FILTERS: "The zones in one panel, the values beside.",
    HALVES: "Equal parts, in the order shown.",
    CHOSEN: "",
}


@dataclass(frozen=True)
class Part:
    """The rows of one panel of a split, in the order it shows them; ``said`` is empty for the part that keeps the
    panel, and for a title given as it is (``title``)."""

    rows: Tuple[str, ...]
    said: Tuple[str, ...] = ()
    title: str = ""


@dataclass(frozen=True)
class Split:
    how: str
    parts: Tuple[Part, ...]


def titled(part: Part, words: Callable[[str], str] = str) -> str:
    """The title of a new panel of a split, its message through ``words`` (a translation), cut to fit a title."""
    if part.title or not part.said:
        return part.title[:model.MAX_TITLE]
    first, rest = part.said[1], part.said[2:]
    for message in dict.fromkeys((words(part.said[0]), part.said[0])):
        try:  # a translation with a place too many, or a named one, falls back on the message it translates
            room = model.MAX_TITLE - len(message.format("", *rest))
            name = first
            if len(name) > room:
                name = name[:max(room - 1, 0)].rstrip() + "…" if room > 1 else name[:max(room, 0)]
            return message.format(name, *rest).strip(" ·")[:model.MAX_TITLE]
        except (IndexError, KeyError, ValueError):
            continue
    return first[:model.MAX_TITLE]


def _role(row: Mapping[str, Any]) -> Optional[str]:
    kind = kinds.get(row.get("kind"))
    return None if kind is None else kind.role


def _components(rows: Sequence[Mapping[str, Any]]) -> List[List[Mapping[str, Any]]]:
    """The rows by group of layers a spatial filter links (its layer and its targets), in the order they come."""
    parent: Dict[str, str] = {}

    def find(name):
        parent.setdefault(name, name)
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    def layer_of(row):
        layer = row.get("layer_id")  # a row without a layer, or of a kind read as it is, stands alone
        return layer if isinstance(layer, str) and layer else "row:" + str(row.get("id"))

    for row in rows:
        root = find(layer_of(row))
        if _role(row) in (kinds.SPATIAL, kinds.CROSS):
            for target in row.get("targets") or ():
                if isinstance(target, dict) and isinstance(target.get("layer_id"), str) and target["layer_id"]:
                    parent[find(target["layer_id"])] = root
    groups: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        groups.setdefault(find(layer_of(row)), []).append(row)
    return list(groups.values())


def _layer_names(rows: Sequence[Mapping[str, Any]]) -> str:
    return ", ".join(dict.fromkeys(str(row.get("layer_name") or "") for row in rows if row.get("layer_name")))


def _by_layers(module, rows, size, most):
    groups = _components(rows)
    if len(groups) < 2:
        return None
    parts, bucket = [], []
    for group in groups:
        if bucket and len(bucket) + len(group) > size:
            parts.append(bucket)
            bucket = []
        bucket = bucket + group
    parts.append(bucket)
    while len(parts) > most:  # the two neighbours that make the smallest panel
        at = min(range(len(parts) - 1), key=lambda index: len(parts[index]) + len(parts[index + 1]))
        parts[at:at + 2] = [parts[at] + parts[at + 1]]
    return [(parts[0], ())] + [(part, (PLAIN_TITLE, _layer_names(part) or module["title"])) for part in parts[1:]]


def _by_roles(module, rows, size, most):
    shows = [row for row in rows if _role(row) in (kinds.SHOWS, kinds.SHOWS_PICKS)]
    chooses = [row for row in rows if _role(row) not in (kinds.SHOWS, kinds.SHOWS_PICKS)]
    numbers = [row for row in shows if _role(row) == kinds.SHOWS]
    charts = [row for row in shows if _role(row) == kinds.SHOWS_PICKS]
    if len(shows) > size and most >= 3 and min(len(numbers), len(charts)) >= MIN_PART:
        return [(chooses, ()), (numbers, (NUMBERS_TITLE, module["title"])), (charts, (CHARTS_TITLE, module["title"]))]
    return [(chooses, ()), (shows, (FIGURES_TITLE, module["title"]))]


def _by_figures(module, rows, size, most):
    charts = [row for row in rows if _role(row) == kinds.SHOWS_PICKS]
    rest = [row for row in rows if _role(row) != kinds.SHOWS_PICKS]
    return [(rest, ()), (charts, (CHARTS_TITLE, module["title"]))]


def _by_filters(module, rows, size, most):
    fields = [row for row in rows if _role(row) == kinds.FIELD]
    rest = [row for row in rows if _role(row) != kinds.FIELD]
    if not any(_role(row) in (kinds.SPATIAL, kinds.CROSS) for row in rest):
        return None
    return [(rest, ()), (fields, (VALUES_TITLE, module["title"]))]


def _by_halves(module, rows, size, most):
    count = min(-(-len(rows) // size), most)
    parts = [rows[index * len(rows) // count:(index + 1) * len(rows) // count] for index in range(count)]
    return [(parts[0], ())] + [(part, (NEXT_TITLE, module["title"], str(index)))
                               for index, part in enumerate(parts[1:], 2)]


def _sound(parts, rows) -> bool:
    """Whether a cut costs nothing: the filters of layers a spatial filter links stay in one panel (a pass chains
    them, two panels would not), and no new panel gets two filters of one field of one layer (``model.moved_row``
    refuses the second)."""
    place = {row["id"]: index for index, (part, _said) in enumerate(parts) for row in part}
    for group in _components(rows):
        if not any(_role(row) in (kinds.SPATIAL, kinds.CROSS) for row in group):
            continue
        if len({place.get(row["id"]) for row in group if _role(row) not in (kinds.SHOWS, kinds.SHOWS_PICKS)}) > 1:
            return False
    for part, _said in parts[1:]:
        fields = [(row.get("layer_id"), row.get("field")) for row in part if _role(row) == kinds.FIELD]
        try:
            if len(set(fields)) != len(fields):
                return False
        except TypeError:  # a layer or a field that is not text
            return False
    return True


_CUTS = ((LAYERS, _by_layers), (ROLES, _by_roles), (FIGURES, _by_figures), (FILTERS, _by_filters),
         (HALVES, _by_halves))


def proposal(module: Mapping[str, Any], order: Optional[Sequence[str]] = None, *, room: int = model.MAX_MODULES - 1,
             start: int = SPLIT_FROM, size: int = PANEL_SIZE) -> Optional[Split]:
    """The split proposed for ``module``; None when it is small enough, or when no panel can be added.

    Args:
        module: The panel.
        order: The ids of its rows in the order the panel shows them (None: the order of the panel).
        room: The panels the project can still take (``MAX_MODULES`` less those it has).
        start: The widgets from which a split is proposed.
        size: The widgets a panel should hold at most; a group of layers a spatial filter links is never cut for it.
    """
    rows = _ordered(model.widget_rows(module.get("rows", ())), order)
    if len(rows) < max(start, 2 * MIN_PART) or room < 1:
        return None
    for how, cut in _CUTS:
        parts = cut(module, rows, size, room + 1)
        if (parts and len(parts) >= 2 and all(len(part) >= MIN_PART for part, _said in parts)
                and _sound(parts, rows)):
            return Split(how, tuple(Part(tuple(row["id"] for row in part), tuple(said)) for part, said in parts))
    return None


def chosen(module: Mapping[str, Any], parts: Any) -> Split:
    """The split a caller describes: each of ``parts`` is ``{"title": …, "widgets": [ids]}``, a new panel; the widgets
    it does not name stay in the panel, which keeps at least one.

    Raises:
        ModuleError: A part without a title or without a widget, a widget the panel does not hold or named twice,
            or a panel left empty.
    """
    if not isinstance(parts, (list, tuple)) or not parts:
        raise model.ModuleError("parts must list the new panels, each with a title and its widgets.")
    held = [row["id"] for row in model.widget_rows(module.get("rows", ()))]
    taken, found = set(), []
    for part in parts:
        if not isinstance(part, dict):
            raise model.ModuleError("Each part is an object with a title and its widgets.")
        title, widgets = part.get("title"), part.get("widgets")
        if not isinstance(title, str) or not title.strip():
            raise model.ModuleError("Each new panel needs a title.")
        if not isinstance(widgets, (list, tuple)) or not widgets:
            raise model.ModuleError(f"The panel {title.strip()!r} needs at least one widget.")
        for row_id in widgets:
            if row_id not in held:
                raise model.ModuleError(f"No widget {row_id!r} in the panel {module.get('id')}: its widgets are "
                                        f"{', '.join(held) or 'none'}.")
            if row_id in taken:
                raise model.ModuleError(f"The widget {row_id!r} is named twice.")
            taken.add(row_id)
        found.append(Part(tuple(widgets), title=title.strip()))
    kept = tuple(row_id for row_id in held if row_id not in taken)
    if not kept:
        raise model.ModuleError("Leave at least one widget in the panel: to move them all, rename the panel.")
    return Split(CHOSEN, (Part(kept),) + tuple(found))


def made(modules: Sequence[Dict[str, Any]], module_id: str, split: Split, words: Callable[[str], str] = str,
         retired: Iterable[str] = ()) -> Tuple[List[Dict[str, Any]], Tuple[str, ...]]:
    """The panels of the project once ``split`` is made, and the ids of the panels it adds.

    Each part after the first becomes a panel right after its source, with its place, its layout and its options, and
    the icon that suits it beside the others (``icon_choice``); its rows move with their choices and get the ids of
    their new panel (``model.moved_row``). What the source applied stays its own until each panel is filtered again.
    ``retired``: the ids no new panel takes (``model.make_module``).

    Raises:
        ModuleError: The project cannot take that many panels, or a row is gone.
    """
    result, created = model._copy(list(modules)), []
    if len(result) + len(split.parts) - 1 > model.MAX_MODULES:
        raise model.ModuleError(f"A project holds at most {model.MAX_MODULES} panels.")
    for offset, part in enumerate(split.parts[1:], 1):
        source = result[model._index(result, module_id)]
        panel = model.make_module(result, titled(part, words) or source["title"], source["place"], source["icon"],
                                  model.layout_of(source), bool(source.get("auto", False)),
                                  bool(source.get("zoom", False)), retired)
        result = model.with_module(result, panel)
        for position, row_id in enumerate(part.rows):
            result = model.moved_row(result, row_id, panel["id"], position)
        # Its icon says what it shows, not once more what its source shows (audit of 23/12/2026, B1): one tab each
        icon = icon_choice.panel_icon(result[model._index(result, panel["id"])], source["icon"],
                                      icon_choice.siblings(result, panel["id"]))
        result = model.changed_module(result, panel["id"], icon=icon,
                                      position=model._index(result, module_id) + offset)
        created.append(panel["id"])
    return result, tuple(created)
