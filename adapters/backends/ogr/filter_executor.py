"""
OGR Filter Executor

EPIC-1 Phase E4: Backend-specific filter execution for OGR (Shapefile, GeoPackage, etc.).

This module contains OGR-specific methods extracted from filter_task.py:
- build_ogr_filter_from_selection() - Build filter from selection (57 lines)
- execute_ogr_spatial_selection() - Execute spatial selection (159 lines) - DEFERRED
- prepare_ogr_source_geom() - Prepare source geometry for OGR (382 lines) - DEFERRED

Note: execute_ogr_spatial_selection and prepare_ogr_source_geom are deferred because
they have heavy dependencies on self.* instance variables and QGIS processing context.
They need significant refactoring before extraction.

Author: FilterMate Team
Created: January 2026 (EPIC-1 Phase E4)
"""

import logging
import re
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Optional

try:
    from ....filtermate_core.domain.cross_filter import quote_identifier
    from ....filtermate_core.domain.filter_options import BBOX, PREDICATES
    from ....filtermate_core.domain.layer_facts import id_of, layer_features, name_of, provider_key_of, source_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.cross_filter import quote_identifier
    from filtermate_core.domain.filter_options import BBOX, PREDICATES
    from filtermate_core.domain.layer_facts import id_of, layer_features, name_of, provider_key_of, source_of

logger = logging.getLogger('FilterMate.Adapters.Backends.OGR.FilterExecutor')

# =============================================================================
# TEMPORARY LAYER REGISTRY
# Tracks temporary layers created for garbage collection prevention.
# These layers are added to QgsProject with addToLegend=False and must be
# explicitly removed when filtering is complete.
# =============================================================================

_temp_layer_registry_lock = threading.Lock()
_temp_layer_registry = []  # List of layer IDs to clean up


def _log_ogr_phase(name: str, started: float, layer=None, threshold_ms: float = 250.0) -> None:
    """Log ``⏱ <name>`` at INFO when an OGR phase exceeds ``threshold_ms`` (PERF 2026-09-12)."""
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    if elapsed_ms < threshold_ms:
        return
    try:
        label = f" ({name_of(layer)})" if layer is not None else ""
    except (RuntimeError, AttributeError):
        label = ""
    logger.info(f"⏱ {name}: {elapsed_ms:.0f} ms{label}")


def _target_needs_geos_repair(layer) -> bool:
    """True when the target layer holds at least one GEOS-invalid geometry."""
    try:
        from ....core.geometry.geometry_safety import layer_has_invalid_geometries
    except ImportError:
        return True  # keep the historical behaviour (always repair)
    return layer_has_invalid_geometries(layer)


def register_temp_layer(layer_id: str) -> None:
    """
    Register a temporary layer for later cleanup.

    Args:
        layer_id: The QgsMapLayer.id() of the temp layer
    """
    with _temp_layer_registry_lock:
        if layer_id not in _temp_layer_registry:
            _temp_layer_registry.append(layer_id)
            logger.debug(f"[OGR] Registered temp layer for cleanup: {layer_id}")


def cleanup_ogr_temp_layers() -> int:
    """
    Clean up all registered temporary OGR layers.

    This removes layers from the QgsProject that were added with
    addToLegend=False for garbage collection prevention.

    Returns:
        int: Number of layers removed
    """
    from qgis.core import QgsProject

    with _temp_layer_registry_lock:
        if not _temp_layer_registry:
            return 0

        layer_ids = _temp_layer_registry.copy()
        _temp_layer_registry.clear()

    removed_count = 0
    project = QgsProject.instance()

    for layer_id in layer_ids:
        try:
            if project.mapLayer(layer_id) is not None:
                project.removeMapLayer(layer_id)
                removed_count += 1
                logger.debug(f"[OGR] Cleaned up temp layer: {layer_id}")
        except Exception as e:
            logger.warning(f"[OGR] Failed to cleanup temp layer {layer_id}: {e}")

    if removed_count > 0:
        logger.debug(f"[OGR] Cleaned up {removed_count} temporary OGR layers")

    return removed_count


def build_ogr_filter_from_selection(
    layer,
    layer_props: dict,
    selected_fids: list = None,
    distant_geom_expression: str = None
) -> tuple:
    """
    Build filter expression from selected features for OGR layers.

    EPIC-1 Phase E4-S4: Extracted from filter_task.py line 6949 (57 lines)

    Args:
        layer: Layer with selected features
        layer_props: Layer properties dict with keys:
            - primary_key_name: Primary key field name
            - primary_key_is_numeric: Whether PK is numeric
            - layer_schema: Schema name
            - layer_name: Table/layer name
            - layer_geometry_field: Geometry field name
        selected_fids: List of selected feature IDs (optional, reads from layer if None)
        distant_geom_expression: Geometry field expression

    Returns:
        tuple: (filter_expression, full_sql_expression) or (None, None) if no selection
    """
    param_distant_primary_key_name = layer_props["primary_key_name"]
    param_distant_primary_key_is_numeric = layer_props.get(
        "primary_key_is_numeric", True
    )

    # Get selected feature IDs if not provided
    if selected_fids is None:
        try:
            from qgis.core import QgsFeatureRequest
            selected_fids = list(layer.selectedFeatureIds())
        except Exception:
            selected_fids = []

    if not selected_fids:
        return None, None

    # Extract feature IDs from selection
    # CRITICAL FIX: Handle ctid (PostgreSQL internal identifier)
    # ctid is not accessible via feature[field_name], use feature.id() instead
    features_ids = []
    try:
        request = QgsFeatureRequest().setFilterFids(selected_fids)
        for feature in layer_features(layer, request):
            if param_distant_primary_key_name == 'ctid':
                features_ids.append(str(feature.id()))
            else:
                pk_value = feature[param_distant_primary_key_name]
                features_ids.append(str(pk_value))
    except Exception as e:
        logger.warning(f"[OGR] Error extracting feature IDs: {e}")
        # Fallback to fids directly
        features_ids = [str(fid) for fid in selected_fids]

    if len(features_ids) == 0:
        return None, None

    param_expression = '"{pk}" IN ({ids})'.format(
        pk=param_distant_primary_key_name,
        ids=format_ogr_pk_values(features_ids, param_distant_primary_key_is_numeric))
    return build_ogr_filter_from_keys(layer_props, param_expression, distant_geom_expression)


def build_ogr_filter_from_keys(layer_props, param_expression, distant_geom_expression=None):
    """Build the legacy query wrapper without re-reading remote keys by FID."""
    param_distant_primary_key_name = layer_props['primary_key_name']
    param_distant_schema = layer_props.get('layer_schema', '')
    param_distant_table = layer_props['layer_name']
    param_distant_geometry_field = layer_props.get('layer_geometry_field', 'geometry')

    # Build full SELECT expression for manage_layer_subset_strings
    geom_expr = distant_geom_expression or f'"{param_distant_geometry_field}"'

    if param_distant_schema:
        full_expression = (
            f'SELECT "{param_distant_table}"."{param_distant_primary_key_name}", '  # nosec B608
            f'{geom_expr} FROM "{param_distant_schema}"."{param_distant_table}" '
            f'WHERE {param_expression}'
        )
    else:
        # OGR doesn't use schemas
        full_expression = (
            f'SELECT "{param_distant_primary_key_name}", '  # nosec B608
            f'{geom_expr} FROM "{param_distant_table}" '
            f'WHERE {param_expression}'
        )

    return param_expression, full_expression


def format_ogr_pk_values(
    values: list,
    is_numeric: bool = True
) -> str:
    """
    Format primary key values for OGR IN clause.

    EPIC-1 Phase E4-S4: OGR equivalent of PostgreSQL format_pk_values_for_sql

    Args:
        values: List of primary key values
        is_numeric: Whether PK is numeric

    Returns:
        str: Comma-separated values formatted for SQL IN clause
    """
    if not values:
        return ''

    # 2026-10-17: the one formatter of key literals (a non-numeric value in a
    # numeric list is quoted, never written raw).
    try:
        from ....filtermate_core.filter.pk_formatter import format_key_literal
    except ImportError:
        from filtermate_core.filter.pk_formatter import format_key_literal
    return ', '.join(format_key_literal(v, is_numeric) for v in values)


def normalize_column_names_for_ogr(
    expression: str,
    field_names: list
) -> str:
    """
    Normalize column names in expression for OGR layers.

    EPIC-1 Phase E4-S4: OGR equivalent of PostgreSQL function

    OGR/Shapefile field names are case-insensitive but often stored
    in uppercase. This ensures proper matching.

    Args:
        expression: SQL expression string
        field_names: List of actual field names from the layer

    Returns:
        str: Expression with corrected column names
    """
    if not expression or not field_names:
        return expression

    result_expression = expression

    # Build case-insensitive lookup map: uppercase → actual name
    field_lookup = {name.upper(): name for name in field_names}

    # Find all quoted column names in expression
    quoted_cols = re.findall(r'"([^"]+)"', result_expression)

    for col_name in quoted_cols:
        # Skip if column exists with exact case
        if col_name in field_names:
            continue

        # Check for case-insensitive match
        col_upper = col_name.upper()
        if col_upper in field_lookup:
            correct_name = field_lookup[col_upper]
            result_expression = result_expression.replace(
                f'"{col_name}"',
                f'"{correct_name}"'
            )
            logger.debug(f"OGR column case fix: \"{col_name}\" → \"{correct_name}\"")

    return result_expression


