# -*- coding: utf-8 -*-
"""Undo a whole turn of the agent, whatever kind of layer it filtered.

Built on the snapshots of the cross filters: a raster or a point cloud gets its derived
source back too, a layer changed since is left alone, and the history keeps the derived
files of the turn alive.
"""
from __future__ import annotations

import logging
import time
import copy
import dataclasses
import json
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from qgis.core import QgsProject

try:
    from ...filtermate_core.domain.filter_state import CrossOperation, LayerSnapshot
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_state import CrossOperation, LayerSnapshot
    from filtermate_core.domain.layer_kind import LayerKind
from ...core.agent.undo_report import (BARE, CHANGED, EDITING, FAILED, GONE, PROTECTED, REFUSED, UNOPENED, Told, held,
                                       merged)
from ..public_api.operations import _api_service, busy_reason, layer_kind
from ..qgis.coverage_layers.snapshots import take_snapshot
from .turn_effects import MODULE_TOOLS, EffectsRecorder, apply_effects, takes_away

logger = logging.getLogger("FilterMate.agent")

HISTORY_KEY = "filtermate_agent_turn"
MAX_LABEL = 4000
_FILTERED_KINDS = (LayerKind.VECTOR, LayerKind.RASTER, LayerKind.POINT_CLOUD, LayerKind.VECTOR_TILE)
# The effects whose fifth item names what a turn changed (a layer, a layout), as the list of turns shows it.
_NAMED_EFFECTS = ("added", "removed", "style", "edits", "layout", "layout_item", "layout_state", "join", "form",
                  "local_copy")
_FILTER_ONLY = frozenset({'apply_filter', 'cross_filter', 'geometry_filter', 'point_cloud_filter',
                          'clear_filters', 'apply_favorite'})
# The end of a turn waits that long at most for the passes its calls asked of the panels that apply by themselves
# (``settle``), and looks every SETTLE_EVERY milliseconds whether they are over.
SETTLE_LIMIT = 60.0
SETTLE_EVERY = 100


def _panels():
    """The controller of the custom panels of the dock running (``ui/controllers/modules_controller.py``), None."""
    try:
        from ..public_api.panel_options import running_dock
        return getattr(running_dock(), "_fm_modules", None)
    except Exception:  # noqa: BLE001 - no dock, or one being deleted: no pass waits
        logger.debug("Agent undo: the custom panels not reached", exc_info=True)
        return None


def _tell_panels(name: str) -> None:
    """``name`` of the controller of the custom panels called, when a dock has one: ``settle_choices`` before their
    photo, ``begin_turn`` once a call is begun (the passes it asks wait for ``settle`` or ``commit``)."""
    told = getattr(_panels(), name, None)
    if callable(told):
        try:
            told()
        except Exception:  # noqa: BLE001 - its dock deleted meanwhile: the change is made as before
            logger.debug("Agent undo: the custom panels not told %s", name, exc_info=True)


def _release_passes(start: bool = True) -> bool:
    """The passes the calls of a turn asked (``hold``) start now, or go when not ``start``; whether one starts."""
    controller = _panels()
    release = getattr(controller, "release_turn", None)
    if not callable(release):
        return False
    try:
        return bool(release(start=start))
    except Exception:  # noqa: BLE001 - its dock deleted meanwhile
        logger.debug("Agent undo: the passes of the turn not started", exc_info=True)
        return False


def _editing(layer, unsaved: bool = False) -> bool:
    """Whether the user edits ``layer``; ``unsaved``: with edits that are not saved."""
    try:
        return bool(layer.isEditable() and (not unsaved or layer.isModified()))
    except (AttributeError, RuntimeError):  # no such mode, or a layer going away
        return False


