"""
Spatialite Filter Executor

EPIC-1 Phase E4: Backend-specific filter execution for Spatialite.

This module contains Spatialite-specific methods extracted from filter_task.py:
- prepare_spatialite_source_geom() - Prepare source geometry (629 lines - EXTRACTED!)
- qgis_expression_to_spatialite() - Convert QGIS expression to Spatialite SQL
- _build_spatialite_query() - Build complete Spatialite query
- _apply_spatialite_subset() - Apply subset to Spatialite layer
- _manage_spatialite_subset() - Manage Spatialite subset strings

Author: FilterMate Team
Created: January 2026 (EPIC-1 Phase E4)
Updated: EPIC-1 Phase E4-S8 - Extracted prepare_spatialite_source_geom()
"""

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Optional, List, Any, Callable, Dict, Iterable, Tuple

# EPIC-1 E4-S9: Import centralized HistoryRepository
from ...repositories.history_repository import HistoryRepository

try:
    from ....filtermate_core.digest import md5
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.digest import md5

logger = logging.getLogger('FilterMate.Adapters.Backends.Spatialite.FilterExecutor')

_fallback_session: Optional[str] = None


def resolve_session_id(session_id: Optional[str] = None, task_parameters: Optional[dict] = None) -> str:
    """A real session id for the names of the temp tables (``fm_temp_<session>_<name>``).

    The id given, else the one in the task parameters, else a process-wide one of the
    same shape as the app's (8 hexadecimal digits): a table without a session id
    (``fm_temp_<name>``) could not be told from a user's table by the cleanups.

    Args:
        session_id: Session id of the caller (may be None or empty).
        task_parameters: Task parameters, which carry the app's ``session_id``.

    Returns:
        str: Never empty.
    """
    global _fallback_session
    if session_id:
        return str(session_id)
    from_task = (task_parameters or {}).get('session_id')
    if from_task:
        return str(from_task)
    if _fallback_session is None:
        seed = f"{time.time()}_{os.getpid()}_{id(logger)}"
        _fallback_session = md5(seed.encode()).hexdigest()[:8]
    return _fallback_session


# =============================================================================
# EPIC-1 Phase E4-S8: Spatialite Source Geometry Preparation
# =============================================================================

@dataclass
class SpatialiteSourceContext:
    """
    Context object for Spatialite source geometry preparation.

    EPIC-1 Phase E4-S8: Encapsulates all parameters needed for prepare_spatialite_source_geom()
    to enable extraction from filter_task.py with minimal coupling.

    This replaces the many self.* references with a clean data structure.
    """
    # Source layer reference
    source_layer: Any = None  # QgsVectorLayer

    # Task parameters dict
    task_parameters: Dict = field(default_factory=dict)

    # Field expression info: tuple (is_field_expr, field_name) or None
    is_field_expression: Optional[Tuple] = None

    # Expression for filtering
    expression: Optional[str] = None

    # New subset string
    param_source_new_subset: Optional[str] = None

    # 2026-11-12: the new selection (``expression``) applies to the whole layer
    # (the source filter replaces the old subset, or OR), not to the old subset
    # (AND, AND NOT): read without the old subset when it must be read again.
    selection_reads_whole_layer: bool = False

    # Buffer value (None = no buffer, float = buffer distance in meters)
    param_buffer_value: Optional[float] = None

    # 2026-09-13: static buffers are applied once here (QGIS) instead of
    # ST_Buffer() in every subset string; these describe that buffer.
    param_buffer_segments: int = 8
    param_buffer_type: int = 0  # 0=Round, 1=Flat, 2=Square
    param_buffer_expression: Optional[str] = None
    buffer_applied_in_wkt: bool = False  # set by process_spatialite_geometries()

    # Reprojection settings
    has_to_reproject_source_layer: bool = False
    source_layer_crs_authid: Optional[str] = None
    source_crs: Any = None  # QgsCoordinateReferenceSystem

    # Centroid optimization
    param_use_centroids_source_layer: bool = False

    # 2026-10-16: the task's spatial predicates, part of the geometry cache
    # key. None = unknown.
    predicates: Optional[List[str]] = None

    # QGIS Project reference (for transforms)
    PROJECT: Any = None

    # Geometry cache reference (for caching computed geometries)
    geom_cache: Any = None

    # Helper method callbacks (dependency injection)
    geometry_to_wkt: Optional[Callable] = None  # _geometry_to_wkt
    get_optimization_thresholds: Optional[Callable] = None  # _get_optimization_thresholds
    note_result: Optional[Callable] = None  # _note_result


@dataclass
class SpatialiteSourceResult:
    """
    Result from prepare_spatialite_source_geom().

    EPIC-1 Phase E4-S8: Clean return type instead of modifying self.spatialite_source_geom.
    """
    wkt: Optional[str] = None
    success: bool = False
    error_message: Optional[str] = None
    feature_count: int = 0
    geometry_type: Optional[str] = None
    from_cache: bool = False
    buffer_state: Dict = field(default_factory=dict)


class SourceMode:
    """Source mode constants for feature acquisition."""
    TASK_PARAMS = "TASK_PARAMS"
    SUBSET = "SUBSET"
    SELECTION = "SELECTION"
    FIELD_BASED = "FIELD_BASED"
    FALLBACK = "FALLBACK"


