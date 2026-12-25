# -*- coding: utf-8 -*-
"""The map before a step, for the Compare mode, from either history of FilterMate or from a pinned state.

Plain Python. The Compare mode shows the map as it was before a step, left of a swipe line, and as it is on its
right. Three histories feed Undo (agent turns, raster / point cloud operations, vector filters); two shapes come out
of them:

- a ``CrossOperation`` (agent turns, raster and point cloud filters): a pair of ``LayerSnapshot`` (before, after)
  per layer it changed; a derived raster or point cloud had another source before. A turn of the agent also keeps
  its ``effects`` (adapters/agent/turn_effects.py): a style, a layer checked or not, a layer added or removed;
- a ``HistoryEntry`` (vector filters of the dock): the subset string each layer had before.

A pin is a third way: a :class:`MapState` kept when the user pinned the map, compared with the map now.

Each becomes a :class:`BeforeMap`: :class:`BeforeState` items (what a clone of a layer needs to be drawn as it was),
the layers of the map now not drawn before, the layers hidden now drawn before, and what cannot be drawn again.
"""
from __future__ import annotations

from dataclasses import dataclass, field, is_dataclass, replace
from typing import Any, Callable, Collection, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple


# Effects of a turn of the agent (adapters/agent/turn_effects.py) the comparison does not draw again: named instead.
UNSHOWN_EFFECTS = ("tree", "edits", "current_style", "join", "project_crs", "layer_name")


@dataclass(frozen=True)
class BeforeState:
    """A layer as it was before the step. ``source`` / ``provider`` empty: the layer kept its source; ``subset``
    None: it kept its filter; ``style`` None: it kept its style."""

    layer_id: str
    subset: Optional[str] = ""
    source: str = ""
    provider: str = ""
    # The snapshot of a cross operation or of a pin (adapters/qgis/coverage_layers/snapshots.LayerSnapshot):
    # restored the way Undo restores it (vector tile style, alpha band, NoData); None for a vector filter of the dock.
    snapshot: Any = field(default=None, compare=False, repr=False)
    # The style the layer had (symbology, labels, rendering), as the XML adapters/agent/turn_effects._style writes.
    style: Optional[str] = field(default=None, repr=False)

    @property
    def other_source(self) -> bool:
        return bool(self.source)


@dataclass(frozen=True)
class BeforeMap:
    """The map before a step, as the layers of the map now are to be drawn left of the line.

    Attributes:
        states: the layers drawn as they were (another filter, source or style).
        absent: ids of layers of the map now not drawn before (added since, or hidden before).
        present: ids of layers drawn before though hidden now (unchecked since), in the order of the map before.
        missing: names of what was on the map and cannot be drawn again (a layer removed since).
        label: what the step was (the description of the operation); empty for a pin.
        pinned_at: when the state compared was pinned (a ``time.time()``), None for a step of the history.
        unshown: what the step changed that is not drawn as it was, as ``(effect kind, layer id or "", name)``
            (the layer tree, the CRS of the project, edits, a join, the style chosen in the style manager, a name).
    """

    states: Tuple[BeforeState, ...] = ()
    absent: FrozenSet[str] = frozenset()
    present: Tuple[str, ...] = ()
    missing: Tuple[str, ...] = ()
    label: str = ""
    pinned_at: Optional[float] = None
    unshown: Tuple[Tuple[str, str, str], ...] = ()

    @property
    def empty(self) -> bool:
        """Nothing to draw otherwise: the map before is the map now (a layer removed is not drawn either way)."""
        return not (self.states or self.absent or self.present)


@dataclass(frozen=True)
class LayerState:
    """One layer of the map at one moment, as a pin keeps it.

    Attributes:
        layer_id: QGIS layer id.
        name: its name then, to say it is gone.
        snapshot: its filter (``LayerSnapshot``: subset, derived source, vector tile style); None when not read.
        style: its style as XML; None when not read.
        visible: drawn then (checked in the layer tree, with its groups).
    """

    layer_id: str
    name: str = ""
    snapshot: Any = None
    style: Optional[str] = field(default=None, repr=False)
    visible: bool = False


@dataclass(frozen=True)
class MapState:
    """Every layer of the project at one moment (``taken_at``, a ``time.time()``), in the order of the layer tree.

    ``unshown``: what the state cannot draw as it was, named when it is compared (``BeforeMap.unshown``): a pin of the
    map before a step keeps there what that step changed and a pin cannot hold.
    """

    layers: Tuple[LayerState, ...] = ()
    taken_at: float = 0.0
    unshown: Tuple[Tuple[str, str, str], ...] = ()


