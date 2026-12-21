"""The state of a panel on its layers, its Unfilter, Undo and Redo; Filtrer is a pass (panel_pass.PanelPass)."""
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from qgis.core import QgsProject

from ...core.agent.widgets import conjuncts, recomposed
try:
    from ...filtermate_core.domain.filter_state import CrossOperation
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_state import CrossOperation
from ...core.modules import model, raster_filter
from ...core.modules.apply_plan import settings
from ...core.modules.cross import fingerprint
from ...core.modules.pass_state import holds_own, own_prints, taken_in_click, unfilter_subset, without_spatial
from ...core.services.cross_filter_service import get_cross_filter_service
from ..agent import agent_widgets
from ..public_api import operations
from ..qgis.point_cloud_capability import is_raster_layer
from ..qgis.coverage_layers.snapshots import restore_snapshot, take_snapshot
from . import layer_filter
from .store import read_modules

SLOW_KEPT = 100000
STATUS_CUTS = 50000  # characters of a filter the state of a panel cuts at its ANDs; a longer one is read as a text
_ACTIVE = False  # a pass of a panel is under way (PanelPass); Unfilter, Undo and Redo run at once
_METADATA = {}  # op_id -> (applied before, applied after); layer history lives in the dock service
_SETTINGS = {}  # op_id -> (criteria before, criteria after)
_FIRST_ROWS = {}  # panel id -> the rows it held before the first step of its history (``hold_first_rows``)
# op_id -> (stages, replaced, rows) of the pass: what Undo and Redo hand back to the rows of the panel
_PASSES = {}
# op_id -> (charts before, charts after): the choice each chart of the panel applied (``applied_pick``), handed back to
# them by Undo and Redo whatever the panel applies by itself or not (model.with_applied_picks)
_PICKS = {}
# op_id -> (rows before, rows after, charts' choices before) of a step that took back the choices of the panel with its
# filter (« Reset all »): Undo and Redo hand them back to the rows whatever the panel applies by itself or not, and
# Undo shows again the choices its charts showed and did not apply yet
_CHOICES = {}
# The effect of a step of a panel that changed its choices alone (« Reset all » of a panel that filtered no layer): the
# history keeps a step only when it changed a layer or did something else
CHOICES_ONLY = "panel_choices"
# What the panel says, in its words (ModulesController._words translates them, with their values).
BUSY = "FilterMate is busy."
EDITS_FIRST = "Save or discard layer edits before removing this filter."
REFUSED_BY = "The filter was refused by {}."


def pass_running():
    """Whether a pass of a panel is under way: FILTERING must not start meanwhile (filter_mate_app.manage_task)."""
    return _ACTIVE


class Said(ValueError):
    """An error said by a message the panel translates and the values it is said with (``RunReport.reason``)."""

    def __init__(self, message, *values):
        super().__init__(message.format(*values) if values else message)
        self.reason = (message, *values)


@dataclass
class RunReport:
    done: dict = field(default_factory=dict)
    skipped: dict = field(default_factory=dict)
    error: str = ""
    applied: dict = field(default_factory=dict)
    settings: object = None
    # row id -> the subset its source had just before its step; None after an Undo or a Redo that cannot say it
    stages: object = field(default_factory=dict)
    replaced: dict = field(default_factory=dict)  # row id -> the names of the layers where a later filter replaced it
    rows: object = None  # the rows as the step now applied had them (Undo, Redo); None when it is not known
    # ``rows`` are the choices the step itself changed (« Reset all », its Undo and Redo): the rows take them back
    # whatever the panel applies by itself or not
    choices: bool = False
    # The choices the charts of the panel show without applying them, to show once the step is done (« Reset all »:
    # none; its Undo: those of before it), as {row id: choice}; None: they keep what they show
    picks: object = None
    # The charts of the panel with the choice each applies once the step is done (a pass, Unfilter, Undo, Redo): saved
    # with its result only; None when it is not known (they keep what they hold)
    charts: object = None
    reason: tuple = ()  # the message of ``error`` and its values, when it is one of the panel's (``Said``)


def snapshot(layer):
    return take_snapshot(layer, layer_filter.kind_of(layer))


@lru_cache(maxsize=128)
def _cut_kept(text):
    return tuple(conjuncts(text))


def _cut(text):
    """``conjuncts``, kept for the texts the state of a panel reads twice a second (none longer than ``STATUS_CUTS``)."""
    return _cut_kept(text) if len(text) <= STATUS_CUTS else tuple(conjuncts(text))