def determine_spatialite_source_mode(context: SpatialiteSourceContext) -> Tuple[str, Dict]:
    """
    Determine the source mode for feature acquisition.

    EPIC-1 Phase E4-S8: Extracted from prepare_spatialite_source_geom() mode detection logic.

    Priority order:
    1. TASK_PARAMS - task_features from task_parameters (most reliable, thread-safe)
    2. SUBSET - getFeatures() with subset string
    3. SELECTION - selectedFeatures()
    4. FIELD_BASED - all features with field expression
    5. FALLBACK - all features (should be rare)

    Args:
        context: SpatialiteSourceContext with layer and parameters

    Returns:
        tuple: (mode: str, metadata: dict)
    """
    source_layer = context.source_layer
    task_parameters = context.task_parameters
    is_field_expression = context.is_field_expression

    has_subset = bool(source_layer.subsetString())
    has_selection = source_layer.selectedFeatureCount() > 0

    # Check if we're in field-based mode
    is_field_based_mode = (
        is_field_expression is not None and
        isinstance(is_field_expression, tuple) and
        len(is_field_expression) >= 2 and
        is_field_expression[0] is True
    )

    # Check task_features
    task_features = task_parameters.get("task", {}).get("features", [])
    has_task_features = task_features and len(task_features) > 0

    logger.info("[Spatialite] === determine_spatialite_source_mode DEBUG ===")
    logger.info(f"[Spatialite]   has_task_features: {has_task_features} ({len(task_features) if task_features else 0} features)")
    logger.info(f"[Spatialite]   has_subset: {has_subset}")
    logger.info(f"[Spatialite]   has_selection: {has_selection}")
    logger.info(f"[Spatialite]   is_field_based_mode: {is_field_based_mode}")

    metadata = {
        "has_task_features": has_task_features,
        "has_subset": has_subset,
        "has_selection": has_selection,
        "is_field_based_mode": is_field_based_mode,
        "task_features": task_features,
        "feature_fids": task_parameters.get("task", {}).get("feature_fids", []),
    }

    if has_task_features and not is_field_based_mode:
        return SourceMode.TASK_PARAMS, metadata
    elif has_subset and not has_task_features:
        return SourceMode.SUBSET, metadata
    elif has_selection and not is_field_based_mode:
        return SourceMode.SELECTION, metadata
    elif is_field_based_mode:
        return SourceMode.FIELD_BASED, metadata
    else:
        return SourceMode.FALLBACK, metadata


def validate_spatialite_features(
    task_features: List,
    layer: Any = None,
    cancel_check: Optional[Callable[[], bool]] = None
) -> Tuple[List, int, int]:
    """
    Validate QgsFeature objects from task parameters.

    EPIC-1 Phase E4-S8: Extracted validation logic.
    Handles thread-safety issues where QgsFeature objects become invalid.

    v4.2.8: Added cancel_check parameter for cancellation support.

    Args:
        task_features: List of QgsFeature objects
        layer: Source layer for fallback info
        cancel_check: Optional callback to check for cancellation

    Returns:
        tuple: (valid_features: list, validation_errors: int, skipped_no_geometry: int)
    """
    valid_features = []
    validation_errors = 0
    skipped_no_geometry = 0
    cancel_check_interval = 100  # v4.2.8: Check every 100 features

    for i, f in enumerate(task_features):
        # v4.2.8: Periodic cancellation check
        if cancel_check and i > 0 and i % cancel_check_interval == 0:
            if cancel_check():
                logger.info(f"[Spatialite] Feature validation canceled at {i}/{len(task_features)} features")
                break

        try:
            if f is None or f == "":
                continue
            if hasattr(f, 'hasGeometry') and hasattr(f, 'geometry'):
                if f.hasGeometry() and not f.geometry().isEmpty():
                    valid_features.append(f)
                    if i < 3:
                        geom = f.geometry()
                        bbox = geom.boundingBox()
                        logger.debug(f"  Feature[{i}]: type={geom.wkbType()}, "
                                   f"bbox=({bbox.xMinimum():.1f},{bbox.yMinimum():.1f})-"
                                   f"({bbox.xMaximum():.1f},{bbox.yMaximum():.1f})")
                else:
                    skipped_no_geometry += 1
                    logger.debug(f"[Spatialite]   Skipping feature[{i}] without valid geometry")
            elif f:
                valid_features.append(f)
        except Exception as e:
            validation_errors += 1
            logger.warning(f"[Spatialite]   Feature[{i}] validation error (thread-safety): {e}")
            continue

    return valid_features, validation_errors, skipped_no_geometry


def _own_reading(layer):
    """What the features of ``layer`` are read from (source_refusal.own_reading)."""
    try:
        from ..source_refusal import own_reading
    except ImportError:  # loaded outside the plugin package (unit tests)
        return layer
    return own_reading(layer)


def _geometry_only_features(layer) -> List:
    """Materialise the layer's current features WITHOUT attributes.

    PERF 2026-09-12: the resolved source features only feed
    :func:`process_spatialite_geometries` (geometry) and the geometry cache key
    (feature ids). Loading attributes for every row of a filtered source layer
    doubled the memory footprint for nothing.

    2026-09-13: an empty result is retried with a plain request and logged
    with the layer state (a filtered road layer came back empty from the
    worker thread with ``featureCount() == -1`` while the canvas showed it).
    """
    from qgis.core import QgsFeatureRequest
    layer = _own_reading(layer)
    request = QgsFeatureRequest()
    request.setNoAttributes()
    features = list(layer_features(layer, request))
    if features:
        return features
    try:
        state = (
            f"valid={layer.isValid()}, featureCount={layer.featureCount()}, "
            f"subset={len(layer.subsetString() or '')} chars"
        )
    except Exception as exc:  # pragma: no cover - diagnostics only
        state = f"state unavailable: {exc}"
    logger.warning(f"[Spatialite] No feature returned without attributes ({state}) - retrying with a plain request")
    features = list(layer_features(layer, QgsFeatureRequest()))
    logger.warning(f"[Spatialite]   plain request returned {len(features)} feature(s)")
    return features


def _apply_static_buffer(geometry: Any, context: 'SpatialiteSourceContext') -> Optional[Any]:
    """Buffer the dissolved source geometry once, in QGIS.

    2026-09-13: ``ST_Buffer(ST_GeomFromText(<wkt>), d)`` in the subset string
    is re-evaluated by every statement on every filtered layer (count, extent,
    each canvas refresh). For a few thousand road segments that is several
    hundred milliseconds per statement, times 36 layers. Buffering here costs
    it once, and the polygon then simplifies far better than the lines (a
    multi-line string cannot drop below two vertices per part).

    Returns the buffered geometry, or None when no static buffer applies (no
    value, a dynamic expression, or an empty/invalid result) so the SQL
    ``ST_Buffer()`` path stays in charge.
    """
    distance = context.param_buffer_value
    if not distance:
        return None
    if context.param_buffer_expression and str(context.param_buffer_expression).strip():
        return None
    segments = max(int(context.param_buffer_segments or 8), 1)
    try:
        buffered = None
        try:
            from qgis.core import Qgis
            cap_styles = {
                0: Qgis.EndCapStyle.Round, 1: Qgis.EndCapStyle.Flat, 2: Qgis.EndCapStyle.Square,
                'round': Qgis.EndCapStyle.Round, 'flat': Qgis.EndCapStyle.Flat, 'square': Qgis.EndCapStyle.Square,
            }
            cap_key = context.param_buffer_type
            if isinstance(cap_key, str):
                cap_key = cap_key.strip().lower()
            cap = cap_styles.get(cap_key, Qgis.EndCapStyle.Round)
            buffered = geometry.buffer(float(distance), segments, cap, Qgis.JoinStyle.Round, 2.0)
        except (ImportError, AttributeError, TypeError):
            buffered = geometry.buffer(float(distance), segments)
        if buffered is None or buffered.isEmpty():
            logger.warning(f"[Spatialite] Buffer of {distance} produced an empty geometry - ST_Buffer() left to SQL")
            return None
        logger.info(f"[Spatialite]   ✓ Buffer of {distance} applied once in QGIS ({segments} segments)")
        return buffered
    except Exception as exc:
        logger.warning(f"[Spatialite] Buffer of {distance} failed in QGIS ({exc}) - ST_Buffer() left to SQL")
        return None


