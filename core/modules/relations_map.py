# -*- coding: utf-8 -*-
"""The map of the relations: the layers the panels read, the links between them, and each widget wired to what it
reads (the mockup of 16/12/2026, tab « Relations » of the window of panels); independent of QGIS and Qt.

``build`` says what there is to draw, ``reach`` what the choice of a widget leads to, ``place`` where each thing
stands for a width. A duo is a band across the map: its upper panel at the left, its lower panel at the right. The
layers stand in one column between them, as a tree is read: each one followed by those under it, so that no wire of
a panel has a layer to cross. With panels on one side only, the layers stand at the other edge of the map: the wires
have its whole width, and no side of it is left empty (23/12/2026). A link only guessed (the values of two layers
tell it, nothing declares it) is drawn too, apart from the others: no panel follows it until it is confirmed.
"""
from __future__ import annotations

from typing import (Any, Callable, Collection, Dict, FrozenSet, Iterable, List, Mapping, NamedTuple, Optional,
                    Sequence, Set, Tuple)

from . import facet_rows, kinds
from .facets import Link, ancestors, from_the_top, subject_of
from .shared_choice import as_read
from .spatial import acts

TOP, BOTTOM = "top", "bottom"
Rect = Tuple[int, int, int, int]  # x, y, width, height
Point = Tuple[int, int]

# The sizes of the map, in pixels, as the mockup draws them: a panel 248 wide at 16 of each edge, a row of 42 each 48,
# a layer 300 wide at most with a field each 26.
EDGE, SIDE, PAD, HEAD, ROW, ROW_TALL, FOOT, GAP = 16, 248, 7, 28, 48, 42, 6, 12
CARD, CARD_LEAST, CARD_HEAD, FIELD, LEVEL_GAP, AISLE, LANE = 300, 160, 44, 26, 56, 72, 24
# The label of a link is 24 tall and 170 wide at most; two of them share the room between two layers, each 13 from
# its middle. A link that goes around the layers leaves a layer 6 under its top, the next one of that layer 5 lower
# (the wires of the panels end lower still, at the middle of its head), each one 12 further right than the one
# before.
PILL, LABEL, SLOT, ARM, ARM_STEP, AROUND = 24, 170, 13, 6, 5, 12
LEAST_WIDTH = 2 * (EDGE + SIDE + AISLE) + CARD_LEAST + 2 * LANE  # of a map with nothing to make it wider
MOST_LINKS = 40  # those told to the agent, declared or guessed (``facts``)


class Node(NamedTuple):
    """A widget of a panel."""

    panel: str
    row: str
    title: str
    kind: str
    layer: str  # the layer it reads
    field: str  # what it reads of it; "" for its features
    acts: bool  # it chooses: what is chosen in it leads to a filter. Else it only shows
    also: Tuple[str, ...] = ()  # the other layers it tells something of (the visits of a place)
    targets: Tuple[str, ...] = ()  # the layers it filters by where they stand: those of a spatial filter


class Band(NamedTuple):
    """A panel: one half of a duo, or a panel that goes alone.

    Attributes:
        side: The half of the dock it opens in, ``TOP`` or ``BOTTOM``: where it stands on the map, left or right.
        windowed: It is in the panels window, not in a half of the dock: the map names it by where it is
            (« Places, dashboard », 23/12/2026: it read « Places, bottom » there).
    """

    panel: str
    title: str
    side: str
    nodes: Tuple[Node, ...]
    windowed: bool = False


class Field(NamedTuple):
    """A field of a layer that a widget or a link reads."""

    name: str
    kinds: Tuple[str, ...]  # the kinds of the widgets that read it, in their order
    key: bool  # a link goes through it


class Card(NamedTuple):
    """A layer."""

    layer: str
    name: str
    fields: Tuple[Field, ...]