def build_ogr_simple_filter(
    primary_key_name: str,
    feature_ids: list,
    is_numeric: bool = True
) -> str:
    """
    Build simple OGR filter for primary key IN clause.

    EPIC-1 Phase E4-S4: Utility for OGR subset strings

    Args:
        primary_key_name: Primary key field name
        feature_ids: List of feature IDs to include
        is_numeric: Whether PK is numeric

    Returns:
        str: OGR filter expression
    """
    if not feature_ids:
        return ""

    formatted_ids = format_ogr_pk_values(feature_ids, is_numeric)
    return f'{quote_identifier(primary_key_name)} IN ({formatted_ids})'


def apply_ogr_subset(
    layer,
    subset_string: str,
    queue_subset_func=None
) -> bool:
    """
    Apply subset string to OGR layer with thread safety.

    EPIC-1 Phase E4-S4: Thread-safe OGR subset application

    Args:
        layer: QGIS vector layer
        subset_string: SQL subset string
        queue_subset_func: Function to queue subset for main thread

    Returns:
        bool: True if successful
    """
    try:
        from ....filtermate_core.domain.source_capability import classify_layer
    except ImportError:
        from filtermate_core.domain.source_capability import classify_layer
    if classify_layer(layer).requires_server_translation:
        from ...qgis.server_filter_translation import apply_server_subset, prepare_server_subset
        prepare_server_subset(layer, subset_string)
        if queue_subset_func:
            queue_subset_func(layer, subset_string)
            return True
        return apply_server_subset(layer, subset_string)
    if queue_subset_func:
        # Thread-safe: queue for main thread application
        queue_subset_func(layer, subset_string)
        return True
    else:
        # Direct application (only safe from main thread)
        try:
            return layer.setSubsetString(subset_string)
        except Exception as e:
            logger.error(f"[OGR] Failed to apply OGR subset: {e}")
            return False


def combine_ogr_filters(
    existing_filter: str,
    new_filter: str,
    combine_operator: str = "AND"
) -> str:
    """
    Combine two OGR filters with a logical operator.

    EPIC-1 Phase E4-S4: Utility for combining OGR filters

    Args:
        existing_filter: Existing filter expression
        new_filter: New filter to combine
        combine_operator: "AND", "OR", or "NOT"

    Returns:
        str: Combined filter expression
    """
    if not existing_filter:
        return new_filter
    if not new_filter:
        return existing_filter

    if combine_operator.upper() == "NOT":
        return f"({existing_filter}) AND NOT ({new_filter})"
    else:
        return f"({existing_filter}) {combine_operator.upper()} ({new_filter})"


# =============================================================================
# EPIC-1 Phase E4-S8: OGR Reset and Unfilter Actions
# Parity with PostgreSQL and Spatialite backends
# =============================================================================

def execute_reset_action_ogr(
    layer,
    queue_subset_func=None,
    cleanup_temp_layers: bool = True
) -> bool:
    """
    Execute reset action for OGR backend.

    Clears the filter on a layer and optionally cleans up temporary layers.
    Provides parity with execute_reset_action_postgresql and _reset_action_spatialite.

    Args:
        layer: QgsVectorLayer to reset
        queue_subset_func: Function to queue subset string for main thread
        cleanup_temp_layers: Whether to cleanup temporary OGR layers

    Returns:
        bool: True if successful
    """
    try:
        # Cleanup temporary layers if requested
        if cleanup_temp_layers:
            cleaned = cleanup_ogr_temp_layers()
            if cleaned > 0:
                logger.debug(f"[OGR] Reset: Cleaned up {cleaned} temporary OGR layers")

        # Clear the subset string
        if queue_subset_func:
            # Thread-safe: queue for main thread application
            queue_subset_func(layer, '')
            logger.debug(f"[OGR] Reset: Queued empty subset for {name_of(layer)}")
        else:
            # Direct application (only safe from main thread)
            layer.setSubsetString('')
            logger.debug(f"[OGR] Reset: Applied empty subset directly for {name_of(layer)}")

        logger.debug(f"[OGR] OGR Reset completed for layer: {name_of(layer)}")
        return True

    except Exception as e:
        logger.error(f"[OGR] Failed to execute OGR reset: {e}")
        return False


def execute_unfilter_action_ogr(
    layer,
    previous_subset: str = None,
    queue_subset_func=None
) -> bool:
    """
    Execute unfilter action for OGR backend (restore previous filter state).

    Restores the previous filter state or clears the filter if no previous state.
    Provides parity with execute_unfilter_action_postgresql and _unfilter_action_spatialite.

    Note: For OGR layers, history is managed by the HistoryService/UndoRedoHandler.
    This function just applies the provided previous_subset string.

    Args:
        layer: QgsVectorLayer to unfilter
        previous_subset: Previous subset string to restore (empty string clears filter)
        queue_subset_func: Function to queue subset string for main thread

    Returns:
        bool: True if successful
    """
    try:
        # Determine what subset to apply
        subset_to_apply = previous_subset if previous_subset else ''

        if queue_subset_func:
            # Thread-safe: queue for main thread application
            queue_subset_func(layer, subset_to_apply)
            logger.debug(
                f"Unfilter: Queued {'previous' if previous_subset else 'empty'} "
                f"subset for {name_of(layer)}"
            )
        else:
            # Direct application (only safe from main thread)
            layer.setSubsetString(subset_to_apply)
            logger.debug(
                f"Unfilter: Applied {'previous' if previous_subset else 'empty'} "
                f"subset directly for {name_of(layer)}"
            )

        if previous_subset:
            logger.debug(f"[OGR] OGR Unfilter: Restored previous state for {name_of(layer)}")
        else:
            logger.debug(f"[OGR] OGR Unfilter: Cleared filter for {name_of(layer)} (no previous state)")

        return True

    except Exception as e:
        logger.error(f"[OGR] Failed to execute OGR unfilter: {e}")
        return False


# =============================================================================
# EPIC-1 Phase E4-S7: OGR Source Geometry Preparation
# =============================================================================


@dataclass
class OGRSourceContext:
    """
    Context object for OGR source geometry preparation.

    EPIC-1 Phase E4-S7: Encapsulates all parameters needed for prepare_ogr_source_geom()
    to enable extraction from filter_task.py with minimal coupling.

    This replaces the many self.* references with a clean data structure.
    """
    # Source layer reference
    source_layer: Any = None  # QgsVectorLayer

    # Task parameters
    task_parameters: dict = field(default_factory=dict)

    # Field expression info: tuple (is_field_expr, field_name) or None
    is_field_expression: Optional[tuple] = None

    # Filter expression (from execute_source_layer_filtering)
    expression: Optional[str] = None

    # New subset string
    param_source_new_subset: Optional[str] = None

    # Reprojection settings
    has_to_reproject_source_layer: bool = False
    source_layer_crs_authid: Optional[str] = None

    # Centroid optimization
    param_use_centroids_source_layer: bool = False

    # Spatialite fallback mode (for buffer handling)
    spatialite_fallback_mode: bool = False

    # Buffer parameter (None = no buffer, float/QgsProperty = buffer distance)
    buffer_distance: Any = None

    # Helper method callbacks (dependency injection)
    copy_filtered_layer_to_memory: Optional[Callable] = None
    copy_selected_features_to_memory: Optional[Callable] = None
    create_memory_layer_from_features: Optional[Callable] = None
    reproject_layer: Optional[Callable] = None
    convert_layer_to_centroids: Optional[Callable] = None
    get_buffer_distance_parameter: Optional[Callable] = None
    feedback: Any = None