def recover_spatialite_features_from_fids(
    layer: Any,
    feature_fids: List
) -> List:
    """
    Recover features using FIDs when QgsFeature objects are invalid.

    EPIC-1 Phase E4-S8: FID recovery logic for thread-safety issues.

    Args:
        layer: Source layer to fetch features from
        feature_fids: List of feature IDs

    Returns:
        list: Recovered features or empty list
    """
    if not feature_fids or not layer:
        return []

    try:
        from ..source_refusal import ids_may_change
        if ids_may_change(layer):
            return []
        from qgis.core import QgsFeatureRequest
        request = QgsFeatureRequest().setFilterFids(feature_fids)
        recovered = list(layer_features(_own_reading(layer), request))
        if recovered:
            logger.debug(f"[Spatialite]   ✓ Recovered {len(recovered)} features using FIDs")
        return recovered
    except Exception as e:
        logger.error(f"[Spatialite]   ❌ FID recovery failed: {e}")
        return []


def resolve_spatialite_features(
    context: SpatialiteSourceContext,
    mode: str,
    metadata: Dict
) -> Tuple[List, bool]:
    """
    Resolve features based on the determined source mode.

    EPIC-1 Phase E4-S8: Extracted feature resolution logic.

    Args:
        context: SpatialiteSourceContext
        mode: Source mode from determine_spatialite_source_mode()
        metadata: Metadata dict from mode detection

    Returns:
        tuple: (features: list, recovery_attempted: bool)
    """
    source_layer = context.source_layer
    recovery_attempted = False
    features = []

    if mode == SourceMode.TASK_PARAMS:
        logger.info("[Spatialite] === resolve_spatialite_features (TASK PARAMS PRIORITY MODE) ===")
        task_features = metadata["task_features"]
        logger.info(f"[Spatialite]   Using {len(task_features)} features from task_parameters (thread-safe)")

        # Validate features
        valid_features, validation_errors, skipped_no_geometry = validate_spatialite_features(
            task_features, source_layer
        )

        total_failures = validation_errors + skipped_no_geometry
        features = valid_features
        unread_count = validation_errors
        logger.info(f"[Spatialite]   Valid features after filtering: {len(features)}")

        feature_fids = metadata.get("feature_fids", [])
        if not feature_fids:
            feature_fids = context.task_parameters.get("feature_fids", [])

        if skipped_no_geometry > 0:
            logger.warning(f"[Spatialite]   Skipped {skipped_no_geometry} features with no/empty geometry")

        # Recovery logic if all features failed
        if len(features) == 0 and len(task_features) > 0 and total_failures > 0:
            recovery_attempted = True
            logger.error(f"[Spatialite]   ❌ ALL {len(task_features)} task_features failed validation")

            # Try FID recovery
            if feature_fids:
                logger.info(f"[Spatialite]   → Attempting recovery using {len(feature_fids)} feature_fids")
                features = recover_spatialite_features_from_fids(source_layer, feature_fids)
                unread_count = validation_errors and max(0, len(feature_fids) - len(features))

            # Try selection recovery
            if len(features) == 0 and source_layer.selectedFeatureCount() > 0:
                logger.info("[Spatialite]   → Attempting recovery from source layer selection")
                features = recover_spatialite_features_from_fids(source_layer, list(source_layer.selectedFeatureIds()))

        elif validation_errors:
            # 2026-12-28: some of them only: read again too, as for a target of OGR
            from ..source_refusal import unread_feature_ids
            again = recover_spatialite_features_from_fids(source_layer, unread_feature_ids(task_features, feature_fids))
            features = features + again
            unread_count = max(0, validation_errors - len(again))

        if unread_count and features and context.note_result:
            from ..source_refusal import unread_features_warning
            context.note_result(unread_features_warning(name_of(source_layer), unread_count), warn=True)

    elif mode == SourceMode.SUBSET:
        logger.info("[Spatialite] === resolve_spatialite_features (FILTERED MODE) ===")
        logger.info(f"[Spatialite]   Source layer has filter: {source_layer.subsetString()[:100]}")
        features = _geometry_only_features(source_layer)
        logger.debug(f"[Spatialite]   Retrieved {len(features)} features")

    elif mode == SourceMode.SELECTION:
        logger.info("[Spatialite] === resolve_spatialite_features (MULTI-SELECTION MODE) ===")  # nosec B608
        try:
            from qgis.core import QgsFeatureRequest
            selected_fids = list(source_layer.selectedFeatureIds())
            if selected_fids:
                request = QgsFeatureRequest().setFilterFids(selected_fids)
                features = list(layer_features(_own_reading(source_layer), request))
        except Exception as e:
            logger.error(f"[Spatialite] Failed to get selected features: {e}")

    elif mode == SourceMode.FIELD_BASED:
        logger.info("[Spatialite] === resolve_spatialite_features (FIELD-BASED MODE) ===")
        logger.info(f"[Spatialite]   Field name: '{context.is_field_expression[1] if context.is_field_expression else 'unknown'}'")
        features = _geometry_only_features(source_layer)

    else:  # FALLBACK
        logger.info("[Spatialite] === resolve_spatialite_features (FALLBACK MODE) ===")
        expression = _source_filter_expression(context)
        if expression:
            # 2026-11-12: the source filter queued for the main thread is not
            # on the layer yet; read the features it keeps, never the whole
            # layer (a custom expression keeping nothing filtered the targets
            # by every source feature).
            features = _features_matching(source_layer, expression, task_parameters=context.task_parameters)
        else:
            from qgis.core import QgsMessageLog, Qgis
            QgsMessageLog.logMessage(
                f"⚠️ FALLBACK MODE: Using ALL {source_layer.featureCount()} features",
                "FilterMate", Qgis.MessageLevel.Warning
            )
            features = _geometry_only_features(source_layer)

    return features, recovery_attempted


