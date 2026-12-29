# -*- coding: utf-8 -*-
"""The duos « + » offers for a project, read in the links of its layers: deterministic, no model, nothing created.

The mockup of 16/12/2026: « Added from the links of the project. Above what is chosen, below what filters. » The
adapter (``adapters/modules/ready_duos.py``) reads the project into a ``ProjectProfile`` and its links; ``offers``
turns them into two or three ``Offer``, each of one to three SHORT duos:

- ``KEYS``: a layer in the middle of the links (the places), what holds it (the districts), what it holds (the
  visits): choose and count, compare, then one by one;
- ``NEAR``: a layer that no key links to that one, filtered by its distance to what is kept there;
- ``GUESSED``: layers whose fields look linked though the project does not declare it: a form or a join says it, or
  only their values. The links are written on the offer and stay to be confirmed: without them the duos are made of
  one layer alone;
- ``AROUND``: a layer no family speaks of, as FILTERING filters (asked on 18/12/2026, an extract of OpenStreetMap
  without any link): above its best category to click and its names, below the other layers within a distance of what
  is chosen above;
- ``ALONE``: no link to read and no other layer around: the current layer, or the richest one.

A field worth nothing is in no widget (``profile.flaw``: an identifier, empty, one value; a web address is a link of
the card only), and a layer of fewer than two features or without a field to choose by has no duo: it can still be
filtered by the distance. A widget is the arguments of ``adapters/modules/rows.create_row``. The texts are English, as
every text of core/modules: a title is ``(message, *values)`` and goes through the words of the caller
(``Duo.named``).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
import math
import re
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from . import profile
from .facets import Link
from .model import MAX_MODULES, MAX_TITLE

try:
    from ...filtermate_core.domain.stable_key import looks_like_key_name
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.domain.stable_key import looks_like_key_name

KEYS, NEAR, GUESSED, ALONE, AROUND = "keys", "near", "guessed", "alone", "around"
MOST_OFFERS = 3
MOST_LEVELS = 2  # the lists above the list of the middle layer: region, district, then the place
MOST_PICKED = 20000  # the features a list to choose from reads at most: beyond, the search of EXPLORING is faster
NEAR_METRES = 50  # the distance an offer by distance starts with, changed in its widget
# The distances an offer around a layer filters at, in metres: about twice the distance between its features
# (``near_metres``), rounded up to one of these, as a person says it.
STEPS = (50, 100, 150, 200, 300, 500, 1000, 2000, 5000, 10000)
# The layers around a layer an offer is made for: the most useful ones. They were filtered by the distance and
# counted under it (the review of 18/12/2026: filtering every other layer of the project replaced the filters of the
# other panels and of FILTERING there, and one layer being edited stopped it). Since 20/12/2026 none is ticked for
# the user (« Celles que je coche »): they only say which layers get an offer, the same ones as before.
COUNTED = 3
# The features of a layer at most for the layers around it: the spatial filter below reads every feature it shows
# at each Filter above, on the main thread (as many as a list to choose from reads, ``MOST_PICKED``)
MOST_AROUND = MOST_PICKED
FEW = 6  # the values that stand in a list of boxes: the second field of a duo, « open » or the state
MOST_FITS = 4  # the fields ``fits`` names for a widget: the best ones, a line the model reads
CARD_FIELDS = 4  # of the card of a feature
# Numbers no one compares: coordinates, and what a GIS writes of the shape by itself.
SHAPE_WORDS = ("shape_", "st_area", "st_length", "st_perimeter", "objectid")
COORDINATES = frozenset(("x", "y", "z", "lon", "lat", "long", "longitude", "latitude", "coord_x", "coord_y"))
SHAPE_NAMES = COORDINATES | frozenset(("area", "perimeter", "length", "surface", "perimetre", "longueur"))

# The words, for the translation files: each goes through ``words`` (context « Modules »).
CHOOSE, FIGURES, COMPARED = "Choose", "In figures", "Against the whole"
CARD, LIST, COUNT, MEAN, PER = "Card", "Results", "{} (count)", "{} (average)", "{} per {}"
WHY_KEYS, WHY_KEY = "Keys {}", "Key {}"
WHY_GUESSED, WHY_GUESSES = "Guessed link: {}", "Guessed links: {}"
# The same, when a form (« Value relation ») or a join of the project says every link of the offer (28/12/2026)
WHY_STATED = {"form": "Linked by a form: {}", "join": "Linked by a join: {}"}
WHY_NEAR, WHY_ALONE = "No key: by the distance", "No link with another layer"
# Decided on 20/12/2026: the invitation alone, without a distance nor a number of layers
WHY_AROUND = "Tick the layers to filter"
NAME_ONE, NAME_MANY, NAME_NEAR = "{}", "{}, in {} duos", "{} around what is kept in {}"
NAME_AROUND = "{} and the layers around"
CARDS, NEARBY, WITHIN = "{}: cards", "{} nearby", "Within {} m"
SAID = {"pick": "choice", "stat": "figures", "compare": "comparison", "record": "card", "results": "results",
        "spatial": "distance"}
# The forms the panels of an offer take (asked on 18/12/2026: « top and bottom, or duo, or single »): the two panels
# that open and filter together, the same two each chosen on its own, or their widgets in one panel. And the upper
# panel alone above FILTERING, which filters the layers around in the place of the lower one (asked on 20/12/2026:
# « filtering doit venir souvent avec des pannels optimisé spé widgets (mode exploring en haut), donc faciliter duo
# avec filtering en bas »): only for a duo FILTERING can stand for (``native_filter``). And the dashboard (A8 of
# 23/12/2026, once the grid of the panels window was there): the panels of ``SINGLE`` put on its page, as
# « Placement ▸ Dashboard » does for a panel that exists.
DUO, APART, SINGLE, ABOVE, DASHBOARD = "duo", "apart", "single", "above", "dashboard"
FORMS = (DUO, APART, SINGLE, ABOVE, DASHBOARD)

Widget = Dict[str, Any]
Words = Callable[[str], str]


@dataclass(frozen=True)
class Hints:
    """What the project itself says of a layer: the field its style is drawn by, the one its features are named by (a
    guess of QGIS when no one set it), the one the forms of the other layers name them by."""

    style: str = ""
    label: str = ""
    form: str = ""

    @property
    def names(self) -> Tuple[str, str]:
        """The fields its features may be named by, the surest first: a form lists them by its own, to choose one."""
        return self.form, self.label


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


def native_filter(duo: Duo) -> Optional[Dict[str, Any]]:
    """What FILTERING does in the place of the lower panel of ``duo``, once its upper panel stands above FILTERING:
    ``{"layer", "targets", "predicates", "metres"}``, the layer chosen in above, the layers filtered around what is
    chosen (none: those the user ticks in FILTERING, which keeps the ones it has), by which relations and how far.
    None when the lower panel does what FILTERING does not: a key followed, or a filter from another layer than the
    one chosen in above."""
    chosen = {widget.get("layer") for widget in duo.above}
    for widget in duo.below:
        if widget.get("kind") != "spatial" or chosen != {widget.get("layer")}:
            continue
        settings = widget.get("settings") or {}
        return dict(layer=widget["layer"], targets=list(widget["targets"]),
                    predicates=list(settings.get("geometric_predicates") or ["Intersect"]),
                    metres=float(settings.get("buffer_value") or 0.0))
    return None


def panel_count(duos: Sequence[Duo], form: str) -> int:
    """How many panels Add makes of ``duos`` in the form ``form``, read in the duos alone (the button of the page,
    22/12/2026): one for each in a single panel (on the dashboard too), one above FILTERING for a duo it can stand for, two otherwise. A duo
    whose layers turn out to hold no widget makes none: what was made is said after (``ReadyDuos.made``)."""
    if form in (SINGLE, DASHBOARD):
        return len(duos)
    return sum(1 if form == ABOVE and native_filter(duo) is not None else 2 for duo in duos)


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


def layers_of(duos: Iterable[Duo]) -> Set[str]:
    """The ids of the layers the widgets of ``duos`` read: their own, the one whose features they count beside it
    (``related``, ``per``), those a spatial filter reaches (``targets``)."""
    found: Set[Any] = set()
    for widget in (widget for duo in duos for widget in (*duo.above, *duo.below)):
        found.update((widget.get("layer"), widget.get("per"), (widget.get("related") or {}).get("layer")))
        found.update(widget.get("targets") or ())
    return {name for name in found if name}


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


def explained(duo: Duo) -> Tuple[str, str]:
    """What stands above and below a duo in plain words, for the model to tell the user (English, as the answers of
    the tools): « the values of Type to click; the names, a click chooses one; the card of the one chosen » and « the
    layers the user ticks in it, within 150 m of what is chosen above (none is ticked yet) »."""
    return _plainly(duo.above), _plainly(duo.below)


def _plainly(widgets: Sequence[Widget]) -> str:
    parts, counted = [], []
    for widget in widgets:
        title, kind = said(widget["title"]) if isinstance(widget["title"], tuple) else widget["title"], widget["kind"]
        if kind == "stat" and widget.get("aggregate") == "count":
            counted.append(widget["title"][1] if widget["title"][:1] == (COUNT,) else title)
        elif kind == "spatial":
            metres, many = f"{widget['settings']['buffer_value']:g}", len(widget["targets"])
            around = (f"the {many} other layer{'s' * (many > 1)} within {metres} m of what is chosen above" if many
                      else f"the layers the user ticks in it, within {metres} m of what is chosen above (none is "
                           f"ticked yet)")
            parts.append(around if widget["title"][:1] == (WITHIN,) else f"{title}: within {metres} m of what is kept")
        else:
            parts.append({"chart": f"a histogram of {title}, a bar clicked chooses its span"
                          if widget.get("shape") == "histogram" else f"the values of {title} to click",
                          "pick": f"a list of {title} to choose one", "results": "the names, a click chooses one",
                          "record": "the card of the one chosen", "values": f"the values of {title} to tick",
                          "range": f"two bounds on {title}", "period": f"a period of {title}"}.get(kind, title))
    if counted:
        parts.append("how many features of " + ", ".join(counted) + " are left")
    return "; ".join(parts)


# --- reading a layer ----------------------------------------------------------------------------------------------


class _Layer:
    """A layer, with the fields that are worth a widget: not its keys, nor what the shape is made of, nor a field worth
    nothing (``profile.flaw``); a web address is kept for the card alone, as a link."""

    def __init__(self, own: profile.LayerProfile, linked: FrozenSet[str], hints: Hints) -> None:
        self.id, self.name, self.count = own.layer_id, own.name, own.feature_count or 0
        self.spatial = own.geometry in (profile.POINT, profile.LINE, profile.POLYGON)
        self.own, self.hints = own, hints
        flawed = profile.flaws(own)
        self.fields = [item for item in own.fields if item.name not in linked and not _of_shape(item.name)
                       and flawed.get(item.name) in (None, profile.LINK)]
        read = replace(own, fields=tuple(self.fields))
        self.label = self._label(read)
        kinds = [item for item in profile._chart_fields(read) if item is not self.label and (
            item.name == hints.style or item.kind != profile.INTEGER or not is_code(item.name))]
        style = [item for item in kinds if item.name == hints.style]
        self.kinds = style + [item for item in kinds if item not in style]  # what the map is coloured by comes first
        # A postcode read as a real (a file imported) is no more a measure (second review of 27/12/2026)
        self.numbers = [item for item in profile._range_fields(read) if not is_code(item.name)]
        self.days = [item for item in self.fields if item.kind == profile.DATE and profile._readable(item)]

    def _label(self, read: profile.LayerProfile) -> Optional[profile.FieldProfile]:
        """The field its features are named by: the one the project shows them with, else an almost unique text."""
        texts = [item for item in read.fields if item.kind == profile.TEXT and profile._readable(item)]
        shown = next((item for name in self.hints.names for item in texts if item.name == name and (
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

    @property
    def choosable(self) -> bool:
        """Whether it has something to choose: two features at least, or a count not known (a layer read late), and a
        field to choose them by."""
        return (self.own.feature_count is None or self.count >= 2) and self.weight > 0

    def useful(self, current: str) -> Tuple[Any, ...]:
        """Its place among the layers to offer, the most useful first: a category to click and names to choose by,
        then the layer the user works on, then the most features (never a layer of one feature: no duo)."""
        return (-(bool(self.kinds or self.numbers) + bool(self.label)), self.id != current, -self.weight, -self.count,
                self.name.casefold(), self.id)


def _of_shape(name: str) -> bool:
    lower = name.casefold()
    return lower in SHAPE_NAMES or lower.startswith(SHAPE_WORDS)


# A name with one of these words says how much, whatever it holds beside (« pop_insee », « nb_codes_postaux »)
_HOW_MUCH = frozenset(("pop", "population", "nb", "nbre", "nombre", "count", "taux", "rate", "part", "pct", "share", "revenu",
                       "revenus", "income", "total", "somme", "sum", "moyenne", "mean", "avg", "mediane", "median", "densite",
                       "density", "surface", "superficie", "area", "longueur", "length", "montant", "prix", "price", "med", "tx",
                       "conso", "consommation", "score", "volume", "hauteur", "height", "debit", "cout", "cost", "menages",
                       "habitants", "logements", "emplois", "households"))
_NAMES_ONE = ("code", "codes", "id", "fid", "gid")


def says_how_much(name: str) -> bool:
    """Whether a word of the name of a field is that of a measure (« pop_region », « insee_pop »)."""
    return any(word in _HOW_MUCH for word in re.split(r"[\W_]+", name.casefold()))


def is_code(name: str) -> bool:
    """A number that names something: a postcode, an INSEE or a LAS code, not a measure. « pop_insee » is one (review of
    27/12/2026), as « geocode_score » and « insee_pop »; « pop_code » is the code of a point of presence."""
    lower = name.casefold()
    words = [word for word in re.split(r"[\W_]+", lower) if word]
    if len(words) > 1 and says_how_much(name) and words[0] not in _NAMES_ONE and words[-1] not in _NAMES_ONE:
        return False
    return any(word in lower for word in ("code", "insee", "siren", "siret", "postal")) or looks_like_key_name(
        name) or lower in ("cp", "id", "fid", "gid")


def _titled(item: profile.FieldProfile) -> str:
    return profile._name(item)


def _known_by(layer: _Layer) -> str:
    """The field the features of ``layer`` are known by, "" for none: its label, else a name several features share
    (the 300 street names of 1 000 segments): a list to choose from takes it, and chooses them all."""
    if layer.label is not None:
        return layer.label.name
    # A field of a few categories names nothing, whatever its own name holds (review of 26/12/2026: « libre »,
    # « type_economie » were taken for names)
    texts = [item for item in layer.fields if item.kind == profile.TEXT and profile._readable(item)
             and item not in layer.kinds]
    found = next((item for name in layer.hints.names for item in texts if item.name == name), None) or next(
        (item for item in texts if any(hint in item.name.casefold() for hint in profile.NAME_HINTS)), None)
    return found.name if found is not None else ""


def fits(own: profile.LayerProfile, hints: Hints = Hints()) -> Dict[str, Any]:
    """The fields of a layer worth a widget, by what they hold, best first, as the dashboards of « + » choose them
    (``_Layer``): ``name`` the field its features are known by (what a list to choose from, the results and a card
    show), ``categories`` its fields of few values with how many each has (the one the map is coloured by first,
    then 3 to 8 values, then more: bars, a pie, boxes to tick), ``numbers`` those that measure (no code, no
    coordinate; a surface or a length of the shape last: a range, a histogram, a sum), ``dates`` its dates.
    ``MOST_FITS`` of each; what has no field is left out, {} for a layer with none of them.

    Asked on 26/12/2026 (« choix des bons widgets »): the model chose a field by its name, « + » by its values; this
    tells the model what « + » knows. By what the fields hold, not by widget (review of 26/12/2026): boxes to tick
    take up to ``profile.MAX_VALUES`` values where the duos stop at ``FEW``, a histogram takes a number; the model
    reads the count of values and chooses. ``name_doubt`` says when the name may not tell the features apart
    (``_name_doubt``)."""
    layer = _Layer(own, frozenset(), hints)
    flawed = profile.flaws(own)
    shaped = [item for item in own.fields if _of_shape(item.name) and item.name.casefold() not in COORDINATES
              and item.name not in flawed and not is_code(item.name)
              and not item.name.casefold().startswith(("objectid", "object_id"))]  # a row number of an export
    numbers = layer.numbers + profile._range_fields(replace(own, fields=tuple(shaped)))
    name = _known_by(layer)
    found = {"name": name,
             "name_doubt": _name_doubt(own, name),
             "categories": {item.name: item.distinct for item in layer.kinds[:MOST_FITS]},
             "numbers": [item.name for item in numbers[:MOST_FITS]],
             "dates": [item.name for item in layer.days[:MOST_FITS]]}
    return {kind: fields for kind, fields in found.items() if fields}


def _name_doubt(own: profile.LayerProfile, name: str) -> str:
    """Why the field ``name`` is not known to tell the features of ``own`` apart; "" when each of them, all read, has
    a value of its own in it, or when there is no such field. The distinct values counted are neither NULL nor blank,
    ``MAX_ZONE_FEATURES`` at most."""
    field = next((item for item in own.fields if item.name == name), None)
    if field is None:
        return ""
    count = own.feature_count
    if field.capped:
        return (f"not proven unique: more than {profile.MAX_ZONE_FEATURES} values for {count} features, "
                "not all compared")
    if field.distinct is None or count is None or own.count_guessed or field.distinct > count:
        return "not proven unique: the values or the count of features are not known exactly"
    if field.distinct < count:
        return f"{field.distinct} values for {count} features: names repeat or are missing"
    return "not proven unique: only the filtered features were read" if own.filtered else ""


# --- the widgets --------------------------------------------------------------------------------------------------


def _pick(layer: _Layer, key: str = "") -> Optional[Widget]:
    if layer.label is None or not 2 <= layer.count <= MOST_PICKED:
        return None
    return dict(kind="pick", layer=layer.id, field=layer.label.name, title=layer.name, card=CHOOSE,
                **({"key": key} if key else {}))


def _count(layer: _Layer) -> Widget:
    # Its title says it counts: the panel, its list and its figure all said « Places » (audit of 23/12/2026, B5)
    return dict(kind="stat", layer=layer.id, aggregate="count", title=(COUNT, layer.name), card=FIGURES)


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
    """What the card of a feature tells: its category, its number, its date, then the others in their order, a web
    address among them (a link)."""
    best = layer.kinds[:2] + layer.numbers[:1] + layer.days[:1]
    rest = [item for item in layer.fields if item.link or profile._readable(item)]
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


def near_metres(span: Optional[Tuple[float, float]], count: Optional[int]) -> int:
    """The distance the layers around a layer are filtered at, from what is chosen in it: twice the distance between
    its features were they spread evenly over its extent (the square root of its area for each one), rounded up to a
    step (50, 100, 150, 200 m…). A disc of that radius holds a dozen features of its own density: around each feature
    chosen, the next ones of the other layers, not the whole map. ``NEAR_METRES`` when its size is not known.

    The 272 amenities of La Valette spread over 1.15 km by 1.06 km, one each 67 m: 150 m, the distance Simon chose in
    FILTERING (18/12/2026).

    Args:
        span: The width and the height of its extent in metres (``profile.LayerProfile.span``, read by
            ``adapters/modules/project_profile.layer_span`` whatever its CRS).
        count: Its features.
    """
    if not span or not count or count < 2:
        return NEAR_METRES
    spacing = math.sqrt(max(span[0] * span[1], 0.0) / count)
    return next((step for step in STEPS if step >= 2 * spacing), STEPS[-1])


def _metres(layer: _Layer) -> int:
    return near_metres(layer.own.span, layer.count)


def _chart(layer: _Layer) -> List[Widget]:
    """The chart that chooses in ``layer``: the bars of its best category, else the histogram of its best number."""
    if layer.kinds:
        return [dict(kind="chart", layer=layer.id, field=layer.kinds[0].name, shape="bars",
                     title=_titled(layer.kinds[0]))]
    return [dict(kind="chart", layer=layer.id, field=item.name, shape="histogram", title=_titled(item))
            for item in layer.numbers[:1]]


def _above(layer: _Layer, key: str) -> List[Widget]:
    """What is chosen in a layer the duo « around » turns around: its best category to click and its names, a click on
    one shows its card; no list « All (272) ‹ › » beside the names, it would say them twice."""
    return _kept(*_chart(layer), _one(layer, "results", key, None, LIST), _one(layer, "record", key, None, CARD))


def _around(layer: _Layer, others: Sequence[_Layer], key: str) -> Optional[Duo]:
    """What is chosen in ``layer`` above (``_above``), the layers around it below, as FILTERING does with what
    EXPLORING chooses: a spatial filter from every feature it shows once the choice above is applied (``_every``),
    Intersect within ``near_metres``, the layer itself left as it is.

    The layers it filters are those the user ticks, none for them (decided on 20/12/2026, « Celles que je coche »:
    in the row of the filter, or in FILTERING under the upper panel). The ``others``, the most useful of the layers
    around, were ticked and counted under it: a duo filtered three layers nobody had chosen. An offer is still made
    only where there are some.

    The filter of each of the layers ticked is kept, AND the distance: what another panel or FILTERING set there
    stays, and each pass starts again from it (``pass_state.starting_point`` takes back what the last one wrote).
    When the choice above keeps nothing, the pass below is refused and its panel says so
    (``panel_pass.KEEPS_NOTHING``): the layers around keep what they held, as after any refused pass, and Undo or
    Unfilter take them back. Unfilter of the bar of the dock takes back the active layer alone, as everywhere: the
    layers around keep the distance from the last choice until the duo is unfiltered, or Undo.
    """
    above = _above(layer, key)
    if not above or not others:
        return None
    metres = _metres(layer)
    around = dict(kind="spatial", layer=layer.id, title=(WITHIN, metres), mode="custom_selection",
                  expression=_every(layer, key), targets=[], filter_source=False,
                  settings=dict(geometric_predicates=["Intersect"], buffer_value=float(metres),
                                other_layers_combine_operator="AND"))
    return Duo((layer.name,), above, _kept(around))


def _every(layer: _Layer, key: str) -> str:
    """An expression each feature of ``layer`` passes, and that compares something: one that compares nothing is not
    read as a choice (``spatial.chooses``). Its key is never NULL; without one, its name or its first field, NULL or
    not (a layer of memory, of a CSV)."""
    if key:
        return profile.quote_identifier(key) + " IS NOT NULL"
    field = profile.quote_identifier(layer.label.name if layer.label is not None else layer.own.fields[0].name)
    return f"{field} IS NOT NULL OR {field} IS NULL"


def _in_turn(layers: Sequence[_Layer], current: str, room: Callable[[], int]) -> Iterable[_Layer]:
    """The layers to make offers of, one after the other while there is ``room()`` for one more: the most useful first
    (``_Layer.useful``); the one the user works on, or asks about, takes the last place left when richer ones would
    fill them."""
    pending = sorted(layers, key=lambda item: item.useful(current))
    mine = next((item for item in pending if item.id == current), None)
    while pending and room() > 0:
        layer = mine if mine in pending and room() == 1 else pending[0]
        pending.remove(layer)
        yield layer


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
           limit: int = MOST_OFFERS, guesses: Optional[Sequence[Link]] = None,
           stated: Optional[Mapping[Link, str]] = None, named: bool = False, unconfirmed: bool = True) -> List[Offer]:
    """The duos to offer, the best first; none when nothing can be chosen nor filtered.

    Args:
        links: The links the project and its databases declare (``adapters/modules/links.py``).
        hints: What the project says of its layers.
        keys: ``{layer: a field each feature has its own value of}``.
        modules: The panels of the project: a duo already there is not offered again, and each takes room.
        current: The layer the user works on.
        guesses: The links guessed, checked by the caller; None to read them in the values of the profile.
        stated: Those of ``guesses`` a form or a join of the project says, and which of the two (``WHY_STATED``).
        named: Whether the user named ``current``: the offers with a widget or a link of it come before the others.
        unconfirmed: False to leave out what makes nothing without its guessed links (``Offer.made``), for a caller that
            cannot confirm them: it takes the place of no other offer.
    """
    read, stated = _Project(project, links, hints or {}, keys or {}, guesses), stated or {}
    shown = _shown(modules)
    found: List[Offer] = []
    own: List[Offer] = []  # those with a widget or a link of the layer the user named
    told: set = set()  # the layers an offer already speaks of
    # Those the panels of the project choose in: a layer only counted under another one is still to offer
    used = {layer_id for kind, layer_id, _field in shown if kind != "stat"}

    def add(kind: str, duos: Sequence[Duo], name: Any, why: Tuple[Any, ...], layers: Iterable[str],
            guesses: Sequence[Link] = (), plain: Sequence[Duo] = ()) -> None:
        kept = tuple(duo for duo in duos if not _there(duo, shown))
        if kept:
            found.append(Offer(kind, name(kept) if callable(name) else name, why, kept, tuple(guesses), tuple(plain)))
            told.update(layers)
            if named and current in {*layers, *layers_of((*kept, *plain))}:
                own.append(found[-1])

    def because(followed: Sequence[Link], guesses: Sequence[Link]) -> Tuple[Any, ...]:
        """What links the layers of an offer: its links guessed when it has some, else those it follows."""
        fields = list(dict.fromkeys(link.child_field for link in guesses or followed))
        says = {stated.get(link) for link in guesses}
        why = (WHY_STATED[says.pop()] if len(says) == 1 and says <= set(WHY_STATED) else
               (WHY_GUESSES if len(fields) > 1 else WHY_GUESSED) if guesses else
               WHY_KEYS if len(fields) > 1 else WHY_KEY)
        return why, ", ".join(fields)

    def by_itself(layer: _Layer) -> None:
        """What ``layer`` has by itself. A link it has all the same is said: one that waits to be confirmed, or whose two
        layers make no duo."""
        followed, guesses = ([link for link in links if layer.id in (link.parent, link.child)]
                             for links in (read.links, read.guessed))
        add(ALONE, _alone(read, layer), (NAME_ONE, layer.name),
            because(followed, guesses) if followed or guesses else (WHY_ALONE,), [layer.id])

    first, lead = None, []
    said = [link for link in read.guessed if link in stated]
    # What a form or a join says before what is only guessed, as what the project declares before both
    for kind, followable in ((KEYS, read.links), (GUESSED, read.links + said), (GUESSED, read.links + read.guessed)):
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
            plain = (read.family(centre_id, read.links)[0] or _alone(read, centre)) if guesses else ()
            first = first or (centre if duos else None)
            if guesses and not plain and not unconfirmed:
                continue  # its layers stay to offer, and so does what is around it
            told.update(family if duos else ())
            before = len(found)
            add(kind, duos, lambda kept, centre=centre: _named(centre, kept), because(followed, guesses),
                family, guesses, plain)
            if centre is first:
                lead.extend(found[before:])

    def more(count: int, *layers: _Layer) -> bool:
        """Whether an offer about ``layers`` is worth making beside ``count`` others: a layer named has its own."""
        return count < limit or named and current in {layer.id for layer in layers}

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
        if layer.id not in told and more(len(found), layer, first):
            add(NEAR, [duo], (NAME_NEAR, layer.name, first.name), (WHY_NEAR,), [layer.id])
            break  # one: the other layers no key links are those around what is chosen in them, below
    # A layer no offer speaks of, with something to choose: the other layers around what is chosen in it. One that has
    # nothing to choose (a feature, or no field worth a widget) is never offered; it may be counted under another.
    # A layer of more than MOST_AROUND features is no source: the spatial filter below would read it at each Filter.
    # The layers counted below, the richest first; one of a feature last, whose count says little.
    spatial = sorted((layer for layer in read.layers.values() if layer.spatial and layer.count),
                     key=lambda layer: (layer.count < 2, -layer.weight, -layer.count, layer.name.casefold(), layer.id))
    candidates = sorted((layer for layer in spatial if layer.id not in told | used and layer.choosable
                         and layer.count <= MOST_AROUND and _above(layer, read.keys.get(layer.id, ""))),
                        key=lambda item: (item.id != current, item.useful(current)))
    # Each source filters the most useful of the others, and no source of these offers is filtered by another of
    # them: made together, each would filter the layer the other chooses in (the review of 18/12/2026). The layer the
    # user works on, or asks about, is chosen first: its offer is made, with the best layers around it.
    sources: Dict[str, Tuple[_Layer, List[_Layer]]] = {}
    for layer in candidates:
        if not more(len(found) + len(sources), layer):
            break
        others = [other for other in spatial if other is not layer and other.id not in sources][:COUNTED]
        if others and not any(layer in around for _source, around in sources.values()):
            sources[layer.id] = (layer, others)
    for layer, others in sorted(sources.values(), key=lambda pair: pair[0].useful(current)):
        duo = _around(layer, others, read.keys.get(layer.id, ""))
        if duo is not None:
            add(AROUND, [duo], (NAME_AROUND, layer.name), (WHY_AROUND,), [layer.id])
    if not found:
        alone = [item for item in read.layers.values() if item.id not in used and item.choosable]
        for layer in _in_turn(alone, current, lambda: limit - len(found)):
            by_itself(layer)
    if named and not own:  # the others speak of other layers: what it has by itself, as when it is the only one
        layer = read.layers.get(current)
        if layer is not None and layer.choosable and layer.id not in used:
            by_itself(layer)
    order = {KEYS: 0, NEAR: 1, AROUND: 1, GUESSED: 2, ALONE: 3}
    best = lead[0] if lead else None  # the family the one by distance turns around, guessed or not

    def place(offer: Offer) -> int:
        return -1 if offer is best else order[offer.kind]

    def first_of(ranked: List[Offer], limit: int) -> List[Offer]:
        """Those of ``ranked`` that take the ``limit`` places."""
        if len(ranked) <= limit:
            return ranked
        # One of each kind before a second family. But with a link a form or a join says: a table of codes takes the
        # place of no family the project declares, nor does a guess, which would stand where what is said does not
        aside = {offer.kind for offer in ranked} >= {KEYS, GUESSED} and any(
            link in stated for offer in ranked for link in offer.links)
        asked = [offer for offer in ranked if not (aside and offer.kind == GUESSED)]
        firsts = [next(offer for offer in asked if offer.kind == kind) for kind in dict.fromkeys(
            offer.kind for offer in asked)]
        return sorted((firsts + [offer for offer in ranked if offer not in firsts])[:limit], key=place)

    # What the project has no room for leaves its place to another offer found. It was counted among them above all the
    # same: what is around, or alone, may not have been looked for (seen from 95 panels on)
    room = (MAX_MODULES - len(modules)) // 2
    ranked = [offer for offer in sorted(found, key=place) if max(len(offer.duos), len(offer.plain)) <= room]
    before = first_of([offer for offer in ranked if offer in own], limit)
    return before + first_of([offer for offer in ranked if offer not in own], limit - len(before))


def _alone(read: _Project, layer: _Layer) -> List[Duo]:
    return _family(layer, [], None, read.keys.get(layer.id, ""))