def _unique(states: Iterable[BeforeState]) -> List[BeforeState]:
    """The first state of each layer: an operation that changed a layer twice keeps its state before both."""
    seen, kept = set(), []
    for state in states:
        if state.layer_id and state.layer_id not in seen:
            seen.add(state.layer_id)
            kept.append(state)
    return kept


def from_history_entry(entry: Any) -> List[BeforeState]:
    """States before a vector filter of the dock (``HistoryEntry.previous_filters``)."""
    pairs = getattr(entry, "previous_filters", None) or ()
    return _unique(BeforeState(str(layer_id), str(subset or "")) for layer_id, subset in pairs)


def from_cross_operation(operation: Any) -> List[BeforeState]:
    """States before a cross operation (an agent turn, a raster / point cloud filter): its snapshots before."""
    states = []
    for before, after in getattr(operation, "changes", None) or ():
        source_changed = bool(before.source) and before.source != getattr(after, "source", None)
        states.append(BeforeState(
            before.layer_id, str(before.subset or ""),
            before.source if source_changed else "", (before.provider or "") if source_changed else "", before))
    return _unique(states)


def map_from_history_entry(entry: Any, layer_ids: Optional[Collection[str]] = None) -> BeforeMap:
    """The map before a vector filter of the dock, for the layers of ``layer_ids`` (all of them: None)."""
    states = [state for state in from_history_entry(entry) if layer_ids is None or state.layer_id in layer_ids]
    return BeforeMap(tuple(states), label=str(getattr(entry, "description", "") or ""))


def map_from_operation(operation: Any) -> BeforeMap:
    """The map before a cross operation: its snapshots before, and what its effects changed beside the filters.

    The state of a layer before the operation is the one before the first effect that touched it. An operation
    recorded by "undo back to here" holds the effects of the steps it undid (``effects_reversed``): undoing it applies
    them again, so the map before it is the map after them, after the last effect on each layer. What the comparison
    does not draw (the layer tree, the CRS, edits, joins...) is named in ``unshown``.
    """
    effects = (getattr(operation, "effects", None) or (), bool(getattr(operation, "effects_reversed", False)))
    return map_with_effects(from_cross_operation(operation), (effects,), str(getattr(operation, "description", "") or ""))


Joined = Callable[[str, str], str]


def _plain(label: str, text: str) -> str:
    return f"{label}: {text}"


def _shape(joined: Joined) -> Optional[Tuple[str, str, str]]:
    """What ``joined`` writes before a title, between it and its text, and after: None when it writes the text
    first, or loses one of the two (nothing is read back then)."""
    try:
        said = joined("\x00", "\x01")
    except Exception:  # noqa: BLE001 — a sentence of a catalogue that cannot be filled: the labels stay as they are
        return None
    before, title, after = said.partition("\x00")
    between, text, end = after.partition("\x01")
    return (before, between, end) if title and text and between else None


def together(labels: Iterable[str], joined: Optional[Joined] = None) -> str:
    """The labels of what one click does: the two steps of a duo are "Places: Port" and "Places: cafe", that is
    "Places: Port, cafe".

    ``joined``: how a title and what it says were joined (``infrastructure.wording.labelled``: « Places : Port » in
    French, « Places：Port » in Chinese, a sentence of the catalogue). The labels are read back by it and joined
    again by it; one written the plain way (": ") is read too.
    """
    shape = _shape(joined) if joined is not None else None
    if shape is None:
        joined = _plain  # no sentence, or one nothing can be read back from: the plain way
    shapes = [one for one in dict.fromkeys((shape, ("", ": ", ""))) if one is not None]
    found: Dict[str, List[str]] = {}
    for label in labels:
        head, rest = label or "", None
        for before, between, end in shapes:
            inner = head[len(before):len(head) - len(end)] if end else head[len(before):]
            if head.startswith(before) and head.endswith(end) and between in inner:
                head, _, rest = inner.partition(between)
                break
        found.setdefault(head, []).extend([] if rest is None else [rest])
    return " · ".join(joined(head, ", ".join(dict.fromkeys(rest))) if rest else head
                      for head, rest in found.items() if head or rest)


