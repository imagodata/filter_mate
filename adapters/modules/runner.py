"""Apply a custom tab on the main thread, computing spatial steps in QGIS workers."""
from dataclasses import dataclass, field

from qgis.core import QgsFeedback, QgsProject

from ...core.agent.widgets import recomposed
try:
    from ...filtermate_core.domain.filter_state import CrossOperation
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_state import CrossOperation
    from filtermate_core.domain.layer_kind import LayerKind
from ...core.modules import model
from ...core.modules.apply_plan import plan, settings
from ...core.modules.cross import fingerprint
from ...core.modules.pass_state import starting_subset, unfilter_subset
from ...core.services.cross_filter_service import CrossFilterService, get_cross_filter_service
from ..agent import agent_widgets
from ..public_api import operations
from ..qgis.coverage_layers.snapshots import restore_snapshot, take_snapshot
from .rows import chosen_features
from .store import layer_of

SLOW_KEPT = 100000
_ACTIVE = False
_METADATA = {}  # op_id -> (applied before, applied after); layer history lives in the dock service
_SETTINGS = {}  # op_id -> (criteria before, criteria after)


@dataclass
class RunReport:
    done: dict = field(default_factory=dict)
    skipped: dict = field(default_factory=dict)
    error: str = ""
    applied: dict = field(default_factory=dict)
    settings: object = None


def _snapshot(layer):
    return take_snapshot(layer, LayerKind.VECTOR)


def _prepared(module, project, report):
    rows = []
    for row in module["rows"]:
        if row.get("kind") not in ("cross", "range", "values") or not row.get("on", True):
            rows.append(row)
            continue
        layer = layer_of(row, project)
        if layer is None:
            report.skipped[row.get("layer_name") or row.get("layer_id", "")] = "Its layer is no longer in the project."
            continue
        row = dict(row, layer_id=layer.id())
        if row["kind"] == "cross":
            targets = []
            for target in row["targets"]:
                found = layer_of(target, project)
                if found is None:
                    report.skipped[target.get("layer_name") or target["layer_id"]] = "Its layer is no longer in the project."
                else:
                    targets.append(dict(target, layer_id=found.id()))
            if not targets:
                continue
            row["targets"] = targets
        rows.append(row)
    return dict(module, rows=rows)


def _write(layer, expression):
    if expression != agent_widgets.filter_of(layer) and not layer.setSubsetString(expression):
        raise ValueError(f"The filter was refused by {layer.name()}.")
    agent_widgets._WRITTEN[layer.id()] = (expression, layer.subsetString() or "")


def _record(module, before, layers, applied, report):
    pairs = tuple((snapshot, _snapshot(layers[key])) for key, snapshot in before.items()
                  if not snapshot.same_state(_snapshot(layers[key])))
    report.done = {old.layer_id: layers[old.layer_id].name() for old, _new in pairs}
    report.applied = applied
    if pairs:
        operation = CrossOperation(model.history_key(module["id"]), pairs, description="tab " + module["title"])
        _METADATA[operation.op_id] = (model._copy(module.get("applied", {})), model._copy(applied))
        previous = module if module.get("applied") else dict(module, rows=[])
        _SETTINGS[operation.op_id] = (module.get("applied_settings", settings(previous)), report.settings)
        get_cross_filter_service().history.push(operation)
        history = get_cross_filter_service().history
        kept = {op.op_id for key in history.sources() for op in history.undo_stack(key) + history.redo_stack(key)}
        for key in list(_METADATA):
            if key not in kept:
                del _METADATA[key]
                _SETTINGS.pop(key, None)