@lru_cache(maxsize=64)
def _cut_prints(text):
    """How many times a filter no longer than ``STATUS_CUTS`` holds the fingerprint of each of its conditions: read
    twice a second by the bands of the panels window (``_left_standing``), worked out once for each text."""
    return Counter(fingerprint(part) for part in _cut_kept(text))


def _parts(conditions):
    """The conditions of a panel as the filter of a layer gives them back: each cut at its ANDs.

    A range with its two bounds is two conditions in a filter. Kept as one text, the panel never found it again
    there: the range could not be widened, and Unfilter left it on the layer. What an earlier version kept whole
    is read the same way.
    """
    return tuple(part for condition in conditions or () for part in _cut(condition))


def _recall(layer):
    """A project opened again: the words the panels filtered a raster with. Its filter is one selection of pixels, where
    the conditions of two panels are no longer told apart; they are when, together, they say that very selection."""
    held = layer_filter.read(layer)
    if not held or agent_widgets._WRITTEN.get(layer.id(), ("", None))[1] == held:
        return
    asked = dict.fromkeys(part for module in read_modules()
                          for part in _parts((module.get("applied", {}).get(layer.id()) or {}).get("conditions")))
    words = " AND ".join(f"({part})" for part in asked)
    if asked and raster_filter.selection(words) == raster_filter.selection(held):
        agent_widgets._WRITTEN[layer.id()] = (words, held)


def _carried(layer, state):
    """Whether ``layer`` still holds what the panel left there: what its status line says.

    A layer a spatial list filtered holds a filter that was the panel's alone: it must be the same, to the letter.
    Elsewhere the panel only added its conditions: they are its own wherever they still stand, whatever FILTERING,
    another panel or the agent added since. A filter longer than ``STATUS_CUTS`` (a list of thousands of ids) is
    not cut at its ANDs to find them: that froze the dock at each tick. Their texts being in it is enough there.
    """
    if fingerprint(layer_filter.read(layer)) == state["print"]:
        return True
    if is_raster_layer(layer):
        _recall(layer)
    if state.get("spatial"):
        return False
    own, text = _parts(state.get("conditions")), agent_widgets.filter_of(layer)
    if not own or any(part not in text for part in own):
        return False
    if len(text) > STATUS_CUTS:
        return True
    held = _cut(text)
    return all(held.count(part) >= own.count(part) for part in own)


def state_of(module, project=None):
    """``none``, ``applied`` or ``changed``: whether the layers still hold what the panel left on them."""
    project = project if project is not None else QgsProject.instance()
    applied = module.get("applied", {})
    if not applied:
        return "none"
    layers = {key: project.mapLayer(key) for key in applied}
    return "applied" if all(layer is not None and _carried(layer, applied[key])
                            for key, layer in layers.items()) else "changed"


def write(layer, expression):
    """Write a filter in the widgets' words, kept to read it back in them (agent_widgets.filter_of)."""
    if expression != agent_widgets.filter_of(layer) and not layer_filter.put(layer, expression):
        raise Said(layer_filter.why_refused(layer, expression) or REFUSED_BY, layer.name())
    agent_widgets._WRITTEN[layer.id()] = (expression, layer_filter.read(layer))


def charts_of(rows):
    """The charts of ``rows``, with the choice each applied: what a step hands back to them (``RunReport.charts``)."""
    return [model._copy(row) for row in rows or () if isinstance(row, dict) and row.get("kind") == "chart"]


def record_pass(module, before, layers, applied, report, rows_before=None, choices=False, said=""):
    """One step of the panel's Undo: the layers it changed since ``before``, what it holds before and after.

    Args:
        rows_before: The rows of the panel as it held them before the step (the choices its charts applied then);
            ``module["rows"]`` when not given.
        choices: The step changed the choices of the panel too (« Reset all »): it is a step even when no layer
            changed, one of the choices alone (``CHOICES_ONLY``).
        said: What the step did, as the history and the tooltip of Undo tell it ("Places: Port, cafe"); the title of
            the panel when not given.

    Returns:
        The operation pushed on the history of the panel; None when nothing changed (no step).
    """
    pairs = tuple((taken, snapshot(layers[key])) for key, taken in before.items()
                  if not taken.same_state(snapshot(layers[key])))
    report.done = {old.layer_id: layers[old.layer_id].name() for old, _new in pairs}
    report.applied = applied
    if pairs or choices:
        operation = CrossOperation(model.history_key(module["id"]), pairs, description=said or module["title"],
                                   effects=() if pairs else ((CHOICES_ONLY, module["id"]),))
        _METADATA[operation.op_id] = (model._copy(module.get("applied", {})), model._copy(applied))
        previous = module if module.get("applied") else dict(module, rows=[])
        _SETTINGS[operation.op_id] = (module.get("applied_settings", settings(previous)), report.settings)
        _PASSES[operation.op_id] = (dict(report.stages or {}), model._copy(report.replaced or {}),
                                    model._copy(module.get("rows", [])))
        _PICKS[operation.op_id] = (charts_of(module.get("rows") if rows_before is None else rows_before),
                                   charts_of(module.get("rows")) if report.charts is None else model._copy(report.charts))
        get_cross_filter_service().history.push(operation)
        history = get_cross_filter_service().history
        kept = {op.op_id for key in history.sources() for op in history.undo_stack(key) + history.redo_stack(key)}
        for key in list(_METADATA):
            if key not in kept:
                del _METADATA[key]
                _SETTINGS.pop(key, None)
                _PASSES.pop(key, None)
                _PICKS.pop(key, None)
                _CHOICES.pop(key, None)
        return operation
    return None