class Map(NamedTuple):
    duos: Tuple[Tuple[Optional[Band], Optional[Band]], ...]  # (the upper panel, the lower one), in the order of the tabs
    cards: Tuple[Card, ...]  # each layer after those above it
    links: Tuple[Link, ...]  # those the panels follow: of the project, of its databases
    subjects: Mapping[str, str]  # panel -> the layer its duo is about
    # The panels of a duo that filters by a place: QGIS alone says what its choices leave, no link is followed
    apart: FrozenSet[str] = frozenset()
    # The links the fields and the values of two layers tell, that nothing declares: drawn, never followed
    guessed: Tuple[Link, ...] = ()

    def bands(self) -> List[Band]:
        return [band for pair in self.duos for band in pair if band is not None]

    def node(self, panel: str, row: str) -> Optional[Node]:
        return next((node for band in self.bands() if band.panel == panel for node in band.nodes if node.row == row),
                    None)


def _field_of(row: Mapping[str, Any]) -> str:
    """What a widget reads of its layer, as the panels read it (``facet_rows.column_of``): a field, an expression, the
    key of a list of features; "" for one that reads its features (a count, a spatial filter)."""
    try:
        column = facet_rows.column_of(dict(row))
    except KeyError:  # a list of features kept without its key
        column = None
    return str(column[1]) if column else ""


def _acts(row: Mapping[str, Any]) -> bool:
    kind = kinds.get(row.get("kind"))
    return kind is not None and kind.role in (kinds.FIELD, kinds.SHOWS_PICKS, kinds.SPATIAL, kinds.CROSS)


def _node(panel: str, row: Mapping[str, Any]) -> Optional[Node]:
    kind = kinds.get(row.get("kind"))
    if kind is None or kind.hidden or kind.role == kinds.ACTION or not row.get("layer_id"):
        return None  # what is chosen on the map is kept by the panel without a widget: no row for it here either
    other = row.get("per") or row.get("related") or {}
    also = [other.get("layer_id")] if isinstance(other, dict) else []
    targets = [target.get("layer_id") for target in row.get("targets") or () if isinstance(target, dict)]
    acts = _acts(row)
    if kind.role in (kinds.SPATIAL, kinds.CROSS) and not row.get("on", True):
        acts, also, targets = False, also + targets, []  # switched off: it filters nothing, and says what it would

    def others(layers: Iterable[Any]) -> Tuple[str, ...]:
        return tuple(str(layer) for layer in dict.fromkeys(layers) if layer and layer != row["layer_id"])
    return Node(panel, str(row["id"]), str(row.get("title") or ""), str(row["kind"]), str(row["layer_id"]),
                _field_of(row), acts, others(also), others(targets))


