"""Two custom panels of one title in one stack, and the one panel they make (asked on 18/12/2026).

A duo made again (« + », the agent, by hand) left two upper panels « Aménités », in two duos. FilterMate offers to merge
them; the user may keep both, for each pair once (a pair kept apart is not offered again while both are twins).
FILTERING, EXPLORING and AGENT are no custom panels: they never count. Independent of QGIS and Qt.

The panel kept is the older one, the first of the project (or the one whose menu asked): its title, its icon, its place,
its options and the buttons of its margin stay its own. The widgets of the other one follow its own, in the order it
shows them, those it had already left out; a card of the other one stays whole (a list under the list it depends on).
Two widgets are one when they are of one kind, on one layer, of one field (or expression, or aggregate): what only says
how a widget looks (bars or a pie, the columns of the results) or what its layer held when it was made does not part
them.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import choosers, kinds, model
from .duos import FILTERING
from .map_zone import MAP_ZONE
from .similar_objects import LIKENESS, SHOWN as ALIKE_SHOWN, SIMILAR_OBJECTS
from .zone_values import ZONE_VALUES

# What only shows a widget, beside ``model._SHOWN_KEYS``: a chart in bars or in a pie of one field is one widget, so are
# the results of one layer whatever their columns. Not the mode of a chart: a histogram chooses bounds, bars values
# (``widget_types.pick_criterion``).
_SHOWN = {"chart": ("shape", "label_expression"), "values": ("look", "labels"), "stat": ("look",),
          "summary": ("statistics",), choosers.RECORD: ("fields", "subtitle", "related"),
          choosers.RESULTS: ("fields", "related")}
# What a widget chooses among, as its layer held it when it was made: it does not part two widgets, but a choice made
# among other values or bounds is not taken by the other one.
_AMONG = {"values": ("values",), "range": ("minimum", "maximum", "integer")}
# What goes with the choice of a widget: the objects a search found, of which some are rejected (``similar_objects``),
# what the layer selector keeps beside the features chosen (``spatial``).
_WITH_CHOICE = {SIMILAR_OBJECTS: ALIKE_SHOWN, "spatial": ("by_layer",), **model._CHOICE_MODE}
# What parts two widgets though it only shows them (``model._SHOWN_KEYS``: a segment clicked asks no pass): the
# values of a zone measure its pixels or their slope, two widgets of one raster (D10 of the audit of 21/12/2026)
_PARTS = {ZONE_VALUES: ("quantity",)}
# The choices of a widget (``model._CHOICE_KEYS``), and the one a chart applied (Filter applies it again)
_CHOICES = model._CHOICE_KEYS + ("applied_pick",)
# A card of the panel gone named by a code the panel kept has already: another code (« a », « c »: no title)
_CODES = tuple("abcdefghijklmnopqrstuvwxyz") + tuple(str(number) for number in range(1, 100))


class TooMany(model.ModuleError):
    """The panel kept would hold more widgets than a panel may (``model.MAX_ROWS``), or more choices made on the map
    (``on_map``: a project read again keeps that many)."""

    def __init__(self, title: str, count: int, on_map: bool = False) -> None:
        super().__init__(f"{title!r} would hold {count} {'choices made on the map' if on_map else 'widgets'}; a "
                         f"panel holds {model.MAX_ROWS} at most.")
        self.title, self.count, self.on_map = title, count, on_map


class Explorer(model.ModuleError):
    """The panel gone opens with FILTERING in the place of EXPLORING, and the panel kept with ``mate``: one of them
    would lose its place."""

    def __init__(self, mate: str) -> None:
        super().__init__("One of these panels opens with FILTERING, the other one with another panel.")
        self.mate = mate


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
    whose choice was not the same and stays the one of the panel kept; ``explorer``, the panel kept when it opens
    with FILTERING now in the place of the panel gone."""

    added: int = 0
    left_out: Tuple[str, ...] = ()
    lost: Tuple[str, ...] = ()
    explorer: str = ""


def title_key(title: Any) -> str:
    """A title as two panels are compared by: no case, no space at its ends, one space between its words, an accent
    typed in one piece or in two (NFC)."""
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(title or "")).strip().casefold())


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
    """The pairs kept apart, as the project keeps them (``dump_apart``), each as ``pair_key`` writes it; none from what
    cannot be read."""
    try:
        value = json.loads(text) if isinstance(text, str) and text else []
    except ValueError:
        return frozenset()
    found = [key.split("|") for key in value if isinstance(key, str)
             and re.fullmatch(r"m[1-9][0-9]*\|m[1-9][0-9]*", key)] if isinstance(value, list) else []
    return frozenset(pair_key(first, second) for first, second in found if first != second)