def carried(module, project=None):
    """The ids of the layers that still hold what the panel left on them (``_carried``)."""
    project = project if project is not None else QgsProject.instance()
    applied = module.get("applied", {})
    return {key for key in applied
            if project.mapLayer(key) is not None and _carried(project.mapLayer(key), applied[key])}


def _left_standing(layer, state):
    """``layer``, that a spatial list of the panel filtered, still holds each condition the list left there as its own
    (``pass_state.own_prints``: not the base it kept under them), whatever was added on it since. Read twice a second
    by the bands of the panels window: a filter longer than ``STATUS_CUTS`` (a list of thousands of ids) is not cut
    at its ANDs, that froze the dock; it is not seen standing there, as before."""
    prints = own_prints(state)
    text = layer_filter.read(layer)
    if not prints or len(text) > STATUS_CUTS:
        return False
    held = _cut_prints(text)
    return all(held[part] >= count for part, count in Counter(prints).items())


def standing(module, project=None):
    """The ids of the layers where what the panel wrote still stands, whoever added to it since: those of ``carried``,
    and a layer a spatial list of the panel filtered that still holds what the list left there, under the conditions
    another panel added since (``_left_standing``). Who filters a layer, as the band of a block of the panels window
    names it (PanelCriteria._owners, 20/12/2026); not what the panel says of itself (``state_of``)."""
    project = project if project is not None else QgsProject.instance()
    found = set()
    for key, state in (module.get("applied") or {}).items():
        layer = project.mapLayer(key)
        if layer is not None and (_carried(layer, state) or state.get("spatial") and _left_standing(layer, state)):
            found.add(key)
    return found


def unfilter_refusal(module, project=None):
    """Why the filter of ``module`` cannot be removed now; empty when it can be tried."""
    project = project if project is not None else QgsProject.instance()
    if _ACTIVE or operations.busy_reason():
        return BUSY
    layers = [project.mapLayer(key) for key in module.get("applied", {}) if project.mapLayer(key) is not None]
    if any(layer.isEditable() for layer in layers):
        return EDITS_FIRST
    return ""


def claims(modules, layer_id):
    """What the panels ``modules`` hold as their own on the layer ``layer_id``, by the fingerprints of their conditions
    (``pass_state.own_prints``), each as many times as they wrote it: what a spatial « — » that replaced them puts
    back when it takes back its own (``pass_state.without_spatial``)."""
    found = Counter()
    for module in modules:
        entry = (module.get("applied") or {}).get(layer_id)
        if entry:
            found.update(own_prints(entry))
    return found


