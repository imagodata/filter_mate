# -*- coding: utf-8 -*-
"""The one construction of the parameters of a native filter task (FilterEngineTask).

FILTERING builds them after reading its widgets (FilterMateApp.get_task_parameters); a panel builds them from a
choice and settings of its own (``native_filter_parameters``), without the dock and without writing PROJECT_LAYERS.
The dict has the shape of a PROJECT_LAYERS entry (``infos`` / ``exploring`` / ``filtering``) plus the ``task``
section of this run.
"""
import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence

logger = logging.getLogger("FilterMate.NativeFilter")

# A selection expression holds one of these; an expression without any is a display expression (a field).
_COMPARISON_OPERATORS = ('=', '>', '<', '!=', '<>', ' IN ', ' LIKE ', ' ILIKE ', ' IS NULL', ' IS NOT NULL',
                         ' BETWEEN ', ' NOT ', '~')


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
    """The expression when it selects (holds a comparison operator), else ``''`` (a display expression)."""
    if expression and not any(operator in expression.upper() for operator in _COMPARISON_OPERATORS):
        logger.debug(f"task_section: display expression '{expression}' dropped, no comparison operator")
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
