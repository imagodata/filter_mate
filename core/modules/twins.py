"""Two custom panels of one title in one stack, and the one panel they make (asked on 18/12/2026).

A duo made again (« + », the agent, by hand) left two upper panels « Aménités », in two duos. FilterMate offers to merge
them; the user may keep both, for each pair once (a pair kept apart is not offered again while both are twins).
FILTERING, EXPLORING and AGENT are no custom panels: they never count. Independent of QGIS and Qt.

The panel kept is the older one, the first of the project (or the one whose menu asked): its title, its icon, its place,
its options and the buttons of its margin stay its own. The widgets of the other one follow its own, those it had
already left out. Two widgets are one when they are of one kind, on one layer, of one field (or expression, or
aggregate): what only says how a widget looks (bars or a pie, the values its layer held when it was made) does not part
them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from . import kinds, model
from .duos import FILTERING
from .map_zone import MAP_ZONE

# What says how a widget looks or what its layer held when it was made, beside the choice and what only shows it
# (``model._CHOICE_KEYS``, ``model._SHOWN_KEYS``): a chart in bars or in a pie of one field is one widget.
_LOOKS = {"chart": ("shape", "mode"), "values": ("values", "labels", "look"),
          "range": ("minimum", "maximum", "integer"), "stat": ("look",)}
_ANY_LOOK = ("id", "applied_pick", "height")


class TooMany(model.ModuleError):
    """The panel kept would hold more widgets than a panel may (``model.MAX_ROWS``)."""

    def __init__(self, title: str, count: int) -> None:
        super().__init__(f"{title!r} would hold {count} widgets; a panel holds {model.MAX_ROWS} at most.")
        self.title, self.count = title, count


@dataclass(frozen=True)
class Proposal:
    """Panels to make one: ``merges`` are (kept, gone), the pair of the upper stack first when a duo is merged whole;
    ``alone`` the panels that open alone after it, the mate of a panel gone."""

    merges: Tuple[Tuple[str, str], ...]
    alone: Tuple[str, ...] = ()

    @property
    def kept(self) -> str:
        return self.merges[0][0]

    @property
    def gone(self) -> str:
        return self.merges[0][1]

    @property
    def whole(self) -> bool:
        """Two duos merged, upper with upper and lower with lower."""
        return len(self.merges) > 1

    def ids(self) -> FrozenSet[str]:
        return frozenset(name for pair in self.merges for name in pair) | frozenset(self.alone)

    def pairs(self) -> FrozenSet[str]:
        """The pairs « Keep both » keeps apart."""
        return frozenset(pair_key(*pair) for pair in self.merges)


@dataclass(frozen=True)
class Merged:
    """What a merge did: the widgets that came, those the panel kept had already (their names), and of those the ones
    whose choice was not the same and stays the one of the panel kept."""

    added: int = 0
    left_out: Tuple[str, ...] = ()
    lost: Tuple[str, ...] = ()


def title_key(title: Any) -> str:
    """A title as two panels are compared by: no case, no space at its ends, one space between its words."""
    return re.sub(r"\s+", " ", str(title or "")).strip().casefold()


def _number(module_id: str) -> int:
    found = re.fullmatch(r"m([0-9]+)", module_id or "")
    return int(found.group(1)) if found else 0


def pair_key(first: str, second: str) -> str:
    """« m3|m7 »: a pair of panels, whatever the order it is given in."""
    return "|".join(sorted((first, second), key=lambda name: (_number(name), name)))


def groups(modules: Sequence[Dict[str, Any]], place: Optional[str] = None) -> List[List[str]]:
    """The ids of the panels of one title in one stack, two or more, in the order of the project (the oldest first);
    those of the upper stack first."""
    found: Dict[Tuple[str, str], List[str]] = {}
    for module in modules:
        if place is None or module["place"] == place:
            found.setdefault((module["place"], title_key(module["title"])), []).append(module["id"])
    order = {name: index for index, name in enumerate(model.PLACES)}
    return [ids for (where, _title), ids in sorted(found.items(), key=lambda item: order.get(item[0][0], 9))
            if len(ids) > 1]


def twins_of(modules: Sequence[Dict[str, Any]], module_id: str) -> List[str]:
    """The other panels of the title and of the stack of ``module_id``, in the order of the project."""
    return next(([name for name in ids if name != module_id] for ids in groups(modules) if module_id in ids), [])


def _held(modules: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {module["id"]: module for module in modules}


def _custom_mate(modules: Sequence[Dict[str, Any]], module_id: str) -> str:
    """The panel of the other stack ``module_id`` opens with; "" for none, and for FILTERING, which is no custom
    panel."""
    found = model.mate(modules, module_id)
    return "" if found in ("", FILTERING) else found


def proposal(modules: Sequence[Dict[str, Any]], kept: str, gone: str,
             apart: Iterable[str] = ()) -> Proposal:
    """``gone`` merged into ``kept``, two panels of one title in one stack. When each opens with a panel of the other
    stack and these two have one title too (and were not kept apart, ``apart``), the two duos are merged whole; else
    the mate of ``gone`` opens alone after it.

    Raises:
        model.ModuleError: They are not two such panels (any more).
    """
    held = _held(modules)
    first, second = held.get(kept), held.get(gone)
    if (first is None or second is None or kept == gone or first["place"] != second["place"]
            or title_key(first["title"]) != title_key(second["title"])):
        raise model.ModuleError("These panels have no longer one title in one stack.")
    below, other = _custom_mate(modules, kept), _custom_mate(modules, gone)
    if below and other and title_key(held[below]["title"]) == title_key(held[other]["title"]) \
            and pair_key(below, other) not in set(apart):
        pairs = ((kept, gone), (below, other))
        return Proposal(pairs if first["place"] == "top" else pairs[::-1])
    return Proposal(((kept, gone),), (other,) if other else ())


def proposals(modules: Sequence[Dict[str, Any]], apart: Iterable[str] = ()) -> List[Proposal]:
    """What to offer now: in each group of twins, its first pair not kept apart (``apart``: ``pair_key``), the older
    panel kept; a duo merged whole from its upper pair. No panel is in two of them: the next pair is offered once the
    first one is merged or kept apart."""
    apart = set(apart)
    found: List[Proposal] = []
    used: set = set()
    for ids in groups(modules):
        for first, second in combinations(ids, 2):
            if pair_key(first, second) in apart or {first, second} & used:
                continue
            offer = proposal(modules, first, second, apart)
            if offer.ids() & used:
                continue
            found.append(offer)
            used |= offer.ids()
            break
    return found


def still_apart(modules: Sequence[Dict[str, Any]], apart: Iterable[str]) -> FrozenSet[str]:
    """The pairs kept apart that are still twins: a panel deleted, renamed or moved since leaves no pair behind, and
    a panel made later under the id of one gone is asked about."""
    now = {pair_key(*pair) for ids in groups(modules) for pair in combinations(ids, 2)}
    return frozenset(key for key in apart if key in now)


def read_apart(text: Any) -> FrozenSet[str]:
    """The pairs kept apart, as the project keeps them (``dump_apart``); none from what cannot be read."""
    try:
        value = json.loads(text) if isinstance(text, str) and text else []
    except ValueError:
        return frozenset()
    return frozenset(key for key in value if isinstance(key, str)
                     and re.fullmatch(r"m[1-9][0-9]*\|m[1-9][0-9]*", key)) if isinstance(value, list) else frozenset()


def dump_apart(apart: Iterable[str]) -> str:
    return json.dumps(sorted(apart, key=lambda key: [_number(name) for name in key.split("|")]))


def _layer_of(row: Dict[str, Any]) -> str:
    return row.get("layer_id") or row.get("layer_name") or ""


def identity(row: Dict[str, Any]) -> str:
    """What makes two widgets one: all but their choice, what only shows them and how they look."""
    skipped = set(model._CHOICE_KEYS + model._SHOWN_KEYS + _ANY_LOOK + _LOOKS.get(row.get("kind"), ()))
    held = {key: value for key, value in row.items() if key not in skipped and key not in ("layer_id", "layer_name")}
    held["layer"] = _layer_of(row)
    return json.dumps(held, sort_keys=True, ensure_ascii=False, default=str)


def _choice(row: Dict[str, Any]) -> Dict[str, Any]:
    return {key: row[key] for key in model._CHOICE_KEYS if key in row}


def _chooses(row: Dict[str, Any]) -> bool:
    """Whether the row chooses something: more than « Reset all » leaves it (``model.neutral``)."""
    return _choice(row) != _choice(model.neutral({"rows": [row]})["rows"][0])


def row_name(row: Dict[str, Any]) -> str:
    """A widget as the user knows it: its title; a choice made on the map (no widget shows it) by its layer."""
    if kinds.hidden(row.get("kind")):
        return str(row.get("layer_name") or row.get("kind") or "")
    return str(row.get("title") or row.get("field") or row.get("layer_name") or row.get("kind") or "")


def _zones(modules: Sequence[Dict[str, Any]], ids: Iterable[str]) -> List[Tuple[str, str, str]]:
    """(layer, polygon, name) of each zone drawn in the panels ``ids``."""
    ids = set(ids)
    return [(_layer_of(row), row["wkt"], row_name(row)) for module in modules if module["id"] in ids
            for row in module["rows"] if row.get("kind") == MAP_ZONE and row.get("wkt")]


def merged(modules: Sequence[Dict[str, Any]], offer: Proposal) -> Tuple[List[Dict[str, Any]], Merged]:
    """The panels once ``offer`` is made: each panel gone handed its widgets to the one kept, which gets them after its
    own, under ids of its own. A widget the panel kept has already is left out; its choice goes to the one kept when
    that one chooses nothing and is the same widget to the letter, else it is said lost (``Merged.lost``). A chart
    moved forgets the choice it applied: the filter of the panel gone goes with it (the caller takes it off the
    layers, as a deletion does). The duos of the panels kept stay; a mate of a panel gone opens alone. A zone drawn
    for a raster that no widget of its duo reads after it goes (``model.settled``), said lost too.

    Raises:
        TooMany: A panel kept would hold more than ``model.MAX_ROWS`` widgets: nothing is merged.
        model.ModuleError: The panels of ``offer`` are not in ``modules``.
    """
    result = model._copy(list(modules))
    held = _held(result)
    if any(name not in held for name in offer.ids()):
        raise model.ModuleError("These panels have no longer one title in one stack.")
    added, left_out, lost = 0, [], []
    for kept_id, gone_id in offer.merges:
        kept, gone = held[kept_id], held[gone_id]
        rows = kept["rows"]
        known = {identity(row): row for row in rows}
        for row in gone["rows"]:
            same = known.get(identity(row))
            if same is not None:
                if not kinds.hidden(row.get("kind")):
                    left_out.append(row_name(row))
                if _choice(row) != _choice(same) and _chooses(row):
                    taken = model.with_choices({"rows": [same]}, [dict(row, id=same["id"])])["rows"][0]
                    if not _chooses(same) and _choice(taken) == _choice(row):
                        same.clear()
                        same.update(taken)  # the same widget, that chose nothing here: it takes the choice made there
                    else:
                        lost.append(row_name(row))  # a choice made on the map too: said by its layer
                continue
            moved = model._copy(row)
            moved["id"] = model.new_row_id(kept)
            moved.pop("applied_pick", None)
            rows.append(moved)
            known[identity(moved)] = moved
            added += not kinds.hidden(row.get("kind"))
        rows.sort(key=lambda row: kinds.hidden(row.get("kind")))  # what no widget shows comes last, as ``with_row``
        count = len(model.widget_rows(rows))
        if count > model.MAX_ROWS:
            raise TooMany(kept["title"], count)
    gone_ids = {gone for _kept, gone in offer.merges}
    result = [module for module in result if module["id"] not in gone_ids]
    for kept_id, _gone in offer.merges:
        result = model.with_module(result, held[kept_id])
    result = model.settled(result)
    # A zone no widget of its duo reads any more goes (``model.settled``): the mate left alone held it for the panel
    # merged away, or it came into a duo that reads no such raster. Said, as a choice not kept.
    drawn = {(layer, wkt) for layer, wkt, _name in _zones(result, [module["id"] for module in result])}
    lost += [name for layer, wkt, name in _zones(modules, offer.ids()) if (layer, wkt) not in drawn]
    return result, Merged(added, tuple(left_out), tuple(dict.fromkeys(lost)))


def unmerged(current: Sequence[Dict[str, Any]], before: Sequence[Dict[str, Any]], after: Sequence[Dict[str, Any]],
             offer: Proposal) -> List[Dict[str, Any]]:
    """The panels once the merge ``offer`` is taken back: those it changed (the panels kept, gone, left alone) as they
    were ``before`` it, at their places; the others as they are now, a panel made since last.

    ``after``: the panels as the merge saved them. What the merge took off the layers is the caller's to put back.

    Raises:
        model.ModuleError: One of the panels it changed changed since, or a duo of one of them (its link is written on
            the lower panel), or a panel took the id of one gone.
    """
    was, made, now = _held(before), _held(after), _held(current)
    ids = offer.ids()

    def touching(modules):
        return {pair for pair in model.duos(modules).items() if ids & set(pair)}
    if any(made.get(name) != now.get(name) for name in ids) or any(name not in was for name in ids) \
            or touching(current) != touching(after):
        raise model.ModuleError("These panels changed since they were merged.")
    result = [model._copy(was[module["id"]]) if module["id"] in ids else now[module["id"]]
              for module in before if module["id"] in ids or module["id"] in now]
    result += [module for module in current if module["id"] not in was]
    return model.settled(model._copy(result))


def agent_note(modules: Sequence[Dict[str, Any]], module_id: str, apart: Iterable[str] = ()) -> str:
    """For the model, after a tool made or renamed ``module_id``: the panels of its title in its stack that FilterMate
    now offers to merge it with; "" for none."""
    apart = set(apart)
    others = [name for name in twins_of(modules, module_id) if pair_key(module_id, name) not in apart]
    if not others:
        return ""
    held = _held(modules)
    module = held[module_id]
    return (f"The {'upper' if module['place'] == 'top' else 'lower'} stack has another custom panel titled "
            f"{module['title']!r}: " + ", ".join(f"{held[name]['title']} ({name})" for name in others)
            + ". FilterMate now offers the user, in these panels, to merge them or to keep both. Say so in one "
              "sentence; do not merge them yourself.")


def agent_notes(modules: Sequence[Dict[str, Any]], module_ids: Iterable[str], apart: Iterable[str] = ()) -> str:
    """``agent_note`` of each panel of ``module_ids`` still there, each said once."""
    apart, held = set(apart), _held(modules)
    said = [agent_note(modules, name, apart) for name in dict.fromkeys(module_ids) if name in held]
    return " ".join(dict.fromkeys(text for text in said if text))