def unfilter(module, project=None, rows=None, picks=None, only=None, whole=(), said="", released=None):
    """Unfilter of a panel: its layers back to what they held before it.

    Args:
        only: The ids of the layers to unfilter; None for all of them. The panel keeps its filter on the others, and
            its choices wait for Filter again.
        whole: Those of them left without any filter, whoever wrote it.
        rows: The rows of the panel after the step, when it takes back its choices too (« Reset all »,
            ``model.neutral``): the report hands them to the panel, and Undo and Redo hand back the rows of either
            side of the step (``RunReport.choices``). It is one step even when no layer changes, as long as a
            choice does. None: the choices stay.
        said: ``record_pass``.
        picks: With ``rows``, the choices the charts of the panel show and do not apply yet ({row id: choice}):
            the step takes them back too, and its Undo shows them again (``RunReport.picks``).
        released: ``{panel id: its applied}`` of the other panels unfiltered in the same click, as they were before
            it: what they hold on a layer goes with them, never put back by a spatial « — » of this one that replaced
            it (``pass_state.without_spatial``); the order of the click changes nothing. What this one wrote that a
            « — » of one of them replaced goes with that one: it takes nothing back there, and says nothing
            (``pass_state.taken_in_click``).
    """
    project = project if project is not None else QgsProject.instance()
    report = RunReport(applied=model._copy(module.get("applied", {})), settings=settings(dict(module, rows=[])))
    if rows is not None:
        report.rows, report.choices, report.picks = model._copy(rows), True, {}
    held = {key: state for key, state in module.get("applied", {}).items() if only is None or key in only}
    left = {key: model._copy(state) for key, state in module.get("applied", {}).items() if key not in held}
    # Its charts apply nothing any more: their choices go with the conditions, in the same save
    report.charts = [row if only is not None and row.get("layer_id") not in held
                     else {key: value for key, value in row.items() if key != "applied_pick"}
                     for row in charts_of(module.get("rows"))]
    report.error = unfilter_refusal(dict(module, applied=held), project)
    if report.error:
        return report
    layers = {key: project.mapLayer(key) for key in held if project.mapLayer(key) is not None}
    before = {key: snapshot(layer) for key, layer in layers.items()}
    released, others = released or {}, None
    try:
        for key, layer in layers.items():
            # Only what a spatial list of the panel filtered ("spatial") was the panel's alone: a layer its lists
            # name and never filtered keeps what FILTERING or another panel wrote there.
            if key in whole:
                write(layer, "")
                continue
            state = held[key]
            words, current = agent_widgets.filter_of(layer), layer_filter.read(layer)
            claimed = together = None
            if state.get("spatial") or released:
                # What the other panels hold there: what a « — » replaced goes back where it is still theirs
                if others is None:
                    others = [other for other in read_modules(project)
                              if other["id"] != module["id"] and other["id"] not in released]
                claimed = claims(others, key)
            if state.get("spatial"):
                together = claims([{"applied": applied} for applied in released.values()], key)
            if released and taken_in_click(current if state.get("spatial") else words, state, claimed,
                                           [applied.get(key) for applied in released.values()]):
                # A « — » of a panel of the same click replaced what it wrote there: that one does not put it back, or
                # takes it off with its own. Nothing of it is left there, nothing to say (21/12/2026)
                continue
            expression = unfilter_subset(current, state, words, claimed, together)
            if expression is None and state.get("spatial"):
                # Changed since: what the spatial list holds as its own is taken out while the layer still holds all
                # of it, what another panel added on it stays; what it replaced goes back where it is still someone's,
                # else the layer is left as it is (a block of the panels window keeping the filter of another one,
                # 20/12/2026)
                expression = without_spatial(current, state, claimed, together)
                if expression is not None:
                    try:
                        write(layer, expression)
                    except Said:  # refused by the provider: left as it was, as before (the panel can still go)
                        expression = None
                    else:
                        continue
            elif expression is None:
                # Changed since (FILTERING, another panel, the agent added theirs): the conditions of the panel are
                # its own wherever they still stand. It takes back those that do, and leaves the rest.
                rest = recomposed(words, _parts(state.get("conditions")), ())
                expression = None if rest == words else rest
            if expression is None:
                report.skipped[layer.name()] = "Changed since, left as is."
                if holds_own(current, state):
                    # What its spatial list left still stands there (a base no one holds any more, a write refused):
                    # left as it is, it is still the panel's, its band names it and its Unfilter can come again
                    left[key] = model._copy(state)
                continue
            write(layer, expression)
        if rows is None:
            record_pass(module, before, layers, left, report, said=said)
        else:
            # The step applies the rows taken back (what Undo of a later pass goes back to), its charts choose nothing
            operation = record_pass(dict(module, rows=rows), before, layers, left, report, rows_before=module["rows"],
                                    choices=module["rows"] != rows or bool(picks), said=said)
            if operation is not None:
                _CHOICES[operation.op_id] = (model._copy(module["rows"]), model._copy(rows), model._copy(picks or {}))
    except Exception as exc:
        report.error, report.reason = str(exc), getattr(exc, "reason", ())
        for key, taken in before.items():
            if project.mapLayer(key) is layers[key]:
                restore_snapshot(layers[key], taken)
    return report