def _source_filter_expression(context: SpatialiteSourceContext) -> str:
    """The expression that selects the source features, '' when the task has none."""
    for candidate in (context.expression, context.param_source_new_subset):
        if candidate and str(candidate).strip():
            return str(candidate)
    return ''


def _unfiltered_copy(layer):
    """A second layer on the data source of ``layer`` without its subset; None when it cannot be opened.

    source_refusal.unfiltered_copy, shared since 2026-11-18 with the hybrid subsets of the source filter.
    """
    from ..source_refusal import unfiltered_copy
    return unfiltered_copy(layer)


def _features_matching(layer, expression: str, source_layer=None, task_parameters=None) -> List:
    """The source features ``expression`` keeps, read in QGIS.

    2026-11-12: an expression that does not parse or fails to evaluate is
    refused (``SourceSelectionError``); it used to leave the whole layer as
    the source.

    Args:
        layer: The layer read: the source layer, or a copy of it without its subset.
        expression: The QGIS text of the selection.
        source_layer: The source layer when ``layer`` is a copy (2026-11-13:
            the expression reads its variables, the copy has none).
        task_parameters: The task's, holding the source context read on the main thread.
    """
    from qgis.core import QgsExpression
    from ..source_refusal import SOURCE_CONTEXT_KEY, read_features, selection_request, source_selection_refusal
    expr = QgsExpression(expression)
    if expr.hasParserError():
        logger.error(f"[Spatialite] Source expression does not parse: {expr.parserErrorString()}")
        raise source_selection_refusal(name_of(layer), unreadable=True)
    try:
        # the layer's variables: the QGIS text of a native subset may read @variables
        request = selection_request(expr, source_layer or layer, (task_parameters or {}).get(SOURCE_CONTEXT_KEY))
        features = list(read_features(layer, request))
    except Exception as e:
        logger.error(f"[Spatialite] Source expression failed: {e}")
        raise source_selection_refusal(name_of(layer), unreadable=True) from e
    logger.info(f"[Spatialite] Source expression keeps {len(features)} feature(s)")
    return features


def process_spatialite_geometries(
    features: List,
    context: SpatialiteSourceContext,
    cancel_check: Optional[Callable[[], bool]] = None
) -> Optional[str]:
    """
    Process geometries from features into WKT for Spatialite.

    EPIC-1 Phase E4-S8: Extracted geometry processing logic.
    Handles reprojection, centroid conversion, union, simplification.

    v4.2.8: Added cancel_check parameter for cancellation support.

    Args:
        features: List of QgsFeature objects
        context: SpatialiteSourceContext with processing parameters
        cancel_check: Optional callback to check for cancellation

    Returns:
        str: WKT string or None if processing failed or canceled
    """
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsWkbTypes

    # Import geometry safety functions (migrated from modules.geometry_safety)
    from ....core.geometry import (
        validate_geometry,
        safe_unary_union,
        safe_collect_geometry,
        safe_as_geometry_collection,
        extract_polygons_from_collection,
        get_geometry_type_name
    )

    raw_geometries = [f.geometry() for f in features if f.hasGeometry()]
    logger.debug(f"[Spatialite] process_spatialite_geometries: {len(raw_geometries)} geometries")

    if len(raw_geometries) == 0:
        logger.error("[Spatialite] No geometries found in features")
        return None

    geometries = []
    target_crs = QgsCoordinateReferenceSystem(context.source_layer_crs_authid)

    # Setup reprojection
    transform = None
    if context.has_to_reproject_source_layer and context.source_crs:
        source_crs_obj = QgsCoordinateReferenceSystem(context.source_crs.authid())
        transform = QgsCoordinateTransform(source_crs_obj, target_crs, context.PROJECT)
        logger.debug(f"[Spatialite] Will reproject from {context.source_crs.authid()} to {context.source_layer_crs_authid}")

    # v4.2.8: Cancel check interval for geometry processing loop
    cancel_check_interval = 100

    for i, geometry in enumerate(raw_geometries):
        # v4.2.8: Periodic cancellation check
        if cancel_check and i > 0 and i % cancel_check_interval == 0:
            if cancel_check():
                logger.info(f"[Spatialite] Geometry processing canceled at {i}/{len(raw_geometries)} geometries")
                return None

        if geometry.isEmpty():
            continue

        geom_copy = QgsGeometry(geometry)

        # Centroid optimization
        # ORDER OF APPLICATION: Centroid first, then the only part of a multipart, then reprojection
        # This creates points from source geometries before union to WKT
        # Use pointOnSurface (guaranteed inside polygon) instead of centroid()
        # which can fall outside concave polygons (e.g. communes along rivers)
        if context.param_use_centroids_source_layer:
            centroid = geom_copy.pointOnSurface()
            if centroid and not centroid.isEmpty():
                geom_copy = centroid
                logger.debug("[Spatialite] Converted to pointOnSurface")

        # 2026-12-16: a geometry of one part only. convertToSingleType() keeps the first part
        # and drops the others: a town with an island filtered by the mainland alone.
        if geom_copy.isMultipart() and geom_copy.constGet().numGeometries() == 1:
            geom_copy.convertToSingleType()

        if transform:
            geom_copy.transform(transform)

        # Log buffer info (buffer applied via SQL, not here)
        if context.param_buffer_value and context.param_buffer_value != 0:
            buffer_type = "expansion" if context.param_buffer_value > 0 else "erosion"
            logger.debug(f"[Spatialite] Buffer of {context.param_buffer_value}m ({buffer_type}) via ST_Buffer() in SQL")

        geometries.append(geom_copy)

    if len(geometries) == 0:
        logger.error("[Spatialite] No valid geometries after processing")
        return None

    # Dissolve using unaryUnion
    # 2026-10-17: not with a buffer expression. Its distance is evaluated
    # per source feature (the attributes are lost in a union), so every
    # SpatiaLite / GeoPackage target goes to the OGR backend, which buffers
    # each feature and unites afterwards; this WKT is not used for them.
    if context.param_buffer_expression and str(context.param_buffer_expression).strip():
        logger.info(f"[Spatialite] Buffer expression: no dissolve of the {len(geometries)} source geometries")
        collected_geometry = safe_collect_geometry(geometries)
    else:
        logger.info(f"[Spatialite] Applying dissolve (unaryUnion) on {len(geometries)} geometries")
        collected_geometry = safe_unary_union(geometries)

    if collected_geometry is None:
        logger.warning("[Spatialite] unaryUnion failed, falling back to safe_collect_geometry")
        collected_geometry = safe_collect_geometry(geometries)

    if collected_geometry is None:
        logger.error("[Spatialite] Both unaryUnion and collect failed")
        return None

    collected_type = get_geometry_type_name(collected_geometry)
    logger.info(f"[Spatialite] Dissolved geometry type: {collected_type}")

    # Handle GeometryCollection conversion
    if 'GeometryCollection' in collected_type:
        logger.warning(f"[Spatialite] Dissolve produced {collected_type} - converting to homogeneous type")

        has_polygons = any('Polygon' in get_geometry_type_name(g) for g in geometries if validate_geometry(g))
        has_lines = any('Line' in get_geometry_type_name(g) for g in geometries if validate_geometry(g))
        has_points = any('Point' in get_geometry_type_name(g) for g in geometries if validate_geometry(g))

        if has_polygons:
            polygon_parts = extract_polygons_from_collection(collected_geometry)
            if polygon_parts:
                collected_geometry = safe_collect_geometry(polygon_parts)
                if collected_geometry and 'GeometryCollection' in get_geometry_type_name(collected_geometry):
                    converted = collected_geometry.convertToType(QgsWkbTypes.GeometryType.PolygonGeometry, True)
                    if converted and not converted.isEmpty():
                        collected_geometry = converted
        elif has_lines:
            line_parts = []
            for part in safe_as_geometry_collection(collected_geometry):
                part_type = get_geometry_type_name(part)
                if 'Line' in part_type:
                    if 'Multi' in part_type:
                        for sub_part in safe_as_geometry_collection(part):
                            line_parts.append(sub_part)
                    else:
                        line_parts.append(part)
            if line_parts:
                collected_geometry = safe_collect_geometry(line_parts)
        elif has_points:
            point_parts = []
            for part in safe_as_geometry_collection(collected_geometry):
                part_type = get_geometry_type_name(part)
                if 'Point' in part_type:
                    if 'Multi' in part_type:
                        for sub_part in safe_as_geometry_collection(part):
                            point_parts.append(sub_part)
                    else:
                        point_parts.append(part)
            if point_parts:
                collected_geometry = safe_collect_geometry(point_parts)

    # Drop Z/M values for Spatialite compatibility
    if QgsWkbTypes.hasZ(collected_geometry.wkbType()) or QgsWkbTypes.hasM(collected_geometry.wkbType()):
        original_type = get_geometry_type_name(collected_geometry)
        abstract_geom = collected_geometry.constGet()
        if abstract_geom:
            cloned = abstract_geom.clone()
            cloned.dropZValue()
            cloned.dropMValue()
            collected_geometry = QgsGeometry(cloned)
            logger.info(f"[Spatialite]   ✓ Dropped Z/M: {original_type} → {get_geometry_type_name(collected_geometry)}")

    # 2026-09-13: apply the static buffer once here (see _apply_static_buffer)
    context.buffer_applied_in_wkt = False
    buffered_geometry = _apply_static_buffer(collected_geometry, context)
    if buffered_geometry is not None:
        collected_geometry = buffered_geometry
        context.buffer_applied_in_wkt = True

    # Generate WKT with optimized precision
    crs_authid = context.source_layer_crs_authid
    if context.geometry_to_wkt:
        wkt = context.geometry_to_wkt(collected_geometry, crs_authid)
    else:
        wkt = collected_geometry.asWkt()

    geom_type = wkt.split('(')[0].strip() if '(' in wkt else 'Unknown'
    logger.info(f"[Spatialite]   Final geometry type: {geom_type}")
    logger.info(f"[Spatialite]   📏 WKT length: {len(wkt):,} chars")

    # 2026-10-17: the source WKT is never simplified (it used to be, by up
    # to 100 m, then 1 m for Intersects / Disjoint). The expression builder
    # inlines it while that is cheap and hands the layer to the OGR backend
    # otherwise, both exact.

    # Escape single quotes for SQL
    return wkt.replace("'", "''")