def validate_task_features(
    task_features: list,
    layer: Any = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    unread: Optional[list] = None
) -> tuple:
    """
    Validate QgsFeature objects from task parameters.

    EPIC-1 Phase E4-S7: Extracted validation logic from prepare_ogr_source_geom().
    Handles thread-safety issues where QgsFeature objects become invalid.

    v4.2.8: Added cancel_check parameter for cancellation support.

    Args:
        task_features: List of QgsFeature objects or feature-like objects
        layer: Source layer for FID recovery fallback
        cancel_check: Optional callback to check for cancellation (v4.2.8)
        unread: Receives the features that could not be read (2026-12-27),
            those without geometry left aside

    Returns:
        tuple: (valid_features: list, invalid_count: int, recovered_via_fids: bool)
    """
    valid_features = []
    invalid_count = 0
    recovered_via_fids = False
    cancel_check_interval = 100  # v4.2.8: Check every 100 features

    for i, f in enumerate(task_features):
        # v4.2.8: Periodic cancellation check
        if cancel_check and i > 0 and i % cancel_check_interval == 0:
            if cancel_check():
                logger.info(f"[OGR] Feature validation canceled at {i}/{len(task_features)} features")
                break

        try:
            if f is None or f == "":
                continue
            if hasattr(f, 'hasGeometry') and hasattr(f, 'geometry'):
                if f.hasGeometry():
                    geom = f.geometry()
                    if geom is not None and not geom.isEmpty():
                        valid_features.append(f)
                    else:
                        invalid_count += 1
                        logger.debug("[OGR]   Skipping feature with empty geometry")
                else:
                    invalid_count += 1
                    logger.debug("[OGR]   Skipping feature without geometry")
            elif f:
                # Non-QgsFeature truthy value (e.g., feature ID)
                valid_features.append(f)
        except (RuntimeError, AttributeError) as e:
            invalid_count += 1
            if unread is not None:
                unread.append(f)
            logger.warning(f"[OGR]   ⚠️ Feature access error (thread-safety issue?): {e}")

    return valid_features, invalid_count, recovered_via_fids


def recover_features_from_fids(
    layer: Any,
    feature_fids: list,
    task_parameters=None,
    feedback=None,
) -> list:
    """
    Recover features using FIDs when QgsFeature objects are invalid.

    EPIC-1 Phase E4-S7: FID recovery logic for thread-safety issues.

    Args:
        layer: Source layer to fetch features from
        feature_fids: List of feature IDs

    Returns:
        list: Recovered features or empty list
    """
    if not feature_fids or not layer:
        return []

    remote = False
    try:
        try:
            from ...qgis.source_capability_probe import capability_for_layer
            capability = capability_for_layer(layer)
            remote = bool(capability and capability.is_remote_service)
        except ImportError:
            from filtermate_core.domain.source_capability import classify_layer
            remote = classify_layer(layer).is_remote_service
        if remote:
            copied = copy_remote_source(layer, task_parameters, feedback, selected_fids=feature_fids)
            return list(layer_features(copied))
        from ..source_refusal import ids_may_change, own_reading
        if ids_may_change(layer):
            return []
        from qgis.core import QgsFeatureRequest
        request = QgsFeatureRequest().setFilterFids(feature_fids)
        recovered_features = list(layer_features(own_reading(layer), request))
        if recovered_features:
            logger.debug(f"[OGR]   ✓ Recovered {len(recovered_features)} features using FIDs")
        return recovered_features
    except Exception as e:
        if remote:
            raise
        logger.error(f"[OGR]   ❌ FID recovery failed: {e}")
        return []


def determine_source_mode(
    context: OGRSourceContext
) -> tuple:
    """
    Determine which mode to use for OGR source geometry preparation.

    EPIC-1 Phase E4-S7: Mode detection logic extracted for clarity.

    Args:
        context: OGRSourceContext with all parameters

    Returns:
        tuple: (mode: str, features_or_none)
        Modes: "TASK_PARAMS", "SUBSET", "SELECTION", "FIELD_BASED", "EXPRESSION_FALLBACK", "DIRECT"

    Raises:
        SourceSelectionError: None of the selected features can be read, or
            has a geometry (2026-12-27): never every feature of the layer in
            their place.
    """
    layer = context.source_layer
    if not layer:
        return "INVALID", None

    has_subset = bool(layer.subsetString())
    has_selection = layer.selectedFeatureCount() > 0

    # Check field-based mode
    is_field_based = (
        context.is_field_expression is not None and
        isinstance(context.is_field_expression, tuple) and
        len(context.is_field_expression) >= 2 and
        context.is_field_expression[0] is True
    )

    # Check task features
    task_features_raw = context.task_parameters.get("task", {}).get("features", [])
    unread = []
    valid_features, invalid_count, _ = validate_task_features(task_features_raw, layer, unread=unread)
    unread_count = len(unread)
    feature_fids = context.task_parameters.get("task", {}).get("feature_fids", [])
    if not feature_fids:
        feature_fids = context.task_parameters.get("feature_fids", [])

    # FID recovery if all features invalid
    if len(valid_features) == 0 and len(task_features_raw) > 0 and invalid_count > 0:
        valid_features = recover_features_from_fids(layer, feature_fids, context.task_parameters, context.feedback)
        if not valid_features:
            from ..source_refusal import source_selection_refusal
            raise source_selection_refusal(name_of(layer), unreadable=True)
        unread_count = len(unread) and max(0, len(feature_fids) - len(valid_features))
    elif unread:
        # 2026-12-28: some of them only: read again too
        from ..source_refusal import unread_feature_ids
        again = recover_features_from_fids(layer, unread_feature_ids(task_features_raw, feature_fids),
                                           context.task_parameters, context.feedback)
        valid_features = valid_features + again
        unread_count = max(0, len(unread) - len(again))

    note_result = getattr(context.feedback, '_note_result', None)
    if unread_count and note_result is not None:
        from ..source_refusal import unread_features_warning
        note_result(unread_features_warning(name_of(layer), unread_count), warn=True)

    # Determine mode
    if valid_features and len(valid_features) > 0:
        return "TASK_PARAMS", valid_features
    elif has_subset or (has_selection and not is_field_based):
        if has_selection and not has_subset:
            return "SELECTION", None
        return "SUBSET", None
    elif is_field_based:
        return "FIELD_BASED", None
    elif context.expression and context.expression.strip():
        return "EXPRESSION_FALLBACK", context.expression
    elif context.param_source_new_subset and context.param_source_new_subset.strip():
        return "EXPRESSION_FALLBACK", context.param_source_new_subset
    else:
        return "DIRECT", None


def _distance_of(buffer_distance: Any, context: Any) -> Any:
    """The value of a QgsProperty; on the main thread when its expression looks into a memory layer of the project."""
    from ...qgis.main_thread_reads import needs_main_thread, on_main_thread
    if needs_main_thread(buffer_distance.expressionString()):
        return on_main_thread(buffer_distance.value, context, 0)
    return buffer_distance.value(context, 0)


def _in_metres(authid: str) -> bool:
    """Whether the CRS ``authid`` names is valid and measures in metres (core/geometry/crs_utils.is_metric_crs)."""
    try:
        from qgis.core import QgsCoordinateReferenceSystem
        try:
            from ....core.geometry.crs_utils import is_metric_crs
        except ImportError:  # loaded outside the plugin package (unit tests)
            from core.geometry.crs_utils import is_metric_crs
        crs = QgsCoordinateReferenceSystem(str(authid))
        return crs.isValid() and not crs.isGeographic() and is_metric_crs(crs)
    except Exception:  # nosec B110 - unknown: EPSG:3857 as before
        return False


def _keeps_task_metric_crs(context: OGRSourceContext) -> bool:
    """The task chose a CRS in metres to reproject the source to (``configure_metric_crs``): its buffer is drawn there."""
    chosen = context.source_layer_crs_authid if context.has_to_reproject_source_layer else None
    return bool(chosen) and _in_metres(chosen)


def validate_ogr_result_layer(layer: Any) -> tuple:
    """
    Validate the final OGR source layer before storing.

    EPIC-1 Phase E4-S7: Result validation logic extracted.

    Args:
        layer: Processed layer to validate

    Returns:
        tuple: (is_valid: bool, error_message: str or None)
    """
    if layer is None:
        return False, "Final layer is None"

    if not layer.isValid():
        return False, "Final layer is not valid"

    feature_count = layer.featureCount()
    if feature_count is None or feature_count == 0:
        return False, "Final layer has no features"

    # Check for at least one valid geometry
    has_valid_geom = False
    invalid_reason = "unknown"

    try:
        from ....core.geometry.geometry_safety import validate_geometry
    except ImportError:
        # Fallback validation
        def validate_geometry(geom):
            return geom is not None and not geom.isNull() and not geom.isEmpty()

    for feature in layer_features(layer):
        geom = feature.geometry()
        if validate_geometry(geom):
            has_valid_geom = True
            break
        else:
            if geom is None:
                invalid_reason = "geometry is None"
            elif geom.isNull():
                invalid_reason = "geometry is Null"
            elif geom.isEmpty():
                invalid_reason = "geometry is Empty"
            else:
                wkb_type = geom.wkbType()
                invalid_reason = f"wkbType={wkb_type} (Unknown or NoGeometry)"

    if not has_valid_geom:
        return False, f"No valid geometries (reason: {invalid_reason})"

    return True, None


