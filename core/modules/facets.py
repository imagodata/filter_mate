# -*- coding: utf-8 -*-
"""What the choices of a duo leave, layer by layer, and what each widget could still give; independent of QGIS and Qt.

A widget counts what every choice but its own leaves: « Café 20, Bar 10 » under a district chosen, whatever types are
picked. The layers linked by a key follow one another: the places of the district chosen, then the visits of those
places. One layer is the subject of the duo, the one its figures and its filters are about. What is chosen under it (a
status of the visits) keeps the places that have such a visit; what is chosen on it leaves the layers above it alone: a
type of place hides no district.

Several links between the same two layers are one relation: a cable holds the structure it starts from and the one it
ends at, and it is a cable of both. A status of the cables keeps the structures at either end of such a cable, a
structure chosen the cables that start or end there.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

Ids = FrozenSet[int]
Column = Mapping[int, Any]  # feature -> value
Pair = Tuple[str, str]  # (parent, child)


class Link(NamedTuple):
    """``child_field`` of each feature of ``child`` holds the ``parent_field`` of its parent."""

    parent: str
    parent_field: str
    child: str
    child_field: str


class Criterion(NamedTuple):
    """The features of a layer that a widget keeps."""

    row_id: str
    layer_id: str
    ids: Ids


class Follow(NamedTuple):
    """What a link asks of a layer once the choices are made: ``field`` among ``values``.

    Attributes:
        others: ``(field, values)`` of the other links between the same two layers, when they read other fields: the
            features to keep have ``field`` among ``values`` or one of these among its own.
    """

    layer_id: str
    field: str
    values: Tuple[Any, ...]
    others: Tuple[Tuple[str, Tuple[Any, ...]], ...] = ()


def in_order(value: Any) -> Tuple[int, Any]:
    """What sorts values of any kind: the numbers, then the texts whatever their case, then nothing."""
    if value is None or value != value:
        return 2, ""
    return (0, value) if isinstance(value, (bool, int, float)) else (1, str(value).casefold())


def _as_key(value: Any) -> Any:
    """A key as both sides of a link may hold it: 12 and 12.0 are one key, True and 1 too."""
    if isinstance(value, (bool, float)) and float(value).is_integer():
        return int(value)
    return value


def holding(column: Column, values: Iterable[Any]) -> Set[int]:
    """The features whose value in ``column`` is one of ``values``; NULL is the key of nothing. A key kept as a number
    on one side and as a text on the other is the same key."""
    wanted = {_as_key(value) for value in values if value is not None}
    found = {feature for feature, value in column.items() if value in wanted}  # 12.0 is found where 12 is, True where 1 is
    if found or not wanted:
        return found
    texts = {isinstance(value, str) for value in wanted}
    if texts == {next((isinstance(value, str) for value in column.values() if value is not None), None)}:
        return found
    wanted = {str(value) for value in wanted}
    return {feature for feature, value in column.items() if value is not None and str(_as_key(value)) in wanted}


def grouped(parents: Column, children: Column, left: Optional[Ids] = None) -> Dict[int, List[int]]:
    """``{parent: its children among left}`` (None: all of them), by the key both columns hold."""
    texts = [next((isinstance(value, str) for value in column.values() if value is not None), None)
             for column in (parents, children)]
    as_key = _as_key if texts[0] == texts[1] else lambda value: str(_as_key(value))
    by_key: Dict[Any, List[int]] = {}
    for child, value in children.items():
        if value is not None and (left is None or child in left):
            by_key.setdefault(as_key(value), []).append(child)
    return {parent: by_key[as_key(value)] for parent, value in parents.items()
            if value is not None and as_key(value) in by_key}


def ancestors(links: Sequence[Link], layer_id: str) -> Set[str]:
    """The layers above ``layer_id``: its parents, their parents."""
    found: Set[str] = set()
    waiting = [layer_id]
    while waiting:
        child = waiting.pop()
        for link in links:
            if link.child == child and link.parent != layer_id and link.parent not in found:
                found.add(link.parent)
                waiting.append(link.parent)
    return found


def linked(links: Sequence[Link], layer_id: str, other: str) -> bool:
    """Whether links lead from ``layer_id`` to ``other``, up or down: a choice made on one changes what is kept of
    the other."""
    reached, waiting = {layer_id}, [layer_id]
    while waiting:
        here = waiting.pop()
        for link in links:
            for there in ((link.child,) if link.parent == here else (link.parent,) if link.child == here else ()):
                if there not in reached:
                    reached.add(there)
                    waiting.append(there)
    return other in reached


def from_the_top(layers: Iterable[str], links: Sequence[Link]) -> List[str]:
    """The layers, each one after its parents; those of a loop in the order given."""
    left, placed = list(dict.fromkeys(layers)), []
    while left:
        ready = next((layer for layer in left if not any(
            link.child == layer and link.parent in left and link.parent != layer for link in links)), left[0])
        left.remove(ready)
        placed.append(ready)
    return placed


def subject_of(read: Sequence[Tuple[str, bool]], links: Sequence[Link]) -> str:
    """The layer the duo is about.

    Args:
        read: ``(layer, chooses only)`` for each widget of the duo: a list of districts only leads to the places.

    Returns:
        The layer most widgets read besides those that only choose, the one above the others when they are as many; with
        none, the lowest of those chosen in. "" without a widget.
    """
    counts: Dict[str, int] = {}
    for layer, chooses in read:
        counts.setdefault(layer, 0)
        counts[layer] += 0 if chooses else 1
    if not counts:
        return ""
    order = from_the_top(counts, links)
    if not any(counts.values()):
        return order[-1]
    return max(order, key=lambda layer: counts[layer])  # the first of those that are as many: the highest


class Facets:
    """The choices of a panel on the layers it reads with its mate.

    Args:
        layers: ``{layer: its features}``, without the filter of the duo.
        links: The links between them.
        column: ``column(layer, field)``: the values of a field, by feature.
        criteria: What its widgets keep.
        subject: ``subject_of``.
    """

    def __init__(self, layers: Mapping[str, Ids], links: Sequence[Link], column: Callable[[str, str], Column],
                 criteria: Sequence[Criterion], subject: str) -> None:
        self.layers, self.subject = dict(layers), subject
        self.links = tuple(link for link in links if link.parent in layers and link.child in layers
                           and link.parent != link.child)
        self.criteria = tuple(criterion for criterion in criteria if criterion.layer_id in layers)
        # The links of the same two layers are one relation: a feature is linked to another by any of them
        self._pairs: Dict[Pair, List[Link]] = {}
        for link in self.links:
            self._pairs.setdefault((link.parent, link.child), []).append(link)
        self._column = column
        self._above = ancestors(self.links, subject)
        self._order = from_the_top(self.layers, self.links)
        self._made: Dict[FrozenSet[str], _Crossed] = {}

    def kept(self, layer_id: str, without: Iterable[str] = ()) -> Optional[Ids]:
        """The features of a layer that every choice leaves, but those of the widgets ``without``; None for all of
        them: nothing is asked of this layer."""
        return self._result(without).kept.get(layer_id)

    def left(self, layer_id: str, without: Iterable[str] = ()) -> Ids:
        """``kept``, the features of the layer themselves when nothing is asked of it."""
        kept = self.kept(layer_id, without)
        return self.layers[layer_id] if kept is None else kept

    def restricted(self) -> Dict[str, Ids]:
        """``{layer: the features kept}`` of the layers something is asked of, the highest first."""
        kept = self._result(()).kept
        return {layer: kept[layer] for layer in self._order if kept[layer] is not None}

    def follows(self, without: Iterable[str] = ()) -> List[Follow]:
        """What the links add to the filters of the widgets, for Filter: the keys of the parents kept, on the layer
        under them; the keys of the visits chosen, on the places. Not for the choices of the widgets ``without``.

        Each value is written as the layer it filters holds it, and none when every feature of it stays. The links of
        the same two layers ask one thing: the field of one of them among its keys (``Follow.others``)."""
        made, found = self._result(without), []
        for pair, links in self._pairs.items():
            parent, child = pair
            for layer_id, ids, sides in (
                    (parent, made.risen.get(pair), [(link.parent_field, child, link.child_field) for link in links]),
                    (child, made.asked.get(pair), [(link.child_field, parent, link.parent_field) for link in links])):
                if ids is not None:
                    found.append((layer_id, [(field, self._keys(other, key, ids)) for field, other, key in sides]))
        follows = []
        for layer_id, sides in found:
            left: Dict[str, Set[int]] = {}  # by field: both ends of a cable are looked up in the id of the structures
            for field, keys in sides:
                left.setdefault(field, set()).update(holding(self._column(layer_id, field), keys))
            if len(set().union(*left.values())) < len(self.layers[layer_id]):
                asked = [(field, _in_order({self._column(layer_id, field)[feature] for feature in features}))
                         for field, features in left.items()]
                follows.append(Follow(layer_id, asked[0][0], asked[0][1], tuple(asked[1:])))
        return follows

    def _keys(self, layer_id: str, field: str, ids: Ids) -> Set[Any]:
        """The values of ``field`` in ``ids``, NULL aside, for ``holding``."""
        return set(map(self._column(layer_id, field).get, ids)) - {None}

    def _result(self, without: Iterable[str]) -> "_Crossed":
        rows = {criterion.row_id for criterion in self.criteria}
        out = frozenset(row for row in without if row in rows)
        if out not in self._made:
            self._made[out] = self._cross(out)
        return self._made[out]

    def _cross(self, out: FrozenSet[str]) -> "_Crossed":
        own: Dict[str, Optional[Ids]] = {layer: None for layer in self.layers}
        for criterion in self.criteria:
            if criterion.row_id not in out:
                own[criterion.layer_id] = _both(own[criterion.layer_id], criterion.ids)
        up: Dict[str, Optional[Ids]] = dict(own)
        risen: Dict[Pair, Ids] = {}
        given: Dict[Pair, Ids] = {}
        for layer in reversed(self._order):
            for pair, links in self._pairs.items():
                child = pair[1]
                if pair[0] != layer or layer in self._above or up[child] is None:
                    continue
                risen[pair] = up[child]
                # The parents any of their links leads to: the structure a cable starts from, the one it ends at
                given[pair] = frozenset().union(*(holding(self._column(layer, link.parent_field), self._keys(
                    child, link.child_field, up[child])) for link in links))
                up[layer] = _both(up[layer], given[pair])
        down: Dict[str, Optional[Ids]] = {layer: None for layer in self.layers}
        asked: Dict[Pair, Ids] = {}
        for layer in self._order:
            for pair, links in self._pairs.items():
                parent = pair[0]
                if pair[1] != layer:
                    continue
                # Not what this very layer asked of its parent, by any of their links: its features chosen satisfy it,
                # those without a parent too
                parts = [own[parent], down[parent]] + [
                    ids for other, ids in given.items() if other[0] == parent and other != pair]
                parts = [ids for ids in parts if ids is not None]
                if parts:
                    asked[pair] = frozenset.intersection(*parts)
                    down[layer] = _both(down[layer], set().union(*(holding(
                        self._column(layer, link.child_field), self._keys(parent, link.parent_field, asked[pair]))
                        for link in links)))
        kept = {layer: up[layer] if down[layer] is None else _both(up[layer], down[layer]) for layer in self.layers}
        return _Crossed(kept, risen, asked)


class _Crossed(NamedTuple):
    """What the choices ask.

    Attributes:
        kept: The features of each layer they leave; None for all of them.
        risen: For each two layers linked, the features of the child whose parents are kept.
        asked: For each two layers linked, the features of the parent whose children are kept.
    """

    kept: Dict[str, Optional[Ids]]
    risen: Dict[Pair, Ids]
    asked: Dict[Pair, Ids]


def _both(one: Optional[Ids], other: Iterable[int]) -> Ids:
    return frozenset(other) if one is None else one & frozenset(other)


def _in_order(values: Iterable[Any]) -> Tuple[Any, ...]:
    return tuple(sorted(values, key=lambda value: (isinstance(value, str), value)))


def crossed(facets: Sequence[Facets], layer_id: str, without: Iterable[str] = ()) -> Optional[Ids]:
    """What the choices of several panels leave of a layer (``Facets.kept`` of each). Each panel asks its own question
    of the linked layers, « a visit to do » in one and « a visit of this year » in the other, as its own filter does:
    a panel can be taken away, or undone, alone."""
    found: Optional[Ids] = None
    for one in facets:
        kept = one.kept(layer_id, without)
        if kept is not None:
            found = _both(found, kept)
    return found