def _replay(module_id, redo, project):
    report = RunReport()
    if _ACTIVE or operations.busy_reason():
        report.error = BUSY
        return report
    project = project if project is not None else QgsProject.instance()
    service, key = get_cross_filter_service(), model.history_key(module_id)
    stack = service.history.redo_stack(key) if redo else service.history.undo_stack(key)
    if not stack:
        stored = next((m for m in read_modules(project) if m["id"] == module_id), {})
        report.applied = stored.get("applied", {})
        report.settings = stored.get("applied_settings")
        report.stages = None
        return report
    operation = stack[-1]
    changed = (service.redo if redo else service.undo)(key, project)
    report.done = {key: project.mapLayer(key).name() for key in changed if project.mapLayer(key) is not None}
    report.skipped = {name: "Changed since, left as is." for name in service.last_skipped}
    report.applied = model._copy(_METADATA.get(operation.op_id, ({}, {}))[bool(redo)])
    if service.last_skipped_ids:
        # A layer left as it is was not put back: what the panel holds there stays what it held before this step.
        # By its id: two layers may bear one name.
        held = next((m for m in read_modules(project) if m["id"] == module_id), {}).get("applied", {})
        for layer_id in service.last_skipped_ids:
            report.applied.pop(layer_id, None)
            if layer_id in held:
                report.applied[layer_id] = model._copy(held[layer_id])
    report.settings = _SETTINGS.get(operation.op_id, (None, None))[bool(redo)]
    # What the sources held before their steps: those of the pass now applied again (Redo), or of the pass the
    # Undo goes back to; None when a layer was left as it is, or the pass is not known (the panel works it out).
    shown = operation if redo else next(iter(service.history.undo_stack(key)[-1:]), None)
    report.stages, report.replaced, report.rows = (
        _PASSES.get(shown.op_id, (None, {}, None)) if shown is not None and not service.last_skipped_ids
        else (None, {}, None))
    if not operation.changes:
        # A step of the choices alone: the layers hold what they held, the sources of the steps are read again
        report.stages, report.replaced = None, None
    choices = _CHOICES.get(operation.op_id)
    if choices is not None and not service.last_skipped_ids:
        # « Reset all » undone: the choices of before it, even those no pass had applied yet, those its charts
        # showed too; redone: none again
        report.rows, report.choices = model._copy(choices[bool(redo)]), True
        report.picks = {} if redo else model._copy(choices[2])
    # The choices of the charts on the other side of this step; a chart of a layer left as it is keeps its own
    charts = _PICKS.get(operation.op_id, (None, None))[bool(redo)]
    report.charts = None if charts is None else [chart for chart in charts
                                                 if chart.get("layer_id") not in service.last_skipped_ids]
    return report


def hold_first_rows(module_id, rows):
    """The rows of a panel whose layers hold what it applied, its history empty: what Undo of the first step of its
    history gives back to them (``undo``). Said by the panel before a choice changes them."""
    _FIRST_ROWS[module_id] = model._copy(rows)


def undo(module_id, project=None):
    had_steps = can_undo(module_id)
    report = _replay(module_id, False, project)
    if (had_steps and not report.error and report.rows is None and not report.skipped
            and not can_undo(module_id) and module_id in _FIRST_ROWS):
        # The first step of the history undone: no pass before it to say the rows, those held before it (a project
        # opened with its panel applied, a panel made). The panel takes them only when they say what is applied again.
        report.rows = model._copy(_FIRST_ROWS[module_id])
    return report


def redo(module_id, project=None):
    return _replay(module_id, True, project)


def steps(module_id):
    """The operations Undo and Redo of a panel would take; None for none."""
    history, key = get_cross_filter_service().history, model.history_key(module_id)
    return history.peek_undo(key), history.peek_redo(key)


def stacks(module_id):
    """The operations of a panel still applied, oldest first, and those undone, the one to redo first last."""
    history, key = get_cross_filter_service().history, model.history_key(module_id)
    return history.undo_stack(key), history.redo_stack(key)


def can_undo(module_id):
    return get_cross_filter_service().can_undo(model.history_key(module_id))


def can_redo(module_id):
    return get_cross_filter_service().can_redo(model.history_key(module_id))


def forget(module_id):
    """A retired tab's history must not be inherited when its ID is reused."""
    history, key = get_cross_filter_service().history, model.history_key(module_id)
    steps = history.undo_stack(key) + history.redo_stack(key)
    history.clear_source(key)
    _FIRST_ROWS.pop(module_id, None)
    for step in steps:
        _METADATA.pop(step.op_id, None)
        _SETTINGS.pop(step.op_id, None)
        _PASSES.pop(step.op_id, None)
        _PICKS.pop(step.op_id, None)
        _CHOICES.pop(step.op_id, None)