def prepare_ogr_source_geom(
    context: OGRSourceContext
) -> Any:
    """
    Prepare OGR source geometry with optional reprojection and buffering.

    EPIC-1 Phase E4-S7: Extracted from filter_task.py (382 lines → callable function)

    Uses OGRSourceContext to decouple from FilterEngineTask instance.
    Helper methods are injected via context callbacks.

    Process:
    1. Determine source mode (task_params, subset, selection, field-based, direct)
    2. Copy layer to memory if needed
    3. Reproject if needed
    4. Apply centroid optimization if enabled
    5. Validate result

    Args:
        context: OGRSourceContext with all required parameters and callbacks

    Returns:
        QgsVectorLayer or None: Prepared source geometry layer

    Raises:
        SourceSelectionError: The source selection keeps no feature or
            cannot be read (adapters/backends/source_refusal.py).
    """
    from qgis.core import QgsMessageLog, Qgis, QgsExpressionContext
    try:
        from qgis.core import QgsProperty
    except ImportError:
        QgsProperty = None

    from ..source_refusal import own_layer, own_reading

    layer = context.source_layer

    if not layer:
        logger.error("[OGR] prepare_ogr_source_geom: source_layer is None")
        return None

    # Step 0: Determine mode and prepare layer
    mode, mode_data = determine_source_mode(context)

    try:
        from ...qgis.source_capability_probe import capability_for_layer
        capability = capability_for_layer(layer)
        remote_source = bool(capability and capability.is_remote_service)
    except ImportError:  # unit harness without QGIS adapter packages
        from filtermate_core.domain.source_capability import classify_layer
        remote_source = classify_layer(layer).is_remote_service
    if remote_source:
        from ...qgis.remote_materializer import is_partial_source
        if is_partial_source(layer):
            raise ValueError(_remote_message('incomplete_source'))
        fids = None
        if mode == 'TASK_PARAMS':
            from ...qgis.remote_materializer import materialization_limits
            if len(mode_data) > materialization_limits(context.task_parameters).max_features:
                raise ValueError(_remote_message('incomplete_source'))
            if all(hasattr(feature, 'geometry') and hasattr(feature, 'id') for feature in mode_data):
                layer = _memory_source(layer, mode_data)
            else:
                raise ValueError(_remote_message('unverified_filter'))
        elif mode not in ('SELECTION',):
            fids = []
        if mode != 'TASK_PARAMS':
            layer = copy_remote_source(
                layer, context.task_parameters, context.feedback, selected_fids=fids,
                expression=mode_data if mode == 'EXPRESSION_FALLBACK' else None)
        context.task_parameters.setdefault('task', {})['_bounded_remote_source_features'] = layer._filtermate_raw_features
        mode = 'REMOTE_COPY'

    logger.debug(f"[OGR] === prepare_ogr_source_geom ({mode} MODE) ===")
    logger.info(f"[OGR]   Source layer: {name_of(layer)}")
    logger.info(f"[OGR]   Feature count: {layer.featureCount()}")

    if mode == "INVALID":
        logger.error("[OGR]   Mode is INVALID, returning None")
        return None

    elif mode == "TASK_PARAMS":
        valid_features = mode_data
        logger.info(f"[OGR]   Using {len(valid_features)} features from task_parameters")

        if context.create_memory_layer_from_features:
            layer = context.create_memory_layer_from_features(
                valid_features, layer.crs(), "source_from_task"
            )
            if layer:
                logger.debug(f"[OGR]   ✓ Memory layer created with {layer.featureCount()} features")  # nosec B608
            else:
                logger.error("[OGR]   ✗ Failed to create memory layer")  # nosec B608
                layer = context.source_layer

    elif mode == "SELECTION":
        logger.info("[OGR]   Copying selected features to memory")  # nosec B608
        if context.copy_selected_features_to_memory:
            layer = context.copy_selected_features_to_memory(own_reading(layer), "source_selection")

    elif mode == "SUBSET":
        logger.info("[OGR]   Copying filtered layer to memory")
        if context.copy_filtered_layer_to_memory:
            layer = context.copy_filtered_layer_to_memory(own_reading(layer), "source_filtered")

    elif mode == "FIELD_BASED":
        logger.info("[OGR]   Field-based mode: using all filtered features")
        if context.copy_filtered_layer_to_memory:
            layer = context.copy_filtered_layer_to_memory(own_reading(layer), "source_field_based")

    elif mode == "EXPRESSION_FALLBACK":
        filter_to_use = mode_data
        logger.info(f"[OGR]   Expression fallback: '{filter_to_use[:80]}...'")

        # 2026-11-12: an expression that keeps nothing, or cannot be read, is
        # refused; the layer used to stay whole (every source feature filtered
        # the targets while the source showed none).
        from qgis.core import QgsExpression
        from ..source_refusal import SOURCE_CONTEXT_KEY, read_features, selection_request, source_selection_refusal
        expr = QgsExpression(filter_to_use)
        if expr.hasParserError():
            logger.error(f"[OGR]   Expression parse error: {expr.parserErrorString()}")
            raise source_selection_refusal(name_of(layer), unreadable=True)
        try:
            # the layer's variables: the QGIS text of a native subset may read @variables
            # (``layer`` is the source layer itself here, read on the main thread when the task was created)
            request = selection_request(expr, layer, (context.task_parameters or {}).get(SOURCE_CONTEXT_KEY))
            filtered_features = list(read_features(layer, request))
        except Exception as e:
            logger.error(f"[OGR]   Expression filtering failed: {e}")
            raise source_selection_refusal(name_of(layer), unreadable=True) from e
        if not filtered_features:
            raise source_selection_refusal(name_of(layer))
        if context.create_memory_layer_from_features:
            layer = context.create_memory_layer_from_features(
                filtered_features, layer.crs(), "source_expr_filtered"
            )
            if layer:
                logger.info(f"[OGR]   ✓ Filtered to {layer.featureCount()} features")
        else:
            logger.error("[OGR]   ✗ No memory layer for the features of the expression")
            return None

    elif mode == "DIRECT":
        logger.info("[OGR]   Direct mode: using source layer as-is")
        QgsMessageLog.logMessage(
            f"OGR DIRECT MODE: Using {layer.featureCount()} features",
            "FilterMate", Qgis.MessageLevel.Warning
        )

    if layer:
        layer = own_layer(layer)  # what follows is done by QGIS: not in a memory layer of the project

    # Step 1: Handle buffer CRS check
    buffer_distance = context.buffer_distance
    if context.get_buffer_distance_parameter:
        buffer_distance = context.get_buffer_distance_parameter()

    if buffer_distance is not None and layer:
        crs = layer.crs()
        is_geographic = crs.isGeographic()

        eval_distance = buffer_distance
        if QgsProperty and isinstance(buffer_distance, QgsProperty):
            # PERF 2026-09-12: only the first feature is needed to evaluate the
            # data-defined distance; do not materialise the whole layer.
            from qgis.core import QgsFeatureRequest
            iterator = layer_features(layer, QgsFeatureRequest().setLimit(1))
            first_feature = next(iter(iterator), None)
            try:
                iterator.close()  # release the provider cursor right away
            except (AttributeError, RuntimeError):
                pass
            if first_feature is not None:
                ctx = QgsExpressionContext()
                ctx.setFeature(first_feature)
                eval_distance = _distance_of(buffer_distance, ctx)

        # 2026-12-18: the metric CRS the task chose (``configure_metric_crs``, the UTM zone of the source) is kept: the
        # GeoPackage and SpatiaLite filters draw the distance in it, and the numbers said before Filter too. EPSG:3857
        # drew 150 m as 121 m at 36° N, so a Shapefile was filtered with a smaller buffer than a GeoPackage.
        if _keeps_task_metric_crs(context):
            pass
        elif is_geographic and eval_distance and float(eval_distance) > 1:
            logger.warning(
                f"⚠️ Geographic CRS ({crs.authid()}) with buffer {eval_distance}. "
                "Auto-reprojecting to EPSG:3857."
            )
            context.has_to_reproject_source_layer = True
            context.source_layer_crs_authid = 'EPSG:3857'

    # Step 2: Reproject if needed
    if context.has_to_reproject_source_layer and context.reproject_layer:
        layer = context.reproject_layer(layer, context.source_layer_crs_authid)

    # Step 3: Validate result
    is_valid, error_msg = validate_ogr_result_layer(layer)
    if not is_valid:
        logger.error(f"[OGR] prepare_ogr_source_geom: {error_msg}")
        QgsMessageLog.logMessage(
            f"OGR source preparation FAILED: {error_msg}",
            "FilterMate", Qgis.MessageLevel.Critical
        )
        return None

    # Step 4: Centroid optimization
    # ORDER OF APPLICATION: Applied after reprojection (Step 2), before validation (Step 5)
    # This creates a new memory layer with Point geometries from centroids
    if context.param_use_centroids_source_layer:
        if context.convert_layer_to_centroids:
            logger.info("[OGR]   Applying centroid optimization")
            centroid_layer = context.convert_layer_to_centroids(layer)
            if centroid_layer and centroid_layer.isValid() and centroid_layer.featureCount() > 0:
                layer = centroid_layer
                logger.info(f"[OGR]   ✓ Converted to centroids: {layer.featureCount()} points")
            else:
                logger.warning("[OGR]   ⚠️ Centroid conversion failed - using original geometries")
        else:
            # v4.1.3: Warn if centroid requested but callback not provided
            logger.warning("[OGR]   ⚠️ Centroid optimization requested but convert_layer_to_centroids callback not provided!")
            from qgis.core import QgsMessageLog, Qgis
            QgsMessageLog.logMessage(
                "⚠️ Centroid optimization was requested but is not available for this layer type. "
                "Using full geometries instead.",
                "FilterMate", Qgis.MessageLevel.Warning
            )

    # Step 5: the memory layer is NOT added to the project (2026-10-17). It was,
    # "to prevent its garbage collection", from the worker thread (the project's
    # layersAdded / willBeRemoved signals fired there). A layer created in Python
    # lives as long as a reference to it: the task keeps the one returned here
    # (ogr_source_geom), and Processing takes layer objects, in a project or not.
    if layer and layer.isValid() and provider_key_of(layer) == 'memory':
        # PERF 2026-09-12: marker read by FilterMate's layersAdded/WillBeRemoved
        # handlers so this scratch layer never triggers a layer-management task
        layer.setCustomProperty('filterMate/internal_temp', True)

    return layer


