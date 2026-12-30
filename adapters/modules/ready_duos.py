# -*- coding: utf-8 -*-
"""The duos « + » and the agent offer for the open project (``core/modules/ready_duos.py``), and what makes them.

Read-only until ``add_links``: nothing of the project changes by reading it. On the main thread and bounded, as the
profile it starts from (``project_profile.read_project``).
"""
from __future__ import annotations

import dataclasses
import logging
import math
import time
from typing import Any, Callable, Collection, Dict, FrozenSet, List, NamedTuple, Optional, Sequence, Set, Tuple

from qgis.core import QgsProject, QgsRelation

from ...core.modules import icon_choice, model, profile, ready_duos
from ...core.modules.apply_plan import settings
from ...core.modules.duos import FILTERING
from ...core.modules.errors import WidgetError
from ...core.modules.facets import Link, _as_key
from ..agent.agent_widgets import _plain
from . import links
from . import project_profile
from .project_profile import MAX_STAT_FEATURES, READ_MAX_AGE, _empty, read_project
from .rows import create_row
from .store import read_modules, retired

logger = logging.getLogger("FilterMate.Modules")

BUDGET = 1.5  # seconds of the main thread for the keys, then for the values of the links, after the profile
MOST_VALUES = 100000  # the values of a key compared with those of a field that looks like it
OPENED = 0.5  # the same, and for the profile, when the map of the relations reads layers: the tab opens at once
RETRY = 10.0  # seconds the map is drawn without the guesses that failed or that the time cut, then they are read again
RETRY_MOST = 160.0  # and twice as many each time they are again, up to these: what is proved is kept longer (READ_MAX_AGE)
# {the state of the layers asked (``_state``, and what their forms and joins say): (the links guessed between them, when
# they were read, the seconds until those that failed or that the time cut are read again, 0 for none, how far that
# reading went (``_Reading.reached``))}: their values are read once, and not kept past READ_MAX_AGE
_GUESSED: Dict[FrozenSet[Tuple[Any, ...]], Tuple[Tuple[Link, ...], float, float, FrozenSet[Any]]] = {}
# {a link, or a field of a layer: (the state of its layers, whether their values prove it, None for too many to be read,
# when they were read)} (``_Proofs``)
_PROVED: Dict[Tuple[Any, ...], Tuple[Tuple[Any, ...], Optional[bool], float]] = {}
_ERA = 0  # how many times the project was forgotten: ``era``


def _style_field(layer: Any) -> str:
    """The field the layer is coloured by on the map; "" for none, or an expression."""
    renderer = layer.renderer()
    name = renderer.classAttribute() if hasattr(renderer, "classAttribute") else ""
    index = layer.fields().lookupField(name.strip('"')) if name else -1
    return layer.fields().at(index).name() if index >= 0 else ""


def _hints(layer: Any, form: str = "") -> ready_duos.Hints:
    """``form``: the field the forms of the other layers name its features by (``links.labels``)."""
    try:
        return ready_duos.Hints(_style_field(layer), layer.displayField() or "", form)
    except (AttributeError, RuntimeError):
        return ready_duos.Hints(form=form)


# What describe_layer says with the fields of a filtered layer (``layer_told``): they are those the filter left
OF_THE_FILTERED = "read from the features the filter of the layer keeps"
# A table of a server can change without QGIS knowing: its reading is kept a while (``project_profile.READ_MAX_AGE``). A
# file says when it was written, SpatiaLite too (``project_profile._written``)
MAY_BE_LATE = "values changed outside QGIS in the last 5 minutes may be missing"
_DATABASES = ("postgres", "mssql", "oracle", "hana")