def build(modules: Sequence[Mapping[str, Any]], pairs: Mapping[str, str], names: Mapping[str, str],
          links_of: Callable[[List[str]], Sequence[Link]], filtered: Optional[Collection[str]] = None,
          guessed_of: Optional[Callable[[List[str]], Sequence[Link]]] = None,
          windowed: Collection[str] = ()) -> Map:
    """The map of the panels of a project.

    Args:
        modules: The panels, as the project keeps them.
        pairs: ``{upper panel: lower panel}``: those that work together (``model.duos``).
        names: ``{layer id: its name}`` for the layers of the project; a layer that is gone is not drawn.
        links_of: The links between the layers given, by their ids.
        filtered: The layers a duo can be about (those of ``names`` the panels filter: not a raster); None for all.
        guessed_of: The links guessed between the layers given (``adapters/modules/ready_duos.py`` ``guesses``); None
            for none. Drawn apart, they change nothing else of the map: one between two layers a link of ``links_of``
            joins is left out, and of two between the same layers, the second.
        windowed: The panels that are in the panels window, by their ids.
    """
    in_window = set(windowed)
    bands: Dict[str, Band] = {}
    for module in modules:
        nodes = [node._replace(also=tuple(layer for layer in node.also if layer in names),
                               targets=tuple(layer for layer in node.targets if layer in names))
                 for node in (_node(module["id"], row) for row in module.get("rows") or ())
                 if node is not None and node.layer in names]
        side = TOP if module.get("place") == TOP else BOTTOM
        bands[module["id"]] = Band(module["id"], str(module.get("title") or ""), side, tuple(nodes),
                                   module["id"] in in_window)
    lower = set(pairs.values())
    duos: List[Tuple[Optional[Band], Optional[Band]]] = []
    for module in modules:
        name = module["id"]
        if name in pairs and pairs[name] in bands:
            duos.append((bands[name], bands[pairs[name]]))
        elif name not in lower or not any(pairs.get(upper) == name for upper in bands):
            duos.append((bands[name], None) if bands[name].side == TOP else (None, bands[name]))
    read = list(dict.fromkeys(layer for band in bands.values() for node in band.nodes
                              for layer in (node.layer, *node.also, *node.targets) if layer in names))
    links = tuple(link for link in links_of(read) if link.parent in read and link.child in read) if len(read) > 1 else ()
    fields: Dict[str, Dict[str, List[str]]] = {layer: {} for layer in read}
    for band in bands.values():
        for node in band.nodes:
            if node.field:
                fields[node.layer].setdefault(node.field, []).append(node.kind)
    keys: Dict[str, Set[str]] = {layer: set() for layer in read}
    for link in links:
        keys[link.parent].add(link.parent_field)
        keys[link.child].add(link.child_field)
        fields[link.parent].setdefault(link.parent_field, [])
        fields[link.child].setdefault(link.child_field, [])
    cards = tuple(Card(layer, names[layer], tuple(
        Field(name, tuple(dict.fromkeys(said)), name in keys[layer])
        for name, said in sorted(fields[layer].items(), key=lambda item: item[0] not in keys[layer])))
        for layer in _hang(from_the_top(read, links), links)[0])
    # What a duo is about, as the panels find it (adapters/modules/facets.py ``_subjects``): by every widget of its
    # two panels, those the map does not draw too (a choice on the map), but a spatial filter.
    about = set(names) if filtered is None else set(names) & set(filtered)
    rows_of = {module["id"]: module.get("rows") or () for module in modules}
    subjects: Dict[str, str] = {}
    apart: Set[str] = set()
    for pair in duos:
        rows = [(row, kinds.get(row.get("kind"))) for band in pair if band is not None
                for row in as_read(rows_of[band.panel])]
        read_by = [(row["layer_id"], facet_rows.chooses_only(dict(row))) for row, kind in rows
                   if kind is not None and kind.role != kinds.SPATIAL and row.get("layer_id") in about]
        subject = subject_of(read_by, links)
        subjects.update({band.panel: subject for band in pair if band is not None})
        # A spatial filter that chooses: the duo is read by QGIS alone (adapters/modules/facets.py ``read``)
        if any(kind is not None and kind.role == kinds.SPATIAL and row.get("layer_id") and row.get("on", True)
               and acts(dict(row)) for row, kind in rows):
            apart.update(band.panel for band in pair if band is not None)
    linked = {frozenset((link.parent, link.child)) for link in links}
    guessed: Dict[FrozenSet[str], Link] = {}
    # Asked for one layer or none too: nothing is to wait any more for what was drawn before (``guessed_between``)
    for link in guessed_of(read) if guessed_of is not None else ():
        pair = frozenset((link.parent, link.child))
        if link.parent in read and link.child in read and len(pair) == 2 and pair not in linked:
            guessed.setdefault(pair, link)
    return Map(tuple(duos), cards, links, subjects, frozenset(apart), tuple(guessed.values()))


def _carried(layer: str, subject: str, links: Sequence[Link],
             order: Optional[Sequence[str]] = None) -> Tuple[List[str], Set[Link]]:
    """(the layers that follow a choice made in ``layer`` by a duo about ``subject``, the links it goes through), as
    the panels work it out with the features themselves (core/modules/facets.py ``Facets._cross``).

    The choice rises to each layer above its own that is not above the subject (the places that have a visit
    chosen, the lines of the stops chosen), then goes down from each layer reached to those under it, but not back
    down the link it rose by. What is above the subject stays as it is: a place chosen hides no district.
    ``order`` is that of the layers for a loop of links, where it decides.
    """
    links = [link for link in dict.fromkeys(links) if link.parent != link.child]
    order = from_the_top([*(order or ()), layer, *(name for link in links for name in (link.parent, link.child))],
                         links)
    above = ancestors(links, subject)
    up, given = {layer}, []
    for name in reversed(order):
        for link in links:
            if link.parent == name and name not in above and link.child in up:
                given.append(link)
                up.add(name)
    down: Set[str] = set()
    asked = []
    for name in order:
        for link in links:
            if link.child == name and (link.parent == layer or link.parent in down or any(
                    other.parent == link.parent and other != link for other in given)):
                asked.append(link)
                down.add(name)
    found = (up | down) - {layer}
    return [name for name in order if name in found], {*given, *asked}


