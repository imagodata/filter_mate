# -*- coding: utf-8 -*-
"""The options of FilterMate's panels, read and set as the panel itself does it (agent mode).

Per layer, what EXPLORING shows and how the layer filters (``dock.PROJECT_LAYERS[layer_id]["exploring"|"filtering"]``);
for the project, how it exports (``CURRENT_PROJECT["EXPORTING"]``). Which keys and which values: core/agent/
panel_options.py. A change goes the way of the panel: the dict of the dock, then its signal that saves it
(``settingLayerVariable``: the database of FilterMate and the variables of the layer; ``settingProjectVariables``: the
project of FilterMate), then the widgets when they show it. The chat undoes it with the turn
(adapters/agent/turn_effects.py). Main thread only, plain dicts out, ValueError for a refusal.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Sequence

from ...core.agent.panel_options import (
    BUFFER_TYPES, COMBINE_OPERATORS, EXPLORING_KEYS, EXPORT_KEYS, FILTERING_KEYS, GROUPBOXES, MAX_LAYERS_PER_CALL,
    STYLE_FORMATS, LayerFacts, check_export_changes, check_layer_changes, resolve_layer,
)
from ...core.domain.api_requests import PREDICATES

NO_PANEL = "Open the FilterMate panel first: these options are those of its panels."
NOT_SAVED = ("Set for this session: the project has no file yet, and FilterMate saves these options with the project "
             "once the project is saved.")


def dock_problem(dock) -> str:
    """"" when the panel is there with its widgets; else why these options cannot be read or set."""
    return "" if dock is not None and getattr(dock, "widgets_initialized", False) else NO_PANEL


def _project(project):
    if project is not None:
        return project
    from qgis.core import QgsProject
    return QgsProject.instance()


def _is_vector(layer) -> bool:
    from qgis.core import QgsVectorLayer
    return isinstance(layer, QgsVectorLayer)


def _expression_problem(layer, text: str) -> str:
    """Why ``text`` is not an expression of ``layer``: a parse error or a field it does not have; "" when it is."""
    from qgis.core import QgsExpression
    expression = QgsExpression(text)
    if expression.hasParserError():
        return expression.parserErrorString()
    names = set(layer.fields().names())
    for column in sorted(expression.referencedColumns()):
        if column and not column.startswith("#!") and column not in names:
            return f"unknown field {column}"
    return ""


def _crs_problem(value: str) -> str:
    from qgis.core import QgsCoordinateReferenceSystem
    return "" if QgsCoordinateReferenceSystem(value).isValid() else f"{value} is not a valid CRS"


def _folder_problem(path: str) -> str:
    if not os.path.isdir(path):
        return "no such folder"
    return "" if os.access(path, os.W_OK) else "a folder FilterMate cannot write in"


def _driver_map() -> Dict[str, str]:
    from ...core.export.layer_exporter import LayerExporter
    return dict(LayerExporter.DRIVER_MAP)


def _formats() -> Dict[str, str]:
    """The export formats FilterMate takes, each name and alias -> the driver name its panel shows."""
    drivers = _driver_map()
    return dict({name: name for name in drivers.values()}, **drivers)


def _field_names(layer) -> List[str]:
    return list(layer.fields().names())


def _show(dock, layer) -> None:
    """The panel shows ``layer`` again from what it keeps, by its own change of layer: the FILTERING widgets synced
    from the options, EXPLORING reloaded, its active selection mode, the buttons (2026-11-16, review: a reset of the
    filtering buttons emptied the predicates and the buffer, and the next Filter read the empty widgets)."""
    dock.current_layer_changed(layer, manual_change=True)


def _is_current(dock, layer_id: str) -> bool:
    current = getattr(dock, "current_layer", None)
    try:
        return current is not None and current.id() == layer_id
    except RuntimeError:  # the layer of the panel was deleted meanwhile
        return False


def _project_saved() -> bool:
    """The project has a file, so FilterMate keeps its options with it (an unsaved one keeps them for the session)."""
    from qgis.core import QgsProject
    return bool(QgsProject.instance().absoluteFilePath())


def _is_listed_target(layer) -> bool:
    """A raster or point cloud the panel lists among the targets of a vector layer (the rule of its list, options of
    CROSS_FILTER included): the panel keeps them in ``layers_to_filter`` beside the vector layers."""
    from ..qgis.point_cloud_capability import is_listed_coverage_target
    return is_listed_coverage_target(layer, True)


def _facts(project) -> List[LayerFacts]:
    facts = []
    for layer_id, layer in project.mapLayers().items():
        vector = _is_vector(layer)
        facts.append(LayerFacts(layer_id, layer.name(), vector, not vector and _is_listed_target(layer)))
    return facts


def _found(reference: Any, facts: Sequence[LayerFacts]) -> LayerFacts:
    if not isinstance(reference, str) or not reference:
        raise ValueError("Each layer is given by its name or id.")
    layer = resolve_layer(reference, facts)
    if layer is None:
        twins = sum(1 for item in facts if item.name == reference)
        raise ValueError(f"Two layers are named {reference}: give its id." if twins > 1 else f"No layer {reference}.")
    return layer


def _props(dock, layer: LayerFacts) -> Dict[str, Any]:
    props = (getattr(dock, "PROJECT_LAYERS", None) or {}).get(layer.layer_id)
    if not isinstance(props, dict):
        raise ValueError(f"FilterMate has not read {layer.name} yet: select it once in the panel.")
    return props


def _names(ids: Any, project) -> List[str]:
    names = []
    for layer_id in ids if isinstance(ids, list) else []:
        layer = project.mapLayer(layer_id)
        names.append(layer.name() if layer is not None else layer_id)
    return names


def _checked(dock) -> None:
    problem = dock_problem(dock)
    if problem:
        raise ValueError(problem)


def _editing_problem(dock, panels) -> str:
    """The same edit-session rule as operations, on the dock these options actually belong to."""
    if getattr(dock, "_fm_layout_editor", None) is None:
        return ""
    from .operations import editing_reason
    for panel in panels:
        problem = editing_reason(panel, dock=dock)
        if problem:
            return problem
    return ""


def _check_editing(dock, panels) -> None:
    problem = _editing_problem(dock, panels)
    if problem:
        from .exploring_drive import Rearranging
        raise Rearranging(problem)


def _panel(dock, target: LayerFacts) -> Dict[str, Any]:
    """Whether EXPLORING shows ``target`` now, and then its rail as an agent drives it (exploring_drive.py); else the
    layer it shows."""
    from .exploring_drive import panel_state
    try:
        state = panel_state(dock)
    except (AttributeError, RuntimeError):  # a panel half made, or going away: the options are still read
        return {"shown": False}
    if state["layer_id"] != target.layer_id:
        return {"shown": False, "shows": state["layer_name"]}
    return {"shown": True, "in_view": state["in_view"], "kind": state["kind"], "tools": state["tools"]}


def layer_options(dock, layer: str, project=None) -> Dict[str, Any]:
    """What ``layer`` shows in EXPLORING and how it filters, with the values each option takes."""
    _checked(dock)
    project = _project(project)
    target = _found(layer, _facts(project))
    props = _props(dock, target)
    exploring = {key: value for key, value in (props.get("exploring") or {}).items() if key in EXPLORING_KEYS}
    filtering = {key: value for key, value in (props.get("filtering") or {}).items() if key in FILTERING_KEYS}
    if "layers_to_filter" in filtering:
        filtering["layers_to_filter"] = _names(filtering["layers_to_filter"], project)
    return {"layer_name": target.name, "layer_id": target.layer_id, "vector": target.vector,
            "exploring": exploring, "filtering": filtering, "panel": _panel(dock, target),
            "choices": {"current_exploring_groupbox": list(GROUPBOXES), "geometric_predicates": list(PREDICATES),
                        "combine_operators": list(COMBINE_OPERATORS), "buffer_types": list(BUFFER_TYPES)}}


def set_layer_options(dock, layers: List[Dict[str, Any]], project=None) -> Dict[str, Any]:
    """Set the options of several layers, all or none: ``layers`` is ``[{"layer", "exploring", "filtering"}]``."""
    _checked(dock)
    if not isinstance(layers, list) or not layers:
        raise ValueError("Give one layer at least.")
    if len(layers) > MAX_LAYERS_PER_CALL:
        raise ValueError(f"Give at most {MAX_LAYERS_PER_CALL} layers in one call.")
    project = _project(project)
    facts = _facts(project)
    planned, problems = [], []
    for item in layers:
        if not isinstance(item, dict):
            raise ValueError("Each layer is {layer, exploring, filtering}.")
        target = _found(item.get("layer"), facts)
        qgis_layer = project.mapLayer(target.layer_id)
        clean, found = check_layer_changes(
            item.get("exploring") or {}, item.get("filtering") or {}, layer=target, layers=facts, predicates=PREDICATES,
            expression_problem=lambda text, qgis_layer=qgis_layer: _expression_problem(qgis_layer, text),
            fields=_field_names(qgis_layer) if target.vector else ())
        problems += [problem if problem.startswith(f"{target.name}:") else f"{target.name}: {problem}"
                     for problem in found]
        if not found:
            planned.append((target, qgis_layer, _props(dock, target) if target.vector else None, clean))
    if problems:
        raise ValueError("; ".join(problems))
    if any(_is_current(dock, target.layer_id) for target, _layer, _props, _clean in planned):
        # A current-layer reload rebuilds both panels, whatever options this batch changes. Check before the
        # first write; options of a layer not shown remain independent of the visible edit session.
        _check_editing(dock, ("exploring", "filtering"))
    changed, shown = [], False
    for target, qgis_layer, props, clean in planned:
        keys = []
        for group, values in clean.items():
            props.setdefault(group, {}).update(values)
            keys += [(group, key) for key in values]
        if keys:  # an empty list would save every option of the layer
            dock.settingLayerVariable.emit(qgis_layer, keys)
        if _is_current(dock, target.layer_id):
            native = getattr(dock, "_fm_native", None)
            if clean.get("exploring") and native is not None:
                native.choose_here()  # with « Select » on, what is asked here goes to the map
            _show(dock, qgis_layer)
            shown = True
        # What the panel keeps now (it may have put a value back), for the keys asked.
        said = {group: {key: props.get(group, {}).get(key) for key in values} for group, values in clean.items()}
        if "layers_to_filter" in said.get("filtering", {}):
            said["filtering"]["layers_to_filter"] = _names(said["filtering"]["layers_to_filter"], project)
        changed.append({"layer_name": target.name, **said})
    return {"changed": changed, "shown_in_panel": shown}


# --- The panel follows a cross filter of the agent ------------------------------------------------------------------

def _is_remote(layer) -> bool:
    """Whether ``layer`` is a web service (WFS, OGC API, ArcGIS): the panel reads its features its own way."""
    from ..qgis.source_capability_probe import capability_for_layer
    capability = capability_for_layer(layer)
    return capability is not None and bool(capability.is_remote_service)


# The options of a source the panel would read in another way than a cross filter does: Filter in the panel would make
# another filter than the agent's (an expression for the buffer, centroids, a simplified source).
_UNSAID = ("buffer_value_property", "use_centroids_source_layer", "use_centroids_distant_layers",
           "has_simplify_tolerance")
# The source whose options and layer shown the recorder of the turn kept for the call under way
# (adapters/agent/turn_effects.py); the panel follows that call only then, once.
_armed: Optional[str] = None


def arm_follow(layer_id: Optional[str]) -> None:
    """What the panel changes when it follows a cross filter from ``layer_id`` is kept for the undo of the turn (None:
    it is not; the panel is then left as it is)."""
    global _armed
    _armed = layer_id


def _target_ids(labels: Sequence[str], facts: Sequence[LayerFacts]) -> List[str]:
    """The layers a cross filter says it filtered: a name, or ``name (id)`` when two layers bear it."""
    import re
    ids = {item.layer_id for item in facts}
    found = []
    for label in labels:
        match = re.fullmatch(r"(.*) \(([^()]+)\)", label) if isinstance(label, str) else None
        found.append(match.group(2) if match and match.group(2) in ids else label)
    return found


def _active_id() -> str:
    from qgis.utils import iface
    layer = iface.activeLayer() if iface is not None else None
    return layer.id() if layer is not None else ""


def _sync_widgets(dock, layer, props) -> None:
    """The widgets of FILTERING from the options of the layer shown: not a change of layer, which also selects on the
    map when the selection sync of EXPLORING is on, and gives the layer to QGIS as the active one.

    An expression being typed (its change waits for the debounce of the dock) is applied first: the sync sets the
    expression widgets from the options of the layer, and would put back the text they held before the typing; the
    echo of that set then replaces the change that waited."""
    if getattr(dock, "_pending_expression_change", None) is not None:
        timer = getattr(dock, "_expression_debounce_timer", None)
        if timer is not None:
            timer.stop()
        dock._execute_debounced_expression_change()
    dock._synchronize_layer_widgets(layer, props, manual_change=True)


def follow_cross_filter(dock, source: str, targets: Sequence[str], predicates: Sequence[str], buffer: float = 0.0,
                        operator: Optional[str] = None, coverage_min: float = 0.0, project=None) -> bool:
    """After a cross filter of the agent from a vector layer, FILTERING says it, as if the user had set it: the options
    of the source hold the targets filtered, the predicates, the buffer and the operator, and the panel shows the
    source, picked in its selector; True when it does (2026-11-29: the panel showed none of it, and the user redid the
    filter in eight gestures).

    EXPLORING, its group, its expressions and the selection of the source are never changed: the user picks the
    features the panel filters by there. With the selection sync of EXPLORING on, which is how it starts with the row
    of tabs, EXPLORING leaves the map alone until it is used (``NativeDuo.leave_map``); in a dock where it cannot, the
    source is not shown: its options are written, the panel stays on its layer. The panel is left as it is when the
    undo of the turn did not keep what it changes (``arm_follow``), without the panel, for a source it does not list,
    has not read, the user protected, a web service, a busy panel, a coverage minimum it has no option for, a target
    it does not list, or an option of the source it would read otherwise (``_UNSAID``).
    """
    from .exploring_drive import _busy, _listed, _note, _protected, _show_layer, _shown
    global _armed
    armed, _armed = _armed, None
    if dock_problem(dock) or coverage_min or not targets:
        return False
    project = _project(project)
    facts = _facts(project)
    try:
        target = _found(source, facts)
    except ValueError:
        return False
    layer = project.mapLayer(target.layer_id)
    props = (getattr(dock, "PROJECT_LAYERS", None) or {}).get(target.layer_id)
    if armed != target.layer_id or layer is None or not target.vector or not isinstance(props, dict):
        return False
    kept = props.get("filtering") or {}
    if (any(kept.get(key) for key in _UNSAID) or _is_remote(layer) or _protected(layer) or not _listed(dock, layer)
            or _busy(dock)):
        return False
    filtering: Dict[str, Any] = {"has_layers_to_filter": True, "layers_to_filter": _target_ids(targets, facts),
                                 "has_geometric_predicates": True,
                                 "geometric_predicates": list(predicates) or ["Intersect"],
                                 "has_combine_operator": operator is not None, "has_buffer_value": bool(buffer)}
    if operator is not None:
        # The panel combines the filter of the source too once the box is ticked: a cross filter keeps it as it is,
        # AND keeps it (OR or AND NOT would widen it or take the features picked away).
        filtering.update(other_layers_combine_operator=operator, source_layer_combine_operator="AND")
    if buffer:  # the buffer of a cross filter is round, eight segments: the panel's own when its type is unticked
        filtering.update(buffer_value=float(buffer), has_buffer_type=False, buffer_type="Round")
    clean, problems = check_layer_changes({}, filtering, layer=target, layers=facts, predicates=PREDICATES,
                                          expression_problem=lambda _text: "", fields=())
    if problems:
        return False
    values = clean["filtering"]
    absent = object()
    before = {key: kept.get(key, absent) for key in values}
    props.setdefault("filtering", {}).update(values)
    keys = [("filtering", key) for key in values]
    dock.settingLayerVariable.emit(layer, keys)
    shown = _shown(dock)
    if shown is not None and shown.id() == layer.id():
        _sync_widgets(dock, layer, props)
        return True
    native = getattr(dock, "_fm_native", None)
    if (props.get("exploring") or {}).get("is_selecting") and (native is None or not native.leave_map()):
        return True  # the options only: showing the source would select on it
    active = _active_id()
    if _show_layer(dock, layer):
        # Noted as set_exploring notes it: the undo of the turn shows the layer of before again, and gives QGIS its
        # active layer back.
        _note({"kind": "layer", "was": shown.id() if shown is not None else "", "now": layer.id(),
               "active_was": active, "active_now": _active_id()})
        return True
    # Not taken: the options go back as they were, the panel says nothing of the filter.
    for key, value in before.items():
        if value is absent:
            props["filtering"].pop(key, None)
        else:
            props["filtering"][key] = value
    restored = [("filtering", key) for key, value in before.items() if value is not absent]
    removed = [("filtering", key) for key, value in before.items() if value is absent]
    if restored:
        dock.settingLayerVariable.emit(layer, restored)
    if removed:
        dock.resettingLayerVariable.emit(layer, removed)
    return False


def _exporting(dock) -> Dict[str, Any]:
    exporting = dock.project_props.setdefault("EXPORTING", {})
    return exporting


def _apply_export(dock, values: Dict[str, Any], removed: Sequence[str] = ()) -> Dict[str, Any]:
    """Write export options the way the EXPORTING panel holds them, then save. The panel reads the state of a group
    from its box, not from the options (2026-11-16, review: a group left unticked put its defaults back over the
    values set): the boxes are ticked from the options first, the list of layers filled, then the widgets set."""
    exporting = _exporting(dock)
    exporting.update(values)
    for key in removed:
        exporting.pop(key, None)
    for key in EXPORT_KEYS.values():
        widget = ((getattr(dock, "widgets", None) or {}).get("EXPORTING", {}).get(key) or {}).get("WIDGET")
        if key.startswith("HAS_") and widget is not None:
            widget.blockSignals(True)
            try:
                widget.setChecked(bool(exporting.get(key)))
            finally:
                widget.blockSignals(False)
    dock.exporting_populate_combobox()
    dock.set_exporting_properties()
    dock.CONFIG_DATA["CURRENT_PROJECT"]["EXPORTING"] = exporting
    dock.setProjectVariablesEvent()  # saved last: what the panel holds once its widgets are set
    return exporting


def export_options(dock, project=None) -> Dict[str, Any]:
    """How the project exports from the EXPORTING panel, with the formats FilterMate takes."""
    _checked(dock)
    project = _project(project)
    exporting = _exporting(dock)
    answer = {name: exporting[key] for name, key in EXPORT_KEYS.items() if key in exporting}
    if "layers_to_export" in answer:
        answer["layers_to_export"] = _names(answer["layers_to_export"], project)
    return dict(answer, formats=sorted(set(_formats().values())), styles=list(STYLE_FORMATS), saved=_project_saved())


def set_export_options(dock, changes: Dict[str, Any], project=None) -> Dict[str, Any]:
    """Set export options of the project, all or none, as the EXPORTING panel does."""
    _checked(dock)
    _check_editing(dock, ("exporting",))
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Give one export option at least.")
    project = _project(project)
    clean, problems = check_export_changes(changes, layers=_facts(project), formats=_formats(),
                                           crs_problem=_crs_problem, folder_problem=_folder_problem)
    if problems:
        raise ValueError("; ".join(problems))
    exporting = _apply_export(dock, clean)
    by_key = {key: name for name, key in EXPORT_KEYS.items()}
    said = {by_key[key]: exporting.get(key) for key in clean}  # what the panel keeps now
    if "layers_to_export" in said:
        said["layers_to_export"] = _names(said["layers_to_export"], project)
    saved = _project_saved()
    return dict({"changed": said, "saved": saved}, **({} if saved else {"note": NOT_SAVED}))


# --- What the turn of the agent keeps to undo these options (adapters/agent/turn_effects.py) --------------------------

def running_dock():
    """The dock of the running FilterMate, or None (headless, plugin not loaded, panel not made)."""
    try:
        from qgis.utils import plugins
        from ...core.domain.plugin_package import PLUGIN_PACKAGE
        dock = getattr(getattr(plugins.get(PLUGIN_PACKAGE), "app", None), "dockwidget", None)
    except Exception:
        return None
    return None if dock_problem(dock) else dock


def tab_order(dock) -> Optional[Dict[str, Any]]:
    """The order of the tabs of the dock (``LayoutEditor.tab_order``); None without a dock that keeps one."""
    try:
        order = getattr(getattr(dock, "_fm_layout_editor", None), "tab_order", None)
        shown = order() if callable(order) else None
    except Exception:  # noqa: BLE001 - a dock being closed: what is said or done of the panels never fails for it
        return None
    return shown if isinstance(shown, dict) else None


def row_lines(dock) -> Optional[Dict[str, Any]]:
    """The widgets shown in each panel, in their order (``LayoutEditor.row_lines``); None without a dock that keeps
    one."""
    try:
        lines = getattr(getattr(dock, "_fm_layout_editor", None), "row_lines", None)
        shown = lines() if callable(lines) else None
    except Exception:  # noqa: BLE001 - a dock being closed: what is said or done of the panels never fails for it
        return None
    return shown if isinstance(shown, dict) else None


def layer_state(dock, layer_id: str) -> Any:
    """The options of a layer an agent may set, as stored (layers by id); None without the panel or the layer."""
    if dock_problem(dock):
        return None
    props = (getattr(dock, "PROJECT_LAYERS", None) or {}).get(layer_id)
    if not isinstance(props, dict):
        return None
    return {"exploring": {key: value for key, value in (props.get("exploring") or {}).items() if key in EXPLORING_KEYS},
            "filtering": {key: value for key, value in (props.get("filtering") or {}).items() if key in FILTERING_KEYS}}


def restore_layer_state(dock, layer_id: str, part: Dict[str, Any], project=None) -> bool:
    """Put back a part of the options of a layer (``core.agent.panel_options.state_change``) the way set_layer_options
    writes them; False without the panel or layer, or while the affected panel is being edited."""
    if dock_problem(dock):
        return False
    props = (getattr(dock, "PROJECT_LAYERS", None) or {}).get(layer_id)
    layer = _project(project).mapLayer(layer_id)
    if not isinstance(props, dict) or layer is None:
        return False
    allowed = {"exploring": EXPLORING_KEYS, "filtering": FILTERING_KEYS}
    values = {group: {key: value for key, value in entries.items() if key in allowed[group]}
              for group, entries in (part.get("values") or {}).items() if group in allowed}
    keys = [(group, key) for group, entries in values.items() for key in entries]
    removed = [(group, key) for group, key in part.get("absent") or ()
               if key in allowed.get(group, ()) and key in props.get(group, {})]
    if _is_current(dock, layer_id):
        panels = ("filtering",) if all(group == "filtering" for group, _key in keys + removed) else ("exploring", "filtering")
        if _editing_problem(dock, panels):
            return False  # the turn reports this part as left; no option or widget was touched
    for group, entries in values.items():
        props.setdefault(group, {}).update(entries)
    for group, key in removed:
        props[group].pop(key, None)  # an option the turn added
    if keys:  # an empty list would save every option of the layer
        dock.settingLayerVariable.emit(layer, keys)
    if removed:  # out of FilterMate's database and the variables of the layer too
        dock.resettingLayerVariable.emit(layer, removed)
    if _is_current(dock, layer_id):
        if all(group == "filtering" for group, _key in keys + removed):
            # FILTERING alone: its widgets, not a change of layer, which selects on the map when the selection sync
            # of EXPLORING is on (2026-11-29: the undo of a cross filter replaced the selection of its source).
            _sync_widgets(dock, layer, props)
        else:
            _show(dock, layer)
    return True


def export_state(dock) -> Any:
    """The export options of the project an agent may set, under their stored keys; None without the panel."""
    if dock_problem(dock):
        return None
    exporting = _exporting(dock)
    return {key: exporting[key] for key in EXPORT_KEYS.values() if key in exporting}


def restore_export_state(dock, part: Dict[str, Any]) -> bool:
    """Put back a part of the export options (``state_change`` of ``{"EXPORTING": export_state}``) the way
    set_export_options writes them; False while EXPORTING is being edited."""
    if dock_problem(dock):
        return False
    if _editing_problem(dock, ("exporting",)):
        return False
    allowed = set(EXPORT_KEYS.values())
    values = {key: value for key, value in ((part.get("values") or {}).get("EXPORTING") or {}).items() if key in allowed}
    removed = [key for group, key in part.get("absent") or () if group == "EXPORTING" and key in allowed]
    _apply_export(dock, values, removed)
    return True