def layer_told(layer: Any, project: Any = None, **reading: Any) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """What describe_layer tells of the fields of a vector layer, from one reading of it (``project_profile``, kept
    until the layer changes): ``{field: its flaw}`` and ``ready_duos.fits``; ({}, {}) for another layer.

    The fields worth a widget are told of a layer whose values were all read, and of no other (review of
    26/12/2026): a web service, a layer too big or one the time ran out on would be told to have neither a category
    nor a number, and a panel takes no row of a web service. Of a filtered layer they come with ``OF_THE_FILTERED``
    under ``read``: a field of one value there may hold ten without the filter."""
    from .project_profile import _read_layer
    read, whole = _read_layer(layer, project, **reading)  # ``reading``: its budget and its clock, for the tests
    if read is None:
        return {}, {}
    fits = ready_duos.fits(read, _hints(layer, links.labels(project).get(read.layer_id, ""))) if whole else {}
    if fits and read.filtered:
        fits["read"] = OF_THE_FILTERED
    flaws = profile.flaws(read)  # the fields to avoid come from the same reading
    if (fits or flaws) and _provider(layer) in _DATABASES:
        fits["read"] = "; ".join(filter(None, (fits.get("read"), MAY_BE_LATE)))
    return flaws, fits


def _provider(layer: Any) -> str:
    provider = getattr(layer, "providerType", None)
    return provider() if provider is not None else ""


def layer_fits(layer: Any, project: Any = None) -> Dict[str, Any]:
    """The fields of a vector layer worth a widget (``layer_told``); {} for another layer, or one not read whole."""
    return layer_told(layer, project)[1]


def _keys(layers: Sequence[Any], deadline: float, clock: Callable[[], float],
          most: Optional[int] = None) -> Tuple[Dict[str, str], Set[str]]:
    """(``{layer: its unique key field}``, the layers whose key was not looked for, the time being up); a key to prove
    by reading the layer is left out then, and for a layer of more than ``most`` features (None: whatever its size).
    What is known of a key read to its end is kept (``key_field_is_unique``), and the next reading goes on from there;
    one that is never read to its end in the second it has takes the time of the next layers again."""
    from ..qgis.source_capability_probe import feature_count_or_none, stable_key_for_layer
    found, left = {}, set()
    for layer in layers:
        try:
            small = most is None or 0 < (feature_count_or_none(layer) or -1) <= most  # None: a count not known
            late = small and clock() >= deadline
            key = stable_key_for_layer(layer, scan=small and not late)
        except RuntimeError:  # deleted meanwhile
            continue
        if key.is_field:
            found[layer.id()] = key.name
        elif late:
            left.add(layer.id())
    return found, left


def _unsettled(layer: Any) -> bool:
    """Whether the values ``layer`` gives are not its own: those its filter leaves, or those of an edit not saved, where
    QGIS gives the values the features had with those they have (a code that repeats now looked unique)."""
    return bool((layer.subsetString() or "").strip()) or layer.isModified()


def _readable(layer: Any, most: int = MOST_VALUES) -> bool:
    """Whether the map of the relations reads the values of ``layer`` to guess its links: neither filtered (a link would
    come and go with it, or be false: a field unique in what a filter leaves) nor being edited (``_unsettled``), not
    read through a network, of at most ``most`` features (read when the tab opens, on the main thread).

    A PostgreSQL table is read as a file is: ``is_remote`` says a web service or a file read over a network, not a
    database. Its server may be slow, and the time is looked at between two links, not while one is read; as for the
    profile of the project. SQL Server, Oracle and HANA are left out: they are not asked for their count here."""
    from ..qgis.source_capability_probe import capability_for_layer, feature_count_or_none
    capability = capability_for_layer(layer)
    count = feature_count_or_none(layer)
    return (not _unsettled(layer) and not (capability is not None and capability.is_remote)
            and isinstance(count, int) and 0 < count <= most)


def _state(layer: Any) -> Tuple[Any, ...]:
    """What the links guessed for ``layer`` depend on that is read at each turn of the map without reading its
    features: its filter, its source, its fields, how many features it has, whether an edit is not saved, how many times
    one was (a value edited, then saved, changes nothing else). Data only read anew are not looked at: a refresh of the
    map, an Undo of FilterMate or a layer that refreshes itself says so of each layer, and the map read them all again.
    A value another program changed is seen when a guess is confirmed (``still_holds``)."""
    from ..qgis.source_capability_probe import edits_saved, feature_count_or_none
    return (layer.id(), layer.subsetString() or "", layer.source(), feature_count_or_none(layer),
            tuple((field.name(), field.typeName()) for field in layer.fields()), layer.isModified(),
            edits_saved(layer.id()))


# --- the proof of a link, on the values of its two layers