class TurnCheckpoint:
    """The state of the project layers before a turn, and the stack of turns to undo."""

    def __init__(self) -> None:
        self._before: Dict[str, Tuple[LayerSnapshot, LayerKind]] = {}
        self._steps: List[Tuple[str, Dict[str, LayerSnapshot]]] = []
        self._effects = EffectsRecorder()
        # What each step did beside the filters (one per step of ``_steps``), and the recorder of the step under way.
        self._step_effects: List[Tuple[Tuple[Any, ...], ...]] = []
        self._step_recorder: Optional[EffectsRecorder] = None
        # When the turn and each of its steps began: an operation done meanwhile (a raster filtered through the API,
        # a filter of the dock) is placed among them in the history of the project (core/domain/history_timeline.py).
        self._started = 0.0
        self._step_times: List[float] = []
        # The call of each step of ``_steps``: which step a card of the thread shows (``step_of``).
        self._calls: List[Any] = []
        self._open = False
        # The request of the turn being run, kept as the description of its operation.
        self.label = ""
        # Names a step from its tool call (the words the thread shows); None: the tool name.
        self.describe: Optional[Callable[[Any], str]] = None
        # Called when a turn opens, before its first change is made (the map is pinned then, for Compare).
        self.on_open: Optional[Callable[[], None]] = None
        # What the last commit recorded, None when it recorded nothing: the ``op_id`` of its operation, and for each
        # step of the turn kept (by ``step_of``) its rank in ``steps``, or None for a turn of a single step kept
        # (``steps`` is empty then: the turn is that step).
        self.recorded: Optional[Tuple[int, Dict[int, Optional[int]]]] = None
        # What looks whether the passes ``settle`` started are over (kept: a QTimer without parent).
        self._settle_timer = None
        # The panels and the layers when they started: ``(panels, {layer id: its state})``, None without a pass
        # (``turn_passes``: which step of the turn each belongs to).
        self._passes_from: Optional[Tuple[str, Dict[str, LayerSnapshot]]] = None

    @staticmethod
    def _snapshot(layer, kind):
        """State of ``layer``, None when it cannot be captured: one odd layer must not lose the turn."""
        try:
            return take_snapshot(layer, kind)
        except (RuntimeError, ValueError, AttributeError) as exc:
            logger.info("Agent undo: %s not captured: %s", layer.name(), exc)
            return None

    def _label(self, call: Any) -> str:
        if call is None:
            return ""
        try:
            return self.describe(call) if self.describe is not None else str(getattr(call, "name", ""))
        except Exception:
            return str(getattr(call, "name", ""))

    def begin(self, call: Any = None) -> None:
        """Called before each change of a turn: the state of each layer then, a layer added meanwhile included.

        The first state of a layer is what the turn restores; the state before each change is what "undo back to
        here" restores, step by step.
        """
        before_call = dict(self._before)
        was_open, started_before = self._open, self._started
        if getattr(call, "name", "") in MODULE_TOOLS:
            # A choice of the user whose pause is not over is written before the photo of the panels, else the Undo of
            # the turn took it back with the change of the agent. Before the step under way ends too: written between two
            # steps it was in neither, and « undo back to here » left the panel, taken for changed by the user.
            _tell_panels("settle_choices")
        self._close_step()
        if not self._open and self.on_open is not None:
            try:  # what is done when a turn opens never keeps its change from being made
                self.on_open()
            except Exception:  # noqa: BLE001
                logger.debug("Agent undo: the opening of a turn not followed", exc_info=True)
        now = time.time()
        if not self._open or not self._started:
            self._started = now
        self._open, self._passes_from = True, None
        states: Dict[str, LayerSnapshot] = {}
        for layer in QgsProject.instance().mapLayers().values():
            kind = layer_kind(layer)
            if kind not in _FILTERED_KINDS or not layer.isValid():
                continue
            snapshot = self._snapshot(layer, kind)
            if snapshot is None:
                continue
            states[layer.id()] = snapshot
            if layer.id() not in self._before:
                self._before[layer.id()] = (snapshot, kind)
        self._steps.append((self._label(call), states))
        self._step_times.append(now)
        self._calls.append(call)
        self._step_recorder = EffectsRecorder(settings=False)
        if call is not None:
            effects = self._effects
            try:
                # Capture transactionally: a failed capture must not leave baselines which could later
                # attribute a manual change to a tool that was refused before execution.
                effects = copy.deepcopy(self._effects)
                effects.before_call(call, len(self._steps) - 1)
                self._effects = effects
            except Exception:  # noqa: BLE001
                if getattr(call, 'name', '') not in _FILTER_ONLY:
                    self._steps.pop()
                    self._step_times.pop()
                    self._calls.pop()
                    self._step_recorder = None
                    self._before = before_call
                    self._open, self._started = was_open, started_before
                    raise
                logger.warning("Agent undo: what %s did beside the filters not recorded: undo restores the "
                               "filters, not that", self._label(call), exc_info=True)
            try:  # what a step did is for "undo back to here" only: it never keeps a change from being made
                self._step_recorder.before_call(call)
            except Exception:  # noqa: BLE001
                logger.debug("Agent undo: a step not recorded", exc_info=True)
        _tell_panels("begin_turn")

    def end(self, tool: str = "") -> None:
        """Called once the change ``begin`` announced was made: what comes to the project from now until the next
        change (a layer the user loads while the model thinks) is not the turn's; nor, when ``tool`` says which one ran,
        what came during it that it did not add."""
        for recorder in (self._effects, self._step_recorder):
            if recorder is not None:
                try:
                    recorder.after_call(tool)
                except Exception:  # noqa: BLE001 - the turn is then compared whole, as before
                    logger.debug("Agent undo: the end of a step not recorded", exc_info=True)

    def end_call(self, call, result) -> None:
        if getattr(call, 'name', '') == 'select_features' and result.is_error:
            for recorder in (self._effects, self._step_recorder):
                if recorder is not None:
                    recorder.cancel_failed_selection()
        self.end(getattr(call, 'name', ''))

    def _close_step(self) -> None:
        """The step under way ends (the next one begins, or the turn ends): what it did beside the filters."""
        if self._step_recorder is not None:
            recorder, self._step_recorder = self._step_recorder, None
            try:
                done = recorder.finish()
            except Exception:  # noqa: BLE001 - the step is still listed by its filters; the turn undoes it whole
                logger.debug("Agent undo: what a step did beside the filters not recorded", exc_info=True)
                done = ()
            self._step_effects.append(done)

    def _step_record(self, after: Dict[str, LayerSnapshot], calls: Optional[List[int]] = None,
                     settings_calls: FrozenSet[int] = frozenset()):
        """``(steps, effects)``: for each step that changed something, the state before it of the layers it filtered
        (next step's state, or the end of the turn), and what it did beside the filters.

        A step that changed settings (``settings_calls``: their calls) is kept too, its settings undone by their own
        effects. ``calls`` receives the index of the call of each step kept."""
        steps, effects = [], []
        for index, (label, states) in enumerate(self._steps):
            following = self._steps[index + 1][1] if index + 1 < len(self._steps) else after
            changed = tuple(before for layer_id, before in states.items()
                            if layer_id in following and not following[layer_id].same_state(before))
            done = self._step_effects[index] if index < len(self._step_effects) else ()
            if changed or done or index in settings_calls:
                steps.append((label, changed))
                effects.append(done)
                if calls is not None:
                    calls.append(index)
        return tuple(steps), tuple(effects)

    @staticmethod
    def _settings_at_steps(effects, calls: List[int]):
        """The call of each settings effect turned into the number of recorded steps up to it: "back to before
        recorded step k" restores the settings whose number is above k."""
        placed = []
        for effect in effects:
            if effect[0] == "settings" and len(effect) > 4:
                call = effect[4]
                effect = effect[:4] + (sum(1 for index in calls if index <= call),)
            placed.append(effect)
        return tuple(placed)

    def step_of(self, call: Any) -> Optional[int]:
        """The step of the turn under way begun for ``call`` (that very object: two calls may share an id), in the
        order of ``begin``; None when no step was begun for it (a call that reads, or one of another turn)."""
        if not self._open or call is None:
            return None
        return next((index for index, begun in enumerate(self._calls) if begun is call), None)

    def settle(self, done: Callable[[], None]) -> None:
        """The turn is over: the passes its calls asked of the panels that apply by themselves (``hold`` of
        ``ModulesController.ask_moved``) start now, and ``done`` is called once they are over, or after
        ``SETTLE_LIMIT`` seconds; at once when none waits. The engine commits the turn then (``core/agent/chat_engine.py``):
        it records their filters and what the panels applied, so its Undo takes them back with the calls that asked
        them (decision of Simon of 24/12/2026). Started between two calls instead, a pass refused the next one and
        ended after the record of the turn."""
        controller = _panels()
        if not (self._open and _release_passes()):
            done()
            return
        self._before_passes()
        from qgis.PyQt.QtCore import QTimer
        deadline = time.monotonic() + SETTLE_LIMIT
        timer = QTimer()
        timer.setInterval(SETTLE_EVERY)

        def look():
            try:
                pending = bool(controller.passes_pending())
            except Exception:  # noqa: BLE001 - its dock deleted meanwhile
                pending = False
            if pending and time.monotonic() < deadline:
                return
            timer.stop()
            timer.deleteLater()  # ``look`` holds it: it would stay for good
            if self._settle_timer is timer:
                self._settle_timer = None
            if pending:
                logger.info("Agent undo: the passes of the turn still run after %.0f s: recorded without them",
                            SETTLE_LIMIT)
            done()

        timer.timeout.connect(look)
        self._settle_timer = timer
        timer.start()

    def _before_passes(self) -> None:
        """The passes of the turn start at the next turn of the event loop: the panels and the layers are noted as they
        are. A turn of one step needs none of it: its passes are its own."""
        if len(self._steps) < 2:
            return
        try:
            from ...core.modules.model import dumps
            from ..modules.store import read_modules
            project, states = QgsProject.instance(), {}
            for layer_id, (_before, kind) in self._before.items():
                layer = project.mapLayer(layer_id)
                snapshot = self._snapshot(layer, kind) if layer is not None else None
                if snapshot is not None:
                    states[layer_id] = snapshot
            self._passes_from = (dumps(read_modules(project)), states)
        except Exception:  # noqa: BLE001 - they count for the last step, as before
            logger.debug("Agent undo: the panels before the passes of the turn not noted", exc_info=True)

    def _place_passes(self, final: Dict[str, LayerSnapshot]) -> None:
        """The passes of the turn go with the steps that asked them (``turn_passes.in_their_steps``)."""
        noted, self._passes_from = self._passes_from, None
        if noted is None or len(self._step_effects) != len(self._steps):
            return
        try:
            from ...core.modules.model import dumps
            from ..modules.store import read_modules
            from .turn_passes import in_their_steps
            self._steps, self._step_effects = in_their_steps(
                self._steps, self._step_effects, noted[0], dumps(read_modules(QgsProject.instance())), noted[1], final)
        except Exception:  # noqa: BLE001 - they count for the last step, as before; the turn is undone whole all the same
            logger.warning("Agent undo: the passes of the turn stay with its last step", exc_info=True)

    def discard(self) -> None:
        """Forget the turn under way without recording it: its project is closing.

        Committed after, it would compare the closed project with the next one (its notes, widgets, tree, themes,
        bookmarks and CRS with empty ones, the new layers as added) and an Undo would write the old project into the
        new one.
        """
        self._open = False
        self._before = {}
        self._steps = []
        self._effects = EffectsRecorder()
        self._step_effects, self._step_recorder = [], None
        self._started, self._step_times, self._calls = 0.0, [], []
        self._passes_from = None
        self.recorded = None
        _release_passes(start=False)  # their project is going: they go with it
        try:
            from .plugin_settings import take_applied
            take_applied()  # what the agent applied in that turn is not an effect of the next one
        except Exception:
            logger.debug("Agent undo: applied settings not forgotten", exc_info=True)

    def commit(self) -> Sequence[str]:
        """Record the turn when it changed something; names of the layers it changed.

        A pass a call asked that still waits (one not run by the engine, which ``settle`` first: a recipe, a panel
        proposed) starts now, after the record, as it did before 24/12/2026."""
        self.recorded = None
        _release_passes()
        if not self._open:
            return ()
        self._open = False
        self._close_step()
        project = QgsProject.instance()
        changes = []
        names: List[str] = []
        final: Dict[str, LayerSnapshot] = {}
        for layer_id, (before, kind) in self._before.items():
            layer = project.mapLayer(layer_id)
            after = self._snapshot(layer, kind) if layer is not None else None
            if after is not None:
                final[layer_id] = after
            if after is not None and not after.same_state(before):
                changes.append((before, after))
                names.append(layer.name())
        self._place_passes(final)
        effects = tuple(self._under(effect, self._before.get(effect[1])) for effect in self._effects.finish())
        calls: List[int] = []
        steps, step_effects = self._step_record(final, calls, frozenset(
            effect[4] for effect in effects if effect[0] == "settings" and len(effect) > 4))
        effects = self._settings_at_steps(effects, calls)
        step_times = tuple(self._step_times[index] for index in calls if index < len(self._step_times))
        started = self._started
        self._before = {}
        self._steps = []
        self._step_effects = []
        self._started, self._step_times, self._calls = 0.0, [], []
        several = len(steps) > 1
        history = _api_service().history
        operation = CrossOperation(HISTORY_KEY, tuple(changes), description=self.label[:MAX_LABEL],
                                   steps=steps if several else (), step_effects=step_effects if several else (),
                                   effects=effects, started=started,
                                   step_times=step_times if several and len(step_times) == len(steps) else ())
        history.push(operation)
        if history.peek_undo(HISTORY_KEY) is operation:  # a turn that changed nothing is not kept
            self.recorded = (operation.op_id, {index: rank if several else None for rank, index in enumerate(calls)})
        for effect in effects:
            if effect[0] in _NAMED_EFFECTS and len(effect) > 4 \
                    and effect[4] not in names:
                names.append(effect[4])
        return names

    @staticmethod
    def _under(effect: Tuple[Any, ...], before: Optional[Tuple[LayerSnapshot, LayerKind]]) -> Tuple[Any, ...]:
        """A local_copy of the turn with the filter its layer had ``before`` the turn, not when it was called: one the turn
        had set then, and took off after, came back on the service with its Undo (2026-12-28). Any other effect as it is."""
        if effect[0] != "local_copy" or before is None:
            return effect
        return effect[:2] + (json.dumps({**json.loads(effect[2]), "filter": before[0].subset or ""}),) + effect[3:]

    def pending_edit_commits(self) -> Tuple[Tuple[str, int], ...]:
        """Layer IDs and edit-stack positions actually changed by the last recorded turn."""
        if self.recorded is None:
            return ()
        operation = _api_service().history.peek_undo(HISTORY_KEY)
        if operation is None or operation.op_id != self.recorded[0]:
            return ()
        return tuple((effect[1], effect[3]) for effect in operation.effects if effect[0] == 'edits')

    @staticmethod
    def turns() -> List[Dict[str, Any]]:
        """Every turn still known, oldest first: time, request, layers it changed, applied or undone."""
        history = _api_service().history
        project = QgsProject.instance()

        def describe(operation: CrossOperation, applied: bool) -> Dict[str, Any]:
            layers = []
            for before, _after in operation.changes:
                layer = project.mapLayer(before.layer_id)
                layers.append(layer.name() if layer is not None else before.layer_id)
            for effect in getattr(operation, "effects", ()):
                if effect[0] in _NAMED_EFFECTS and len(effect) > 4 \
                        and effect[4] not in layers:
                    layers.append(effect[4])
            return {"time": operation.timestamp, "request": operation.description, "layers": layers,
                    "applied": applied, "steps": [label for label, _states in getattr(operation, "steps", ())]}

        applied = [describe(operation, True) for operation in history.undo_stack(HISTORY_KEY)]
        undone = [describe(operation, False) for operation in reversed(history.redo_stack(HISTORY_KEY))]
        return applied + undone

    @staticmethod
    def applied() -> Tuple[CrossOperation, ...]:
        """The operations of the turns still applied, oldest first (their rank is the one ``turns`` gives)."""
        return _api_service().history.undo_stack(HISTORY_KEY)

    @staticmethod
    def undone_ids() -> FrozenSet[int]:
        """The ``op_id`` of the turns undone and waiting to be done again (Redo): a card of the thread belongs to one."""
        return frozenset(operation.op_id for operation in _api_service().history.redo_stack(HISTORY_KEY))

    @staticmethod
    def can_undo() -> bool:
        return _api_service().can_undo(HISTORY_KEY)

    @staticmethod
    def can_redo() -> bool:
        return _api_service().can_redo(HISTORY_KEY)

    @staticmethod
    def busy() -> str:
        """Why nothing can be restored now, "" when it can."""
        return busy_reason()

    def _apply(self, operation: CrossOperation, use_before: bool, keep: FrozenSet[str] = frozenset(),
               going: FrozenSet[str] = frozenset()) -> Tuple[List[str], List[str], bool]:
        """Put the layers of a turn in one of its states: ``(changed, left as they are and why, the turn waits)``.

        A layer the user changed since is left alone and does not hold the history back. One being edited does: QGIS
        changes neither its filter nor its source. It is looked for before anything moves, so that a turn that waits
        is still whole (2026-12-28). A layer that refused for any other reason, seen by comparing the states afterwards,
        is named and the history goes on (2026-12-27: a filter its source cannot take kept every turn before it out of
        reach; Redo then Undo tries it again). A layer whose id is in ``keep`` (protected from the agent) is left as it
        is. A layer whose id is in ``going`` leaves the project next: its filter is not touched, and cannot refuse.
        """
        project = QgsProject.instance()
        copies, stands = self._copies(operation, use_before, going), {}
        if copies:
            from ..qgis.stream_copy import how_it_stands, read_again
            stands = {layer_id: how_it_stands(*reads) for layer_id, reads in copies.items()}
        names: List[str] = []
        left: List[str] = []
        waiting, pairs, was = {}, [], {}  # was: the state of each layer whose filter is put back, before
        for layer_id in dict.fromkeys([pair[0].layer_id for pair in operation.changes] + list(copies)):
            layer = project.mapLayer(layer_id)
            if layer is not None and layer_id in keep - going:
                left.append(Told(layer.name(), layer_id, PROTECTED))
            elif stands.get(layer_id) == EDITING:
                waiting[layer_id] = layer.name()
        for before, after in operation.changes:
            layer_id = before.layer_id
            layer = project.mapLayer(layer_id)
            if layer is None or layer_id in keep | going or stands.get(layer_id, "there") != "there":
                continue  # (a source that moves takes its filter with it)
            pairs.append((before, after))
            now = was[layer_id] = self._snapshot(layer, LayerKind(before.kind))
            wanted, expected = (before, after) if use_before else (after, before)
            if now is not None and _editing(layer) and now.same_state(expected) and not now.same_state(wanted):
                waiting[layer_id] = layer.name()
        if waiting:
            return [], [Told(name, layer_id, EDITING) for layer_id, name in waiting.items()], True
        for layer_id, reads in copies.items():
            if layer_id in keep:
                continue
            name = reads[0].name()
            try:
                found = read_again(*reads)
            except Exception:  # noqa: BLE001 - one layer must not stop the undo half way
                logger.warning("Agent undo: the source of %s not put back", name, exc_info=True)
                found = FAILED
            if found in ("done", BARE):
                self._tell_changed(layer_id)
            if found == "done":
                names.append(Told(name, layer_id))
            elif found != "there":
                left.append(Told(name, layer_id, found))
        restored = set(_api_service()._restore(reversed(pairs) if use_before else pairs, use_before=use_before,
                                               project=project))
        for before, after in pairs:
            wanted, expected = (before, after) if use_before else (after, before)
            layer, asked = project.mapLayer(wanted.layer_id), wanted.layer_id in restored
            if layer is None:
                continue
            now, found = self._snapshot(layer, LayerKind(wanted.kind)), was[wanted.layer_id]
            # A database may be given a filter with its casts: another text, and the filter asked all the same
            if now is not None and (now.same_state(wanted) or asked and wanted.kind == LayerKind.VECTOR.value
                                    and found is not None and now.subset != found.subset):
                if asked:
                    names.append(Told(layer.name(), wanted.layer_id))
                continue
            if found is not None and not found.same_state(expected) and not found.same_state(wanted):
                why = CHANGED
            elif _editing(layer):  # since it was looked for
                why = EDITING
            elif now is not None and now.source != wanted.source:
                why = self._why_unopened(wanted.source)
            else:
                why = REFUSED if asked and now is not None and now.subset != wanted.subset else FAILED
            left.append(Told(layer.name(), wanted.layer_id, why))
        return names, left, held(left)

    @staticmethod
    def _why_unopened(source: str) -> str:
        from .data_store import exists, is_managed
        return GONE if is_managed(source) and not exists(source) else UNOPENED

    @staticmethod
    def _tell_changed(layer_id: str) -> None:
        """The button of the dock and the marks follow the source of a layer: whatever they raise, it has moved."""
        try:
            from ..public_api.stream_copy import tell_changed
            tell_changed(layer_id)
        except Exception:  # noqa: BLE001
            logger.warning("Agent undo: the dock not told of the source of %s", layer_id, exc_info=True)

    @staticmethod
    def _copies(operation: CrossOperation, use_before: bool, going: FrozenSet[str]
                ) -> Dict[str, Tuple[Any, Dict[str, Any], Dict[str, Any]]]:
        """The layers whose source a local_copy of the turn moved: ``{id: (layer, what it reads next, what the turn left
        it with)}``, as ``stream_copy.what_it_reads`` says it, its filter included."""
        undo = use_before != getattr(operation, "effects_reversed", False)
        project, copies = QgsProject.instance(), {}
        for effect in getattr(operation, "effects", ()):
            layer = project.mapLayer(effect[1]) if effect[0] == "local_copy" and effect[1] not in going else None
            if layer is not None:
                before, after = json.loads(effect[2]), json.loads(effect[3])
                copies[effect[1]] = (layer, before, after) if undo else (layer, after, before)
        return copies

    @staticmethod
    def _one_copy_each(effects: Tuple[Tuple[Any, ...], ...], targets: Dict[str, LayerSnapshot]
                       ) -> Tuple[Tuple[Any, ...], ...]:
        """``effects`` with one local_copy for each layer, from before the first to after the last, under the filters a
        go-back moves: the one of ``targets`` (none: it stays) and the one of now. Those the steps kept are of moments in
        between."""
        copies: Dict[str, Tuple[Dict[str, Any], Dict[str, Any], str]] = {}
        for effect in effects:
            if effect[0] == "local_copy":
                before, after = json.loads(effect[2]), json.loads(effect[3])
                first, last, _name = copies.get(effect[1], (before, after, ""))
                after["saved"] = min(after["saved"], last["saved"])  # edits saved between two of them leave the map too
                copies[effect[1]] = first, after, effect[4]
        kept = [effect for effect in effects if effect[0] != "local_copy"]
        for layer_id, (first, last, name) in copies.items():
            layer = QgsProject.instance().mapLayer(layer_id)
            if layer is not None:
                last["filter"] = layer.subsetString() or ""
                first["filter"] = (targets[layer_id].subset or "") if layer_id in targets else last["filter"]
            first["saved"] = last["saved"]
            kept.append(("local_copy", layer_id, json.dumps(first), json.dumps(last), name))
        return tuple(kept)

    @staticmethod
    def _effects_of(operation: CrossOperation, back: bool, keep: FrozenSet[str] = frozenset(),
                    presence: Optional[bool] = None, edits: Optional[bool] = None, coming: Optional[bool] = None,
                    going: FrozenSet[str] = frozenset(), stay: FrozenSet[str] = frozenset()):
        """Apply the effects of ``operation`` towards its state before (``back``) or after; ``(done, left)``."""
        reversed_ = getattr(operation, "effects_reversed", False)
        # A layer whose filter the operation restores must leave the editing mode the turn put it in; one that goes
        # away next (``going``) keeps it, and its edits come back if a layer refuses its filter.
        filtered = TurnCheckpoint._moving(operation.changes, getattr(operation, "effects", ())) - going
        return apply_effects(getattr(operation, "effects", ()), undo=back != reversed_, keep=keep, presence=presence,
                             edits=edits, close=filtered, coming=coming, stay=stay)

    @staticmethod
    def _moving(changes, effects) -> FrozenSet[str]:
        """The layers whose filter or whose source changes next: none can while it is edited."""
        return frozenset([pair[0].layer_id for pair in changes]
                         + [effect[1] for effect in effects if effect[0] == "local_copy"])

    @staticmethod
    def _staying(going: FrozenSet[str]) -> FrozenSet[str]:
        """The layers of ``going`` that hold edits the user did not save: they stay, whole, as ``remove_layers`` leaves
        them (removed, those edits would be lost for good: nothing brings an edit buffer back)."""
        layers = map(QgsProject.instance().mapLayer, going)
        return frozenset(layer.id() for layer in layers if layer is not None and _editing(layer, unsaved=True))

    @staticmethod
    def _going(operation: CrossOperation, back: bool, keep: FrozenSet[str] = frozenset()) -> FrozenSet[str]:
        """The layers that leave the project when ``operation`` goes to its state before (``back``) or after."""
        undo = back != getattr(operation, "effects_reversed", False)
        return frozenset(effect[1] for effect in getattr(operation, "effects", ())
                         if takes_away(effect, undo) and effect[1] not in keep)

    @staticmethod
    def _brought(before: set) -> set:
        """The ids of the layers in the project now that were not in ``before``: what the pass that brings layers
        back just added, read right after it (a layer added later, by the user or a task, is not counted)."""
        return set(QgsProject.instance().mapLayers()) - before

    @staticmethod
    def _take_back(brought: set) -> None:
        """Remove ``brought``: the layers a move that a layer then refused had just brought back (``_brought``). Only
        those: a layer that came in meanwhile (a Processing output finished while QGIS waited) stays."""
        project = QgsProject.instance()
        for layer_id in brought:
            if project.mapLayer(layer_id) is not None:
                project.removeMapLayer(layer_id)

    def _move(self, operation: CrossOperation, back: bool, keep: FrozenSet[str] = frozenset()):
        """``operation`` to its state before (``back``) or after: ``(changed, left as they are and why, it waits)``.

        The layers that come back first (a filter needs its layer), then the filters, then the layers that go away
        and the rest (a filter empties a selection). The edits of the turn go with the rest, except when they are
        undone: QGIS filters no layer being edited, so they are taken back before the filters, and a layer the turn put
        in editing mode leaves it. When a layer refused its filter (being edited), the edits go back as far as they
        can, what came back goes away again and nothing else changes.

        2026-11-13 (review of 5.1.0): the layers that go away were removed before the filters, and a refusal brought
        them back from their definition: a memory layer the turn had added did not come back, a file layer came back
        without its style nor its edits. They now leave once the filters are restored, so a refusal finds them as they
        were.
        """
        undoing = back != getattr(operation, "effects_reversed", False)
        going = self._going(operation, back, keep)
        present = set(QgsProject.instance().mapLayers())
        done, not_done = self._effects_of(operation, back, keep, presence=True, coming=True)
        brought = self._brought(present)
        if undoing:
            edited, not_edited = self._effects_of(operation, back, keep, presence=False, edits=True, going=going)
            done, not_done = done + edited, not_done + not_edited
        names, left, refused = self._apply(operation, use_before=back, keep=keep, going=going)
        if refused:
            if undoing:
                self._effects_of(operation, not back, keep, presence=False, edits=True)
            self._take_back(brought)
            return names, left, True
        stay = self._staying(going)
        gone, not_gone = self._effects_of(operation, back, keep, presence=True, coming=False, stay=stay)
        more, not_more = self._effects_of(operation, back, keep, presence=False, edits=False if undoing else None,
                                          stay=stay)
        return merged(names, done, gone, more), merged(left, not_done, not_gone, not_more), False

    def undo_to_step(self, step: int, description: str = "") -> Tuple[List[str], List[str]]:
        """The last turn as it was before its step ``step``: a new step of the history, undoable.

        The filters of the layers, and what the steps did beside them (a style, a layer added, a name...), what the user
        changed since left as it is. Names of what changed, and of what was left as it is (changed since, or refused).
        """
        history = _api_service().history
        stack = history.undo_stack(HISTORY_KEY)
        steps = getattr(stack[-1], "steps", ()) if stack else ()
        if not 0 <= step < len(steps):
            return [], []
        step_effects = getattr(stack[-1], "step_effects", ())
        # The settings go back by their own effects (one per step that changed them), turned the way of these:
        # undone, they go to what the settings held before the step.
        settings = tuple((kind, layer_id, after, before) + tuple(rest) for kind, layer_id, before, after, *rest
                         in self._settings_back_to(getattr(stack[-1], "effects", ()), step))
        effects, copied = [], set()
        for effect in (effect for done in step_effects[step:] for effect in done):
            if effect[0] == "local_copy":
                copied.add(effect[1])
            elif effect[0] == "selection" and effect[1] in copied:  # its ids are those of the copy, left next
                effect = effect[:2] + ((),) + effect[3:]
            effects.append(effect)
        effects = tuple(effects) + settings
        targets: Dict[str, LayerSnapshot] = {}
        for _label, befores in steps[step:]:
            for before in befores:
                targets.setdefault(before.layer_id, before)  # the state before the first change at or after it
        return self.back_to(targets, effects, description or steps[step][0])

    def back_to(self, targets: Dict[str, LayerSnapshot], effects: Tuple[Tuple[Any, ...], ...],
                description: str = "", went_back_before: Optional[str] = None) -> Tuple[List[str], List[str]]:
        """The layers of ``targets`` as their snapshots say, and ``effects`` undone: a new step of the history,
        undoable as a turn is.

        What "undo back to here" does for the steps of the last turn, and the history panel of the dock for the map
        before any step of the three histories (2026-11-14, "go back to before this step"). ``effects``: what was
        done beside the filters since, as the turns recorded it, oldest first; what the user changed since is left as
        it is. ``went_back_before``: the label of the step the history panel goes back before, kept on the operation
        (None for "undo back to here"): Undo and Redo of the action bar take it first (H7). Names of what changed, and
        of what was left as it is (changed since, or refused).
        """
        history = _api_service().history
        project = QgsProject.instance()

        def pairs_of(skip) -> List[Tuple[LayerSnapshot, LayerSnapshot]]:
            pairs = []
            for layer_id, target in targets.items():
                layer = project.mapLayer(layer_id) if layer_id not in skip else None
                now = self._snapshot(layer, LayerKind(target.kind)) if layer is not None else None
                if now is not None and not now.same_state(target):
                    pairs.append((now, target))
            return pairs

        # The filters of the layers there now (a layer a later step added is removed by the effects: undoing this
        # operation brings it back first, then its filter), then of those the effects bring back (removed by a later
        # step: back as it was then, filtered by the earlier steps).
        pairs = pairs_of(())
        if not pairs and not effects:
            return [], []
        present = set(project.mapLayers())
        done, not_done = apply_effects(effects, undo=True, presence=True, coming=True)
        brought = self._brought(present)
        pairs += pairs_of({now.layer_id for now, _target in pairs})
        effects = self._one_copy_each(effects, targets)
        # Its effects are those of the steps, undone: undoing this operation applies them again.
        operation = CrossOperation(HISTORY_KEY, tuple(pairs), description=description[:MAX_LABEL],
                                   effects=effects, effects_reversed=True, went_back_before=went_back_before)
        # A layer a later step added leaves below, once the filters are back: its own filter is left as it is (the
        # operation keeps it, for the day it is undone), and a layer that refuses finds it still in the project.
        going = self._going(operation, back=False)
        # The edits before the filters: a layer being edited refuses a filter (see _move).
        edited, not_edited = apply_effects(effects, undo=True, presence=False, edits=True,
                                           close=self._moving(pairs, effects) - going)
        done, not_done = done + edited, not_done + not_edited
        names, left, refused = (self._apply(operation, use_before=False, going=going) if self._moving(pairs, effects)
                                else ([], [], False))
        if refused:  # a layer refused (being edited by the user): what moved goes back, it can be tried again
            apply_effects(effects, undo=False, presence=False, edits=True)
            self._take_back(brought)
            return names, left
        stay = self._staying(going)
        gone, not_gone = apply_effects(effects, undo=True, presence=True, coming=False, stay=stay)
        more, not_more = apply_effects(effects, undo=True, presence=False, edits=False, stay=stay)
        # Its layers are those it set back (H7: Undo and Redo of the action bar freeze them, ``changed_layers``): a
        # layer left as it is (changed meanwhile) is none of them, nor put back when it is undone. A layer leaving the
        # project keeps its filter of then, for the day this operation is undone.
        set_back = tuple(pair for pair in pairs if pair[0].layer_id in going or self._holds(project, pair[1]))
        if len(set_back) != len(pairs):
            operation = dataclasses.replace(operation, changes=set_back)
        if names or done or gone or more:
            history.push(operation)
        return merged(names, done, gone, more), merged(left, not_done, not_gone, not_more)

    def _holds(self, project, target: LayerSnapshot) -> bool:
        """Whether the layer of ``target`` is in the project, in that state."""
        layer = project.mapLayer(target.layer_id)
        now = self._snapshot(layer, LayerKind(target.kind)) if layer is not None else None
        return now is not None and now.same_state(target)

    @staticmethod
    def _settings_back_to(effects, step: int):
        """The settings of the last turn changed at or after its recorded step ``step``, as effects going from what
        they hold now to what they held before that step (a step of the history of its own, undoable)."""
        from .plugin_settings import current_values
        wanted: Dict[str, Any] = {}
        last: Dict[str, Any] = {}  # what the turn left each setting at
        for effect in effects:
            if effect[0] != "settings" or len(effect) <= 4:
                continue
            last.update(json.loads(effect[3]))
            if effect[4] > step:
                for path, value in json.loads(effect[2]).items():
                    wanted.setdefault(path, value)
        if not wanted:
            return ()
        now = current_values(wanted)
        # A setting the user changed since the turn is theirs: left as it is.
        moved = {path: value for path, value in wanted.items()
                 if now.get(path) != value and now.get(path) == last.get(path)}
        if not moved:
            return ()
        return (("settings", "", json.dumps({path: now.get(path) for path in moved}), json.dumps(moved), 0),)

    def undo(self, keep: FrozenSet[str] = frozenset()) -> Tuple[List[str], List[str]]:
        """Undo the last turn: names of the layers restored, and of those left as they are.

        When one is being edited (``undo_report.held``), the turn stays where it was and can be tried again. The layers
        whose ids are in ``keep`` (protected from the agent, when the agent undoes its turn) are left as they are.
        """
        history = _api_service().history
        operation = history.undo(HISTORY_KEY)
        if operation is None:
            return [], []
        names, left, refused = self._move(operation, back=True, keep=keep)
        if refused:
            history.redo(HISTORY_KEY)
        return names, left

    def redo(self) -> Tuple[List[str], List[str]]:
        """Apply again the last turn undone: names of the layers changed, and of those left as they are."""
        history = _api_service().history
        operation = history.redo(HISTORY_KEY)
        if operation is None:
            return [], []
        names, left, refused = self._move(operation, back=False)
        if refused:
            history.undo(HISTORY_KEY)
        return names, left
