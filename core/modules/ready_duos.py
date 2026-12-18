# -*- coding: utf-8 -*-
"""The duos « + » offers for a project, read in the links of its layers: deterministic, no model, nothing created.

The mockup of 16/12/2026: « Added from the links of the project. Above what is chosen, below what filters. » The
adapter (``adapters/modules/ready_duos.py``) reads the project into a ``ProjectProfile`` and its links; ``offers``
turns them into two or three ``Offer``, each of one to three SHORT duos:

- ``KEYS``: a layer in the middle of the links (the places), what holds it (the districts), what it holds (the
  visits): choose and count, compare, then one by one;
- ``NEAR``: a layer that no key links to that one, filtered by its distance to what is kept there;
- ``GUESSED``: layers whose fields look linked though nothing in the project says so. The links are written on the
  offer and stay to be confirmed: without them the duos are made of one layer alone;
- ``ALONE``: no link to read: the current layer, or the richest one.

A widget is the arguments of ``adapters/modules/rows.create_row``. The texts are English, as every text of
core/modules: a title is ``(message, *values)`` and goes through the words of the caller (``Duo.named``).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import profile
from .facets import Link
from .model import MAX_MODULES, MAX_TITLE

try:
    from ...filtermate_core.domain.stable_key import looks_like_key_name
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.domain.stable_key import looks_like_key_name

KEYS, NEAR, GUESSED, ALONE = "keys", "near", "guessed", "alone"
MOST_OFFERS = 3
MOST_LEVELS = 2  # the lists above the list of the middle layer: region, district, then the place
MOST_PICKED = 20000  # the features a list to choose from reads at most: beyond, the search of EXPLORING is faster
NEAR_METRES = 50  # the distance an offer by distance starts with, changed in its widget
FEW = 6  # the values that stand in a list of boxes: the second field of a duo, « open » or the state
CARD_FIELDS = 4  # of the card of a feature
# Numbers no one compares: coordinates, and what a GIS writes of the shape by itself.
SHAPE_WORDS = ("shape_", "st_area", "st_length", "st_perimeter", "objectid")
SHAPE_NAMES = frozenset(("x", "y", "z", "lon", "lat", "long", "longitude", "latitude", "area", "perimeter", "length",
                         "surface", "perimetre", "longueur", "coord_x", "coord_y"))

# The words, for the translation files: each goes through ``words`` (context « Modules »).
CHOOSE, FIGURES, COMPARED = "Choose", "In figures", "Against the whole"
CARD, LIST, MEAN, PER = "Card", "Results", "{} (average)", "{} per {}"
WHY_KEYS, WHY_KEY = "Keys {}", "Key {}"
WHY_GUESSED, WHY_GUESSES = "Guessed link: {}", "Guessed links: {}"
WHY_NEAR, WHY_ALONE = "No key: by the distance", "No link with another layer"
NAME_ONE, NAME_MANY, NAME_NEAR = "{}", "{}, in {} duos", "{} around what is kept in {}"
CARDS, NEARBY = "{}: cards", "{} nearby"
SAID = {"pick": "choice", "stat": "figures", "compare": "comparison", "record": "card", "results": "results",
        "spatial": "distance"}
# The forms the panels of an offer take (asked on 18/12/2026: « top and bottom, or duo, or single »): the two panels
# that open and filter together, the same two each chosen on its own, or their widgets in one panel.
DUO, APART, SINGLE = "duo", "apart", "single"
FORMS = (DUO, APART, SINGLE)

Widget = Dict[str, Any]
Words = Callable[[str], str]


@dataclass(frozen=True)
class Hints:
    """What the project itself says of a layer: the field its style is drawn by, the one its features are named by."""

    style: str = ""
    label: str = ""


@dataclass(frozen=True)
class Duo:
    """Two short panels that open together: what is chosen above, what filters below."""

    title: Tuple[Any, ...]
    above: Tuple[Widget, ...]
    below: Tuple[Widget, ...]

    def named(self, words: Words = str) -> str:
        return said(self.title, words)[:MAX_TITLE].rstrip()

    def said(self, words: Words = str) -> Tuple[str, str]:
        """What stands above, and below, in a few words: « Choice, figures », « type, open »."""
        return _parts(self.above, words), _parts(self.below, words)


@dataclass(frozen=True)
class Offer:
    """One line of « + ». ``links``: the links guessed, to add to the project once confirmed; ``plain``: the duos
    without them."""

    kind: str
    name: Tuple[Any, ...]
    why: Tuple[Any, ...]
    duos: Tuple[Duo, ...]
    links: Tuple[Link, ...] = ()
    plain: Tuple[Duo, ...] = ()

    def named(self, words: Words = str) -> str:
        return said(self.name, words)

    def reason(self, words: Words = str) -> str:
        return said(self.why, words)

    def made(self, confirmed: bool = False) -> Tuple[Duo, ...]:
        """The duos to create: those of the links only once they are ``confirmed``."""
        return self.duos if confirmed or not self.links else self.plain


def said(text: Sequence[Any], words: Words = str) -> str:
    """``(message, *values)`` in the words of the caller; a value that is itself such a message is said first."""
    message, values = text[0], [said(value, words) if isinstance(value, tuple) else value for value in text[1:]]
    try:
        return words(message).format(*values)
    except (IndexError, KeyError, ValueError):  # a translation that lost a place
        return message.format(*values)


def _parts(widgets: Sequence[Widget], words: Words) -> str:
    told = []
    for widget in widgets:
        kind = "compare" if widget.get("look") == "compare" else widget["kind"]
        told.append(words(SAID[kind]) if kind in SAID else widget["title"])
    if told and told[0] not in {widget["title"] for widget in widgets}:  # a field keeps the name it has
        told[0] = told[0][:1].upper() + told[0][1:]
    return ", ".join({name.casefold(): name for name in reversed(told)}[name] for name in dict.fromkeys(
        name.casefold() for name in told))


# --- reading a layer ----------------------------------------------------------------------------------------------


class _Layer:
    """A layer, with the fields that are worth a widget: not its keys, nor what the shape is made of."""

    def __init__(self, own: profile.LayerProfile, linked: FrozenSet[str], hints: Hints) -> None:
        self.id, self.name, self.count = own.layer_id, own.name, own.feature_count or 0
        self.spatial = own.geometry in (profile.POINT, profile.LINE, profile.POLYGON)
        self.own, self.hints = own, hints
        self.fields = [item for item in own.fields if item.name not in linked and not _of_shape(item.name)]
        read = replace(own, fields=tuple(self.fields))
        self.label = self._label(read)
        kinds = [item for item in profile._chart_fields(read) if item is not self.label and (
            item.name == hints.style or item.kind != profile.INTEGER or not _is_code(item.name))]
        style = [item for item in kinds if item.name == hints.style]
        self.kinds = style + [item for item in kinds if item not in style]  # what the map is coloured by comes first
        self.numbers = [item for item in profile._range_fields(read)
                        if item.kind == profile.REAL or not _is_code(item.name)]
        self.days = [item for item in self.fields if item.kind == profile.DATE and profile._readable(item)]

    def _label(self, read: profile.LayerProfile) -> Optional[profile.FieldProfile]:
        """The field its features are named by: the one the project shows them with, else an almost unique text."""
        texts = [item for item in read.fields if item.kind == profile.TEXT and profile._readable(item)]
        shown = next((item for item in texts if item.name == self.hints.label and (
            item.distinct is None or item.capped or 2 * item.distinct > self.count)), None)
        named = next((item for item in texts if item.distinct is None and any(
            hint in item.name.casefold() for hint in profile.NAME_HINTS)), None)
        return shown or (profile._label(read) if self.count else None) or named

    def without(self, names: Iterable[str]) -> "_Layer":
        """The layer once links are followed through ``names``: the lists above it choose by them."""
        names = set(names)
        if not names & {item.name for item in self.kinds}:
            return self
        other = copy.copy(self)
        other.kinds = [item for item in self.kinds if item.name not in names]
        return other

    @property
    def weight(self) -> int:
        """How much there is to choose and to filter with."""
        return bool(self.label) + bool(self.kinds) + bool(self.numbers) + bool(self.days)


def _of_shape(name: str) -> bool:
    lower = name.casefold()
    return lower in SHAPE_NAMES or lower.startswith(SHAPE_WORDS)


def _is_code(name: str) -> bool:
    """A number that names something: a postcode, an INSEE or a LAS code, not a measure."""
    lower = name.casefold()
    return any(word in lower for word in ("code", "insee", "siren", "siret", "postal")) or looks_like_key_name(
        name) or lower in ("cp", "id", "fid", "gid")


def _titled(item: profile.FieldProfile) -> str:
    return profile._name(item)


# --- the widgets --------------------------------------------------------------------------------------------------


def _pick(layer: _Layer, key: str = "") -> Optional[Widget]:
    if layer.label is None or not 2 <= layer.count <= MOST_PICKED:
        return None
    return dict(kind="pick", layer=layer.id, field=layer.label.name, title=layer.name, card=CHOOSE,
                **({"key": key} if key else {}))


def _count(layer: _Layer) -> Widget:
    return dict(kind="stat", layer=layer.id, aggregate="count", title=layer.name, card=FIGURES)


def _choice_of(layer: _Layer, most: int = 2) -> List[Widget]:
    """A chart of its best field, then the values of a second one, few enough for boxes."""
    if not layer.kinds:
        return []
    first = layer.kinds[0]
    found = [dict(kind="chart", layer=layer.id, field=first.name, shape="bars", title=_titled(first))]
    second = next((item for item in layer.kinds[1:] if item.distinct is not None and item.distinct <= FEW), None)
    if second is not None:
        found.append(dict(kind="values", layer=layer.id, field=second.name, title=_titled(second)))
    return found[:most]


def _days(layer: _Layer) -> List[Widget]:
    return [dict(kind="period", layer=layer.id, field=item.name, title=_titled(item)) for item in layer.days[:1]]


def _range(layer: _Layer) -> List[Widget]:
    return [dict(kind="range", layer=layer.id, field=item.name, title=_titled(item)) for item in layer.numbers[:1]]


def _card_fields(layer: _Layer) -> List[str]:
    """What the card of a feature tells: its category, its number, its date, then the others in their order."""
    best = layer.kinds[:2] + layer.numbers[:1] + layer.days[:1]
    rest = [item for item in layer.fields if profile._readable(item)]
    names = dict.fromkeys(item.name for item in best + rest if item is not layer.label)
    return list(names)[:CARD_FIELDS]


def _related(layer: Optional[_Layer]) -> Dict[str, Any]:
    if layer is None:
        return {}
    fields = [item.name for item in layer.days[:1] + layer.kinds[:1]]
    return dict(related=dict(layer=layer.id, fields=fields, title=layer.name))


def _one(layer: _Layer, kind: str, key: str, child: Optional[_Layer], title: str) -> Optional[Widget]:
    """The card of a feature, or the list of those left; the two need a key each feature has its own value of."""
    if layer.label is None or not key:
        return None
    fields = _card_fields(layer)
    return dict(kind=kind, layer=layer.id, field=layer.label.name, key=key, title=(title,),
                fields=fields if kind == "record" else [item.name for item in layer.numbers[:1]], **_related(child))


def _kept(*widgets: Optional[Widget]) -> Tuple[Widget, ...]:
    return tuple(widget for widget in widgets if widget)


# --- the duos -----------------------------------------------------------------------------------------------------


def _family(centre: _Layer, above: Sequence[Tuple[_Layer, str]], child: Optional[_Layer], key: str) -> List[Duo]:
    """The duos of a layer, of those that hold it (the widest first, with its key) and of one it holds."""
    lists = [_pick(layer, own) for layer, own in above] + [_pick(centre, key)]
    figures = [_count(centre)] + ([_count(child)] if child else [])
    below = _choice_of(centre)
    card, results = _one(centre, "record", key, child, CARD), _one(centre, "results", key, child, LIST)
    numbers, days = _range(centre), _days(centre) or (_days(child) if child else [])
    compared = []
    if centre.numbers:
        best = centre.numbers[0]
        compared.append(dict(kind="stat", layer=centre.id, aggregate="mean", field=best.name, look="compare",
                             title=(MEAN, _titled(best)), card=COMPARED))
    if child:
        compared.append(dict(kind="stat", layer=child.id, aggregate="per", per=centre.id, look="compare",
                             title=(PER, child.name, centre.name), card=COMPARED))
    if not child and not (compared and (numbers or days)):  # one duo says it all: its list, its card, what is left
        filters = _kept(*(below[:1] or numbers or days), results)
        top = _kept(*lists, card) if card else _kept(*lists, *figures)
        return [Duo((centre.name,), top, filters)] if top and filters else []
    duos = []
    if below or numbers or days:
        duos.append(Duo((centre.name,), _kept(*lists, *figures), _kept(*(below or numbers or days))))
    if compared and below and (numbers or days):  # without a chart, the numbers are in the first one
        heart = _titled(centre.numbers[0]) if centre.numbers else days[0]["title"]
        duos.append(Duo((heart,), _kept(*compared), _kept(*numbers, *days)))
    last = _kept(*(_choice_of(child, 1) if child else []), results)
    if card and last:
        duos.append(Duo((child.name,) if child else (CARDS, centre.name), (card,), last))
    return duos


def _near(layer: _Layer, centre: _Layer, key: str, centre_key: str) -> Optional[Duo]:
    """``layer`` around what is kept of ``centre``: no key, the distance of a spatial filter, from every feature its
    layer shows (a field each one has: an expression that compares nothing is not read as a choice)."""
    filters = _choice_of(layer, 1) + _range(layer)
    every = centre_key or (centre.label.name if centre.label is not None else "")
    if not filters or not every:
        return None
    around = dict(kind="spatial", layer=centre.id, title=(NEARBY, layer.name), mode="custom_selection",
                  expression=profile.quote_identifier(every) + " IS NOT NULL", targets=[layer.id], filter_source=False,
                  settings=dict(geometric_predicates=["Intersect"], buffer_value=float(NEAR_METRES)))
    card = _one(layer, "record", key, None, CARD)
    return Duo((layer.name,), _kept(card, _count(layer)), _kept(around, *filters[:2]))


# --- the links nobody wrote ---------------------------------------------------------------------------------------


def _singular(name: str) -> str:
    word = name.casefold().replace("é", "e").replace("è", "e").strip()
    return word[:-1] if len(word) > 3 and word[-1] in "sx" else word


def guessed(layers: Sequence[profile.LayerProfile], links: Sequence[Link] = (),
            keys: Optional[Mapping[str, str]] = None) -> Tuple[List[Link], List[Link]]:
    """The links two fields look like, never followed until someone confirms them; then those only their names tell, for
    a caller that can compare their values (``adapters/modules/ready_duos.py``).

    Every value of a field of a layer is one of those a field of another layer has once each. Two small numbers prove
    nothing (1 to 8 are the keys of any layer): a number counts only under the name of the other layer (``quartier_id``
    and the layer « Quartiers »). A text of two values or more is enough by itself.
    """
    known = {frozenset((link.parent, link.child)) for link in links}
    found, named = [], []
    for parent in layers:
        if parent.remote or not parent.feature_count:
            continue
        word, key = _singular(parent.name), (keys or {}).get(parent.layer_id, "")
        unique = [item for item in parent.fields if item.values and None not in item.values
                  and item.distinct == parent.feature_count and len(item.values) >= 2]
        own_key = next((item for item in parent.fields if item.name == key), None)
        for child in layers:
            if child is parent or child.remote or frozenset((parent.layer_id, child.layer_id)) in known or (
                    child.feature_count or 0) < parent.feature_count:
                continue
            for own in unique:
                held = {str(value) for value in own.values}
                for item in child.fields:
                    values = {str(value) for value in item.values or () if value is not None}
                    if len(values) < 2 or not values <= held or (item.kind == profile.TEXT) != (
                            own.kind == profile.TEXT):
                        continue
                    if item.kind != profile.TEXT and not _names_it(item.name, word):
                        continue
                    found.append(((own.name != key, own.kind != profile.TEXT, -len(values), parent.name, child.name,
                                   own.name, item.name), Link(parent.layer_id, own.name, child.layer_id, item.name)))
            if own_key is not None:
                named += [Link(parent.layer_id, key, child.layer_id, item.name) for item in child.fields
                          if item.values is None and _names_it(item.name, word) and looks_like_key_name(item.name)
                          and (item.kind == profile.TEXT) == (own_key.kind == profile.TEXT)]
    chosen: Dict[FrozenSet[str], Link] = {}
    for _rank, link in sorted(found, key=lambda pair: pair[0]):
        chosen.setdefault(frozenset((link.parent, link.child)), link)
    return list(chosen.values()), [link for link in named if frozenset((link.parent, link.child)) not in chosen]


def _names_it(name: str, word: str) -> bool:
    """Whether a field says the name of a layer: ``quartier_id``, ``id_quartier``, ``idQuartier``."""
    bare = name.casefold().replace("é", "e").replace("è", "e")
    return len(word) >= 3 and (word in bare or word.replace(" ", "_") in bare)


# --- the offers ---------------------------------------------------------------------------------------------------


class _Project:
    def __init__(self, project: profile.ProjectProfile, links: Sequence[Link], hints: Mapping[str, Hints],
                 keys: Mapping[str, str], guesses: Optional[Sequence[Link]]) -> None:
        usable = [layer for layer in project.layers if not layer.remote and not layer.protected and layer.fields]
        names = {layer.layer_id for layer in usable}
        self.profiles = usable
        self.links = [link for link in dict.fromkeys(links) if link.parent in names and link.child in names
                      and link.parent != link.child]
        self.guessed = [link for link in guesses if link.parent in names and link.child in names
                        ] if guesses is not None else guessed(usable, self.links, keys)[0]
        linked: Dict[str, set] = {}
        for link in self.links + self.guessed:
            linked.setdefault(link.parent, set()).add(link.parent_field)
            linked.setdefault(link.child, set()).add(link.child_field)
        # A text that looks like a link is still worth a list by itself: only what the project declares is set aside.
        declared = {(side, name) for link in self.links for side, name in (
            (link.parent, link.parent_field), (link.child, link.child_field))}
        self.layers = {layer.layer_id: _Layer(layer, frozenset(
            item.name for item in layer.fields if item.name in linked.get(layer.layer_id, ())
            and ((layer.layer_id, item.name) in declared or item.kind != profile.TEXT)),
            hints.get(layer.layer_id, Hints())) for layer in usable}
        self.keys = keys

    def key(self, layer_id: str, links: Sequence[Link]) -> str:
        """The field each feature of a layer has its own value of: the one its links follow, else its unique key."""
        return next((link.parent_field for link in links if link.parent == layer_id), "") or self.keys.get(layer_id, "")

    def family(self, centre_id: str, links: Sequence[Link]) -> Tuple[List[Duo], List[Link]]:
        """The duos around a layer, and the links they follow."""
        centre, followed, above, at = self.layers[centre_id], [], [], centre_id
        while len(above) < MOST_LEVELS:
            holder = max((link for link in links if link.child == at and link.parent not in [centre_id] + [
                layer.id for layer, _key in above] and self.layers[link.parent].label is not None),
                key=lambda link: (-self.layers[link.parent].count, link.parent), default=None)
            if holder is None:
                break
            followed.insert(0, holder)
            above.insert(0, (self.layers[holder.parent], holder.parent_field))
            at = holder.parent
        held = max((link for link in links if link.parent == centre_id),
                   key=lambda link: (self.layers[link.child].weight, self.layers[link.child].count, link.child),
                   default=None)
        if held is not None:
            followed.append(held)
        child = self.layers[held.child].without([held.child_field]) if held is not None else None
        centre = centre.without(link.child_field for link in followed if link.child == centre_id)
        return _family(centre, above, child, self.key(centre_id, links)), followed


def _named(centre: _Layer, duos: Sequence[Duo]) -> Tuple[Any, ...]:
    return (NAME_MANY, centre.name, len(duos)) if len(duos) > 1 else (NAME_ONE, centre.name)


def _centres(project: _Project, links: Sequence[Link], current: str) -> List[str]:
    """The layers in the middle of the links, the best first: one held and that holds, then the current one, then the
    one with the most to say."""
    names = {side for link in links for side in (link.parent, link.child)}

    def rank(name: str) -> Tuple[Any, ...]:
        layer = project.layers[name]
        sides = (any(link.child == name for link in links) + any(link.parent == name for link in links))
        return (-sides, name != current, not layer.spatial, -layer.weight, -layer.count, layer.name.casefold(), name)

    return sorted(names, key=rank)


def _there(duo: Duo, shown: FrozenSet[Tuple[str, str, str]]) -> bool:
    """Whether the panels of the project already show most of what a duo would."""
    own = {(widget["kind"], widget["layer"], widget.get("field", "")) for widget in duo.above + duo.below}
    return len(own & shown) >= profile.SIMILAR * len(own)


def _shown(modules: Sequence[Dict[str, Any]]) -> FrozenSet[Tuple[str, str, str]]:
    return frozenset((row.get("kind"), row.get("layer_id"), row.get("field", ""))
                     for module in modules for row in module.get("rows", ()))


def there(duo: Duo, modules: Sequence[Dict[str, Any]]) -> bool:
    """Whether the panels of the project already show most of what ``duo`` would: ``offers`` leaves it out, and so
    does what creates an offer made before they were there."""
    return _there(duo, _shown(modules))


def offers(project: profile.ProjectProfile, links: Sequence[Link] = (), hints: Optional[Mapping[str, Hints]] = None,
           keys: Optional[Mapping[str, str]] = None, modules: Sequence[Dict[str, Any]] = (), current: str = "",
           limit: int = MOST_OFFERS, guesses: Optional[Sequence[Link]] = None) -> List[Offer]:
    """The duos to offer, the best first; none when nothing can be chosen nor filtered.

    Args:
        links: The links the project and its databases declare (``adapters/modules/links.py``).
        hints: What the project says of its layers.
        keys: ``{layer: a field each feature has its own value of}``.
        modules: The panels of the project: a duo already there is not offered again, and each takes room.
        current: The layer the user works on.
        guesses: The links guessed, checked by the caller; None to read them in the values of the profile.
    """
    read = _Project(project, links, hints or {}, keys or {}, guesses)
    shown = _shown(modules)
    found: List[Offer] = []
    told: set = set()  # the layers an offer already speaks of
    used = {layer_id for _kind, layer_id, _field in shown}  # those the panels of the project do

    def add(kind: str, duos: Sequence[Duo], name: Any, why: Tuple[Any, ...], layers: Iterable[str],
            guesses: Sequence[Link] = (), plain: Sequence[Duo] = ()) -> None:
        kept = tuple(duo for duo in duos if not _there(duo, shown))
        if kept:
            found.append(Offer(kind, name(kept) if callable(name) else name, why, kept, tuple(guesses), tuple(plain)))
            told.update(layers)

    first, lead = None, []
    for kind, followable in ((KEYS, read.links), (GUESSED, read.links + read.guessed)):
        for centre_id in _centres(read, followable, current):
            centre = read.layers[centre_id]
            if centre_id in told:
                continue
            duos, followed = read.family(centre_id, followable)
            guesses = [link for link in followed if link in read.guessed]
            if not followed or bool(guesses) != (kind == GUESSED):
                continue
            family = {side for link in followed for side in (link.parent, link.child)}
            if first is not None and family <= told | used:
                continue  # the same links seen from their other end
            first = first or (centre if duos else None)
            told.update(family if duos else ())
            fields = list(dict.fromkeys(link.child_field for link in guesses or followed))
            why = ((WHY_GUESSES if len(fields) > 1 else WHY_GUESSED) if guesses else
                   WHY_KEYS if len(fields) > 1 else WHY_KEY)
            plain = (read.family(centre_id, read.links)[0] or _alone(read, centre)) if guesses else ()
            before = len(found)
            add(kind, duos, lambda kept, centre=centre: _named(centre, kept), (why, ", ".join(fields)),
                family, guesses, plain)
            if centre is first:
                lead.extend(found[before:])

    # What no key links to the first family, around what it keeps.
    joined = {side for link in read.links + read.guessed for side in (link.parent, link.child)}
    near = []
    if first is not None and first.spatial:
        free = [layer for name, layer in read.layers.items() if name not in joined and layer.spatial and layer.count]
        for layer in sorted(free, key=lambda item: (item.id != current, -item.weight, -item.count, item.name)):
            duo = _near(layer, first, read.keys.get(layer.id, ""), read.key(first.id, read.links))
            if duo is not None:
                near.append((layer, duo))
    for layer, duo in near:
        if layer.id not in told and len(found) < limit:
            add(NEAR, [duo], (NAME_NEAR, layer.name, first.name), (WHY_NEAR,), [layer.id])
            break
    if not found:
        for layer in sorted((item for item in read.layers.values() if item.id not in used),
                            key=lambda item: (item.id != current, -item.weight, -item.count, item.name)):
            add(ALONE, _alone(read, layer), (NAME_ONE, layer.name), (WHY_ALONE,), [layer.id])
            if len(found) >= limit:
                break
    order = {KEYS: 0, NEAR: 1, GUESSED: 2, ALONE: 3}
    best = lead[0] if lead else None  # the family the one by distance turns around, guessed or not

    def place(offer: Offer) -> int:
        return -1 if offer is best else order[offer.kind]

    ranked = sorted(found, key=place)
    if len(ranked) > limit:  # one of each kind before a second family
        firsts = [next(offer for offer in ranked if offer.kind == kind) for kind in dict.fromkeys(
            offer.kind for offer in ranked)]
        ranked = sorted((firsts + [offer for offer in ranked if offer not in firsts])[:limit],
                        key=place)
    room = (MAX_MODULES - len(modules)) // 2
    return [offer for offer in ranked if max(len(offer.duos), len(offer.plain)) <= room]


def _alone(read: _Project, layer: _Layer) -> List[Duo]:
    return _family(layer, [], None, read.keys.get(layer.id, ""))