def map_from_operations(operations: Sequence[Any], joined: Optional[Joined] = None) -> BeforeMap:
    """The map before operations undone together, oldest first (:func:`map_from_operation` for one). ``joined``: how
    their labels were written (:func:`together`)."""
    if len(operations) == 1:
        return map_from_operation(operations[0])
    return map_with_effects(
        [state for operation in operations for state in from_cross_operation(operation)],
        [(getattr(operation, "effects", None) or (), bool(getattr(operation, "effects_reversed", False)))
         for operation in operations],
        together((str(getattr(operation, "description", "") or "") for operation in operations), joined))


Effects = Tuple[Sequence[Tuple[Any, ...]], bool]


def map_with_effects(states: Iterable[BeforeState], effects: Sequence[Effects], label: str = "") -> BeforeMap:
    """The map before a run of operations: ``states``, the filter of each layer before them, and what they did beside
    the filters, ``effects``: for each operation, oldest first, its effects and whether they go the other way
    (``effects_reversed``, see :func:`map_from_operation`).

    The state of a layer before the run is the one before the first effect of the run that touched it, whatever
    operation it comes from.
    """
    states = {state.layer_id: state for state in _unique(states)}
    order = list(states)
    absent, present, missing, unshown = set(), [], {}, []
    seen = set()  # (what, layer id): only the first effect met counts
    for done, reversed_ in effects:
        done = list(done or ())
        if reversed_:
            done.reverse()  # the first one met on each layer is the last one applied
        for effect in done:
            if len(effect) < 2:
                continue
            kind, layer_id = effect[0], str(effect[1] or "")
            before = (effect[3] if reversed_ else effect[2]) if len(effect) > 3 else None
            name = str(effect[4]) if len(effect) > 4 and effect[4] else ""
            group = "presence" if kind in ("added", "removed") else kind
            if (group, layer_id) in seen:
                continue
            seen.add((group, layer_id))
            if kind == "style" and layer_id and before:
                state = states.get(layer_id)
                states[layer_id] = replace(state, style=before) if state is not None else BeforeState(
                    layer_id, None, style=before)
                if state is None:
                    order.append(layer_id)
            elif kind == "visibility" and layer_id and len(effect) > 3 and bool(effect[2]) != bool(effect[3]):
                if before:
                    present.append(layer_id)
                else:
                    absent.add(layer_id)
            elif kind in ("added", "removed") and layer_id:
                # Added by the operation (or removed by one that undid its adding): not on the map before it.
                if (kind == "added") != reversed_:
                    absent.add(layer_id)
                else:
                    missing[layer_id] = name or layer_id
            elif kind in UNSHOWN_EFFECTS:
                unshown.append((kind, layer_id, name))
    present = [layer_id for layer_id in present if layer_id not in absent]
    drawn = tuple(states[layer_id] for layer_id in order if layer_id not in absent)  # an absent layer needs no clone
    gone = tuple(name for layer_id, name in missing.items() if layer_id not in absent)
    # A layer not on the map before (added by the operation) or not drawn at all (removed) has nothing else to name.
    unshown = tuple(item for item in unshown if not item[1] or (item[1] not in absent and item[1] not in missing))
    return BeforeMap(drawn, frozenset(absent), tuple(present), gone, label, unshown=unshown)


def _filter_key(snapshot: Any) -> Tuple[str, str, str, str]:
    """What restoring a snapshot changes (``LayerSnapshot.same_state``)."""
    return tuple(str(getattr(snapshot, name, "") or "") for name in ("source", "provider", "subset", "renderer_xml"))