def reach(layer: str, subject: str, links: Sequence[Link], order: Optional[Sequence[str]] = None) -> List[str]:
    """The layers that follow a choice made in ``layer`` by a duo about ``subject``, each after those above it."""
    return _carried(layer, subject, links, order)[0]


def _led(drawn: Map, node: Node) -> Tuple[List[str], Set[Link]]:
    """(the layers that follow the choice of a widget, in the order the map shows them; the links it goes through)."""
    order = [card.layer for card in drawn.cards]
    if not node.acts:
        return [], set()
    # A layer only a guessed link holds stands under the layer it would be linked to (``_frame``): what follows is
    # worked out in the order of the cards, as without it, and said in the order of the map.
    shown = _frame(drawn)[0] if drawn.guessed else order
    if node.targets:  # by where they stand: no link is followed
        return [layer for layer in shown if layer in node.targets], set()
    if node.panel in drawn.apart:
        return [], set()
    found, through = _carried(node.layer, drawn.subjects.get(node.panel) or node.layer, drawn.links, order)
    return [layer for layer in shown if layer in found], through


def followed(drawn: Map, node: Node) -> List[str]:
    """The layers that follow the choice of a widget, as the map shows them from its top; none for one that only
    shows, nor for one of a duo that filters by a place (but the layers that place filters)."""
    return _led(drawn, node)[0]


def carried(drawn: Map, node: Node) -> Set[Link]:
    """The links the choice of a widget goes through."""
    return _led(drawn, node)[1]


def touched(drawn: Map, node: Node) -> List[str]:
    """The layers a widget has to do with, its own first: those it reads, and those its choice leads to."""
    return list(dict.fromkeys([node.layer, *node.also, *followed(drawn, node)]))


def facts(drawn: Map, names: Mapping[str, str]) -> Dict[str, Any]:
    """What the map shows beside the widgets themselves, in words for the agent: the ``links`` the panels follow, those
    only ``guessed`` (drawn, never followed), and under each widget that chooses the layers that follow its choice
    (``follows``); a widget that is not there leads to no other layer."""
    def said(links: Sequence[Link]) -> List[str]:
        return [f"{names.get(link.child, link.child)}.{link.child_field} holds "
                f"{names.get(link.parent, link.parent)}.{link.parent_field}" for link in links[:MOST_LINKS]] + (
                    [f"{len(links) - MOST_LINKS} more"] if len(links) > MOST_LINKS else [])
    follows = {node.row: [names.get(layer, layer) for layer in found] for band in drawn.bands() for node in band.nodes
               if (found := followed(drawn, node))}
    return {"links": said(drawn.links), **({"guessed": said(drawn.guessed)} if drawn.guessed else {}),
            **({"follows": follows} if follows else {})}


class Wire(NamedTuple):
    """From a widget to a layer it reads: to the field it reads of it, or to its head."""

    panel: str
    row: str
    layer: str
    start: Point  # at the widget
    end: Point  # at the layer
    acts: bool  # the widget chooses in this layer


class Bond(NamedTuple):
    """A link between two layers, and where its key is said."""

    link: Link
    path: Tuple[Point, ...]  # from the parent to the child
    label: Rect  # where its key is said: on its line between two layers, at its left when it passes beside layers
    guessed: bool = False  # one of ``Map.guessed``: no panel follows it


class Plan(NamedTuple):
    size: Tuple[int, int]
    bands: Dict[str, Rect]
    nodes: Dict[Tuple[str, str], Rect]
    cards: Dict[str, Rect]
    fields: Dict[Tuple[str, str], Rect]
    wires: List[Wire]
    bonds: List[Bond]