def _keyed(value: Any) -> Optional[str]:
    """A value as the panels compare the two sides of a link (``core/modules/facets.holding``): 12, 12.0 and « 12 » are
    one key. None for NULL, "" and blanks: the key of nothing."""
    value = _plain(value)
    return None if _empty(value) else str(_as_key(value))


def _values(layer: Any, name: str, most: int) -> Optional[List[Any]]:
    """The values of the field named exactly ``name``, each once, none without that field; None when they were not
    read: those of a layer that is not (``_readable``), or more than ``MOST_VALUES``."""
    if layer is None or not _readable(layer, most):
        return None
    index = layer.fields().indexFromName(name)
    found = list(layer.uniqueValues(index, MOST_VALUES + 1)) if index >= 0 else []
    return found if len(found) <= MOST_VALUES else None


def _key_values(layer: Any, name: str, most: int) -> Optional[Set[str]]:
    """The values of a field that is a key: each feature has one, its own. None of them for another field, and where the
    filter of the layer would take two of them for one ("ab" and "AB", ``folds_case``); None when they were not read
    (``_values``)."""
    from ..qgis.feature_count import count_up_to
    from ..qgis.source_capability_probe import folds_case
    found = _values(layer, name, most)
    if found is None:
        return None
    keys = {_keyed(value) for value in found}
    if None in keys or len({key.lower() for key in keys} if folds_case(layer) else keys) != len(found):
        return set()
    return keys if count_up_to(layer, MOST_VALUES, exact=True) == len(found) else set()


def _within(layer: Any, name: str, keys: Optional[Set[str]], most: int) -> bool:
    """Whether every value of a field is one of ``keys``, two at least: one alone tells nothing."""
    found = _values(layer, name, most) if keys else None
    held = {_keyed(value) for value in found or ()} - {None}
    return len(held) > 1 and held <= keys


class _Proofs:
    """Which links the values of their two layers prove, for one reading of the project (``_guessing``): each value of
    the field of the parent once, every value of the child one of them.

    What is read is kept while its layers stay as they are (``_PROVED``): a reading that the time cuts goes on where the
    last one stopped, instead of reading the same first links again. The keys of a layer are read once for every
    link to it.

    Args:
        most: The most features of a layer whose values are read. Those of a bigger one say nothing of its links: they
            are left unread (None), not false, and no other reading would do better (``cut``).
    """

    def __init__(self, project: QgsProject, clock: Callable[[], float], budget: float,
                 most: int = MAX_STAT_FEATURES) -> None:
        self._project, self._clock, self._deadline, self._most = project, clock, clock() + budget, most
        self._states: Dict[str, Tuple[Any, ...]] = {}
        self._keys: Dict[Tuple[str, str], Optional[Set[str]]] = {}
        self.used: Set[Tuple[Any, ...]] = set()  # the keys and the links it told of, read now or kept
        self.cut = False  # a link was left unread: the time was up

    def holds(self, link: Link) -> Optional[bool]:
        """Whether the values of its two layers prove ``link``; None when they were left unread: by the time, or as a
        layer is too big or its key has too many of them."""
        if any(count is None or count > self._most for count in self._counts(link)):
            return None
        key = link.parent, link.parent_field

        def unique() -> Optional[bool]:
            keys = self._key(*key)
            return None if keys is None else bool(keys)
        # The key by itself first: one that repeats is not read again for each form that names it
        return self._kept(key, (link.parent,), unique) and self._kept(
            link, (link.parent, link.child),
            lambda: _within(self._project.mapLayer(link.child), link.child_field, self._key(*key), self._most))

    def size(self, link: Link) -> int:
        """How many features its two layers have: the small ones are read first."""
        return sum(count or 0 for count in self._counts(link))

    def _counts(self, link: Link) -> List[Optional[int]]:
        from ..qgis.source_capability_probe import feature_count_or_none
        return [feature_count_or_none(self._project.mapLayer(name)) for name in (link.parent, link.child)]

    def close(self) -> None:
        """The reading ends. Cut, what it used is as good as read now: the one that goes on from it finds it all,
        however many times the time cuts it."""
        for what in self.used if self.cut else ():
            _PROVED[what] = (*_PROVED[what][:2], self._clock())

    def _key(self, layer_id: str, name: str) -> Optional[Set[str]]:
        if (layer_id, name) not in self._keys:
            self._keys[layer_id, name] = _key_values(self._project.mapLayer(layer_id), name, self._most)
        return self._keys[layer_id, name]

    def _state(self, layer_id: str) -> Tuple[Any, ...]:
        """``_state``, and the turn of its data: a proof is no older than the last time QGIS read them anew."""
        from ..qgis.source_capability_probe import data_turns
        if layer_id not in self._states:
            layer = self._project.mapLayer(layer_id)
            self._states[layer_id] = (*_state(layer), data_turns(layer_id)) if layer is not None else ()
        return self._states[layer_id]

    def _kept(self, what: Tuple[Any, ...], names: Tuple[str, ...],
              read: Callable[[], Optional[bool]]) -> Optional[bool]:
        """``read()``, or what it gave while the layers ``names`` stay as they are; None once the time is up."""
        try:
            states = tuple(self._state(name) for name in names)
            kept = _PROVED.get(what)
            if kept is None or kept[0] != states or not 0 <= self._clock() - kept[2] <= READ_MAX_AGE:
                if self._clock() > self._deadline:
                    self.cut = True
                    return None
                try:
                    proved = read()
                except (SystemError, TypeError):  # a field of maps or lists
                    proved = False
                kept = _PROVED[what] = (states, proved, self._clock())
        except RuntimeError:  # a layer deleted meanwhile
            return False
        self.used.add(what)
        return kept[1]


