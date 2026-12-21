# -*- coding: utf-8 -*-
"""What the choices of a duo leave, layer by layer, and what each widget could still give; independent of QGIS and Qt.

A widget counts what every choice but its own leaves: « Café 20, Bar 10 » under a district chosen, whatever types are
picked. The layers linked by a key follow one another: the places of the district chosen, then the visits of those
places. One layer is the subject of the duo, the one its figures and its filters are about. What is chosen under it (a
status of the visits) keeps the places that have such a visit; what is chosen on it leaves the layers above it alone: a
type of place hides no district.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

Ids = FrozenSet[int]
Column = Mapping[int, Any]  # feature -> value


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
    """What a link asks of a layer once the choices are made: ``field`` among ``values``."""

    layer_id: str
    field: str
    values: Tuple[Any, ...]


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
    found = {feature for feature, value in column.items() if value is not None and _as_key(value) in wanted}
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

        Each value is written as the layer it filters holds it, and none when every feature of it stays."""
        made, found = self._result(without), []
        for link in self.links:
            for layer_id, field, ids, other, key in (
                    (link.parent, link.parent_field, made.risen.get(link), link.child, link.child_field),
                    (link.child, link.child_field, made.asked.get(link), link.parent, link.parent_field)):
                if ids is not None:
                    found.append((layer_id, field, self._keys(other, key, ids)))
        follows = []
        for layer_id, field, keys in found:
            column = self._column(layer_id, field)
            left = holding(column, keys)
            if len(left) < len(self.layers[layer_id]):
                follows.append(Follow(layer_id, field, _in_order({column[feature] for feature in left})))
        return follows

    def _keys(self, layer_id: str, field: str, ids: Ids) -> Tuple[Any, ...]:
        column = self._column(layer_id, field)
        return _in_order({_as_key(column.get(feature)) for feature in ids} - {None})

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
        up, risen, given = dict(own), {}, {}
        for layer in reversed(self._order):
            for link in self.links:
                if link.parent != layer or layer in self._above or up[link.child] is None:
                    continue
                risen[link] = up[link.child]
                given[link] = frozenset(holding(self._column(layer, link.parent_field), self._keys(
                    link.child, link.child_field, up[link.child])))
                up[layer] = _both(up[layer], given[link])
        down: Dict[str, Optional[Ids]] = {layer: None for layer in self.layers}
        asked = {}
        for layer in self._order:
            for link in self.links:
                if link.child != layer:
                    continue
                # Not what this very layer asked of its parent: its features chosen satisfy it, those without a parent too
                parts = [own[link.parent], down[link.parent]] + [
                    ids for other, ids in given.items() if other.parent == link.parent and other != link]
                parts = [ids for ids in parts if ids is not None]
                if parts:
                    asked[link] = frozenset.intersection(*parts)
                    down[layer] = _both(down[layer], holding(self._column(layer, link.child_field), self._keys(
                        link.parent, link.parent_field, asked[link])))
        kept = {layer: up[layer] if down[layer] is None else _both(up[layer], down[layer]) for layer in self.layers}
        return _Crossed(kept, risen, asked)


class _Crossed(NamedTuple):
    """What the choices ask.

    Attributes:
        kept: The features of each layer they leave; None for all of them.
        risen: For each link, the features of the child whose parents are kept.
        asked: For each link, the features of the parent whose children are kept.
    """

    kept: Dict[str, Optional[Ids]]
    risen: Dict[Link, Ids]
    asked: Dict[Link, Ids]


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