def _hang(layers: Sequence[str], links: Sequence[Link]) -> Tuple[List[str], Dict[str, Link]]:
    """The layers as a tree is read, each one followed by those under it, and for each the link it hangs by.

    A layer under several others comes once they all stand, and hangs by the last of them: never above one of those
    it depends on. In a loop of links, where none is above the others, the first given starts. ``layers`` come each
    after those above it (``from_the_top``).
    """
    wanted = set(layers)
    above: Dict[str, Set[str]] = {layer: set() for layer in layers}
    below: Dict[str, List[Link]] = {layer: [] for layer in layers}
    for link in links:
        if link.parent in wanted and link.child in wanted and link.parent != link.child:
            above[link.child].add(link.parent)
            below[link.parent].append(link)
    placed: List[str] = []
    hangs: Dict[str, Link] = {}
    seen: Set[str] = set()  # placed, or waiting its turn
    stands: Set[str] = set()

    def walk(top: str) -> None:
        waiting = [top]  # no call into itself: a chain of links may be long
        while waiting:
            layer = waiting.pop()
            placed.append(layer)
            stands.add(layer)
            ready: Dict[str, Link] = {}
            for link in below[layer]:  # the first link, for two between the same layers
                if link.child not in seen and link.child not in ready and above[link.child] <= stands:
                    ready[link.child] = link
            for child, link in reversed(list(ready.items())):
                seen.add(child)
                hangs[child] = link
                waiting.append(child)

    def over(layer: str) -> Set[str]:
        """Every layer above it, through any number of links."""
        found: Set[str] = set()
        waiting = [layer]
        while waiting:
            for parent in above[waiting.pop()] - found:
                found.add(parent)
                waiting.append(parent)
        return found

    for layer in layers:  # those under nothing
        if layer not in seen and not above[layer]:
            seen.add(layer)
            walk(layer)
    while len(placed) < len(layers):
        # What a loop of links holds. The first given of a loop nothing else leads to starts: not a layer under
        # the loop, which would stand above the one it depends on.
        left = [layer for layer in layers if layer not in seen]
        start = next((layer for layer in left if all(layer in over(other) for other in over(layer) - stands)), left[0])
        seen.add(start)
        walk(start)
    return placed, hangs


def _lanes(order: Sequence[str], hangs: Mapping[str, Link]) -> Dict[Link, int]:
    """Where the links that pass over layers go down: a lane at the right of those layers, counted from the right.
    A link that passes over an end of another one goes at its right: no two of them cross, and none crosses a
    layer."""
    at = {layer: index for index, layer in enumerate(order)}
    lanes: Dict[Link, int] = {}
    for link in sorted((link for link in hangs.values() if at[link.child] - at[link.parent] > 1),
                       key=lambda link: (at[link.parent], -at[link.child])):
        over = [lane for other, lane in lanes.items()
                if at[other.parent] < at[link.parent] < at[other.child]
                or (other.parent == link.parent and at[other.child] > at[link.child])]
        lanes[link] = 1 + max(over) if over else 0
    return lanes


def _hung(layers: Sequence[str], links: Sequence[Link], guessed: Sequence[Link]) -> List[Link]:
    """The guessed links a layer may hang by: the first one to a layer no link of ``links`` hangs, from a layer that
    is not under it. The layer stands under the one it would be linked to, where it is read; nothing follows it there.
    """
    wanted = set(layers)
    under: Dict[str, Set[str]] = {layer: set() for layer in layers}
    for link in links:
        if link.parent in wanted and link.child in wanted and link.parent != link.child:
            under[link.parent].add(link.child)
    held = {child for children in under.values() for child in children}
    taken = []
    for link in guessed:
        if link.parent not in wanted or link.child not in wanted or link.parent == link.child or link.child in held:
            continue
        below: Set[str] = set()
        waiting = [link.child]
        while waiting:
            for child in under[waiting.pop()] - below:
                below.add(child)
                waiting.append(child)
        if link.parent in below:
            continue  # it would close a loop: it goes around the layers
        taken.append(link)
        held.add(link.child)
        under[link.parent].add(link.child)
    return taken