def _said(layers: Sequence[Any], known: Sequence[Link], project: QgsProject,
          proofs: _Proofs) -> Tuple[Dict[Link, str], List[Link]]:
    """(the links the forms and the joins of ``layers`` say (``links.stated``) that their values prove, and which of the
    two says each; those left unread, by the time or as too big): one at most between two layers, the first that holds,
    and none between two that one of ``known`` joins, the small layers first.

    A join is tried both ways, as its author wrote it first: the layer joined is the parent when it has each value once
    and every one of the other layer. Else it is the child when the other has: several readings for a town, or one each
    with some missing (decided on 29/12/2026: the layer that has them all is the parent, whichever is joined)."""
    joined, found, unread = {frozenset((link.parent, link.child)) for link in known}, {}, []
    said = links.stated(layers, project)
    for link in sorted(said, key=proofs.size):  # of two layers, those of the forms stay first
        pair = frozenset((link.parent, link.child))
        if pair in joined:
            continue
        way, held = link, proofs.holds(link)
        if held is False and said[link] == links.JOIN:
            way = links.reverse(link)
            held = proofs.holds(way)
        if held:
            found[way] = said[link]
            joined.add(pair)
        elif held is None:
            unread.append(link)
    return found, unread


class _Reading(NamedTuple):
    """What ``_guessing`` reads of a project."""

    read: Any  # its profile
    layers: List[Any]
    keys: Dict[str, str]
    known: List[Link]  # the links between its layers
    sure: List[Link]  # those to propose between them, checked on their values
    said: Dict[Link, str]  # those of ``sure`` a form or a join says (``_said``), and which of the two
    cut: bool  # the time was up before every key and every link was read
    reached: FrozenSet[Any]  # how far it went: the layers whose key was looked for, the keys and the links told of