def apply(module, project=None, feedback=None):
    global _ACTIVE
    project = project if project is not None else QgsProject.instance()
    feedback = feedback if feedback is not None else QgsFeedback()
    report = RunReport(applied=model._copy(module.get("applied", {})), settings=settings(module))
    reason = operations.busy_reason()
    if _ACTIVE or reason:
        report.error = reason or "A custom tab is already running."
        return report
    module = _prepared(module, project, report)
    prepared = plan(module, agent_widgets.quote_field, agent_widgets.quote_value)
    layers = {key: project.mapLayer(key) for key in prepared.layers if project.mapLayer(key) is not None}
    if any(layer.isEditable() for layer in layers.values()):
        report.error = "Save or discard the edits of these layers before filtering: " + ", ".join(
            layer.name() for layer in layers.values() if layer.isEditable())
        return report
    before = {key: _snapshot(layer) for key, layer in layers.items()}
    words = {key: agent_widgets.filter_of(layer) for key, layer in layers.items()}  # as the widgets wrote them
    closed = []

    def reset(*_args):
        closed.append(True)
        feedback.cancel()

    project.cleared.connect(reset)
    project.readProject.connect(reset)
    _ACTIVE = True
    try:
        cross_targets = set()
        for row in prepared.cross:
            if closed or feedback.isCanceled():
                raise ValueError("Canceled.")
            features = chosen_features(row, project)
            if not features:
                report.skipped[row["layer_name"]] = "The chosen features are no longer visible in this layer."
                continue
            targets = [layers[target["layer_id"]] for target in row["targets"]]
            result = operations.cross_filter(
                layer_of(row, project), targets, predicates=row["predicates"], buffer=row["buffer"],
                source_features=features, centroid_targets=[layers[t["layer_id"]] for t in row["targets"] if t["centroid"]],
                operator=None, service=CrossFilterService(), project=project, feedback=feedback,
                panel=model.section_key(module["id"]))  # its own tab: FILTERING may be under edit meanwhile
            report.skipped.update(result.skipped)
            if result.error:
                raise ValueError(result.error)
            cross_targets.update(result.done)
        if closed or feedback.isCanceled():
            raise ValueError("Canceled.")
        applied = {}
        spatial_layers = {target["layer_id"] for row in module["rows"] if row.get("kind") == "cross"
                          for target in row["targets"]}
        for key, layer in layers.items():
            if project.mapLayer(key) is not layer:
                raise ValueError("The project layers changed during filtering.")
            old = module.get("applied", {}).get(key, {})
            conditions = prepared.conditions.get(key, ())
            current = agent_widgets.filter_of(layer)
            if key not in cross_targets and (key in spatial_layers or old.get("spatial")) and old \
                    and fingerprint(layer.subsetString() or "") == old["print"]:
                current = ""
            if key not in cross_targets and old and not old.get("conditions") and not conditions:
                if fingerprint(layer.subsetString() or "") == old["print"]:
                    _write(layer, "")
                continue
            _write(layer, recomposed(current, () if key in cross_targets else old.get("conditions", ()), conditions))
            if conditions or key in cross_targets:
                applied[key] = dict(print=fingerprint(layer.subsetString() or ""), conditions=list(conditions),
                                    base=starting_subset(before[key].subset, old or None, words[key])[0])
                if key in cross_targets:
                    applied[key]["spatial"] = True
        _record(module, before, layers, applied, report)
    except Exception as exc:
        report.error = str(exc)
        # A project switch invalidates all captured layers. Never restore into its successor.
        if not closed:
            for key, snapshot in before.items():
                if project.mapLayer(key) is layers[key]:
                    restore_snapshot(layers[key], snapshot)
    finally:
        _ACTIVE = False
        project.cleared.disconnect(reset)
        project.readProject.disconnect(reset)
    return report


def unfilter_refusal(module, project=None):
    """Why the filter of ``module`` cannot be removed now; empty when it can be tried."""
    project = project if project is not None else QgsProject.instance()
    if _ACTIVE or operations.busy_reason():
        return "FilterMate is busy."
    layers = [project.mapLayer(key) for key in module.get("applied", {}) if project.mapLayer(key) is not None]
    if any(layer.isEditable() for layer in layers):
        return "Save or discard layer edits before removing this filter."
    return ""


def unfilter(module, project=None):
    project = project if project is not None else QgsProject.instance()
    report = RunReport(applied=model._copy(module.get("applied", {})), settings=settings(dict(module, rows=[])))
    report.error = unfilter_refusal(module, project)
    if report.error:
        return report
    layers = {key: project.mapLayer(key) for key in module.get("applied", {}) if project.mapLayer(key) is not None}
    before = {key: _snapshot(layer) for key, layer in layers.items()}
    try:
        for key, layer in layers.items():
            state = module["applied"][key]
            if "base" not in state and any(
                    row.get("kind") == "cross" and any(t["layer_id"] == key for t in row["targets"])
                    for row in module["rows"]):
                state = dict(state, spatial=True)
            expression = unfilter_subset(layer.subsetString() or "", state, agent_widgets.filter_of(layer))
            if expression is None:
                report.skipped[layer.name()] = "Changed since, left as is."
                continue
            _write(layer, expression)
        _record(module, before, layers, {}, report)
    except Exception as exc:
        report.error = str(exc)
        for key, snapshot in before.items():
            if project.mapLayer(key) is layers[key]:
                restore_snapshot(layers[key], snapshot)
    return report


def _replay(module_id, redo, project):
    report = RunReport()
    if _ACTIVE or operations.busy_reason():
        report.error = "FilterMate is busy."
        return report
    project = project if project is not None else QgsProject.instance()
    service, key = get_cross_filter_service(), model.history_key(module_id)
    stack = service.history.redo_stack(key) if redo else service.history.undo_stack(key)
    if not stack:
        from .store import read_modules
        stored = next((m for m in read_modules(project) if m["id"] == module_id), {})
        report.applied = stored.get("applied", {})
        report.settings = stored.get("applied_settings")
        return report
    operation = stack[-1]
    changed = (service.redo if redo else service.undo)(key, project)
    report.done = {key: project.mapLayer(key).name() for key in changed if project.mapLayer(key) is not None}
    report.skipped = {name: "Changed since, left as is." for name in service.last_skipped}
    report.applied = model._copy(_METADATA.get(operation.op_id, ({}, {}))[bool(redo)])
    report.settings = _SETTINGS.get(operation.op_id, (None, None))[bool(redo)]
    return report


def undo(module_id, project=None):
    return _replay(module_id, False, project)


def redo(module_id, project=None):
    return _replay(module_id, True, project)


def can_undo(module_id):
    return get_cross_filter_service().can_undo(model.history_key(module_id))


def can_redo(module_id):
    return get_cross_filter_service().can_redo(model.history_key(module_id))


def forget(module_id):
    """A retired tab's history must not be inherited when its ID is reused."""
    history, key = get_cross_filter_service().history, model.history_key(module_id)
    steps = history.undo_stack(key) + history.redo_stack(key)
    history.clear_source(key)
    for step in steps:
        _METADATA.pop(step.op_id, None)
        _SETTINGS.pop(step.op_id, None)