def _frame(drawn: Map) -> Tuple[List[str], Dict[str, Link], Dict[Link, int], List[Link]]:
    """How the layers hang: their order from the top, the link each one hangs by, the lane of each of those that pass
    over layers, and the links that go around the layers: a second link to a layer, one that closes a loop. Of these,
    the shortest first: it goes nearest to the layers, under the longer ones.

    A layer only a guessed link holds hangs by it (``_hung``): the map is read as if the link were there, the cards of
    ``drawn`` keep their order, and what the panels follow is not changed by it.
    """
    layers = [card.layer for card in drawn.cards]
    order, hangs = _hang(layers, [*drawn.links, *_hung(layers, drawn.links, drawn.guessed)])
    at = {layer: index for index, layer in enumerate(order)}
    around = [link for link in dict.fromkeys([*drawn.links, *drawn.guessed])
              if link.parent != link.child and link.parent in at and link.child in at and hangs.get(link.child) != link]
    around.sort(key=lambda link: (abs(at[link.child] - at[link.parent]), min(at[link.child], at[link.parent])))
    return order, hangs, _lanes(order, hangs), around


def _room(lanes: Mapping[Link, int], around: Sequence[Link]) -> Tuple[int, int]:
    """(the least width of the column of the layers, the room beside it): a layer at its narrowest with every lane
    at its right, and the links that go around each 12 further than the one before."""
    return CARD_LEAST + LANE * (1 + max(lanes.values(), default=-1)), max(AISLE, AROUND * (len(around) + 1))


def least_width(drawn: Map) -> int:
    """The least width ``drawn`` needs: narrower, a link would cross a layer. ``LEAST_WIDTH`` at least."""
    _order, _hangs, lanes, around = _frame(drawn)
    column, aisle = _room(lanes, around)
    return max(LEAST_WIDTH, 2 * (EDGE + SIDE + aisle) + column)