def _source_cache_variant(context: SpatialiteSourceContext) -> tuple:
    """Inputs of the source WKT that the geometry cache key must also hold.

    2026-10-16: features, buffer distance, CRS, layer and subset were the
    whole key; the predicates and the buffer shape are part of it too.
    """
    return (
        tuple(sorted(str(p) for p in (context.predicates or ()))),
        context.param_buffer_segments,
        str(context.param_buffer_type),
        context.param_buffer_expression or '',
        bool(context.param_use_centroids_source_layer),
    )


def _build_buffer_state(context: SpatialiteSourceContext) -> Dict:
    """Buffer state stored in ``task_parameters['infos']`` for the expression builders.

    ``applied_in_wkt`` (2026-09-13) tells SpatialiteExpressionBuilder that the
    static buffer is already part of the source WKT, so no ``ST_Buffer()`` is
    added to the subset strings.
    """
    buffer_value = context.param_buffer_value or 0
    existing_buffer_state = {}
    if context.task_parameters and 'infos' in context.task_parameters:
        existing_buffer_state = context.task_parameters['infos'].get('buffer_state', {}) or {}

    is_multi_step = existing_buffer_state.get('is_pre_buffered', False)
    previous_buffer_value = existing_buffer_state.get('buffer_value', 0)
    reuse_previous = is_multi_step and previous_buffer_value == buffer_value

    buffer_state = {
        'has_buffer': buffer_value != 0,
        'buffer_value': buffer_value,
        'is_pre_buffered': reuse_previous,
        'buffer_column': 'geom_buffered' if reuse_previous else 'geom',
        'previous_buffer_value': previous_buffer_value if is_multi_step else None,
        'applied_in_wkt': bool(context.buffer_applied_in_wkt),
    }

    if reuse_previous and buffer_value != 0:
        logger.info(f"[Spatialite]   ✓ Multi-step: Reusing existing {buffer_value}m buffer")
    return buffer_state


