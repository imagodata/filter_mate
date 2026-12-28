# -*- coding: utf-8 -*-
"""One list of what was done to the project, from the three histories of FilterMate, newest first.

Plain Python. Undo reads a different history depending on what is open (the turns of the agent while AGENT is open,
the raster / point cloud operations of the current source, the vector filters of the dock otherwise), and nothing
showed which one, nor what it held. The three do not have the same shape:

- the vector filters of the dock: one stack of ``HistoryEntry`` for the whole dock (core/services/history_service.py),
  each with the subset every layer had before;
- the raster / point cloud / vector tile operations: one stack of ``CrossOperation`` per source layer
  (filtermate_core/domain/filter_state.CrossOperationHistory), each with a pair of snapshots per layer it changed;
- the turns of the agent: ``CrossOperation`` too, in a history of its own, under one key, with the steps of a turn.

Here each becomes a :class:`TimelineItem`, with the state before it of the layers it changed, so that the map can
be drawn as it was before any of them, whatever history it comes from (:func:`states_before`).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from .compare_states import (UNSHOWN_EFFECTS, BeforeMap, BeforeState, Effects, from_cross_operation, from_history_entry,
                             map_with_effects)

# Effects of a turn of the agent that Compare draws (map_with_effects) or names (UNSHOWN_EFFECTS).
MAP_EFFECTS = ("style", "visibility", "added", "removed") + UNSHOWN_EFFECTS

KIND_VECTOR = "vector"
KIND_COVERAGE = "coverage"
KIND_AGENT = "agent"
KIND_STEP = "step"
KINDS = (KIND_VECTOR, KIND_COVERAGE, KIND_AGENT, KIND_STEP)
MAX_LABEL = 200

NameOf = Callable[[str], str]


@dataclass(frozen=True)
class TimelineItem:
    """One thing done: a filter of the dock, a raster / point cloud operation, a turn of the agent or one of its steps.

    Attributes:
        kind: One of ``KINDS``.
        time: When it was done (a turn: when it ended), in seconds since the epoch; a step has the time of its turn,
            to be listed under it.
        label: What was done, in the words its history kept (a request, an expression).
        layers: Names of the layers it changed.
        applied: False once undone: it can be redone, and the map no longer holds it.
        count: ``"kept"`` or ``"kept / total"`` features, when its history says so.
        key: The history it comes from: the id of the source layer, the key of the agent, "" for the dock.
        position: Its rank in that history, oldest first; for a step, its rank in the turn.
        befores: The state before it of each layer it changed (empty for an item undone).
        ref: The entry or operation itself, for the host.
        started: When it began, when known and not ``time``: a turn of the agent, a step of a turn (0: ``time``).
    """

    kind: str
    time: float
    label: str
    layers: Tuple[str, ...] = ()
    applied: bool = True
    count: str = ""
    key: str = ""
    position: int = 0
    befores: Tuple[BeforeState, ...] = field(default=(), compare=False, repr=False)
    ref: Any = field(default=None, compare=False, repr=False)
    started: float = 0.0

    @property
    def begun(self) -> float:
        """When it began: an operation done after that came after it, or during it."""
        return self.started or self.time


def _label(text: Any) -> str:
    return " ".join(str(text or "").split())[:MAX_LABEL]


def _names(layer_ids: Iterable[str], name_of: NameOf) -> Tuple[str, ...]:
    names: List[str] = []
    for layer_id in layer_ids:
        name = name_of(layer_id) or layer_id
        if name not in names:
            names.append(name)
    return tuple(names)


def _seconds(moment: Any) -> float:
    """A ``datetime`` or a number of seconds, as seconds; 0 when neither."""
    stamp = getattr(moment, "timestamp", None)
    try:
        return float(stamp() if callable(stamp) else moment)
    except (TypeError, ValueError, OverflowError, OSError):
        return 0.0


def _entry_count(entry: Any) -> str:
    """The features a vector filter kept on its source, as its entry recorded them; « ≈ » before what PostgreSQL only
    estimates (``Estimate`` of adapters/qgis/feature_count.py)."""
    get = getattr(entry, "get_metadata_value", None)
    if not callable(get):
        return ""
    for key in ("source_feature_count", "feature_count"):
        value = get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return ("≈\u00a0" if getattr(value, "estimated", False) is True else "") + str(value)
    return ""


def vector_items(undo_stack: Sequence[Any], redo_stack: Sequence[Any], name_of: NameOf) -> List[TimelineItem]:
    """The vector filters of the dock: ``undo_stack`` oldest first, ``redo_stack`` with the next to redo last."""
    items = []
    for applied, stack in ((True, undo_stack), (False, redo_stack)):
        for position, entry in enumerate(stack):
            layer_ids = tuple(str(layer_id) for layer_id in getattr(entry, "layer_ids", ()) or ())
            label = _label(getattr(entry, "description", "")) or _label(getattr(entry, "expression", ""))
            items.append(TimelineItem(
                KIND_VECTOR, _seconds(getattr(entry, "timestamp", 0)), label, _names(layer_ids, name_of), applied,
                _entry_count(entry), "", position, tuple(from_history_entry(entry)) if applied else (), entry))
    return items


def _step_befores(steps: Sequence[Tuple[str, Sequence[Any]]], step: int) -> Tuple[BeforeState, ...]:
    """The layers as they were before the step ``step`` of a turn: for each, its state before the first step at or
    after it that changed it (what "undo back to here" restores)."""
    states: Dict[str, BeforeState] = {}
    for _label_of_step, befores in steps[step:]:
        for before in befores:
            states.setdefault(before.layer_id, BeforeState(
                before.layer_id, str(getattr(before, "subset", "") or ""), snapshot=before))
    return tuple(states.values())


def cross_items(key: str, undo_stack: Sequence[Any], redo_stack: Sequence[Any], name_of: NameOf,
                agent: bool = False) -> List[TimelineItem]:
    """The operations of one cross history (a source layer, or the agent): ``undo_stack`` oldest first, ``redo_stack``
    with the next to redo last. The steps of the last turn of the agent applied follow it, as "undo back to here"
    only reaches those."""
    kind = KIND_AGENT if agent else KIND_COVERAGE
    items = []
    for applied, stack in ((True, undo_stack), (False, redo_stack)):
        for position, operation in enumerate(stack):
            layer_ids = [before.layer_id for before, _after in getattr(operation, "changes", ()) or ()]
            names = list(_names(layer_ids, name_of))
            for effect in getattr(operation, "effects", ()) or ():  # a layer the turn added, restyled, removed...
                if len(effect) > 4 and isinstance(effect[4], str) and effect[4] and effect[4] not in names:
                    names.append(effect[4])
            when = _seconds(getattr(operation, "timestamp", 0))
            started = _seconds(getattr(operation, "started", 0)) if agent else 0.0
            items.append(TimelineItem(
                kind, when, _label(getattr(operation, "description", "")), tuple(names), applied, "", key, position,
                tuple(from_cross_operation(operation)) if applied else (), operation, started))
            steps = getattr(operation, "steps", ()) or ()
            times = _step_times(operation)
            if agent and applied and position == len(undo_stack) - 1:
                for index, (label, befores) in enumerate(steps):
                    items.append(TimelineItem(
                        KIND_STEP, when, _label(label), _names([before.layer_id for before in befores], name_of), True,
                        "", key, index, _step_befores(steps, index), operation, times[index] if times else started))
    return items


def _order(item: TimelineItem) -> Tuple[float, int, int]:
    """Newest first; a turn before its steps, and its steps in the order they ran."""
    return (-item.time, 1 if item.kind == KIND_STEP else 0, item.position if item.kind == KIND_STEP else -item.position)


def timeline(*groups: Iterable[TimelineItem]) -> List[TimelineItem]:
    """Every item of ``groups`` in one list, newest first; the steps of a turn stay under it."""
    return sorted((item for group in groups for item in group), key=_order)


PANEL_KEY_PREFIX = "filtermate_module:"
# The history of the Unfilter button, apart in the one of the API: what no custom panel held, a filter of FILTERING or
# one the project came with. Undo takes it with the others (2026-12-18: nothing took it back).
UNFILTER_KEY = "filtermate_unfilter"


def can_go_back(items: Iterable[TimelineItem], item: Optional[TimelineItem]) -> bool:
    """Whether "go back to before this step" can take ``item`` back: a step the map still holds; a step of a custom
    panel only when it is the last one applied of that panel, as going back there is the Undo of the panel (H10), and
    not from under a go-back that changed one of its layers since, as that Undo would be (H7, :func:`gone_back_over`)."""
    if item is None or not item.applied:
        return False
    if not item.key.startswith(PANEL_KEY_PREFIX):
        return True
    items = list(items)
    return last_of_panel(items, item) and gone_back_over(items, item.ref) is None


def last_of_panel(items: Iterable[TimelineItem], item: TimelineItem) -> bool:
    """Whether ``item``, a step of a custom panel, is the last one applied of its panel (its Undo takes it, H10)."""
    return not any(other.key == item.key and other.applied and other.kind != KIND_STEP
                   and other.position > item.position for other in items)


def went_back(operation: Any) -> bool:
    """Whether an operation of the history of the agent is a "go back to before this step" of the history panel: it
    keeps the step it went back before (``went_back_before``, TurnCheckpoint.back_to).

    Not a turn, nor an "undo back to here" of the agent: that one takes back steps of the last turn of the agent, an
    ordinary step of its history, which the rules of its turns take (:func:`agent_turns_next`). A go-back sets back
    what any history did since the step (:func:`states_before`), and leaves their stacks as they are (H7).
    """
    return getattr(operation, "went_back_before", None) is not None


def step_key(ref: Any) -> Any:
    """What an entry or an operation is known by while it is kept: its ``op_id`` (an operation, rebuilt with the same
    one when a layer is forgotten); its ``entry_id`` and its layers (a filter of the dock: split in two parts when a
    layer leaves its scope, both keep the ``entry_id``); else the object itself."""
    op_id = getattr(ref, "op_id", None)
    if op_id is not None:
        return ("op_id", op_id)
    entry_id = getattr(ref, "entry_id", None)
    if entry_id is not None:
        return ("entry_id", entry_id, tuple(sorted(str(layer_id) for layer_id in getattr(ref, "layer_ids", ()) or ())))
    return ("object", id(ref))


def changed_layers(ref: Any) -> FrozenSet[str]:
    """The ids of the layers whose filter or source an entry or an operation changed: those of its entry (a filter of
    the dock), of its changes (an operation; a go-back keeps those it set back, TurnCheckpoint.back_to). Not what it
    did beside them (a style, a selection, the visibility, the edits, the widgets of the former dashboard...): the
    freeze of H7 keeps a filter or a source from coming back over a go-back, nothing else."""
    changes = getattr(ref, "changes", None)
    if changes is not None:
        return frozenset(before.layer_id for before, _after in changes)
    return frozenset(str(layer_id) for layer_id in getattr(ref, "layer_ids", ()) or ())


def gone_back_over(items: Iterable[TimelineItem], ref: Any, layers: Optional[FrozenSet[str]] = None
                   ) -> Optional[TimelineItem]:
    """The go-back still applied (:func:`went_back`) that ``ref`` would be taken over; None when there is none.

    ``ref``: the next entry or operation Undo or Redo would take in another history (a filter of the dock, a raster /
    point cloud step, a step of a custom panel); ``layers``: the layers it would restore, when only a part of it (the
    current layer of a filter of the dock of several layers); all those it changed otherwise. It is taken over a
    go-back done after it that changed one of those layers: it would put back on that layer a state the go-back set
    back, a map nobody asked for (H7: three filters, back to before the first, and Undo of the dock applied the result
    of the second). By the layers, not by the date alone (rule of 2026-12-10): a step older than a go-back that changed
    none of its layers stays undoable. The newest such go-back.
    """
    when = _seconds(getattr(ref, "timestamp", 0))
    layers = changed_layers(ref) if layers is None else layers
    found = [item for item in items if item.kind == KIND_AGENT and item.applied and went_back(item.ref)
             and item.time > when and layers & changed_layers(item.ref)]
    return max(found, key=lambda item: item.time) if found else None


def _holds(other: TimelineItem, back: TimelineItem, layers: FrozenSet[str]) -> bool:
    """Whether ``other``, a change of another history applied, keeps the go-back ``back`` from being taken first: done
    after it, on one of the layers it changed (``layers``), or on any layer for a go-back that changed none (the
    layer tree, the themes, the CRS of the project: nothing to tell what touches it)."""
    return other.applied and other.time > back.time and (not layers or bool(layers & changed_layers(other.ref)))


def holding(items: Iterable[TimelineItem], back: TimelineItem, key: str, elsewhere: Iterable[TimelineItem] = ()
            ) -> Optional[TimelineItem]:
    """The newest change applied of another history than the history of the agent ``key`` that keeps the go-back
    ``back`` from being taken first (:func:`back_first`, ``elsewhere`` the same): what Undo must take back before it;
    None when there is none."""
    items = list(items)
    layers = changed_layers(back.ref)
    found = [item for item in items + _outside_turns(items, key, elsewhere) if item.kind != KIND_STEP
             and not (item.kind == KIND_AGENT and item.key == key) and _holds(item, back, layers)]
    return max(found, key=lambda item: item.time) if found else None


def _outside_turns(items: List[TimelineItem], key: str, elsewhere: Iterable[TimelineItem]) -> List[TimelineItem]:
    """``elsewhere`` (what the API recorded, not listed) but what an operation of the history of the agent ``key``
    did while it ran (a filter of a vector source by a turn, :func:`agent_turns_next`): that turn undone set it back,
    though the API still holds it."""
    runs = [(item.begun, item.time) for item in items if item.kind == KIND_AGENT and item.key == key]
    return [item for item in elsewhere if not any(begun <= item.time <= ended for begun, ended in runs)]


def back_first(items: Iterable[TimelineItem], key: str, elsewhere: Iterable[TimelineItem] = (),
               undone_with: Optional[Dict[Any, FrozenSet[Any]]] = None) -> Tuple[int, int]:
    """``(undo, redo)``: how many go-backs of the history panel (:func:`went_back`) of the history of the agent ``key``
    Undo and Redo of the action bar take first, one after the other, whatever section is open (H7, rule of
    2026-12-10).

    Undo takes the last operation applied of that history when it is a go-back, Redo the next one undone; and so on
    for the one under it. A go-back loses its place as soon as a change of another history done after it, applied,
    changed one of the layers it changed (a filter of the dock, an Unfilter, a raster / point cloud step, a step of a
    custom panel; ``elsewhere``: what the API recorded, not listed, an Unfilter of the bubble...): Undo and Redo walk
    the section open again. A change after it on other layers leaves it first. A go-back that changed no layer (the
    layer tree, the themes...) loses it at the next change of any layer. A turn of the agent done after it is on top
    of it: the rules of the turns apply.

    Redo is the mirror of Undo: a go-back undone loses its place once a step of another history was undone after it,
    which Redo puts back first. ``undone_with``: for a go-back undone (by :func:`step_key`), the keys of the entries
    and operations of the other histories already undone when it was; a go-back it does not know is taken on the
    changes applied alone. What the API recorded while an operation of the history of the agent ran is that
    operation's (:func:`_outside_turns`).
    """
    items = list(items)
    turns = sorted((item for item in items if item.kind == KIND_AGENT and item.key == key),
                   key=lambda item: item.position)
    others = [item for item in items + _outside_turns(items, key, elsewhere) if item.kind != KIND_STEP
              and not (item.kind == KIND_AGENT and item.key == key)]

    def takes(turn: TimelineItem) -> bool:
        if not went_back(turn.ref):
            return False
        layers = changed_layers(turn.ref)
        if any(_holds(other, turn, layers) for other in others):
            return False
        known = (undone_with or {}).get(step_key(turn.ref)) if not turn.applied else None
        return known is None or not any(not other.applied and step_key(other.ref) not in known for other in others)
    return (walkable([turn for turn in turns if turn.applied], takes),
            walkable([turn for turn in turns if not turn.applied], takes))


def _step_times(operation: Any) -> Tuple[float, ...]:
    """When each step of a turn began, when its record says so for every step; () otherwise."""
    steps = getattr(operation, "steps", ()) or ()
    times = tuple(getattr(operation, "step_times", ()) or ())
    return times if steps and len(times) == len(steps) else ()


def _done_since(item: TimelineItem, target: TimelineItem) -> Optional[Tuple[Tuple[BeforeState, ...], List[Effects]]]:
    """What of ``item`` was done after ``target`` began: the state before it of the layers it changed then, and what it
    did beside the filters; None for nothing (``item`` came before, is undone, or is ``target`` itself).

    A turn of the agent is recorded when it ends (its ``time``) but began earlier (``started``): an operation of
    another history done meanwhile (a raster filtered through the API by the turn, a filter of the dock) finds it under
    way. Of a turn under way when ``target`` began, only the steps begun after that count, when the turn says when
    each began; when it does not (a turn of one step, a record of an earlier version), nothing of it counts: what it
    did before ``target`` was on the map then, and what it did after cannot be told apart. The passes a turn waited for
    ran at its end, whichever step asked them: they add nothing to its steps, which hold them.
    """
    if not item.applied or item.kind == KIND_STEP or item is target or _same_operation(item, target):
        return None
    if target.kind == KIND_STEP and item.key.startswith(PANEL_KEY_PREFIX) \
            and _seconds(getattr(target.ref, "started", 0)) <= item.time <= target.time:
        return None  # a pass of its turn: its steps hold it, at the one that asked it (adapters/agent/turn_passes.py)
    if item.kind == KIND_AGENT and not (target.kind in (KIND_AGENT, KIND_STEP) and item.key == target.key):
        since = target.begun
        if item.time < since:
            return None
        if item.begun < since:  # under way when target began
            steps, times = getattr(item.ref, "steps", ()) or (), _step_times(item.ref)
            first = next((index for index, begun in enumerate(times) if begun >= since), None)
            if first is None:
                return None
            step_effects = getattr(item.ref, "step_effects", ()) or ()
            return (_step_befores(steps, first),
                    [(tuple(effect for done in step_effects[first:] for effect in done), False)])
        return item.befores, [_effects_of(item.ref)]
    if not _after(item, target):
        return None
    return item.befores, [_effects_of(item.ref)] if item.kind == KIND_AGENT else []


def _since(items: Iterable[TimelineItem], target: TimelineItem) -> List[Tuple[Tuple[BeforeState, ...], List[Effects]]]:
    """What each item did after ``target`` began, oldest first."""
    found = []
    for item in sorted(items, key=lambda other: (other.time, other.position)):
        done = _done_since(item, target)
        if done is not None:
            found.append(done)
    return found


def states_before(items: Iterable[TimelineItem], target: TimelineItem) -> List[BeforeState]:
    """The layers as they were before ``target``, among those changed since: for each, its state before the first
    item applied, at or after ``target``, that changed it, whatever history that item comes from (of a turn of the
    agent under way at ``target``, the steps begun after it: see :func:`_done_since`).

    A step counts for its turn: what follows the turn is looked at, never its other steps twice. Nothing for an item
    undone: the map no longer holds it.
    """
    if not target.applied:
        return []
    states: Dict[str, BeforeState] = {}
    for state in target.befores:
        states.setdefault(state.layer_id, state)
    for befores, _effects in _since(items, target):
        for state in befores:
            states.setdefault(state.layer_id, state)
    return list(states.values())


def _same_operation(item: TimelineItem, target: TimelineItem) -> bool:
    """A step and its turn are one operation: the turn adds nothing to what follows its step."""
    return target.kind == KIND_STEP and item.ref is not None and item.ref is target.ref


def _after(item: TimelineItem, target: TimelineItem) -> bool:
    """Was ``item`` done after ``target`` began? In one history its rank says so; across two, the clock."""
    if item.key == target.key and item.kind == target.kind:
        return item.position > target.position
    if target.kind == KIND_STEP and item.key == target.key and item.kind == KIND_AGENT:
        return item.time > target.time
    return item.time >= target.begun


def map_before(items: Sequence[TimelineItem], target: TimelineItem) -> BeforeMap:
    """The map before ``target``, for Compare: each layer changed since as it was then (:func:`states_before`), and
    what the turns of the agent did since beside the filters (a style, a layer shown, hidden, added or removed), as it
    was before the first of them.

    The turns counted are ``target`` itself (a step: the steps of its turn from that one, what "undo back to here"
    undoes) and those done after it (of a turn under way at ``target``, its steps begun after it). Empty for an item
    undone: the map no longer holds it.
    """
    if not target.applied:
        return BeforeMap(label=target.label)
    return map_with_effects(states_before(items, target), _effects_since(items, target), target.label)


def _effects_since(items: Sequence[TimelineItem], target: TimelineItem) -> List[Effects]:
    """What the turns of the agent did beside the filters from ``target`` on, oldest first: ``target`` itself (a
    step: the steps of its turn from that one), then those done after it."""
    effects: List[Effects] = []
    if target.kind == KIND_STEP:
        step_effects = getattr(target.ref, "step_effects", ()) or ()
        effects.append((tuple(effect for done in step_effects[target.position:] for effect in done), False))
    elif target.kind == KIND_AGENT:
        effects.append(_effects_of(target.ref))
    for _befores, done in _since(items, target):
        effects.extend(done)
    return effects


# What going back to before a step undoes beside the filters: what makes the map (a layer added, removed, shown,
# hidden, restyled, renamed, moved in the tree, read from its local copy, the CRS of the project). Not the data (edits),
# nor what is the agent's own or the user's elsewhere (notes, panels, recipes, settings, bookmarks, themes, a selection,
# a layout).
BACK_EFFECTS = frozenset({"added", "removed", "visibility", "style", "current_style", "tree", "layer_name",
                          "project_crs", "local_copy"})


def _as_done(effects: Sequence[Tuple[Any, ...]], reversed_: bool) -> List[Tuple[Any, ...]]:
    """``effects`` as a turn records what it did, oldest first. An operation that undid effects ("undo back to
    here", going back to a step) holds them as they were done: what it did itself is each of them turned round, the
    last first."""
    if not reversed_:
        return list(effects)
    turned = []
    for effect in reversed(effects):
        kind = effect[0] if effect else ""
        if kind in ("added", "removed"):
            turned.append(("removed" if kind == "added" else "added",) + tuple(effect[1:]))
        elif len(effect) > 3:  # (kind, layer, before, after, ...)
            turned.append((kind, effect[1], effect[3], effect[2]) + tuple(effect[4:]))
    return turned


def effects_before(items: Sequence[TimelineItem], target: TimelineItem) -> Tuple[Tuple[Any, ...], ...]:
    """What was done to the map beside the filters from ``target`` on (``BACK_EFFECTS``), as the turns recorded it,
    oldest first: undone, with the layers of :func:`states_before` given their state of then, the map is as it was
    before ``target``. Empty for an item undone."""
    if not target.applied:
        return ()
    return tuple(effect for effects, reversed_ in _effects_since(items, target)
                 for effect in _as_done(effects, reversed_) if effect and effect[0] in BACK_EFFECTS)


def agent_item(items: Iterable[TimelineItem], key: str, turn: int, step: Optional[int] = None) -> Optional[TimelineItem]:
    """The turn of the agent applied at rank ``turn`` of its history ``key`` (oldest first, as the history page of the
    agent lists it), or its step ``step``; None when ``items`` hold neither (undone since, or a step of an earlier
    turn: only those of the last turn applied are listed)."""
    found = next((item for item in items if item.kind == KIND_AGENT and item.key == key and item.applied
                  and item.position == turn), None)
    if found is None or step is None:
        return found
    return next((item for item in items if item.kind == KIND_STEP and item.key == key and item.ref is found.ref
                 and item.position == step), None)


def _draws(befores: Sequence[Any], effects: Iterable[Tuple[Any, ...]]) -> bool:
    """Whether a turn or a step changed the map as Compare draws or names it: a filter, a style, a layer shown, hidden,
    added or removed, the layer tree... (not a note, a selection, a widget or a setting)."""
    return bool(befores) or any(effect and effect[0] in MAP_EFFECTS for effect in effects)


def changes_map(operation: Any) -> bool:
    """Whether a turn of the agent (its operation) changed the map as Compare draws or names it."""
    return _draws(getattr(operation, "changes", ()) or (), getattr(operation, "effects", ()) or ())


def card_target(undo_stack: Sequence[Any], op_id: int, step: Optional[int]) -> Optional[Tuple[int, Optional[int], bool]]:
    """What the card of an action of the agent compares with (``HistoryController.compare_agent_turn``): ``(turn,
    step, exact)``, the rank of its turn in ``undo_stack`` (the turns applied, oldest first) and the rank of its step,
    or None (the whole turn); ``exact``: that is the map before the action itself.

    ``op_id``: the operation of the turn; ``step``: the rank of the action among the steps of the turn, None for a turn
    of a single step (the turn is the action). Only the steps of the last turn applied are compared one by one (as the
    history lists them): the card of a step of an earlier turn compares with the map before its whole turn, not
    exact. None when the turn is no longer applied (undone, or forgotten), or when the action changed nothing of the
    map.
    """
    rank = next((index for index, operation in enumerate(undo_stack) if getattr(operation, "op_id", None) == op_id),
                None)
    if rank is None:
        return None
    operation = undo_stack[rank]
    if step is None:
        return (rank, None, True) if changes_map(operation) else None
    steps = getattr(operation, "steps", ()) or ()
    step_effects = getattr(operation, "step_effects", ()) or ()
    if not 0 <= step < len(steps) or not _draws(steps[step][1], step_effects[step] if step < len(step_effects) else ()):
        return None
    return (rank, step, True) if rank == len(undo_stack) - 1 else (rank, None, False)


def _effects_of(operation: Any) -> Effects:
    return getattr(operation, "effects", ()) or (), bool(getattr(operation, "effects_reversed", False))


def linked_pairs(entries: Sequence[Any], source_id: str, run_ids: Sequence[Optional[int]],
                 operations: Sequence[Any]) -> List[Tuple[Any, Any]]:
    """The raster / point cloud operation each vector filter of the dock of ``source_id`` ran with, as Undo (or Redo)
    takes them together (CoverageModeController.run_vector_source_task): ``(entry, operation)`` pairs.

    ``entries``: the stack of the vector filters, the next taken last; ``run_ids``: the ``op_id`` each run of the
    source recorded (None: nothing clipped), the next taken last; ``operations``: the cross stack of the source, the
    next taken last. Each entry of the source taken takes a run, and the operation on top of the cross stack with it
    when the run recorded that one. The clock cannot pair them: each is recorded when its own task ends. An entry left
    without its source (its part undone alone, 2026-11-14) is no run of the layer that took its place (``ran_from``).
    """
    mine = [entry for entry in entries if _ran_from(entry, source_id)]
    stack = list(operations)
    pairs = []
    for entry, op_id in zip(reversed(mine), reversed(list(run_ids))):
        if stack and op_id is not None and getattr(stack[-1], "op_id", None) == op_id:
            pairs.append((entry, stack.pop()))
    return pairs


def _ran_from(entry: Any, source_id: str) -> bool:
    """``entry`` is a vector filter run from ``source_id`` (``HistoryEntry.ran_from``; its first layer otherwise)."""
    ran_from = getattr(entry, "ran_from", None)
    if callable(ran_from):
        return bool(ran_from(source_id))
    return tuple(getattr(entry, "layer_ids", ()) or ())[:1] == (source_id,)


def link(items: Sequence[TimelineItem], pairs: Iterable[Tuple[Any, Any]]) -> List[TimelineItem]:
    """``items`` with each vector filter of ``pairs`` and the raster / point cloud operation it ran with made one step:
    the filter holds the state before of the layers of the operation too, and the operation takes the time of the
    filter. The map before either is the map before both, as Undo undoes both; each keeps its line."""
    by_ref = {id(item.ref): index for index, item in enumerate(items) if item.ref is not None}
    linked = list(items)
    for entry, operation in pairs:
        at, other = by_ref.get(id(entry)), by_ref.get(id(operation))
        if at is None or other is None:
            continue
        vector, cross = linked[at], linked[other]
        known = {state.layer_id for state in vector.befores}
        linked[at] = replace(vector, befores=vector.befores + tuple(
            state for state in cross.befores if state.layer_id not in known))
        linked[other] = replace(cross, time=vector.time, started=0.0)
    return linked


@dataclass(frozen=True)
class UndoFocus:
    """The history Undo and Redo of the action bar walk now, and what they would take.

    Attributes:
        kind: ``KIND_VECTOR``, ``KIND_COVERAGE`` or ``KIND_AGENT``; "" when they walk none (another section is open).
        undo: What Undo would undo now: an entry or an operation (a vector filter and the raster / point cloud step
            it ran with), empty when nothing.
        redo: What Redo would redo now.
        undo_left: How many steps Undo can take one after the other from here.
        redo_left: How many steps Redo can take.
        source: The name of the layer whose raster / point cloud history they walk, or what names the custom panels.
        redo_source: The same for Redo when it is not ``source`` (None: ``source``).
        redo_kind: The history Redo walks when it is not ``kind`` (None: ``kind``). Out of the focus of the agent,
            either button alone can take a turn of the agent (:func:`agent_turns_next`), or a go-back
            (:func:`back_first`).
        refused: Why Undo, and Redo, refuse the step their history would take (it changed a layer a go-back set back
            since, :func:`gone_back_over`); "" when they do not. ``undo`` (``redo``) is empty then.
        parts: The layers Undo, and Redo, would restore of the filter of the dock they take when only a part of it
            (the current layer, without layers to filter); empty: all those it changed.
        first: Whether Undo, and Redo, take a go-back first, whatever section is open (:func:`back_first`).
    """

    kind: str = ""
    undo: Tuple[Any, ...] = ()
    redo: Tuple[Any, ...] = ()
    undo_left: int = 0
    redo_left: int = 0
    source: str = ""
    redo_kind: Optional[str] = None
    refused: Tuple[str, str] = ("", "")
    parts: Tuple[FrozenSet[str], FrozenSet[str]] = (frozenset(), frozenset())
    first: Tuple[bool, bool] = (False, False)
    redo_source: Optional[str] = None

    def history_of(self, undo: bool) -> str:
        """The history Undo (``undo``) or Redo walks."""
        return self.kind if undo or self.redo_kind is None else self.redo_kind

    def source_of(self, undo: bool) -> str:
        """Whose history Undo (``undo``) or Redo walks, when its kind does not say it."""
        return self.source if undo or self.redo_source is None else self.redo_source


def of_panels(refs: Sequence[Any]) -> bool:
    """Whether what Undo or Redo would take is a step of the custom panels (one, or the two of one click)."""
    return bool(refs) and str(getattr(refs[0], "source_layer_id", "")).startswith(PANEL_KEY_PREFIX)


def of_unfilter(refs: Sequence[Any]) -> bool:
    """Whether what Undo or Redo would take is a click on Unfilter (``UNFILTER_KEY``)."""
    return bool(refs) and getattr(refs[0], "source_layer_id", "") == UNFILTER_KEY


def made_at(refs: Sequence[Any]) -> Tuple[float, int]:
    """When the newest of ``refs`` was made, to order the steps of several histories: its time, then its ``op_id`` (a
    process-wide counter; none for a filter of the dock). A redo leaves it as it was: what is redone is no new step."""
    return max(((_seconds(getattr(ref, "timestamp", 0)), getattr(ref, "op_id", 0) or 0) for ref in refs),
               default=(0.0, 0))


def redo_marks(done: Iterable[Any], undone: Iterable[Any], seen: Tuple[float, int], marks: Mapping[Any, Tuple[float, int]]
               ) -> Tuple[Tuple[float, int], Dict[Any, Tuple[float, int]]]:
    """What tells the steps Redo lost (``lost_for_redo``): for each step undone, the newest step known when it was
    first seen undone. A step made after that is newer than this mark, applied or undone since, read then or not
    (2026-12-18: the loss was noted only when the stacks were read while the newer step was applied).

    Read again at each change, from every step applied (``done``) and undone (``undone``) of every history, walked now
    or not: a step undone out of the order of another history (the banner of a panel, another source of the dock) is
    not lost for the steps that were there before.

    A reader that starts (a dock made again while the histories stay) did not see what it finds undone being undone:
    a step applied that is newer was made since, as far as it can tell, and the step is marked by its own time, lost.

    Args:
        seen: The newest step seen so far (``made_at``); ``(0.0, 0)`` for a reader that starts.
        marks: By ``step_key``, what was found so far.

    Returns:
        ``seen`` and ``marks``, as they are now.
    """
    done, undone = list(done), list(undone)
    starts, applied = seen == (0.0, 0) and not marks, made_at(done)
    seen = max([seen, *(made_at((ref,)) for ref in done + undone)])
    found = {}
    for ref in undone:
        key, own = step_key(ref), made_at((ref,))
        # Redone since: undone again, it is marked again
        found[key] = marks[key] if key in marks else own if starts and applied > own else seen
    return seen, found


def lost_for_redo(done: Iterable[Any], undone: Iterable[Any], marks: Mapping[Any, Tuple[float, int]],
                  beside: Iterable[Any] = ()) -> FrozenSet[Any]:
    """The steps undone Redo no longer takes, of histories walked as one (``walked_together``): those undone before a
    step was made in any of them, as in a single history, even once that step is undone too (2026-12-18: a filter of a
    panel undone, one of the dock made then undone, and Redo put back the filter of the panel). Each history keeps
    them, for its own panel.

    Only the histories walked together now count: a step made in a history Undo and Redo do not walk from here takes
    nothing from them (2026-12-18: a filter of a raster took Redo from the vector filters, which never walked it),
    unless it changed a layer of the step undone (``changed_layers``): an operation of a raster filters vector layers
    too, its targets, and Redo of a filter of one of them would write over it.

    Args:
        done, undone: Every step applied, and undone, of the histories walked now.
        marks: ``redo_marks``, read from every history.
        beside: The steps, applied or undone, of the histories not walked now.

    Returns:
        Their keys (``step_key``).
    """
    done, undone = list(done), list(undone)
    newest = made_at(done + undone)
    elsewhere = [(made_at((ref,)), changed_layers(ref)) for ref in beside]

    def lost(ref: Any) -> bool:
        mark = marks.get(step_key(ref))
        if mark is None:
            return False
        if newest > mark:
            return True
        layers = changed_layers(ref)
        return any(when > mark and layers & changed for when, changed in elsewhere)
    return frozenset(step_key(ref) for ref in undone if lost(ref))


def redoable(stack: Sequence[Any], lost: FrozenSet[Any]) -> int:
    """How many steps of ``stack`` (the next one to redo last) Redo takes before one it lost (``lost_for_redo``)."""
    count = 0
    for ref in reversed(stack):
        if step_key(ref) in lost:
            break
        count += 1
    return count


def walked_together(*histories: UndoFocus) -> UndoFocus:
    """Histories Undo and Redo walk as one, whichever section is open: the custom panels, the filters of the dock and
    the clicks on Unfilter (2026-12-17: a filter made in a panel could not be undone from another one, nor from
    EXPLORING and FILTERING, and Compare had nothing to show there).

    Undo takes the newest change of them all, Redo the oldest one undone: the order of Undo, the other way round,
    whichever comes first in ``histories`` (the one of the section open, whose kind stays when none has a step).
    What each would redo leaves out what it lost (``lost_for_redo``): a step undone before another one was made.
    """
    own = histories[0]
    undone = [focus for focus in histories if focus.undo]
    following = [focus for focus in histories if focus.redo]
    first = max(undone, key=lambda focus: made_at(focus.undo)) if undone else own
    takes = min(following, key=lambda focus: made_at(focus.redo)) if following else own
    redo_kind, redo_source = takes.history_of(False), takes.source_of(False)
    return replace(
        own, kind=first.kind, undo=first.undo, source=first.source,
        undo_left=sum(focus.undo_left for focus in undone) if undone else own.undo_left,
        redo=takes.redo, redo_left=sum(focus.redo_left for focus in following) if following else own.redo_left,
        redo_kind=None if redo_kind == first.kind else redo_kind,
        redo_source=None if redo_source == first.source else redo_source,
        parts=(first.parts[0], takes.parts[1]), refused=(first.refused[0], takes.refused[1]),
        first=(first.first[0], takes.first[1]))


def walkable(stack: Sequence[Any], takes: Callable[[Any], bool],
             whole: Callable[[Any], bool] = lambda entry: True) -> int:
    """How many entries of ``stack`` (the next one last) Undo or Redo takes one after the other: it stops at the first
    one ``takes`` refuses (a vector filter out of the scope of the current layer), and after the first one it takes
    a part of only (``whole`` False: the part of the current layer of a filter of several layers, the rest of it stays
    next, out of the scope)."""
    count = 0
    for entry in reversed(stack):
        if not takes(entry):
            break
        count += 1
        if not whole(entry):
            break
    return count


def agent_turns_next(items: Iterable[TimelineItem], key: str) -> Tuple[int, int]:
    """``(undo, redo)``: how many turns of the agent (its history ``key``) Undo and Redo take one after the other when
    the history they walk otherwise has nothing to take (out of the focus of the agent: EXPLORING opened to look at a
    filter of the agent, FILTERING open without a filter of the dock in its scope).

    A turn is taken while nothing applied in the other histories is newer than it: Undo the last turn applied, as long
    as it is the newest change of the project; Redo the next turn undone, as long as redoing it puts it back as the
    newest change. A filter of the dock or a raster / point cloud operation done after it, applied, stops both: it
    was done on the map that turn left, and is undone first (or the turn stays undone). What a turn did itself in
    another history (a raster filtered through the API by the turn) was done while it ran, between when it began and
    its ``time``: while the turn is applied it counts for that turn, never against the others. Once the turn is
    undone nothing excuses it: a change of the dock made during it (or left applied by it) is newer than the turns
    before it, and Undo does not take them over it.
    """
    items = list(items)
    turns = sorted((item for item in items if item.kind == KIND_AGENT and item.key == key),
                   key=lambda item: item.position)
    # Only the window of a turn still applied excuses what was done in it: what is applied from the window of an
    # undone turn (a filter of the dock made while it ran) is newer than the turns before it.
    runs = [(turn.begun, turn.time) for turn in turns if turn.applied]
    others = [item.time for item in items if item.kind != KIND_STEP and item.applied
              and not (item.kind == KIND_AGENT and item.key == key)
              and not any(begun <= item.time <= ended for begun, ended in runs)]
    newest = max(others) if others else None

    def takes(turn: TimelineItem) -> bool:
        return newest is None or turn.time >= newest
    return (walkable([turn for turn in turns if turn.applied], takes),
            walkable([turn for turn in turns if not turn.applied], takes))


def mark(item: TimelineItem, focus: UndoFocus) -> str:
    """``"undo"`` for what Undo would undo now, ``"redo"`` for what Redo would redo, "" otherwise (a step of a turn
    is never taken alone by the action bar)."""
    if item.kind == KIND_STEP or item.ref is None:
        return ""
    if item.applied and any(item.ref is ref for ref in focus.undo):
        return "undo"
    if not item.applied and any(item.ref is ref for ref in focus.redo):
        return "redo"
    return ""


def label_of(ref: Any) -> str:
    """What an entry or an operation did, in the words its history kept (as the label of its item)."""
    return _label(getattr(ref, "description", "")) or _label(getattr(ref, "expression", ""))


def counts(items: Iterable[TimelineItem]) -> Tuple[int, int]:
    """``(to undo, to redo)`` among ``items``, the steps of a turn left out."""
    done = undone = 0
    for item in items:
        if item.kind == KIND_STEP:
            continue
        if item.applied:
            done += 1
        else:
            undone += 1
    return done, undone


def latest(items: Iterable[TimelineItem], applied: bool = True) -> Optional[TimelineItem]:
    """The newest item applied (or undone), steps left out; None when there is none."""
    found = [item for item in items if item.kind != KIND_STEP and item.applied == applied]
    return min(found, key=_order) if found else None