def map_from_pin(pinned: MapState, now: MapState) -> BeforeMap:
    """The map as it was pinned, compared with the map now: only the layers that differ are drawn otherwise.

    A layer drawn then and now is drawn as it was when its filter, source or style changed; a layer drawn then and
    hidden now is drawn too, a layer added since or hidden then is not; a layer drawn then and removed since is named
    in ``missing``. A layer hidden then and now is left alone, whatever happened to it.
    """
    current = {layer.layer_id: layer for layer in now.layers}
    states, absent, present, missing = [], set(), [], []
    for was in pinned.layers:
        layer = current.get(was.layer_id)
        if layer is None:
            if was.visible:
                missing.append(was.name or was.layer_id)
            continue
        if not was.visible:
            if layer.visible:
                absent.add(was.layer_id)
            continue
        if not layer.visible:
            present.append(was.layer_id)
        filtered = (was.snapshot is not None and layer.snapshot is not None
                    and _filter_key(was.snapshot) != _filter_key(layer.snapshot))
        styled = was.style is not None and layer.style is not None and was.style != layer.style
        if filtered or styled:
            snapshot = was.snapshot if filtered else None
            source = str(getattr(snapshot, "source", "") or "")
            moved = filtered and source != str(getattr(layer.snapshot, "source", "") or "")
            states.append(BeforeState(
                was.layer_id, str(getattr(snapshot, "subset", "") or "") if filtered else None,
                source if moved else "", str(getattr(snapshot, "provider", "") or "") if moved else "", snapshot,
                was.style if styled else None))
    pinned_ids = {layer.layer_id for layer in pinned.layers}
    absent.update(layer.layer_id for layer in now.layers if layer.visible and layer.layer_id not in pinned_ids)
    current_ids = set(current)
    unshown = tuple(item for item in pinned.unshown if not item[1] or item[1] in current_ids)  # a layer gone: missing
    return BeforeMap(tuple(states), frozenset(absent), tuple(present), tuple(missing), pinned_at=pinned.taken_at,
                     unshown=unshown)


# Id of a layer a pin names only (removed since the state pinned): never the id of a layer of QGIS.
REMOVED_PREFIX = "removed since:"


def _snapshot_before(snapshot: Any, state: BeforeState) -> Any:
    """The filter of a layer before a step, as a pin keeps it: ``snapshot``, the filter it has now, with the subset
    (and source) ``state`` gives; the snapshot of ``state`` itself when it has one (a cross operation)."""
    if state.subset is None and not state.other_source:
        return snapshot  # the step kept its filter
    if state.snapshot is not None:
        return state.snapshot
    if snapshot is None or not is_dataclass(snapshot):
        return None  # not read: not compared
    changes = {"subset": state.subset or ""}
    if state.other_source:
        changes.update(source=state.source, provider=state.provider or getattr(snapshot, "provider", ""))
    return replace(snapshot, **changes)


def pin_before(now: MapState, before: BeforeMap, taken_at: float) -> MapState:
    """The map ``now`` with the layers changed since a step as they were before it (``before``): what a pin of the map
    before that step keeps, taken at ``taken_at``.

    A layer drawn otherwise takes back its filter and style; a layer not on the map before is hidden, one hidden since
    is shown; one removed since is kept by its name only (named when compared, as a layer removed since a pin is).
    What ``before`` does not draw (``unshown``) is kept to be named, and so is a layer whose filter of then cannot be
    kept (its filter of now not read): it is compared as it is now, never silently.
    """
    states = {state.layer_id: state for state in before.states}
    layers, unshown = [], list(before.unshown)
    for layer in now.layers:
        if layer.layer_id in before.absent:
            layers.append(replace(layer, visible=False))
            continue
        if layer.layer_id in before.present:
            layer = replace(layer, visible=True)
        state = states.get(layer.layer_id)
        if state is not None:
            snapshot = _snapshot_before(layer.snapshot, state)
            if snapshot is None and (state.subset is not None or state.other_source):
                unshown.append(("filter", layer.layer_id, layer.name))
            layer = replace(layer, snapshot=snapshot, style=state.style if state.style is not None else layer.style)
        layers.append(layer)
    layers += [LayerState(f"{REMOVED_PREFIX}{index}", name, visible=True) for index, name in enumerate(before.missing)]
    return MapState(tuple(layers), taken_at, tuple(unshown))


def before_layer_order(drawn: Sequence[str], order: Sequence[str], absent: Collection[str],
                       present: Sequence[str]) -> List[str]:
    """The layers of the map before, top first: those drawn now (``drawn``, top first) but ``absent``, and
    ``present`` each at its place in ``order`` (the rendering order of the layer tree, top first)."""
    layers = [layer_id for layer_id in drawn if layer_id not in absent]
    rank = {layer_id: index for index, layer_id in enumerate(order)}
    for layer_id in present:
        if layer_id in layers or layer_id in absent:
            continue
        place = rank.get(layer_id)
        at = len(layers)  # unknown to the tree: at the bottom
        if place is not None:
            at = next((index for index, other in enumerate(layers) if rank.get(other, -1) > place), len(layers))
        layers.insert(at, layer_id)
    return layers