def prepare_spatialite_source_geom(context: SpatialiteSourceContext) -> SpatialiteSourceResult:
    """
    Prepare source geometry for Spatialite filtering.

    EPIC-1 Phase E4-S8: Main orchestration function extracted from filter_task.py.
    Converts selected features to WKT format for use in Spatialite spatial queries.
    Handles reprojection, buffering, caching, and geometry optimization.

    Supports all geometry types including non-linear geometries:
    - CIRCULARSTRING, COMPOUNDCURVE, CURVEPOLYGON, MULTICURVE, MULTISURFACE

    Performance: Uses cache to avoid recalculating for multiple layers.

    Args:
        context: SpatialiteSourceContext with all required parameters

    Returns:
        SpatialiteSourceResult with WKT and metadata

    Raises:
        SourceSelectionError: The source selection keeps no feature or
            cannot be read (adapters/backends/source_refusal.py).
    """
    source_layer = context.source_layer

    if not source_layer:
        return SpatialiteSourceResult(
            success=False,
            error_message="No source layer provided"
        )

    # Step 1: Determine source mode
    mode, metadata = determine_spatialite_source_mode(context)
    logger.info(f"[Spatialite] Source mode: {mode}")

    # Step 2: Check cache first
    current_subset = source_layer.subsetString() or ''
    layer_id = id_of(source_layer)

    if context.geom_cache:
        # Get features for cache key (we need to resolve first for proper cache lookup)
        # For now, check if we have cached data
        pass  # Cache lookup moved after feature resolution for proper key

    # Step 3: Resolve features
    features, recovery_attempted = resolve_spatialite_features(context, mode, metadata)

    if not features:
        if recovery_attempted:
            logger.error("[Spatialite] BLOCKING fallback - recovery was attempted")
            return SpatialiteSourceResult(
                success=False,
                error_message="Cannot recover source features. Verify selection before filtering."
            )

        # Expression fallback. 2026-11-12: no "final fallback" to every feature
        # of the layer any more: an expression that keeps nothing, or cannot be
        # read, is refused (the targets were filtered by the whole source).
        filter_to_use = _source_filter_expression(context)
        if filter_to_use:
            from ..source_refusal import SourceSelectionError, source_selection_refusal
            if mode != SourceMode.FALLBACK:  # FALLBACK has just read it
                scope = source_layer
                if context.selection_reads_whole_layer and source_layer.subsetString():
                    # 2026-11-12: replaced (or OR): an old subset keeping nothing
                    # says nothing of the new selection
                    scope = _unfiltered_copy(source_layer) or source_layer
                try:
                    features = _features_matching(scope, filter_to_use, source_layer, context.task_parameters)
                except SourceSelectionError:
                    # The layer read by its mode showed nothing already; the
                    # expression may be the SQL of its provider, not QGIS.
                    features = []
            if not features:
                raise source_selection_refusal(name_of(source_layer))

    if not features:
        return SpatialiteSourceResult(
            success=False,
            error_message="No features found for geometry preparation"
        )

    logger.info(f"[Spatialite] Processing {len(features)} features")
    logger.debug(f"[Spatialite] Buffer value: {context.param_buffer_value}")
    logger.debug(f"[Spatialite] Target CRS: {context.source_layer_crs_authid}")

    # Step 4: Check cache with proper key
    # 2026-10-16: ``is not None`` (an empty GeometryCache is falsy, so the
    # cache was never filled) and the GeometryCache keyword API (the old
    # positional call matched SourceGeometryCache and would have raised);
    # the key now holds the predicates too (_source_cache_variant).
    cache_variant = _source_cache_variant(context)
    if context.geom_cache is not None:
        cached_geom = context.geom_cache.get(
            layer_id=layer_id,
            feature_ids=features,
            buffer_value=context.param_buffer_value,
            target_crs_authid=context.source_layer_crs_authid,
            subset_string=current_subset,
            variant=cache_variant
        )

        if cached_geom is not None:
            cached_wkt = cached_geom.get('wkt')
            wkt_type = cached_wkt.split('(')[0].strip() if cached_wkt else 'Unknown'

            # Validate cache - check if buffer expected but cached is LineString
            cache_is_valid = True
            if context.param_buffer_value and context.param_buffer_value != 0:
                if 'LineString' in wkt_type or 'Line' in wkt_type:
                    logger.error("[Spatialite] ❌ CACHE BUG DETECTED - stale geometry without buffer")
                    context.geom_cache.clear()
                    cache_is_valid = False

            if cache_is_valid:
                logger.info("[Spatialite] ✓ Using CACHED source geometry for Spatialite")
                # 2026-09-13: the cached WKT may already carry the static buffer
                context.buffer_applied_in_wkt = bool(cached_geom.get('buffer_applied', False))
                return SpatialiteSourceResult(
                    wkt=cached_wkt,
                    success=True,
                    feature_count=len(features),
                    geometry_type=wkt_type,
                    from_cache=True,
                    buffer_state=_build_buffer_state(context)
                )

    # Step 5: Process geometries
    wkt = process_spatialite_geometries(features, context)

    if not wkt:
        return SpatialiteSourceResult(
            success=False,
            error_message="Geometry processing failed"
        )

    geom_type = wkt.split('(')[0].strip() if '(' in wkt else 'Unknown'
    logger.info(f"[Spatialite]   WKT length: {len(wkt)} chars")
    logger.info("[Spatialite] === prepare_spatialite_source_geom END ===")

    # Step 6: Build buffer state for multi-step filters
    buffer_state = _build_buffer_state(context)

    # Step 7: Store in cache
    if context.geom_cache is not None:
        context.geom_cache.put(
            layer_id=layer_id,
            geometry={'wkt': wkt, 'buffer_applied': context.buffer_applied_in_wkt},
            feature_ids=features,
            buffer_value=context.param_buffer_value,
            target_crs_authid=context.source_layer_crs_authid,
            subset_string=current_subset,
            variant=cache_variant
        )
        logger.info("[Spatialite] ✓ Source geometry computed and CACHED")

    return SpatialiteSourceResult(
        wkt=wkt,
        success=True,
        feature_count=len(features),
        geometry_type=geom_type,
        from_cache=False,
        buffer_state=buffer_state
    )


try:
    from ....filtermate_core.sql.spatialite.qgis_expression import qgis_expression_to_spatialite  # noqa: F401  (moved to the host-free core)
except ImportError:  # imported from the repository root (tests)
    from filtermate_core.sql.spatialite.qgis_expression import qgis_expression_to_spatialite  # noqa: F401

try:
    from ....filtermate_core.domain.cross_filter import quote_identifier
    from ....filtermate_core.domain.layer_facts import id_of, layer_features, name_of, source_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.cross_filter import quote_identifier
    from filtermate_core.domain.layer_facts import id_of, layer_features, name_of, source_of