def _guessing(project: QgsProject, clock: Callable[[], float], only: Optional[Collection[str]] = None,
              budget: float = BUDGET, linked: bool = True, most: Optional[int] = None,
              proved: int = MAX_STAT_FEATURES) -> _Reading:
    """The links of ``project`` and those to propose between its layers; of the layers ``only`` names when given. What a
    form or a join says comes first: what is guessed is proposed only between two layers it says nothing of, or
    nothing that holds. A layer filtered or being edited has none: its values are not its own (``_unsettled``).

    Args:
        budget: The seconds of the profile, then as many for the keys, then as many for the values of the links: what a
            database takes to say its own (``links.between``) is taken from none.
        linked: False to guess a link between two layers a link joins too: what is guessed does not change with them.
        most: The most features of a layer whose key is proved by reading it; None for any.
        proved: Those of a layer whose values prove a link (``_Proofs``): as many as a click reads (``still_holds``).
    """
    from ..qgis.source_capability_probe import folds_case
    read = read_project(project, budget=budget, only=only)
    layers = [layer for layer in (project.mapLayer(own.layer_id) for own in read.layers) if layer is not None]
    local = {own.layer_id for own in read.layers if not own.remote}
    keys = {own.layer_id: own.key for own in read.layers if own.key}
    proper, left = _keys([layer for layer in layers if layer.id() in local and layer.id() not in keys],
                        clock() + budget, clock, most)
    keys.update(proper)
    known = links.between(layers, project)
    unsettled = {layer.id() for layer in layers if _unsettled(layer)}
    whole = [own for own in read.layers if not own.remote and not own.protected and own.layer_id not in unsettled]
    # « Codes_fid », that a join with « Codes » brings, holds its keys whatever the two layers have in common
    brought = {layer.id(): links.brought(layer) for layer in layers}
    whole = [dataclasses.replace(own, fields=tuple(field for field in own.fields if field.name not in
                                                   brought[own.layer_id])) if brought.get(own.layer_id) else own
             for own in whole]
    shown, proofs = {own.layer_id for own in whole}, _Proofs(project, clock, budget, proved)
    said, unread = _said([layer for layer in layers if layer.id() in shown], known if linked else (), project, proofs)
    # Between two layers a form or a join says linked, no guess stands for what was left unread
    sure, named = ready_duos.guessed(whole, [*(known if linked else ()), *said, *unread], keys)
    # A guess by the values does not know the files whose filter takes "ab" for "AB": refused at the click, not offered
    sure = [*said, *(link for link in sure if not folds_case(project.mapLayer(link.parent)) or proofs.holds(link))]
    pairs = {frozenset((link.parent, link.child)) for link in sure}
    for link in sorted(named, key=proofs.size):
        pair = frozenset((link.parent, link.child))
        if pair not in pairs and proofs.holds(link):  # one link between two layers: the first field that holds
            sure.append(link)
            pairs.add(pair)
    proofs.close()
    return _Reading(read, layers, keys, known, sure, said, bool(left) or proofs.cut,
                    frozenset({layer.id() for layer in layers} - left | proofs.used))


def guesses(project: Any = None, layers: Optional[Collection[str]] = None,
            clock: Callable[[], float] = time.monotonic) -> List[Link]:
    """The links two layers of ``project`` (the open one by default) have by what a form or a join says of them, else by
    the names and the values of their fields, that neither the project nor their database declares: never followed
    until the user confirms one (« + », the map of the relations). Their values prove each; one at most between two
    layers; none with a layer filtered or being edited. Those the time left unread are read the next time.

    Args:
        layers: The ids of the layers to guess between; None for those of the project (``project_profile``).
    """
    project = QgsProject.instance() if project is None else project
    return _guessing(project, clock, layers).sure


