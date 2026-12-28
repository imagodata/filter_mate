# -*- coding: utf-8 -*-
"""The one construction of the parameters of a native filter task (FilterEngineTask).

FILTERING builds them after reading its widgets (FilterMateApp.get_task_parameters); a panel builds them from a
choice and settings of its own (``native_filter_parameters``), without the dock and without writing PROJECT_LAYERS.
The dict has the shape of a PROJECT_LAYERS entry (``infos`` / ``exploring`` / ``filtering``) plus the ``task``
section of this run.
"""
import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence

try:
    from ...filtermate_core.domain.expression_kind import is_filter_expression
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.expression_kind import is_filter_expression

logger = logging.getLogger("FilterMate.NativeFilter")

# Why FilterMateApp.run_native_filter launched no task (its ``native_filter_refusal``); the choice that keeps nothing
# once the edits are saved is choice.REFUSED_KEEPS_NOTHING.
NOT_LAUNCHED_CLOSING = "closing"  # the plugin unloads, or every layer of the project is being removed
NOT_LAUNCHED_BUSY = "busy"  # an operation of the API or a server filter runs
NOT_LAUNCHED_GONE = "gone"  # the source is no longer in the project
NOT_LAUNCHED_EDITS = "edits"  # the dialog of the layers in edit mode was canceled: the user's own choice


def _deduplicated(features: Sequence) -> List:
    """The features, each id once (the first one kept); items without ``id`` kept as they are."""
    kept, seen = [], set()
    for feature in features or ():
        if hasattr(feature, 'id'):
            feature_id = feature.id()
            if feature_id in seen:
                continue
            seen.add(feature_id)
        kept.append(feature)
    return kept


def _feature_ids(features: Sequence) -> List[int]:
    """The valid feature ids (>= 0), for the worker to read the features again (QgsFeature objects are not
    thread-safe)."""
    ids = []
    for feature in features or ():
        try:
            if hasattr(feature, 'id') and callable(feature.id):
                feature_id = feature.id()
                if feature_id is not None and feature_id >= 0:
                    ids.append(feature_id)
        except Exception as e:  # a feature whose C++ object is gone
            logger.warning(f"task_section: could not get the id of a feature: {e}")
    return ids


def selection_expression(expression: Optional[str]) -> str:
    """The expression when it selects, by the rule EXPLORING shares, else ``''`` (a display expression).

    2026-12-27: a list of operators of its own read ``"id" IN(1,2)`` and ``regexp_match(...)`` as displays.
    """
    if expression and not is_filter_expression(expression):
        logger.debug(f"task_section: display expression '{expression}' dropped, it tests nothing")
        return ''
    return expression


def task_section(
    features: Sequence,
    expression: str,
    layers_to_filter: List[Dict],
    *,
    is_selecting: bool,
    options: Mapping,
    session_id: str = "",
    db_file_path: str = "",
    project_uuid: str = "",
    forced_backends: Optional[Mapping] = None,
    history_manager: Any = None,
) -> Dict[str, Any]:
    """The ``task`` section of a filter, unfilter or reset task.

    Args:
        features: The source features chosen (deduplicated by id here).
        expression: The selection expression of the choice; a display expression becomes ``''``.
        layers_to_filter: The ``infos`` of the targets (LayerFilterBuilder.build_layers_to_filter).
        is_selecting: The task selects the source features again after the filter (IS_SELECTING).
        options: The OPTIONS of the project.
        session_id: Session of the materialized views of this client.
        db_file_path: The FilterMate database of the project.
        project_uuid: The project id.
        forced_backends: The backends forced by layer id; no key when None.
        history_manager: Only for an unfilter that reads the history.

    Returns:
        The section, as FilterEngineTask reads it.
    """
    count = len(features) if features else 0
    features = _deduplicated(features)
    if len(features) != count:
        logger.debug(f"task_section: features deduplicated {count} -> {len(features)}")
    section = {
        "features": features,
        "feature_fids": _feature_ids(features),
        "is_selecting": is_selecting,
        "expression": selection_expression(expression),
        "options": options,
        "layers": layers_to_filter,
        "db_file_path": db_file_path,
        "project_uuid": project_uuid,
        "session_id": session_id,
    }
    if history_manager is not None:
        section["history_manager"] = history_manager
    if forced_backends is not None:
        section["forced_backends"] = forced_backends
    return section


def with_features(section: Mapping, features: Sequence) -> Dict[str, Any]:
    """A copy of a ``task`` section with other source features (the choice read again)."""
    features = _deduplicated(features)
    return dict(section, features=features, feature_fids=_feature_ids(features))