# =============================================================================
# EPIC-1 Phase E4-S7b: OGR Spatial Selection Execution
# =============================================================================

@dataclass
class OGRSpatialSelectionContext:
    """
    Context object for OGR spatial selection execution.

    EPIC-1 Phase E4-S7b: Encapsulates parameters for _execute_ogr_spatial_selection()
    """
    # Source geometry layer (prepared by prepare_ogr_source_geom)
    ogr_source_geom: Any = None

    # Predicates dict: {predicate_enum: True, ...}
    current_predicates: dict = field(default_factory=dict)

    # Combine operator settings
    has_combine_operator: bool = False
    param_other_layers_combine_operator: str = "AND"

    # Callback for spatial index verification
    verify_and_create_spatial_index: Optional[Callable] = None

    # Remote work uses the same cancellation and configuration as the task.
    feedback: Any = None
    task_parameters: dict = field(default_factory=dict)
    buffer_value: Any = None
    buffer_expression: Optional[str] = None
    use_centroids: bool = False
    primary_key_name: Optional[str] = None


def _remote_message(reason):
    """Translated, credential-free explanation of an incomplete remote read."""
    from qgis.PyQt.QtCore import QCoreApplication
    messages = {
        'feature_limit': QCoreApplication.translate(
            'RemoteMaterializer', 'Partial result: the remote feature limit was reached.'),
        'timeout': QCoreApplication.translate(
            'RemoteMaterializer', 'Partial result: the remote time limit was reached.'),
        'cancelled': QCoreApplication.translate(
            'RemoteMaterializer', 'Remote filtering was cancelled; the previous filter is kept.'),
        'key_limit': QCoreApplication.translate(
            'RemoteMaterializer', 'More than 500 keys would be sent to the service; narrow the selection or use a local copy.'),
        'no_stable_key': QCoreApplication.translate(
            'RemoteMaterializer', 'The service has no stable key; use a local copy.'),
        'extent_source': QCoreApplication.translate(
            'RemoteMaterializer',
            'This web service layer was cut by the extent of a source: its filter keeps features outside that '
            'source. Select the features to use, or unfilter it, before using it as a source.'),
        'unbounded_source': QCoreApplication.translate(
            'RemoteMaterializer', 'Select or filter the remote source before spatial filtering.'),
        'unverified_filter': QCoreApplication.translate(
            'RemoteMaterializer', 'The service filter cannot be proved complete. Select source features or use a local copy.'),
        'incomplete_source': QCoreApplication.translate(
            'RemoteMaterializer', 'The remote source copy is incomplete; the previous filter is kept.'),
        'partial_empty': QCoreApplication.translate(
            'RemoteMaterializer', 'Partial result: no matching feature was confirmed before the limit; the previous filter is kept.'),
        'disjoint_partial': QCoreApplication.translate(
            'RemoteMaterializer', 'The intersecting remote copy is incomplete; a disjoint filter cannot be computed safely.'),
        'mixed_disjoint': QCoreApplication.translate(
            'RemoteMaterializer', 'Disjoint combined with another predicate requires a local copy of the remote target.'),
        'invalid_geometry': QCoreApplication.translate(
            'RemoteMaterializer', 'The remote spatial predicate could not be evaluated; the previous filter is kept.'),
        # Not a refusal: what is said of a service cut by the extent of the source (cut_by_extent).
        'by_extent': QCoreApplication.translate(
            'RemoteMaterializer',
            'Cut by the extent of the source: the matching features of this web service cannot be listed (too '
            'many for one request, or no stable key). Features inside that extent may lie outside the source itself.'),
        # The same cut where the service refused the keys it was sent (extent_fallback): their address was too long.
        'by_extent_refused': QCoreApplication.translate(
            'RemoteMaterializer',
            'Cut by the extent of the source: the web service refused the list of its matching features (most '
            'often a request too long for it). Features inside that extent may lie outside the source itself.'),
        # The same cut where no read can be checked (QGIS before 3.26, or before 3.36 under Python 3.12).
        'by_extent_unverified': QCoreApplication.translate(
            'RemoteMaterializer',
            'Cut by the extent of the source: this version of QGIS cannot check the answers of a web service, so '
            'its matching features are not listed. Features inside that extent may lie outside the source itself.'),
    }
    return messages.get(reason, QCoreApplication.translate(
        'RemoteMaterializer',
        'The remote copy could not be read or filtered; the previous filter is kept.'))


def copy_remote_source(layer, params=None, feedback=None, selected_fids=None, expression=None):
    """Copy only selected or filtered remote source rows into a bounded scratch layer.

    An incomplete source is refused: its missing geometries could change an
    exact union predicate, in particular Contains, Within and Disjoint.
    """
    from qgis.core import QgsFeatureRequest
    from ...qgis.remote_materializer import (
        bounded_source_layer, materialization_limits, read_bounded_features, require_worker,
        supports_materialization,
        is_partial_source,
    )
    require_worker()
    started = time.monotonic()
    if feedback is not None and feedback.isCanceled():
        raise ValueError(_remote_message('cancelled'))
    if not supports_materialization(layer):
        raise ValueError(_remote_message('unverified_filter'))
    if selected_fids is None:
        # Match determine_source_mode: a filtered source wins over a stale
        # highlighted selection, unless selection mode was explicitly chosen.
        fids = [] if layer.subsetString() else list(layer.selectedFeatureIds())
    else:
        fids = list(selected_fids)
    if not fids and not layer.subsetString():
        raise ValueError(_remote_message('unbounded_source'))
    if is_partial_source(layer):
        raise ValueError(_remote_message('incomplete_source'))
    from ...qgis.remote_materializer import is_extent_source
    if not fids and is_extent_source(layer):
        # Its filter is a cut by extent: features beside the source that cut it are kept. A selection is exact.
        raise ValueError(_remote_message('extent_source'))
    request = QgsFeatureRequest()
    if fids:
        request.setFilterFids(fids)
    if expression:
        # The caller's expression remains an exact local check as well.
        from ...qgis.remote_materializer import _local_predicate
        matches = _local_predicate(expression, layer.fields())
    else:
        def matches(feature):
            return True
    features = []
    received_fids = set()

    def consume(feature):
        received_fids.add(feature.id())
        if matches(feature):
            features.append(feature)
        return False  # internal source copies never send their keys to a service

    limits = materialization_limits(params)
    reader = layer if fids else None
    source_factory = None if fids else lambda: bounded_source_layer(layer, limits)
    remaining = limits.timeout_seconds - (time.monotonic() - started)
    if remaining <= 0:
        raise ValueError(_remote_message('timeout') + ' ' + _remote_message('incomplete_source'))
    limits = replace(limits, timeout_seconds=remaining)
    outcome = read_bounded_features(reader, request, limits, feedback,
                                    consume, lambda feature: feature.id(), source_uri=layer.source(),
                                    source_factory=source_factory, provider_key=layer.dataProvider().name().lower())
    if not outcome.complete:
        raise ValueError(_remote_message(outcome.reason) + ' ' + _remote_message('incomplete_source'))
    if fids and received_fids != set(fids):
        raise ValueError(_remote_message('incomplete_source'))
    return _memory_source(layer, features)