def guessed_between(layers: Sequence[Any], project: Any = None,
                    clock: Callable[[], float] = time.monotonic) -> Tuple[Link, ...]:
    """``guesses`` between ``layers`` for the map of the relations (ui/layout/relations_view.py), which asks at each of
    its turns: read again only when one of them changes (``_state``: its filter, source, fields or count, an edit), or
    what their forms and their joins say.

    Only the layers it can read at once are read (``_readable``): one filtered, being edited, too big or behind a
    network is guessed again once it can be. A link is guessed between two layers whether a link already joins them or
    not (the map leaves those out): adding or taking back a relation reads nothing again. Layers whose guesses failed
    are drawn without them for ``RETRY`` seconds, and so are the links the time left unread: the next reading goes on
    from there. Left again, they wait twice as long, up to ``RETRY_MOST``: a slow server is not read without end every
    ten seconds. After that wait, a reading that went no further than the one before is the last (a key never read to
    its end in its second): these layers are read again once one of them changes, or others are drawn. Asked for one
    layer or none, it reads nothing, and nothing waits any more for those drawn before.
    """
    project = QgsProject.instance() if project is None else project
    key = frozenset((*(_state(layer) for layer in layers), *links.stated(layers, project).items()))
    for other in [other for other, (_found, _at, wait, _reached) in _GUESSED.items() if wait and other != key]:
        del _GUESSED[other]  # not drawn any more: nothing waits for them (``next_retry``)
    found, at, waited, before = _GUESSED.get(key, ((), 0.0, 0.0, frozenset()))
    if key in _GUESSED and clock() - at < (waited or READ_MAX_AGE):
        return found
    found, left, reached = (), False, frozenset()
    asked = [layer.id() for layer in layers if _readable(layer)]
    if len(asked) > 1:
        try:
            reading = _guessing(project, clock, asked, OPENED, linked=False, most=profile.MAX_ZONE_FEATURES,
                                proved=MOST_VALUES)
            found, left, reached = tuple(reading.sure), reading.cut, reading.reached
        except Exception:  # noqa: BLE001 - the map is drawn without them, and asks again a while later
            logger.warning("The links between these layers were not guessed", exc_info=True)
            left = True
    _GUESSED.pop(key, None)
    while len(_GUESSED) >= links.MOST_SETS:
        _GUESSED.pop(next(iter(_GUESSED)))
    wait = 0.0
    if left:  # after the longest wait, a reading that went no further than the one before is the last
        wait = math.inf if waited == RETRY_MOST and reached == before else min(2 * waited, RETRY_MOST) or RETRY
    _GUESSED[key] = (found, clock(), wait, reached)
    return found


def next_retry(clock: Callable[[], float] = time.monotonic) -> Optional[float]:
    """Seconds until the guesses that failed or that the time cut are read again (``guessed_between``); None when none
    waits. The map of the relations reads itself again then: nothing else would tell it."""
    pending = [at + wait for _found, at, wait, _reached in _GUESSED.values() if 0 < wait < math.inf]
    return max(0.0, min(pending) - clock()) if pending else None


def still_holds(link: Link, project: Any = None) -> bool:
    """Whether ``link`` holds on the values its two layers have now, read again: what ``guessed_between`` and « + » keep
    may be older than an edit. False reads them again at the next turn of the map and in « + ».

    The layers may be as big as those whose values « + » reads (``MAX_STAT_FEATURES``), more than those of the map: a
    link it offers can be added."""
    project = QgsProject.instance() if project is None else project
    try:
        keys = _key_values(project.mapLayer(link.parent), link.parent_field, MAX_STAT_FEATURES)
        held = _within(project.mapLayer(link.child), link.child_field, keys, MAX_STAT_FEATURES)
    except (RuntimeError, SystemError, TypeError):  # deleted meanwhile, a field of maps or lists
        held = False
    if not held:
        for key in [key for key in _GUESSED if any(state[0] in (link.parent, link.child) for state in key)]:
            del _GUESSED[key]
        for what in [what for what, (states, *_rest) in _PROVED.items() if any(
                state[:1] in ((link.parent,), (link.child,)) for state in states)]:
            del _PROVED[what]
    return held


def forget() -> None:
    """Another project is open: its layers may bear the ids of those of the last one (``links.forget``), and what the
    map of the relations added to the last one is not taken back from this one (``era``)."""
    global _ERA
    _GUESSED.clear()
    _PROVED.clear()
    project_profile.forget()
    _ERA += 1


def era() -> int:
    """How many times the project was forgotten (``forget``, at each project cleared or read)."""
    return _ERA


def offers(project: Any = None, current: str = "", limit: int = ready_duos.MOST_OFFERS, modules: Any = None,
           clock: Callable[[], float] = time.monotonic, named: bool = False,
           unconfirmed: bool = True) -> List[ready_duos.Offer]:
    """The duos to offer for ``project`` (the open one by default), as « + » and the agent show them.

    Args:
        current: The id of the layer the user works on.
        modules: The panels it has; None to read them.
        named: Whether the user named that layer (``core/modules/ready_duos.py`` ``offers``).
        unconfirmed: False to leave out what makes nothing without its guessed links.
    """
    project = QgsProject.instance() if project is None else project
    found, labels = _guessing(project, clock), links.labels(project)
    return ready_duos.offers(
        found.read, found.known, {layer.id(): _hints(layer, labels.get(layer.id(), "")) for layer in found.layers},
        found.keys, read_modules(project) if modules is None else modules, current, limit, guesses=found.sure,
        stated=found.said, named=named, unconfirmed=unconfirmed)