def build_spatialite_query(
    sql_subset_string: str,
    table_name: str,
    geom_key_name: str,
    primary_key_name: str,
    custom: bool,
    buffer_expression: str = None,
    buffer_value: float = None,
    buffer_segments: int = 8,
    buffer_type: str = "Round",
    task_parameters: dict = None
) -> str:
    """
    Build Spatialite query for simple or complex (buffered) subsets.

    EPIC-1 Phase E4-S2: Extracted from filter_task.py line 10616 (64 lines)

    Args:
        sql_subset_string: SQL query for subset
        table_name: Source table name
        geom_key_name: Geometry field name
        primary_key_name: Primary key field name
        custom: Whether custom buffer expression is used
        buffer_expression: QGIS expression for dynamic buffer
        buffer_value: Static buffer value in meters
        buffer_segments: Number of segments for round buffers
        buffer_type: Buffer type ('Round', 'Flat', 'Square')
        task_parameters: Task parameters dict

    Returns:
        str: Spatialite SELECT query
    """
    if custom is False:
        # Simple subset - use query as-is
        return sql_subset_string

    # Complex subset with buffer (adapt from PostgreSQL logic)
    buffer_expr = (
        qgis_expression_to_spatialite(buffer_expression)
        if buffer_expression
        else str(buffer_value)
    )

    # Build ST_Buffer style parameters (quad_segs for segments, endcap for type)
    buffer_type_mapping = {
        "Round": "round",
        "Flat": "flat",
        "Square": "square"
    }
    buffer_type_str = (
        task_parameters.get("filtering", {}).get("buffer_type", "Round")
        if task_parameters
        else buffer_type
    )
    endcap_style = buffer_type_mapping.get(buffer_type_str, "round")
    quad_segs = buffer_segments

    # Build style string for Spatialite ST_Buffer
    style_params = f"quad_segs={quad_segs}"
    if endcap_style != 'round':
        style_params += f" endcap={endcap_style}"

    # Build Spatialite SELECT (similar to PostgreSQL CREATE MATERIALIZED VIEW)
    # Note: Spatialite uses same ST_Buffer syntax as PostGIS
    query = f"""
        SELECT
            ST_Buffer({geom_key_name}, {buffer_expr}, '{style_params}') as {geom_key_name},
            {primary_key_name},
            {buffer_expr} as buffer_value
        FROM {table_name}
        WHERE {primary_key_name} IN ({sql_subset_string})
    """  # nosec B608 - identifiers quoted, values are numeric ids or SQL fragments FilterMate built from QGIS layer metadata

    return query


def apply_spatialite_subset(
    layer,
    name: str,
    primary_key_name: str,
    sql_subset_string: str,
    cur=None,
    conn=None,
    current_seq_order: int = 0,
    session_id: str = None,
    project_uuid: str = None,
    source_layer_id: str = None,
    queue_subset_func=None
) -> bool:
    """
    Apply subset string to layer and update history.

    EPIC-1 Phase E4-S4: Extracted from filter_task.py line 10591 (44 lines)

    Args:
        layer: QGIS vector layer
        name: Temp table name
        primary_key_name: Primary key field name
        sql_subset_string: Original SQL subset string for history
        cur: Spatialite cursor for history
        conn: Spatialite connection for history
        current_seq_order: Sequence order for history
        session_id: Session ID for multi-client isolation
        project_uuid: Project UUID for history
        source_layer_id: Source layer ID for history
        queue_subset_func: Function to queue subset string for main thread

    Returns:
        bool: True if successful
    """
    # Build session-prefixed name for multi-client isolation
    session_name = f"{resolve_session_id(session_id)}_{name}"

    # Apply subset string to layer (reference temp table)
    # v4.4.4: Use fm_temp_ prefix for new tables
    key = quote_identifier(primary_key_name)
    layer_subsetString = (
        f'{key} IN '
        f'(SELECT {key} FROM fm_temp_{session_name})'  # nosec B608
    )
    logger.debug(f"[Spatialite] Applying Spatialite subset string: {layer_subsetString}")

    # THREAD SAFETY: Queue subset string for application in finished()
    if queue_subset_func:
        queue_subset_func(layer, layer_subsetString)

    # EPIC-1 E4-S9: Use centralized HistoryRepository instead of direct SQL
    if cur and conn and project_uuid:
        history_repo = HistoryRepository(conn, cur)
        try:
            history_repo.insert(
                project_uuid=project_uuid,
                layer_id=id_of(layer),
                subset_string=sql_subset_string,
                seq_order=current_seq_order,
                source_layer_id=source_layer_id or ''
            )
        except Exception as e:
            logger.warning(f"[Spatialite] Failed to update Spatialite history: {e}")
        finally:
            history_repo.close()

    return True