def _provider_call(layer, method, *args):
    """Call a provider method of a layer created in a worker thread.

    PyQt invalidates the wrapper of a C++-created QObject from a destroyed() notification queued to
    the main thread and keyed by address: a provider created where a deleted object lived can lose its
    fresh wrapper while alive ("wrapped C/C++ object ... has been deleted", #207). sip checks the
    wrapper before the call, so the method did not run; the layer hands a usable wrapper again.
    """
    for attempt in range(3):
        try:
            return getattr(layer.dataProvider(), method)(*args)
        except RuntimeError:
            if attempt == 2:
                raise


def _memory_source(layer, features):
    """Copy already bounded source rows without a provider re-read."""
    from qgis.core import QgsFeature, QgsVectorLayer, QgsWkbTypes
    memory = QgsVectorLayer(QgsWkbTypes.displayString(layer.wkbType()), 'filtermate_remote_source', 'memory')
    memory.setCrs(layer.crs())
    _provider_call(memory, 'addAttributes', list(layer.fields()))
    memory.updateFields()
    raw = tuple(QgsFeature(feature) for feature in features)
    added, _ = _provider_call(memory, 'addFeatures', [QgsFeature(feature) for feature in raw])
    if not added:
        raise ValueError(_remote_message('read_error'))
    memory.updateExtents()
    memory._filtermate_raw_features = raw
    return memory