def add_links(found: Sequence[Link], project: Any = None) -> List[str]:
    """Write links the user confirmed as relations of the project (its properties, « Relations »): their ids."""
    project = QgsProject.instance() if project is None else project
    manager, made = project.relationManager(), []
    try:
        for link in found:
            if link in links.declared(project):
                continue
            parent, child = project.mapLayer(link.parent), project.mapLayer(link.child)
            if parent is None or child is None:
                raise model.ModuleError("A layer of this link is no longer in the project.")
            relation = QgsRelation()
            relation.setId(f"filtermate_{link.parent}_{link.child}_{link.child_field}")
            if manager.relation(relation.id()).isValid():
                continue  # written before, by another field pair: the project keeps its own
            relation.setName(f"{child.name()} → {parent.name()}")
            relation.setReferencedLayer(link.parent)
            relation.setReferencingLayer(link.child)
            relation.addFieldPair(link.child_field, link.parent_field)
            if not relation.isValid():
                # validationError: QGIS 3.28 and later
                raise model.ModuleError(getattr(relation, "validationError", str)() or "This link is not valid.")
            manager.addRelation(relation)
            made.append(relation.id())
    except Exception:
        drop_links(made, project)  # none of them, or all
        raise
    return made


def drop_links(made: Sequence[str], project: Any = None) -> None:
    """Take back the links ``add_links`` wrote, when their panels could not be made, or when the map of the relations
    takes back the one it added."""
    project = QgsProject.instance() if project is None else project
    for name in made:
        project.relationManager().removeRelation(name)


def still_added(link: Link, made: Sequence[str], project: Any = None) -> bool:
    """Whether the relations ``add_links`` wrote for ``link`` (their ids ``made``) are in the project as it wrote them:
    one the user changed or wrote again meanwhile is the user's, never taken back."""
    project = QgsProject.instance() if project is None else project
    manager = project.relationManager()
    for name in made:
        relation = manager.relation(name)
        if not relation.isValid() or (relation.referencedLayerId(), relation.referencingLayerId(),
                                      dict(relation.fieldPairs())) != (link.parent, link.child,
                                                                       {link.child_field: link.parent_field}):
            return False
    return bool(made)


def _filled(candidates: List[Dict[str, Any]], name: str, widgets: Sequence[Dict[str, Any]],
            words: Callable[[str], str], project: Any) -> Tuple[List[Dict[str, Any]], int]:
    """``candidates`` with the ``widgets`` in the panel ``name``, and how many of them: a widget its layer cannot have
    is left out, and those a panel has no more room for. None without its spatial filter: the counts of the layers
    around a choice would count them whole."""
    made = 0
    for widget in widgets:
        rows = next(module["rows"] for module in candidates if module["id"] == name)
        if len(model.widget_rows(rows)) >= model.MAX_ROWS:
            break  # the widgets of two panels in one: it holds no more
        args = dict(widget)
        title = args.get("title", "")
        args["title"] = ready_duos.said(title, words) if isinstance(title, tuple) else title
        if args.get("card"):
            args["card"] = words(args["card"])
        try:
            row = create_row(candidates, name, project=project, **args)
        except WidgetError as error:
            logger.info("Ready duo: a widget left out (%s)", error)
            if widget.get("kind") == "spatial":
                return candidates, 0
            continue
        candidates, made = model.with_row(candidates, name, row), made + 1
    return candidates, made