def manage_spatialite_subset(
    layer,
    sql_subset_string: str,
    primary_key_name: str,
    geom_key_name: str,
    name: str,
    custom: bool = False,
    cur=None,
    conn=None,
    current_seq_order: int = 0,
    session_id: str = None,
    project_uuid: str = None,
    source_layer_id: str = None,
    queue_subset_func=None,
    get_spatialite_datasource_func=None,
    task_parameters: dict = None
) -> bool:
    """
    Handle Spatialite temporary tables for filtering.

    EPIC-1 Phase E4-S4: Extracted from filter_task.py line 10635 (66 lines)

    Alternative to PostgreSQL materialized views using create_temp_spatialite_table().

    Args:
        layer: QGIS vector layer
        sql_subset_string: SQL query for subset
        primary_key_name: Primary key field name
        geom_key_name: Geometry field name
        name: Unique name for temp table
        custom: Whether custom buffer expression is used
        cur: Spatialite cursor for history
        conn: Spatialite connection for history
        current_seq_order: Sequence order for history
        session_id: Session ID for multi-client isolation
        project_uuid: Project UUID for history
        source_layer_id: Source layer ID for history
        queue_subset_func: Function to queue subset string for main thread
        get_spatialite_datasource_func: Function to get datasource info
        task_parameters: Task parameters dict for buffer options

    Returns:
        bool: True if successful
    """
    try:
        from ....infrastructure.database.sql_utils import create_temp_spatialite_table
    except ImportError:
        logger.error("[Spatialite] create_temp_spatialite_table not available")
        return False

    # Get datasource information
    if get_spatialite_datasource_func:
        db_path, table_name, layer_srid, is_native_spatialite = (
            get_spatialite_datasource_func(layer)
        )
    else:
        # Fallback: assume it's a native Spatialite layer
        db_path = source_of(layer).split('|')[0]
        table_name = source_of(layer).split('table=')[1].split(' ')[0] if 'table=' in source_of(layer) else name_of(layer)
        layer_srid = layer.crs().authid().split(':')[1] if layer.crs().authid() else '4326'
        is_native_spatialite = True

    # For non-Spatialite layers, use QGIS subset string directly
    if not is_native_spatialite:
        if queue_subset_func:
            queue_subset_func(layer, sql_subset_string)
        return True

    # Build Spatialite query (simple or buffered)
    spatialite_query = build_spatialite_query(
        sql_subset_string=sql_subset_string,
        table_name=table_name,
        geom_key_name=geom_key_name,
        primary_key_name=primary_key_name,
        custom=custom,
        task_parameters=task_parameters
    )

    # Create the temporary table with the session-prefixed name apply_spatialite_subset()
    # reads (fm_temp_<session>_<name>): the table that is created, the subset that is set
    # and the cleanup (cleanup_session_temp_tables, "Clear Temp Tables") must agree on it.
    # It is created in the layer's own database, not in FilterMate's: the subset string
    # is evaluated by the layer's provider on its own connection to that file, which
    # cannot see a table that lives in another database.
    session_id = resolve_session_id(session_id, task_parameters)
    session_name = f"{session_id}_{name}"
    temp_table_name = f"fm_temp_{session_name}"
    logger.info(
        f"Creating Spatialite temp table '{temp_table_name}' "
        f"(session: {session_id})"
    )

    success = create_temp_spatialite_table(
        db_path=db_path,
        table_name=temp_table_name,
        sql_query=spatialite_query,
        geom_field=geom_key_name,
        srid=layer_srid
    )

    if not success:
        logger.error("[Spatialite] Failed to create Spatialite temp table")
        return False

    # Apply subset and update history
    return apply_spatialite_subset(
        layer=layer,
        name=name,
        primary_key_name=primary_key_name,
        sql_subset_string=sql_subset_string,
        cur=cur,
        conn=conn,
        current_seq_order=current_seq_order,
        session_id=session_id,
        project_uuid=project_uuid,
        source_layer_id=source_layer_id,
        queue_subset_func=queue_subset_func
    )


def get_last_subset_info(cur, layer, project_uuid: str, conn=None) -> tuple:
    """
    Get the last subset information for a layer from history.

    EPIC-1 Phase E4-S4: Extracted from filter_task.py line 10703 (28 lines)

    Args:
        cur: Database cursor
        layer: QgsVectorLayer
        project_uuid: Project UUID
        conn: Database connection (optional, for HistoryRepository)

    Returns:
        tuple: (last_subset_id, last_seq_order, layer_name, sanitized_name)
    """
    from ....infrastructure.database.sql_utils import sanitize_sql_identifier

    layer_name = name_of(layer)
    # Use sanitize_sql_identifier to handle all special chars (em-dash, etc.)
    name = sanitize_sql_identifier(id_of(layer).replace(layer_name, ''))

    # EPIC-1 E4-S9: Use centralized HistoryRepository if connection available
    if conn:
        history_repo = HistoryRepository(conn, cur)
        try:
            last_entry = history_repo.get_last_entry(project_uuid, id_of(layer))
            if last_entry:
                return last_entry.id, last_entry.seq_order, layer_name, name
            else:
                return None, 0, layer_name, name
        except Exception as e:
            logger.warning(f"[Spatialite] Failed to get last subset info via repository: {e}")
            return None, 0, layer_name, name
        finally:
            history_repo.close()

    # Fallback to direct SQL if no connection provided
    try:
        cur.execute(
            """SELECT * FROM fm_subset_history
               WHERE fk_project = ? AND layer_id = ?
               ORDER BY seq_order DESC LIMIT 1;""",
            (project_uuid, id_of(layer))
        )

        results = cur.fetchall()
        if len(results) == 1:
            result = results[0]
            return result[0], result[5], layer_name, name
        else:
            return None, 0, layer_name, name
    except Exception as e:
        logger.warning(f"[Spatialite] Failed to get last subset info: {e}")
        return None, 0, layer_name, name


def cleanup_session_temp_tables(
    db_path: str,
    session_id: Optional[str] = None,
    exclude_referenced_by: Iterable[str] = ()
) -> int:
    """
    Clean up all temporary tables for a specific session.

    EPIC-1 Phase E4-S4: New function for session cleanup

    Drops the temporary tables (and their R-tree indexes) named
    ``fm_temp_<session_id>_*`` (legacy ``mv_<session_id>_*``). The match is exact
    and case-sensitive, and a table registered as a GeoPackage layer is never
    dropped. Should be called when closing the plugin or resetting.

    Args:
        db_path: Path to Spatialite database
        session_id: Session identifier prefix. Without one nothing is dropped
            (callers that only know the database get 0, not an error).
        exclude_referenced_by: Subset strings of the layers that are filtered right now:
            a table they name is kept (its layer would lose its filter).

    Returns:
        int: Number of tables cleaned up
    """
    from ....infrastructure.database.temp_objects import drop_filtermate_temp_tables

    if not session_id or not db_path:
        return 0

    count = len(drop_filtermate_temp_tables(
        db_path, session_id=session_id, exclude_referenced_by=exclude_referenced_by))
    if count > 0:
        logger.info(
            f"Cleaned up {count} Spatialite temp table(s) "
            f"for session {session_id}"
        )
    return count


def normalize_column_names_for_spatialite(
    expression: str,
    field_names: list
) -> str:
    """
    Normalize column names in expression for Spatialite.

    EPIC-1 Phase E4-S4: Spatialite equivalent of PostgreSQL function

    Spatialite is case-insensitive for column names by default,
    but we still need to ensure proper quoting.

    Args:
        expression: SQL expression string
        field_names: List of actual field names from the layer

    Returns:
        str: Expression with properly quoted column names
    """
    import re

    if not expression or not field_names:
        return expression

    result_expression = expression

    # Find all unquoted column references that match field names
    for field_name in field_names:
        # Pattern: word boundary + field name + word boundary (not already quoted)
        pattern = r'(?<!")\b' + re.escape(field_name) + r'\b(?!")'
        replacement = f'"{field_name}"'
        result_expression = re.sub(pattern, replacement, result_expression)

    return result_expression