def dump_apart(apart: Iterable[str]) -> str:
    return json.dumps(sorted(apart, key=lambda key: [_number(name) for name in key.split("|")]))


def _layer_of(row: Dict[str, Any]) -> str:
    return row.get("layer_id") or row.get("layer_name") or ""


def identity(row: Dict[str, Any]) -> str:
    """What makes two widgets one: all but their choice, what only shows them and what they choose among."""
    kind = row.get("kind")
    skipped = set(_CHOICES + model._SHOWN_KEYS + ("id",) + _SHOWN.get(kind, ()) + _AMONG.get(kind, ())
                  + _WITH_CHOICE.get(kind, ())) - set(_PARTS.get(kind, ()))
    held = {key: value for key, value in row.items() if key not in skipped and key not in ("layer_id", "layer_name")}
    held["layer"] = _layer_of(row)
    return json.dumps(held, sort_keys=True, ensure_ascii=False, default=str)


def _choice(row: Dict[str, Any]) -> Dict[str, Any]:
    return {key: row[key] for key in _CHOICES + _WITH_CHOICE.get(row.get("kind"), ()) if key in row}


def _nothing(row: Dict[str, Any]) -> Dict[str, Any]:
    """``row`` choosing nothing, as « Reset all » leaves it (``model.neutral``); « Similar objects » as made, no search
    made yet."""
    row = model._copy(row)
    model._choose_nothing(row)
    if row.get("kind") == SIMILAR_OBJECTS:
        row.update(likeness=LIKENESS, rejected=[], near=0, found=[], searched_from="")
    return row


def _chooses(row: Dict[str, Any]) -> bool:
    """Whether the row chooses something: more than « Reset all » leaves it."""
    return _choice(row) != _choice(_nothing(row))


def _takes(same: Dict[str, Any], row: Dict[str, Any]) -> bool:
    """``same``, a widget of the panel kept, takes the choice of ``row``, the same widget come from the panel gone,
    when it chooses nothing itself, among the same values or bounds. Whether it took it."""
    if _chooses(same) or any(same.get(key) != row.get(key) for key in _AMONG.get(row.get("kind"), ())):
        return False
    for key in _CHOICES + _WITH_CHOICE.get(row.get("kind"), ()):
        same.pop(key, None)
    same.update(model._copy(_choice(row)))
    return True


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


def _reads(rows: Iterable[Dict[str, Any]], zone: Dict[str, Any]) -> bool:
    """Whether a widget of ``rows`` reads the raster of ``zone``: by its id or its name (``model.settled``)."""
    return any(row.get("kind") != MAP_ZONE and (zone.get("layer_id") and row.get("layer_id") == zone["layer_id"]
                                                or zone.get("layer_name") and row.get("layer_name") == zone["layer_name"])
               for row in rows)


def _free_code(code: str, used: Iterable[str]) -> str:
    """``code`` for a card come from the panel gone, another one when a card of the panel kept bears it: two cards of
    one code side by side would make one. A name the card shows takes a number (« Choose 2 »)."""
    used = set(used)
    if code not in used:
        return code
    if model.card_title(code):
        number = 2
        while f"{code[:model.MAX_ROW_TITLE - 1 - len(str(number))]} {number}" in used:
            number += 1
        return f"{code[:model.MAX_ROW_TITLE - 1 - len(str(number))]} {number}"
    return next((name for name in _CODES if name not in used), code)