def native_settings(duos: Sequence[ready_duos.Duo], made: Sequence[Dict[str, Any]],
                    project: Any = None) -> List[Dict[str, Any]]:
    """What FILTERING is set to under the panels of ``duos`` made ``ABOVE``, as ``panel_options.set_layer_options``
    takes it: for the layer chosen in each upper panel, the relation and the distance its lower panel would have
    filtered by, and its layers to filter when it names some: a duo around a layer names none since 20/12/2026
    (« Celles que je coche »), and those of FILTERING stay as the user has them. The first duo of a layer says it; a
    duo FILTERING cannot stand for says nothing.

    Args:
        made: The panels ``panels`` made of them: a duo it left out (no widget its layer could have) has no panel
            above FILTERING, and the options of its layer stay as the user has them. A layer to filter the project
            no longer has is left out, and with none left nothing is set.
    """
    project = QgsProject.instance() if project is None else project
    read = {row.get("layer_id") for module in made if module.get("duo") == FILTERING
            for row in model.widget_rows(module["rows"])}
    found: Dict[str, Dict[str, Any]] = {}
    for duo in duos:
        native = ready_duos.native_filter(duo)
        if native is None or native["layer"] not in read:
            continue
        targets = [layer_id for layer_id in native["targets"] if project.mapLayer(layer_id) is not None]
        if targets or not native["targets"]:
            found.setdefault(native["layer"], dict(native, targets=targets))
    # A duo that names no layer to filter leaves those of FILTERING as the user has them: they tick their own
    return [dict(layer=layer, filtering=dict(dict(layers_to_filter=native["targets"]) if native["targets"] else {},
                                             geometric_predicates=native["predicates"],
                                             buffer_value=native["metres"]))
            for layer, native in found.items()]


def panels(modules: Sequence[Dict[str, Any]], duos: Sequence[ready_duos.Duo], words: Callable[[str], str] = str,
           project: Any = None, form: str = ready_duos.DUO) -> Tuple[List[Dict[str, Any]], List[str]]:
    """``modules`` with the panels of ``duos``; then the id of the first panel of each: the upper one, or the only one.

    Args:
        form: ``DUO`` (also for a form that is none of them), each pair opens and filters together; ``APART``,
            the same two panels, one above and one below, each chosen on its own; ``SINGLE``, their widgets in one
            panel, what is chosen first; ``DASHBOARD``, the same single panels, which the caller then puts on the page of
            the panels window (nothing here knows a window); ``ABOVE``, the upper panel alone, which opens with FILTERING
            (``native_settings`` says what FILTERING is then set to): a duo FILTERING cannot stand for is made a duo.

    Raises:
        model.ModuleError: No room for them, or no widget could be made.
    """
    project = QgsProject.instance() if project is None else project
    form = form if form in ready_duos.FORMS else ready_duos.DUO
    candidates, uppers = list(modules), []
    for duo in duos:
        kept, ids, whole = candidates, [], True
        above = form == ready_duos.ABOVE and ready_duos.native_filter(duo) is not None
        parts = ((("bottom", (duo.above, duo.below)),) if form in (ready_duos.SINGLE, ready_duos.DASHBOARD)
                 else (("top", (duo.above,)),) if above
                 else (("bottom", (duo.below,)), ("top", (duo.above,))))
        for place, groups in parts:
            module = model.make_module(kept, duo.named(words), place, retired=retired())
            module["applied_settings"] = settings(dict(module, rows=[]))
            kept = model.with_module(kept, module)
            for widgets in groups:
                kept, made = _filled(kept, module["id"], widgets, words, project)
                whole = whole and made > 0  # what chooses without what filters, or half a duo, is none
            # The icon of its subject, as a panel the agent makes (core/modules/icon_choice.py, 22/12/2026), unless a
            # tab beside it has it: a pair is one tab, with the icon of its panel above (audit of 23/12/2026, B1)
            filled = next(tab for tab in kept if tab["id"] == module["id"])
            paired = len(parts) == 2 and form != ready_duos.APART
            taken = () if paired and place == "bottom" else icon_choice.siblings(
                kept, module["id"], ids[0] if paired else "")
            icon = icon_choice.panel_icon(filled, filled["icon"], taken)
            if icon != filled["icon"]:
                kept = model.changed_module(kept, module["id"], icon=icon)
            ids.append(module["id"])
        if not whole:
            continue
        if above:
            kept = model.with_duo(kept, ids[0], FILTERING)
        elif form in (ready_duos.DUO, ready_duos.ABOVE):
            kept = model.with_duo(kept, ids[1], ids[0])
        else:
            for name in ids:
                kept = model.with_duo(kept, name)  # a link left by a panel that went would make a duo of it
        candidates = kept
        uppers.append(ids[-1])
    if not uppers:
        raise model.ModuleError("None of these panels could be made from the layers as they are.")
    return candidates, uppers