def place(drawn: Map, width: int, label_wide: Optional[Callable[[Link], Optional[int]]] = None,
          more: Optional[Callable[[str], int]] = None, _column_at: Optional[int] = None) -> Plan:
    """Where each thing of the map stands, in a map ``width`` wide (``least_width`` at least).

    Args:
        label_wide: The width of the label of a link, ``LABEL`` at most; None for the widest.
        more: The lines a layer has under its fields (its other fields, folded or not), ``FIELD`` tall each; None for
            none.
        _column_at: Its own second pass: where the column of the layers starts, when the keys of its links asked for
            room at its left.
    """
    order, hangs, lanes, around = _frame(drawn)
    column, aisle = _room(lanes, around)
    width = max(int(width), LEAST_WIDTH, 2 * (EDGE + SIDE + aisle) + column)
    left, right = EDGE, width - EDGE - SIDE
    bands: Dict[str, Rect] = {}
    nodes: Dict[Tuple[str, str], Rect] = {}
    y = EDGE
    for pair in drawn.duos:  # the two panels of a duo in boxes as tall as each other
        tall = HEAD + ROW * max(len(band.nodes) for band in pair if band is not None) + FOOT
        for band, x in zip(pair, (left, right)):
            if band is None:
                continue
            bands[band.panel] = (x, y, SIDE, tall)
            for index, node in enumerate(band.nodes):
                nodes[band.panel, node.row] = (x + PAD, y + HEAD + ROW * index, SIDE - 2 * PAD, ROW_TALL)
        y += tall + GAP
    sides_bottom = y - GAP + EDGE if drawn.duos else EDGE
    # The layers in one column between the panels: one that a link passes over is narrower, the link at its right.
    # The column is as wide as its lanes ask, wider than a layer of the mockup when they are many.
    at = {layer: index for index, layer in enumerate(order)}
    room_left = left + SIDE + aisle
    room = right - aisle - room_left
    wide = max(column, min(max(CARD, column), room))
    at_left = any(pair[0] is not None for pair in drawn.duos)
    at_right = any(pair[1] is not None for pair in drawn.duos)
    centred = room_left + (room - wide) // 2
    if _column_at is not None:
        x = _column_at
    elif at_left == at_right:  # panels on both sides, or none: in the middle
        x = centred
    elif at_right:  # none at the left: the layers there, the wires have the width of the map
        x = left
    else:  # none at the right: the layers there, the links that go around them at their right
        x = width - EDGE - aisle - wide
    by_layer = {card.layer: card for card in drawn.cards}
    cards: Dict[str, Rect] = {}
    fields: Dict[Tuple[str, str], Rect] = {}
    y = EDGE
    for layer in order:
        over = [lane for link, lane in lanes.items() if at[link.parent] < at[layer] < at[link.child]]
        mine = wide - LANE * (1 + max(over)) if over else wide
        height = CARD_HEAD + FIELD * (len(by_layer[layer].fields) + (max(0, int(more(layer))) if more else 0))
        cards[layer] = (x, y, mine, height)
        for index, field in enumerate(by_layer[layer].fields):
            fields[layer, field.name] = (x, y + CARD_HEAD + FIELD * index, mine, FIELD)
        y += height + LEVEL_GAP
    cards_bottom = y - LEVEL_GAP + EDGE if cards else EDGE
    wires: List[Wire] = []
    for pair in drawn.duos:
        for band, at_left in zip(pair, (True, False)):
            for node in band.nodes if band is not None else ():
                node_x, top, node_wide, height = nodes[band.panel, node.row]
                start = (node_x + node_wide if at_left else node_x, top + height // 2)
                for layer in dict.fromkeys((node.layer, *node.also, *node.targets)):
                    if layer not in cards:
                        continue
                    card_x, card_y, card_wide, _tall = cards[layer]
                    own = layer == node.layer
                    acts = own and node.acts or layer in node.targets  # it chooses there, or filters it by a place
                    aim = fields.get((layer, node.field)) if own else None
                    # Its features, not a field: the head of the layer, a wire that only shows under one that chooses
                    end_y = aim[1] + aim[3] // 2 if aim else card_y + CARD_HEAD // 2 + (0 if acts else 8)
                    wires.append(Wire(band.panel, node.row, layer, start,
                                      (card_x if at_left else card_x + card_wide, end_y), acts))
    # Where each link goes down: straight under its layer, in its lane when layers stand between its two, or around
    # the layers at their right for a second link to a layer and for one that closes a loop.
    line_of: Dict[Link, int] = {}
    for child, link in hangs.items():
        line_of[link] = (x + wide - LANE // 2 - LANE * lanes[link] if link in lanes
                         else x + min(cards[link.parent][2], cards[child][2]) // 2)
    for index, link in enumerate(around, 1):
        line_of[link] = x + wide + AROUND * index

    def most(link: Link) -> int:
        asked = label_wide(link) if label_wide is not None else None
        return LABEL if asked is None else max(1, min(int(asked), LABEL))

    def passes(link: Link, index: int) -> bool:
        """Whether a link goes down between the layer ``index`` and the one above it."""
        low, high = sorted((at[link.parent], at[link.child]))
        return low < index <= high

    # The label of a link around the layers ends on its line, between two of the layers it passes: where it hides
    # the fewest other lines, then the nearest to its lower end. One beside the label of the link the layer under
    # there hangs by, two where that layer hangs by none. The links of the project choose first, as if no link were
    # guessed: a guessed one takes what they leave.
    guessed = set(drawn.guessed) - set(drawn.links)
    stands: Dict[Link, int] = {}
    for link in sorted(around, key=lambda link: link in guessed):
        low, high = sorted((at[link.parent], at[link.child]))
        ends = line_of[link] + 10

        def cost(index: int, link: Link = link, ends: int = ends, high: int = high) -> Tuple[bool, int, int]:
            def seen(other: Optional[Link]) -> bool:
                """Whether ``link`` makes room for ``other``: a link of the project sees no guessed one."""
                return other is not None and (link in guessed or other not in guessed)
            room = 1 if seen(hangs.get(order[index])) else 2
            full = sum(1 for other in stands.values() if other == index) >= room
            hidden = sum(1 for other, line in line_of.items() if other != link and seen(other)
                         and ends - most(link) <= line <= ends and passes(other, index))
            return full, hidden, high - index
        stands[link] = min(range(high, low, -1), key=cost)
    labels: Dict[Link, Rect] = {}
    for index in range(1, len(order)):
        middle = cards[order[index]][1] - LEVEL_GAP // 2
        hung = hangs.get(order[index])
        # The link the layer under hangs by above those of the links around that stand here too; those of the project
        # first. Alone, in the middle; else one above the others, and past the room of the two, side by side.
        here = sorted([*([hung] if hung is not None else []), *(link for link in around if stands[link] == index)],
                      key=lambda link: link in guessed)
        taken: Dict[int, int] = {}  # where the next label of a slot ends
        for rank, link in enumerate(here):
            slot = 0 if len(here) == 1 else -SLOT if rank == 0 else SLOT
            if link == hung:
                ends = line_of[hung] + 10 if hung in lanes else line_of[hung] - most(hung) // 2 + most(hung)
            else:
                ends = line_of[link] + 10
            ends = min(ends, taken.get(slot, ends))
            labels[link] = (ends - most(link), middle + slot - PILL // 2, most(link), PILL)
            taken[slot] = ends - most(link) - 6
    arms: Dict[str, int] = {}

    def arm(layer: str) -> int:
        """Where a link around leaves a layer: each one lower than the one before, above where the wires end."""
        count = arms.get(layer, 0)
        arms[layer] = count + 1
        return cards[layer][1] + ARM + ARM_STEP * (count % 3)
    paths: Dict[Link, Tuple[Point, ...]] = {}
    for link in around:
        line, leaves, comes = line_of[link], arm(link.parent), arm(link.child)
        paths[link] = ((cards[link.parent][0] + cards[link.parent][2], leaves), (line, leaves), (line, comes),
                       (cards[link.child][0] + cards[link.child][2], comes))
    for child, link in hangs.items():
        parent = cards[link.parent]
        paths[link] = ((line_of[link], parent[1] + parent[3]), (line_of[link], cards[child][1]))
    # A layer linked to itself has no line: its key is among its fields. Those guessed come after the others.
    bonds = [Bond(link, paths[link], labels[link]) for link in dict.fromkeys(drawn.links) if link in paths]
    bonds += [Bond(link, paths[link], labels[link], True) for link in dict.fromkeys(drawn.guessed) if link in paths]
    if _column_at is None and x == left and labels:
        # The layers at the left edge: the keys of several links between two layers stand one at the left of the
        # other, and would leave the map. The column moves right by what they lack, never past the middle.
        short = EDGE - min(label[0] for label in labels.values())
        if short > 0 and centred > x:
            return place(drawn, width, label_wide, more, _column_at=min(x + short, centred))
    return Plan((width, max(sides_bottom, cards_bottom)), bands, nodes, cards, fields, wires, bonds)


def at(plan: Plan, x: int, y: int) -> Tuple[str, str]:
    """What stands under the point (``x``, ``y``): ("band", its panel), ("card", its layer), or ("", "") for the room
    between them, where something dragged makes a new panel."""
    for kind, rects in (("band", plan.bands), ("card", plan.cards)):
        for key, (left, top, wide, tall) in rects.items():
            if left <= x < left + wide and top <= y < top + tall:
                return kind, key
    return "", ""


def clear_of(plan: Plan, x: int, y: int, margin: int) -> bool:
    """Whether no panel and no layer stands within ``margin`` of the point (``x``, ``y``): a drop there makes a new
    panel, and one just beside a panel or a layer, which missed it, makes none."""
    for rects in (plan.bands, plan.cards):
        for left, top, wide, tall in rects.values():
            if left - margin <= x < left + wide + margin and top - margin <= y < top + tall + margin:
                return False
    return True


def insertion(plan: Plan, drawn: Map, panel: str, y: int) -> int:
    """Where a widget dropped at the height ``y`` in the band of ``panel`` goes among its widgets: before the first
    one whose middle is under ``y``; after the last one else."""
    band = next((band for band in drawn.bands() if band.panel == panel), None)
    if band is None:
        return 0
    for index, node in enumerate(band.nodes):
        rect = plan.nodes.get((panel, node.row))
        if rect is not None and y < rect[1] + rect[3] // 2:
            return index
    return len(band.nodes)