class _Into:
    """A panel kept, as the rows of a panel gone come into it (``merged``)."""

    def __init__(self, module: Dict[str, Any], report: Dict[str, Any]) -> None:
        self.module, self.report = module, report
        self.widgets = model.widget_rows(module["rows"])
        self.hidden = [row for row in module["rows"] if kinds.hidden(row.get("kind"))]
        self.known = {identity(row): row for row in module["rows"]}
        self.taken = {row["id"] for row in module["rows"]}

    def _twin(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The widget of the panel kept that ``row`` is, None for none: it takes the choice of ``row`` when it can,
        else that choice is said lost."""
        same = self.known.get(identity(row))
        if same is None:
            return None
        if not kinds.hidden(row.get("kind")):
            self.report["left_out"].append(row_name(row))
        if _chooses(row) and _choice(row) != _choice(same):
            if _takes(same, row):
                self.report["came"].add(same["id"])
            else:
                self.report["lost"].append(row_name(row))  # a choice made on the map too: said by its layer
        return same

    def _moved(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """``row`` under an id of the panel kept, with its choice (a chart, the one it applied: Filter applies it
        again where it is now)."""
        moved, number = model._copy(row), 1
        while f"{self.module['id']}.w{number}" in self.taken:
            number += 1
        moved["id"] = f"{self.module['id']}.w{number}"
        self.taken.add(moved["id"])
        self.known[identity(moved)] = moved
        self.report["came"].add(moved["id"])
        return moved

    def card(self, rows: Sequence[Dict[str, Any]]) -> None:
        """A widget of the panel gone, or the widgets of one of its cards: they come together after the widgets of the
        panel kept, or after the card of the panel kept whose first widget is the first of theirs (the places of a
        district come under its list there, ``choosers.under``)."""
        head, moving = None, []
        for index, row in enumerate(rows):
            same = self._twin(row)
            if same is None:
                moving.append(self._moved(row))
            elif index == 0:
                head = same
        self.report["added"] += len(moving)
        code = rows[0].get("card") or ""
        if not moving or not code:
            self.widgets += moving
            return
        if head is not None and head.get("card"):
            at = next(index for index, row in enumerate(self.widgets) if row is head)
            while at + 1 < len(self.widgets) and self.widgets[at + 1].get("card") == head["card"]:
                at += 1
            code, self.widgets[at + 1:at + 1] = head["card"], moving
        else:
            code = _free_code(code, (row.get("card") for row in self.widgets))
            self.widgets += moving
        for moved in moving:
            moved["card"] = code

    def on_map(self, row: Dict[str, Any]) -> None:
        """A choice made on the map: it comes last, as ``model.with_row`` keeps them."""
        if self._twin(row) is None:
            self.hidden.append(self._moved(row))

    def rows(self) -> List[Dict[str, Any]]:
        """The rows of the panel kept now.

        Raises:
            TooMany: More widgets than a panel holds, or more choices made on the map than a project read keeps.
        """
        for count, on_map in ((len(self.widgets), False), (len(self.hidden), True)):
            if count > model.MAX_ROWS:
                raise TooMany(self.module["title"], count, on_map)
        return self.widgets + self.hidden


def _runs(rows: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """The widgets of ``rows`` one by one, those of one card together (``model.shared_cards``)."""
    found: List[List[Dict[str, Any]]] = []
    for row in rows:
        if row.get("card") and found and found[-1][-1].get("card") == row["card"]:
            found[-1].append(row)
        else:
            found.append([row])
    return found


def _one_choice(modules: List[Dict[str, Any]], kept: Iterable[str], came: set, lost: List[str]) -> None:
    """The results and the card of a feature of one layer show one choice (``choosers.same_choice``): one come from a
    panel gone that chose another feature than a view of its duo now would have Filter keep both, nothing
    (``ModulesController._one_choice``). The choice of the duo kept stays; the other one is said lost."""
    held = _held(modules)
    for kept_id in kept:
        rows = [row for name in (kept_id, model.mate(modules, kept_id)) if name in held for row in held[name]["rows"]]
        own = [row for row in rows if row["id"] not in came and row.get("kind") in choosers.CARDS and row.get("chosen")]
        for row in rows:
            if row["id"] in came and row.get("kind") in choosers.CARDS and row.get("chosen") and any(
                    choosers.same_choice(row, other) and other["chosen"] != row["chosen"] for other in own):
                lost.append(row_name(row))
                row["chosen"] = []
                row.pop("name", None)


def merged(modules: Sequence[Dict[str, Any]], offer: Proposal,
           orders: Optional[Mapping[str, Sequence[str]]] = None) -> Tuple[List[Dict[str, Any]], Merged]:
    """The panels once ``offer`` is made: each panel gone handed its widgets to the one kept, which gets them after its
    own (a card whole, ``_Into.card``), under ids of its own. A widget the panel kept has already is left out; its
    choice goes to the one kept when that one chooses nothing, among the same values, else it is said lost
    (``Merged.lost``), as a feature chosen in the results that a card of the duo kept does not show. A chart moved
    keeps the choice it applied: the filter of the panel gone is taken off the layers (by the caller, as a deletion
    does), Filter applies it again in the panel kept. The duos of the panels kept stay; a mate of a panel gone opens
    alone, and a zone it held for a raster that the panel kept reads now goes there with that raster. A zone that no
    widget of its duo reads after it goes (``model.settled``), said lost too. A panel gone in the place of EXPLORING
    hands that place to the panel kept.

    ``orders``: the ids of the rows of a panel as it shows them (a session may have moved them); the others follow,
    as they were made.

    Raises:
        TooMany: A panel kept would hold more than ``model.MAX_ROWS`` widgets, or choices made on the map: nothing is
            merged.
        Explorer: The panel gone opens with FILTERING and the panel kept with another panel.
        model.ModuleError: The panels of ``offer`` are not in ``modules``.
    """
    result = model._copy(list(modules))
    held = _held(result)
    if any(name not in held for name in offer.ids()):
        raise model.ModuleError("These panels have no longer one title in one stack.")
    report: Dict[str, Any] = {"added": 0, "left_out": [], "lost": [], "came": set()}
    above, explorer = model.explorers(result), ""
    into = {}
    for kept_id, gone_id in offer.merges:
        kept, gone = held[kept_id], held[gone_id]
        if gone_id in above and kept_id not in above:
            mate = _custom_mate(result, kept_id)
            if mate:
                raise Explorer(held[mate]["title"])
            kept["duo"], explorer = FILTERING, kept_id
        into[kept_id] = _Into(kept, report)
        rank = {row_id: index for index, row_id in enumerate((orders or {}).get(gone_id, ()))}
        for run in _runs(sorted(model.widget_rows(gone["rows"]), key=lambda row: rank.get(row["id"], len(rank)))):
            into[kept_id].card(run)
        for row in gone["rows"]:
            if kinds.hidden(row.get("kind")):
                into[kept_id].on_map(row)
    for alone_id in offer.alone:
        # Its duo is undone: a zone it kept for the raster of the panel gone goes with that raster
        alone, kept_id = held[alone_id], offer.kept
        duo = into[kept_id].widgets + into[kept_id].hidden + [
            row for name in (model.mate(result, kept_id),) if name in held for row in held[name]["rows"]]
        zones = [row for row in alone["rows"] if row.get("kind") == MAP_ZONE
                 and not _reads(alone["rows"], row) and _reads(duo, row)]
        alone["rows"] = [row for row in alone["rows"] if all(row is not zone for zone in zones)]
        for zone in zones:
            into[kept_id].on_map(zone)
    for kept_id, rows in into.items():
        held[kept_id]["rows"] = rows.rows()
    gone_ids = {gone for _kept, gone in offer.merges}
    result = [module for module in result if module["id"] not in gone_ids]
    lost = report["lost"]
    _one_choice(result, into, report["came"], lost)
    for kept_id in into:
        result = model.with_module(result, held[kept_id])
    result = model.settled(result)
    # A zone no widget of its duo reads any more goes (``model.settled``): it came into a duo that reads no such
    # raster. Said, as a choice not kept.
    drawn = {(layer, wkt) for layer, wkt, _name in _zones(result, [module["id"] for module in result])}
    lost += [name for layer, wkt, name in _zones(modules, offer.ids()) if (layer, wkt) not in drawn]
    return result, Merged(report["added"], tuple(report["left_out"]), tuple(dict.fromkeys(lost)), explorer)


def unmerged(current: Sequence[Dict[str, Any]], before: Sequence[Dict[str, Any]], after: Sequence[Dict[str, Any]],
             offer: Proposal) -> List[Dict[str, Any]]:
    """The panels once the merge ``offer`` is taken back: those it changed (the panels kept, gone, left alone) as they
    were ``before`` it, at their places among the others; the others as they are now, in their order of now, a panel
    made since last.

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
    order = [module["id"] for module in current if module["id"] not in ids and module["id"] in was]
    for index, module in enumerate(before):
        if module["id"] in ids:  # after the panel it followed then, wherever that one is now
            follows = next((other["id"] for other in reversed(before[:index]) if other["id"] in order), None)
            order.insert(order.index(follows) + 1 if follows is not None else 0, module["id"])
    result = [model._copy(was[name]) if name in ids else now[name] for name in order]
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
            + ". FilterMate now offers the user to merge them or to keep both. Say so in one "
              "sentence; do not merge them yourself.")


def agent_notes(modules: Sequence[Dict[str, Any]], module_ids: Iterable[str], apart: Iterable[str] = ()) -> str:
    """``agent_note`` of each panel of ``module_ids`` still there, each said once."""
    apart, held = set(apart), _held(modules)
    said = [agent_note(modules, name, apart) for name in dict.fromkeys(module_ids) if name in held]
    return " ".join(dict.fromkeys(text for text in said if text))