def build_filter_task_parameters(
    layer_entry: Mapping,
    task: Dict[str, Any],
    *,
    config_data: Any,
    skip_source_filter: bool,
    forced_backends: Optional[Mapping] = None,
    filtering: Optional[Mapping] = None,
    source_subset: Optional[str] = None,
) -> Dict[str, Any]:
    """The parameters of a task: the PROJECT_LAYERS entry of the source with the ``task`` section of this run.

    Args:
        layer_entry: The PROJECT_LAYERS entry of the source layer (never written).
        task: The section of ``task_section``.
        config_data: The configuration of the plugin (APP.OPTIONS read by the task).
        skip_source_filter: The source is not filtered, its features all count (FILTERING only).
        forced_backends: The backends forced by layer id, at the root where the backends read them.
        filtering: None for FILTERING: the sections stay the live dicts of the entry, as FILTERING has always
            passed them. Settings in the form PROJECT_LAYERS keeps for a panel: every section becomes a copy, the
            settings over the entry's ``filtering``.
        source_subset: The filter the source layer has now (with ``filtering``): ``infos.is_already_subset``.

    Returns:
        The parameters FilterEngineTask receives.
    """
    parameters = dict(layer_entry)
    if filtering is not None:
        parameters["infos"] = dict(layer_entry.get("infos") or {}, is_already_subset=bool(source_subset))
        parameters["exploring"] = dict(layer_entry.get("exploring") or {})
        parameters["filtering"] = dict(layer_entry.get("filtering") or {}, **dict(filtering))
    parameters["task"] = dict(task, config_data=config_data, skip_source_filter=skip_source_filter)
    if forced_backends is not None:
        parameters["forced_backends"] = forced_backends
    return parameters


def _targets(source_layer, layer_ids: Sequence[str], project_layers: Mapping, project) -> List[Dict[str, Any]]:
    """The validated ``infos`` of the targets, auto-filled in copies only (LayerFilterBuilder, nothing written)."""
    try:
        from ...core.services.filter_config_builder import LayerFilterBuilder, LayerFilterConfig
    except (ImportError, ValueError):  # loaded on its own, with the plugin root on the path
        from core.services.filter_config_builder import LayerFilterBuilder, LayerFilterConfig
    builder = LayerFilterBuilder(project_layers, project, LayerFilterConfig(update_project_layers=False))
    return builder.build_layers_to_filter(source_layer, layer_ids=list(layer_ids))


def native_filter_parameters(
    source_layer,
    choice,
    filtering: Mapping,
    *,
    project_layers: Mapping,
    project,
    config_data: Any,
    options: Mapping,
    session_id: str = "",
    db_file_path: str = "",
    project_uuid: str = "",
    forced_backends: Optional[Mapping] = None,
) -> Dict[str, Any]:
    """The parameters of a native filter built without the dock: no current layer, no widget, nothing written.

    The source is filtered on the features of the choice, then the targets of ``filtering`` by its predicates and
    buffer, each combined with the filter the layer has now (FILTERING's rule). Never the « every feature of the
    source » states of FILTERING: an empty choice is not a filter.

    Args:
        source_layer: The source layer (in ``project_layers``).
        choice: A ChoiceReading (adapters/native_filter/choice.read_choice): its features and expression.
        filtering: The settings, in the form PROJECT_LAYERS keeps for FILTERING (``layers_to_filter``,
            ``geometric_predicates``, buffer, combine operators and their ``has_*``; centroids, buffer by expression
            and ``simplify_tolerance`` too).
        project_layers: PROJECT_LAYERS (read only).
        project: The QgsProject of the layers.
        config_data: The configuration of the plugin.
        options: The OPTIONS of the project.
        session_id: Session of the materialized views of this client.
        db_file_path: The FilterMate database of the project.
        project_uuid: The project id.
        forced_backends: The backends forced by layer id.

    Returns:
        The parameters FilterEngineTask receives.

    Raises:
        ValueError: The source is not in PROJECT_LAYERS, or the choice is empty or refused.
    """
    layer_id = source_layer.id()
    if layer_id not in project_layers:
        raise ValueError(f"Layer {layer_id} is not in PROJECT_LAYERS")
    if getattr(choice, "refusal", None):
        raise ValueError(f"Choice refused: {choice.refusal}")
    if getattr(choice, "empty", False) or not (choice.features or choice.expression):
        raise ValueError("Empty choice: nothing to filter by")
    layers = _targets(source_layer, filtering.get("layers_to_filter") or [], project_layers, project)
    task = task_section(choice.features, choice.expression, layers, is_selecting=False, options=options,
                        session_id=session_id, db_file_path=db_file_path, project_uuid=project_uuid,
                        forced_backends=forced_backends)
    return build_filter_task_parameters(
        project_layers[layer_id], task, config_data=config_data, skip_source_filter=False,
        forced_backends=forced_backends, filtering=filtering, source_subset=source_layer.subsetString() or "")