def apply_remote_spatial_filter(builder, layer, source, names, buffer_value, buffer_expression,
                                use_centroids, old_subset, combine_operator):
    """Use a server BBOX and the existing exact OGR union predicate on copied rows.

    The small bridge in expression_builder delegates here so its attribute
    path remains owned by lot A. All result keys come from the first read;
    there is no second, unbounded request by QGIS feature ids.
    """
    from qgis.core import QgsCoordinateTransform, QgsGeometry
    from ...qgis.remote_materializer import materialize, materialization_limits, require_worker
    require_worker()

    def refuse(reason):
        builder.last_error = _remote_message(reason)
        builder.user_warnings.append(builder.last_error)
        return False

    def refuse_with(message):
        builder.last_error = message
        builder.user_warnings.append(message)
        return False

    from ...qgis.source_capability_probe import capability_for_layer
    capability = capability_for_layer(layer)
    # 2026-11-15: where the matching features cannot be listed (no stable key, more than 500 keys), a service
    # that takes a filter by extent is cut by the extent of the source instead of being refused (cut_by_extent).
    extent_possible = bool(capability and getattr(capability, 'takes_extent_subset', False)
                           and (combine_operator or '').strip().upper() != 'AND NOT')
    no_key = builder._key_list_refusal(layer)
    if no_key and not extent_possible:
        return refuse_with(no_key)
    if 'disjoint' in names and names != ['disjoint']:
        return refuse_with(no_key) if no_key else refuse('mixed_disjoint')
    union = builder._source_geometry(source, buffer_value, buffer_expression)
    if union is None:
        return refuse('invalid_geometry')
    union = QgsGeometry(union)
    if not union.isEmpty() and not union.isGeosValid():
        return refuse('invalid_geometry')
    rect = union.boundingBox()
    target_transform = None
    if source.crs() != layer.crs():
        transform = QgsCoordinateTransform(source.crs(), layer.crs(), builder._transform_context())
        rect = transform.transformBoundingBox(rect)
        target_transform = QgsCoordinateTransform(layer.crs(), source.crs(), builder._transform_context())
    complement = names == ['disjoint']

    def write(final, partial):
        """Queue (or set) the subset ``final``; the tail of both ways of filtering."""
        parent = builder.task_params.get('_parent_task') if builder.task_params else None
        if parent is not None and parent.isCanceled():
            return refuse('cancelled')
        from ...qgis.remote_materializer import mark_partial_result
        # 2026-12-28: AND NOT with nothing to take out leaves the filter as it is, and a partial result stays one
        kept = (combine_operator or '').strip().upper() == 'AND NOT' and bool(old_subset) and final == old_subset
        callback = builder.task_params.get('_subset_queue_callback') if builder.task_params else None
        if callback is not None:
            callback(layer, final)
            if not kept:
                mark_partial_result(layer, partial, final)
            return True
        from ....infrastructure.database.sql_utils import safe_set_subset_string
        success = safe_set_subset_string(layer, final)
        if success and not kept:
            mark_partial_result(layer, partial, final)
        return success

    def cut_by_extent(reason=''):
        """The subset that asks the server what meets the extent of the source, queued; None when there is none.

        No key is listed: the result has no bound, and is a cut by extent, said so (a feature inside the rectangle
        and outside the source itself stays). Not for Disjoint: it keeps what lies outside the rectangle, a negation
        the validated WFS dialect does not write (what a server answers for a feature without geometry is not proven).
        """
        if not extent_possible or complement or union.isEmpty():
            return None
        try:
            from ....filtermate_core.domain.source_capability import extent_subset
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import extent_subset
        expression = extent_subset(capability, rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
        if expression is None:
            return None
        builder.user_warnings.append('{}: {}'.format(name_of(layer), _remote_message(
            'by_extent_unverified' if reason == 'unverified_filter' else 'by_extent')))
        builder.remote_materialization_outcome = None  # nothing was read, or what was read is not what is kept
        written = write(builder._combine_with_old_subset(old_subset, combine_operator, expression), False)
        if written:
            from ...qgis.remote_materializer import mark_extent_result
            mark_extent_result(layer, expression)
        return written

    if no_key:
        cut = cut_by_extent()
        return refuse_with(no_key) if cut is None else cut
    oapif = bool(capability and capability.provider_key == 'oapif')
    if oapif and ((old_subset and combine_operator and combine_operator != 'AND')
                  or (combine_operator or '').strip().upper() == 'AND NOT'):
        # 2026-11-12 (review): AND NOT without a previous filter wrote the keys
        # themselves there (no NOT of the keys is proved complete on the server)
        return refuse('unverified_filter')
    if oapif and not (old_subset and combine_operator == 'AND'):
        from ...qgis.remote_materializer import unfiltered_snapshot
        target = unfiltered_snapshot(layer)
    else:
        target = builder._unfiltered_target(layer, old_subset, combine_operator)
    if target is layer and layer.subsetString() and not (
            combine_operator in ('AND', 'AND NOT') and layer.subsetString() == old_subset):
        return refuse('read_error')
    if union.isEmpty():
        keys = ()
        outcome = None
    else:
        from .expression_builder import COVERED_BY_PATTERNS, COVERS_PATTERNS, _de9im_any
        engine = QgsGeometry.createGeometryEngine(union.constGet())
        engine.prepareGeometry()
        tests = {
            'intersects': engine.intersects,
            'contains': engine.within,
            'equals': engine.isEqual,
            'touches': engine.touches,
            'overlaps': engine.overlaps,
            'within': engine.contains,
            'crosses': engine.crosses,
            'covers': lambda geometry: _de9im_any(engine.relate(geometry), COVERED_BY_PATTERNS),
            'coveredby': lambda geometry: _de9im_any(engine.relate(geometry), COVERS_PATTERNS),
        }
        predicates = ['intersects'] if complement else names
        if BBOX.lower() in predicates:
            # The box of ONE source element after its buffer, never the box of the union (read in
            # the source CRS, as the geometries tested below).
            boxes = builder._source_boxes(source, buffer_value, buffer_expression)
            if boxes is None:
                return refuse('invalid_geometry')
            tests[BBOX.lower()] = lambda geometry: any(box.intersects(geometry.boundingBox()) for box in boxes)
        if any(name not in tests for name in predicates):
            return refuse('invalid_geometry')

        def matches(feature):
            if not feature.hasGeometry():
                return False
            geometry = feature.geometry()
            if geometry.isNull() or geometry.isEmpty():
                return False
            if not geometry.isGeosValid():
                raise ValueError('Invalid target geometry')
            if target_transform is not None:
                geometry.transform(target_transform)
            if use_centroids:
                geometry = geometry.pointOnSurface()
                if geometry.isNull():
                    raise ValueError('Point on surface failed')
            return any(tests[name](geometry.constGet()) for name in predicates)

        outcome = materialize(target, rect, '', matches,
                              materialization_limits(builder.task_params), builder._feedback)
        builder.remote_materialization_outcome = outcome
        if not outcome.complete:
            from ...qgis.remote_materializer import supports_reply_validation
            if outcome.reason == 'key_limit' or (
                    outcome.reason == 'unverified_filter' and not supports_reply_validation()):
                # Not listed (more than 500 keys), or not read at all (a QGIS that cannot check what a service
                # answers: the exact filter was refused there, with no way out but a local copy). A read that
                # found nothing on a QGIS that checks its replies is refused as before: a cut by extent would
                # say a wrong reason, and set a filter on a server that may have answered with an error.
                cut = cut_by_extent(outcome.reason)
                return refuse(outcome.reason) if cut is None else cut
            if outcome.reason not in ('feature_limit', 'timeout'):
                return refuse(outcome.reason)
            if complement:
                return refuse('disjoint_partial')
            if (combine_operator or '').strip().upper() == 'AND NOT':
                # 2026-10-20: (old) AND NOT (partial keys) keeps the matching
                # features never read. Same refusal as the API (VectorTargetJob).
                # 2026-11-12: so does NOT (partial keys), written without a
                # previous filter.
                from qgis.PyQt.QtCore import QCoreApplication
                builder.last_error = QCoreApplication.translate(
                    'VectorTargetJob', '{0} AND NOT would keep the features not read; the previous filter is kept.'
                ).format(_remote_message(outcome.reason))
                builder.user_warnings.append(builder.last_error)
                return False
            if not outcome.keys:
                builder.user_warnings.append(_remote_message(outcome.reason))
                return refuse('partial_empty')
            builder.user_warnings.append(_remote_message(outcome.reason))
        keys = outcome.keys
    builder.remote_materialization_outcome = outcome
    # 2026-11-12: the keys of a previous step kept by the combination go to the server too
    through_old = target is layer
    listed = len(keys) if oapif else builder._listed_keys(layer, old_subset, combine_operator, len(keys),
                                                          through_old, complement)
    refusal = builder._key_list_refusal(layer, listed)
    if refusal:
        cut = cut_by_extent()
        return refuse_with(refusal) if cut is None else cut
    if keys and extent_possible and not complement:
        # 2026-11-15: QGIS writes the keys in the address of each request, and a server stops reading an address at
        # a length of its own (8 KB for most): a longer list gave an empty layer, or was refused. Not sent.
        try:
            from ....filtermate_core.domain.source_capability import asks_by_rectangle, key_list_fits
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import asks_by_rectangle, key_list_fits
        from ...qgis.remote_materializer import request_bytes_limit
        sent = list(keys) + [keys[0]] * max(0, listed - len(keys))  # the keys of a previous step go with them
        if not key_list_fits(builder._get_primary_key(layer), sent, request_bytes_limit(builder.task_params),
                             asks_by_rectangle(source_of(layer) if hasattr(layer, 'source') else '')):
            cut = cut_by_extent()
            if cut is not None:
                return cut
    key_filter = builder._build_fid_filter_with_values(layer, list(keys), builder._get_primary_key(layer)) if keys else '1 = 0'
    if complement:
        key_filter = '1 = 1' if not keys else 'NOT ({})'.format(key_filter)
    final = key_filter if oapif else builder._final_subset(layer, old_subset, combine_operator, key_filter,
                                                           through_old, complement)
    if oapif:
        # A CQL2 capability label is not proof that this QGIS/server pair
        # pushes an IN list down. Lot A supplies the FULL-translation guard.
        validator = builder.task_params.get('_remote_subset_validator') if builder.task_params else None
        try:
            if validator is None:
                from ...qgis.server_filter_translation import prepare_server_subset

                def validator(target, expression):
                    return bool(prepare_server_subset(target, expression))
            verified = callable(validator) and validator(layer, final) is True
        except Exception:
            verified = False
        if not verified:
            return refuse('unverified_filter')
    queued = bool(builder.task_params and builder.task_params.get('_subset_queue_callback'))
    if queued and extent_possible and not complement and not union.isEmpty():
        # 2026-11-15: a service may refuse this list of keys (their address is too long for it, well under 500
        # keys: read on a real WFS). Whoever sets it falls back to the cut by extent left here (extent_fallback).
        try:
            from ....filtermate_core.domain.source_capability import extent_subset
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import extent_subset
        from ...qgis.extent_fallback import remember
        by_extent = extent_subset(capability, rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
        if by_extent is not None:
            remember(id_of(layer), final, builder._combine_with_old_subset(old_subset, combine_operator, by_extent))
    return write(final, outcome is not None and not outcome.complete)


def execute_ogr_spatial_selection(
    layer: Any,
    current_layer: Any,
    param_old_subset: str,
    context: OGRSpatialSelectionContext
) -> Optional[str]:
    """
    Execute spatial selection using QGIS processing for OGR/non-PostgreSQL layers.

    EPIC-1 Phase E4-S7b: Extracted from filter_task.py _execute_ogr_spatial_selection()

    STABILITY FIX v2.3.9: Added comprehensive validation before calling selectbylocation
    to prevent access violations from invalid geometries.

    Args:
        layer: Original layer
        current_layer: Potentially reprojected working layer
        param_old_subset: Existing subset string
        context: OGRSpatialSelectionContext with source geom and callbacks

    Returns:
        str: Bounded remote key filter, consumed directly by the handler.
        None: Local processing selection remains available on current_layer.

    Raises:
        Exception: If source geometry is invalid or unavailable
    """
    from qgis.core import (
        QgsVectorLayer, QgsWkbTypes, QgsProcessingContext,
        QgsProcessingFeedback, QgsFeatureRequest
    )
    from ...qgis.source_capability_probe import capability_for_layer
    capability = capability_for_layer(current_layer)
    if capability and capability.is_remote_service:
        from .expression_builder import OGRExpressionBuilder
        queued = []
        params = dict(context.task_parameters)
        params['_subset_queue_callback'] = lambda target, subset: queued.append(subset)
        if context.feedback is not None:
            params['_parent_task'] = context.feedback
        builder = OGRExpressionBuilder(task_params=params)
        numeric = [item.aliases[0] for item in PREDICATES if item.listed and item.qgis_code is not None]
        predicates = {}
        for key in context.current_predicates:
            if str(key).isdigit() and 0 <= int(key) < len(numeric):
                key = numeric[int(key)]
            predicates[key] = True
        expression = builder.build_expression(
            layer_props={}, predicates=predicates, source_geom=context.ogr_source_geom,
            buffer_value=context.buffer_value, buffer_expression=context.buffer_expression,
            use_centroids=context.use_centroids)
        operator = context.param_other_layers_combine_operator if context.has_combine_operator else None
        if not builder.apply_filter(current_layer, expression, param_old_subset, operator):
            raise ValueError(builder.last_error or _remote_message('read_error'))
        if builder.user_warnings:
            # This legacy entry point has no partial-result notification channel.
            # Refuse instead of returning a partial filter without its warning.
            raise ValueError(' '.join(builder.user_warnings))
        context.primary_key_name = builder._get_primary_key(current_layer)
        # The handler consumes the bounded key expression directly. No selection
        # on the live layer and no second server request to recover its keys.
        return queued[-1]
    source_capability = capability_for_layer(context.ogr_source_geom)
    if source_capability and source_capability.is_remote_service:
        context = replace(context, ogr_source_geom=copy_remote_source(
            context.ogr_source_geom, context.task_parameters, context.feedback))
    # select-by-location has no test of the boxes, and BBOX is tested against each source element:
    # refused here rather than run as an Intersect (the code 0 an unknown predicate fell back to).
    # OGRExpressionBuilder.apply_filter selects it by the rectangle of each element.
    if any(str(key).upper() == BBOX for key in (context.current_predicates or {})):
        raise ValueError("BBOX is not available in this selection: OGRExpressionBuilder.apply_filter selects it")

    from qgis import processing

    # Import geometry validation from geometry_safety module
    try:
        from ....core.geometry.geometry_safety import validate_geometry, create_geos_safe_layer
    except ImportError:
        def validate_geometry(geom):
            return geom is not None and not geom.isNull() and not geom.isEmpty()
        create_geos_safe_layer = None

    # Import safe subset setter
    try:
        from ....infrastructure.database.sql_utils import safe_set_subset_string
    except ImportError:
        def safe_set_subset_string(lyr, subset):
            return lyr.setSubsetString(subset)

    ogr_source_geom = context.ogr_source_geom

    # Validate source geometry
    if not ogr_source_geom:
        logger.error("[OGR] ogr_source_geom is None - cannot execute spatial selection")  # nosec B608
        raise Exception("Source geometry layer is not available for spatial selection")

    if not isinstance(ogr_source_geom, QgsVectorLayer):
        logger.error(f"[OGR] ogr_source_geom is not a QgsVectorLayer: {type(ogr_source_geom)}")
        raise Exception(f"Source geometry must be a QgsVectorLayer, got {type(ogr_source_geom)}")

    if not ogr_source_geom.isValid():
        logger.error(f"[OGR] ogr_source_geom is not valid: {ogr_source_geom.name()}")
        raise Exception("Source geometry layer is not valid")

    feature_count = ogr_source_geom.featureCount()
    if feature_count is None or feature_count == 0:
        logger.warning("[OGR] ogr_source_geom has no features - spatial selection will return no results")  # nosec B608
        return

    # Validate at least one geometry
    has_valid_geom = False
    for feature in layer_features(ogr_source_geom):
        geom = feature.geometry()
        if validate_geometry(geom):
            has_valid_geom = True
            break

    if not has_valid_geom:
        logger.error("[OGR] ogr_source_geom has no valid geometries")
        raise Exception("Source geometry layer has no valid geometries")

    logger.info(f"Using ogr_source_geom: {ogr_source_geom.name()}, "
               f"features={feature_count}, "
               f"geomType={QgsWkbTypes.displayString(ogr_source_geom.wkbType())}")

    # Configure processing context
    proc_context = QgsProcessingContext()
    proc_context.setInvalidGeometryCheck(QgsFeatureRequest.InvalidGeometryCheck.GeometrySkipInvalid)
    feedback = QgsProcessingFeedback()

    # Create GEOS-safe source layer
    logger.info("[OGR] 🛡️ Creating GEOS-safe source layer...")
    phase_started = time.perf_counter()
    if create_geos_safe_layer:
        safe_source_geom = create_geos_safe_layer(ogr_source_geom, "_safe_source")
    else:
        safe_source_geom = ogr_source_geom
    _log_ogr_phase("ogr_safe_source", phase_started, ogr_source_geom)

    if safe_source_geom is None:
        logger.warning("[OGR] create_geos_safe_layer returned None, using original")  # nosec B608
        safe_source_geom = ogr_source_geom

    if not safe_source_geom.isValid() or safe_source_geom.featureCount() == 0:
        logger.error("[OGR] No valid source geometries available")
        raise Exception("Source geometry layer has no valid geometries")

    logger.info(f"[OGR] ✓ Safe source layer: {safe_source_geom.featureCount()} features")

    # Process target layer for smaller datasets
    safe_current_layer = current_layer
    use_safe_current = False
    target_count = current_layer.featureCount()
    if target_count and target_count <= 50000 and create_geos_safe_layer:
        # PERF 2026-09-12: copy the target into a repaired memory layer ONLY
        # when a validity scan finds an invalid geometry. Clean layers (the
        # common case) skip a Python copy of up to 50 000 features per filter.
        phase_started = time.perf_counter()
        needs_repair = _target_needs_geos_repair(current_layer)
        _log_ogr_phase("ogr_target_validity_scan", phase_started, current_layer)
        if needs_repair:
            logger.debug("[OGR] 🛡️ Creating GEOS-safe target layer...")
            phase_started = time.perf_counter()
            temp_safe = create_geos_safe_layer(current_layer, "_safe_target")
            if temp_safe and temp_safe.isValid() and temp_safe.featureCount() > 0:
                safe_current_layer = temp_safe
                use_safe_current = True
                logger.info(f"[OGR] ✓ Safe target layer: {safe_current_layer.featureCount()} features")
            _log_ogr_phase("ogr_safe_target", phase_started, current_layer)

    # FIX 2026-01-15: Extract numeric QGIS predicate codes from current_predicates
    # current_predicates peut contenir:
    #   - Des noms SQL comme clés: {'ST_Intersects': 'ST_Intersects'}
    #   - Des codes numériques comme clés: {0: 'ST_Intersects'}  # DEPRECATED v2.10.0
    # Pour processing.run("qgis:selectbylocation"), on a besoin des codes numériques
    #
    # v2.10.0 NOTE: Numeric predicates are now stored separately in filter_task.numeric_predicates
    # to prevent duplicate EXISTS generation in PostgreSQL backend. This code still supports
    # both old format (numeric+string keys mixed) and new format (string keys only) via fallback.

    # DIAGNOSTIC 2026-01-16: Trace predicates received in OGR executor
    logger.info("=" * 70)
    logger.info("[OGR] 🔍 DIAGNOSTIC: execute_ogr_spatial_selection - PREDICATE ANALYSIS")  # nosec B608
    logger.info(f"[OGR]    context.current_predicates = {context.current_predicates}")
    logger.info(f"[OGR]    predicates type = {type(context.current_predicates).__name__}")
    if context.current_predicates:
        logger.info(f"[OGR]    predicates keys = {list(context.current_predicates.keys())}")
        for k, v in context.current_predicates.items():
            logger.info(f"[OGR]       key={k!r} (type={type(k).__name__}), value={v!r}")
    else:
        logger.warning("[OGR]    ⚠️ context.current_predicates is EMPTY!")
    logger.info("=" * 70)

    predicate_list = []
    for key in context.current_predicates.keys():
        if isinstance(key, int):
            # C'est déjà un code numérique QGIS
            predicate_list.append(key)
            logger.debug(f"[OGR]    Found numeric key: {key}")
        elif isinstance(key, str) and key.isdigit():
            # C'est un string numérique
            predicate_list.append(int(key))
            logger.debug(f"[OGR]    Found string-numeric key: {key} -> {int(key)}")

    # Si aucun code numérique trouvé, tenter de convertir les noms SQL en codes
    if not predicate_list:
        logger.warning(f"[OGR] No numeric QGIS predicate codes found in current_predicates: {context.current_predicates}")
        # DIAGNOSTIC 2026-01-16: Try to recover from SQL names
        sql_name_to_code = {
            name: item.qgis_code
            for item in PREDICATES if item.listed and item.qgis_code is not None
            for name in (item.sql, *item.aliases)
        }
        for key in context.current_predicates.keys():
            if isinstance(key, str) and key in sql_name_to_code:
                code = sql_name_to_code[key]
                predicate_list.append(code)
                logger.info(f"[OGR]    ✓ Converted SQL name '{key}' to QGIS code {code}")

        if not predicate_list:
            logger.warning("[OGR]    ⚠️ Could not convert any predicates - Defaulting to 'intersects' (code 0)")
            predicate_list = [0]

    # DIAGNOSTIC LOGS 2026-01-15: Trace OGR spatial selection execution
    logger.info("=" * 70)
    logger.info("[OGR] 🚀 execute_ogr_spatial_selection STARTING")  # nosec B608
    logger.info(f"[OGR]    Layer: {name_of(current_layer) if hasattr(current_layer, 'name') else 'unknown'}")
    logger.info(f"[OGR]    Source geom: {ogr_source_geom.name() if hasattr(ogr_source_geom, 'name') else 'unknown'}")
    logger.info(f"[OGR]    Source features: {ogr_source_geom.featureCount() if hasattr(ogr_source_geom, 'featureCount') else 'unknown'}")
    logger.info(f"[OGR]    Predicate list (numeric): {predicate_list}")
    logger.info(f"[OGR]    Predicate names: {list(context.current_predicates.keys())}")
    logger.info(f"[OGR]    Has combine operator: {context.has_combine_operator}")
    logger.info(f"[OGR]    Combine operator: {context.param_other_layers_combine_operator}")
    logger.info(f"[OGR]    Old subset: {param_old_subset[:100] if param_old_subset else 'None'}...")
    logger.info("=" * 70)

    def map_selection_to_original():
        """Map selection back to original layer if we used safe layer."""
        if use_safe_current and safe_current_layer is not current_layer:
            selected_fids = list(safe_current_layer.selectedFeatureIds())
            if selected_fids:
                current_layer.selectByIds(selected_fids)
                logger.debug(f"[OGR] Mapped {len(selected_fids)} features to original layer")  # nosec B608

    work_layer = safe_current_layer if use_safe_current else current_layer
    verify_index = context.verify_and_create_spatial_index

    # FIX 2026-01-21: Verify spatial index on INTERSECT layer (source geometry)
    # This prevents QGIS warning "Il n'existe pas d'index spatial pour la couche d'intersection"
    # and significantly improves spatial query performance (10-100x faster)
    if verify_index and safe_source_geom:
        verify_index(safe_source_geom, "intersection layer")

    # Execute selection based on combine operator
    if context.has_combine_operator:
        work_layer.selectAll()

        op = context.param_other_layers_combine_operator

        if op == 'OR':
            if verify_index:
                verify_index(work_layer)
            safe_set_subset_string(work_layer, param_old_subset)
            work_layer.selectAll()
            safe_set_subset_string(work_layer, '')
            method = 1
        elif op == 'AND':
            if verify_index:
                verify_index(work_layer)
            method = 2
        elif op == 'NOT AND':
            if verify_index:
                verify_index(work_layer)
            method = 3
        else:
            if verify_index:
                verify_index(work_layer)
            method = 0

        alg_params = {
            'INPUT': work_layer,
            'INTERSECT': safe_source_geom,
            'METHOD': method,
            'PREDICATE': predicate_list
        }
        phase_started = time.perf_counter()
        processing.run("qgis:selectbylocation", alg_params, context=proc_context, feedback=feedback)
        _log_ogr_phase("ogr_selectbylocation", phase_started, current_layer)
        map_selection_to_original()
    else:
        if verify_index:
            verify_index(work_layer)
        alg_params = {
            'INPUT': work_layer,
            'INTERSECT': safe_source_geom,
            'METHOD': 0,
            'PREDICATE': predicate_list
        }
        phase_started = time.perf_counter()
        processing.run("qgis:selectbylocation", alg_params, context=proc_context, feedback=feedback)
        _log_ogr_phase("ogr_selectbylocation", phase_started, current_layer)
