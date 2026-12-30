"""
Geometry Preparation Service for Multi-Backend Filtering

This module handles geometry preparation logic for different provider backends
(PostgreSQL, Spatialite, OGR) during spatial filtering operations.

Extracted from FilterTask as part of God Class refactoring (Phase E6-S3).

Enhanced January 2026 (BMAD Optimization Priority 1):
- Added geometry simplification and validation methods
- Added WKT conversion utilities
- Added buffer-aware tolerance calculations
- Extracted from filter_task.py to reduce complexity
"""

import logging
from typing import Optional, List

from qgis.core import (
    QgsVectorLayer, QgsGeometry, QgsWkbTypes, QgsCoordinateReferenceSystem, QgsFeature
)

try:
    from ...filtermate_core.domain.layer_facts import layer_features
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import layer_features

logger = logging.getLogger('FilterMate.Services.GeometryPreparer')

# Provider constants
PROVIDER_POSTGRES = 'postgresql'


# ==============================================================================
# GEOMETRY CONVERSION UTILITIES (Extracted from filter_task.py)
# ==============================================================================

def geometry_to_wkt(geometry: QgsGeometry, crs_authid: Optional[str] = None) -> str:
    """
    Convert geometry to WKT with optimized precision based on CRS.

    Args:
        geometry: QGIS geometry to convert
        crs_authid: CRS authority ID (e.g., 'EPSG:4326')

    Returns:
        WKT string representation
    """
    if geometry is None or geometry.isEmpty():
        return ""

    precision = get_wkt_precision(crs_authid)
    wkt = geometry.asWkt(precision)
    logger.debug(f"WKT precision: {precision} decimals (CRS: {crs_authid})")
    return wkt


def get_wkt_precision(crs_authid: Optional[str]) -> int:
    """
    Get optimal WKT precision based on CRS type.

    Args:
        crs_authid: CRS authority ID

    Returns:
        Number of decimal places for WKT coordinates
    """
    if not crs_authid:
        return 6  # Default precision

    # Geographic CRS: 8 decimal places (~1.1mm precision)
    if 'EPSG:4326' in crs_authid or 'EPSG:4269' in crs_authid:
        return 8

    # Projected CRS: 2 decimal places (cm precision)
    return 2


def get_buffer_aware_tolerance(
    buffer_value: Optional[float],
    buffer_segments: int,
    buffer_type: int,
    extent_size: float,
    is_geographic: bool = False
) -> float:
    """
    Calculate optimal simplification tolerance considering buffer parameters.

    Args:
        buffer_value: Buffer distance
        buffer_segments: Number of buffer segments
        buffer_type: Buffer end cap style (0=round, 1=flat, 2=square)
        extent_size: Size of geometry extent
        is_geographic: Whether CRS is geographic

    Returns:
        Tolerance value for simplification
    """
    try:
        try:
            from ...filtermate_core.services.buffer_service import BufferService, BufferConfig, BufferEndCapStyle
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.services.buffer_service import BufferService, BufferConfig, BufferEndCapStyle
        config = BufferConfig(
            distance=buffer_value or 0,
            segments=buffer_segments,
            end_cap_style=BufferEndCapStyle(buffer_type)
        )
        return BufferService().calculate_buffer_aware_tolerance(config, extent_size, is_geographic)
    except ImportError:
        logger.warning("BufferService not available, using basic tolerance calculation")
        # Fallback: 0.1% of extent or 1/1000 of buffer distance
        if buffer_value:
            return buffer_value / 1000
        return extent_size / 1000 if extent_size > 0 else 0.001


def aggressive_geometry_repair(geometry: QgsGeometry) -> QgsGeometry:
    """
    Aggressively repair invalid geometry using multiple strategies.

    Args:
        geometry: Geometry to repair

    Returns:
        Repaired geometry
    """
    try:
        from ..geometry import aggressive_geometry_repair as core_repair
        return core_repair(geometry)
    except ImportError:
        logger.warning("core.geometry.aggressive_geometry_repair not available, using basic repair")
        # Fallback: basic buffer(0) repair
        if geometry and not geometry.isEmpty():
            if not geometry.isGeosValid():
                repaired = geometry.buffer(0, 5)
                if repaired and not repaired.isEmpty():
                    return repaired
        return geometry


def repair_invalid_geometries(
    layer: QgsVectorLayer,
    verify_spatial_index_fn=None
) -> QgsVectorLayer:
    """
    Validate and repair all invalid geometries in layer.

    Args:
        layer: Layer to repair
        verify_spatial_index_fn: Optional function to verify spatial index

    Returns:
        Layer with repaired geometries
    """
    try:
        from ..geometry import repair_invalid_geometries as core_repair
        return core_repair(
            layer=layer,
            verify_spatial_index_fn=verify_spatial_index_fn
        )
    except ImportError:
        logger.warning("core.geometry.repair_invalid_geometries not available")
        return layer


# ==============================================================================
# LAYER CONVERSION UTILITIES (Extracted from filter_task.py)
# ==============================================================================

def copy_filtered_layer_to_memory(
    layer: QgsVectorLayer,
    layer_name: str = "filtered_copy"
) -> QgsVectorLayer:
    """
    Copy filtered layer to memory layer.

    Args:
        layer: Source layer (with possible subset filter)
        layer_name: Name for memory layer

    Returns:
        Memory layer with filtered features
    """
    try:
        from ..ports import get_backend_services
        adapter = get_backend_services().get_geometry_preparation_adapter()
        if not adapter:
            raise ImportError("GeometryPreparationAdapter not available")
        result = adapter.copy_filtered_to_memory(layer, layer_name)
        if result.success and result.layer:
            return result.layer
        raise Exception(f"Failed to copy filtered layer: {result.error_message or 'Unknown'}")
    except ImportError as e:
        logger.error(f"GeometryPreparationAdapter not available: {e}")
        raise


def copy_selected_features_to_memory(
    layer: QgsVectorLayer,
    layer_name: str = "selected_copy"
) -> QgsVectorLayer:
    """
    Copy selected features to memory layer.

    Args:
        layer: Source layer with selection
        layer_name: Name for memory layer

    Returns:
        Memory layer with selected features
    """
    try:
        from ..ports import get_backend_services
        adapter = get_backend_services().get_geometry_preparation_adapter()
        if not adapter:
            raise ImportError("GeometryPreparationAdapter not available")
        result = adapter.copy_selected_to_memory(layer, layer_name)
        if result.success and result.layer:
            return result.layer
        raise Exception(f"Failed to copy selected features: {result.error_message or 'Unknown'}")
    except ImportError as e:
        logger.error(f"GeometryPreparationAdapter not available: {e}")
        raise


def create_memory_layer_from_features(
    features: List[QgsFeature],
    crs: QgsCoordinateReferenceSystem,
    layer_name: str = "from_features"
) -> Optional[QgsVectorLayer]:
    """
    Create memory layer from feature list.

    Args:
        features: List of QgsFeature objects
        crs: Coordinate reference system
        layer_name: Name for memory layer

    Returns:
        Memory layer or None on failure
    """
    try:
        from ..ports import get_backend_services
        adapter = get_backend_services().get_geometry_preparation_adapter()
        if not adapter:
            logger.error("GeometryPreparationAdapter not available")
            return None
        result = adapter.create_memory_from_features(features, crs, layer_name)
        if result.success and result.layer:
            return result.layer
        logger.error(f"Failed to create memory layer: {result.error_message or 'Unknown'}")
        return None
    except ImportError as e:
        logger.error(f"GeometryPreparationAdapter not available: {e}")
        return None


def convert_layer_to_centroids(layer: QgsVectorLayer) -> Optional[QgsVectorLayer]:
    """
    Convert layer geometries to centroids.

    Args:
        layer: Source layer

    Returns:
        Layer with centroid geometries or None on failure
    """
    try:
        from ..ports import get_backend_services
        adapter = get_backend_services().get_geometry_preparation_adapter()
        if not adapter:
            logger.error("GeometryPreparationAdapter not available")
            return None
        result = adapter.convert_to_centroids(layer)
        if result.success and result.layer:
            return result.layer
        logger.error(f"Failed to convert to centroids: {result.error_message or 'Unknown'}")
        return None
    except ImportError as e:
        logger.error(f"GeometryPreparationAdapter not available: {e}")
        return None


# ==============================================================================
# MAIN PREPARATION FUNCTION (Original from filter_task.py)
# ==============================================================================


def prepare_geometries_by_provider(
    provider_list,
    task_parameters,
    source_layer,
    param_source_provider_type,
    param_buffer_expression,
    layers_dict,
    prepare_postgresql_geom_callback,
    prepare_spatialite_geom_callback,
    prepare_ogr_geom_callback,
    logger=None,
    postgresql_available=True
):
    """
    Prepare source geometries for each provider type.

    This function determines which geometry representations are needed based on
    the target provider backends and prepares them accordingly. It handles:
    - PostgreSQL: EXISTS subquery vs WKT mode decision
    - Spatialite: WKT string preparation with OGR fallback
    - OGR: Layer-based geometry preparation

    Args:
        provider_list: List of unique provider types to prepare (modified in-place)
        task_parameters: Task configuration dictionary
        source_layer: Source QgsVectorLayer
        param_source_provider_type: Source layer provider type string
        param_buffer_expression: Buffer expression string
        layers_dict: Dictionary of target layers by provider type
        prepare_postgresql_geom_callback: Callback to prepare PostgreSQL geometry
        prepare_spatialite_geom_callback: Callback to prepare Spatialite WKT geometry
        prepare_ogr_geom_callback: Callback to prepare OGR layer geometry
        logger: Optional logger instance for output
        postgresql_available: Whether psycopg2 is available

    Returns:
        dict: Prepared geometries with keys:
            - 'success': bool
            - 'postgresql_source_geom': SQL fragment or None
            - 'spatialite_source_geom': WKT string or None
            - 'ogr_source_geom': QgsVectorLayer or None
            - 'spatialite_fallback_mode': bool flag

    Raises:
        SourceSelectionError: The source selection keeps no feature or cannot be
            read. 2026-11-12: let through the SpatiaLite → OGR fallback.
            2026-11-13: raised too when a target of OGR or SpatiaLite has no
            source geometry at all (the source layer was used whole).
    """
    from ...adapters.backends.source_refusal import SourceSelectionError

    # FIX 2026-01-16: CRITICAL - Use print() to force console output

    # Also log normally
    if logger:
        logger.info("🚀 prepare_geometries_by_provider CALLED")
        logger.info(f"  → provider_list: {provider_list}")
        logger.debug(f"  → param_source_provider_type: {param_source_provider_type}")
        logger.info(f"  → postgresql_available: {postgresql_available}")
        logger.info(f"  → layers_dict keys: {list(layers_dict.keys()) if layers_dict else 'None'}")

    from qgis.core import QgsMessageLog, Qgis

    result = {
        'success': True,
        'postgresql_source_geom': None,
        'spatialite_source_geom': None,
        'ogr_source_geom': None,
        'spatialite_fallback_mode': False
    }

    # Bound a service source before ANY backend prepares WKT. Otherwise the
    # SpatiaLite callback can scan it before the later OGR guard runs.
    from ...adapters.qgis.source_capability_probe import capability_for_layer
    capability = capability_for_layer(source_layer)
    bounded_features = None
    if capability and capability.is_remote_service:
        from ...adapters.backends.ogr.filter_executor import _remote_message
        bounded = prepare_ogr_geom_callback()
        if bounded is None:
            raise ValueError(_remote_message('incomplete_source'))
        result['ogr_source_geom'] = bounded
        source_layer = bounded
        bounded_features = task_parameters.get('task', {}).get('_bounded_remote_source_features')
        if bounded_features is None:
            bounded_features = getattr(bounded, '_filtermate_raw_features', None)
        if bounded_features is None:
            raise ValueError(_remote_message('incomplete_source'))

    def prepare_scoped_wkt():
        """Supply raw source coordinates only while the WKT callback runs."""
        if bounded_features is None:
            return prepare_spatialite_geom_callback()
        section = task_parameters.setdefault('task', {})
        missing = object()
        original = section.get('features', missing)
        section['features'] = bounded_features
        try:
            return prepare_spatialite_geom_callback()
        finally:
            if original is missing:
                section.pop('features', None)
            else:
                section['features'] = original

    # CRITICAL FIX v2.7.3: Use SELECTED/FILTERED feature count, not total table count!
    task_features = task_parameters.get("task", {}).get("features", [])
    if task_features and len(task_features) > 0:
        source_feature_count = len(task_features)
        if logger:
            # 2026-12-28: without the total, which called the layer from the worker for this log alone
            logger.info(f"Using task_features count for WKT decision: {source_feature_count} selected features")
    else:
        source_feature_count = source_layer.featureCount()
        if logger:
            logger.info(f"Using source_layer featureCount for WKT decision: {source_feature_count} total features")

    # CRITICAL FIX v2.7.15 + v4.0.3 (2026-01-16): Check if source is PostgreSQL with connection
    # CRITICAL: IGNORE the stored postgresql_connection_available flag - it may be stale from old config
    # Instead, trust the module-level postgresql_available flag which reflects actual psycopg2 availability
    source_is_postgresql = (
        param_source_provider_type == PROVIDER_POSTGRES and
        postgresql_available  # Use module-level flag, NOT stored config value
    )

    postgresql_needs_wkt = (
        'postgresql' in provider_list and
        postgresql_available and
        source_feature_count <= 50 and  # SIMPLE_WKT_THRESHOLD
        not source_is_postgresql
    )

    # DIAGNOSTIC: Log WKT decision
    if logger:
        logger.debug(
            f"v2.7.15: postgresql_needs_wkt={postgresql_needs_wkt} (count={source_feature_count}, source_is_pg={source_is_postgresql})"
        )
        if postgresql_needs_wkt:
            logger.info(f"PostgreSQL simplified mode: {source_feature_count} features ≤ 50, source is NOT PostgreSQL")
            logger.info("  → Will prepare WKT geometry for direct ST_GeomFromText()")
        elif source_is_postgresql and 'postgresql' in provider_list:
            logger.info(f"PostgreSQL EXISTS mode: source IS PostgreSQL with {source_feature_count} features")
            logger.info("  → Will use EXISTS subquery with table reference (no WKT simplification)")

    # Check if any OGR layer needs Spatialite geometry (WKT)
    # FIX 2026-01-17: ALL OGR layers need WKT for spatial filtering, not just GeoPackages
    # The OGR backend uses WKT in expressions like Intersects(GeomFromText('...'), geometry)
    ogr_needs_spatialite_geom = False
    if 'ogr' in provider_list and layers_dict and 'ogr' in layers_dict:
        # FIX 2026-01-17: Set True for ANY OGR layer, as they all need WKT for spatial predicates
        ogr_needs_spatialite_geom = True
        if logger:
            ogr_layer_count = len(layers_dict['ogr'])
            logger.info(f"  FIX 2026-01-17: {ogr_layer_count} OGR layer(s) detected - will prepare WKT geometry")
            for layer, layer_props in layers_dict['ogr'][:3]:  # Show first 3
                layer_source = layer.source() if hasattr(layer, 'source') else ''
                is_gpkg = any(ext in layer_source.lower() for ext in ['.gpkg', '.sqlite', '.db'])
                gpkg_tag = " (GeoPackage/SQLite)" if is_gpkg else " (Shapefile/other)"
                logger.info(f"    - {layer.name()}{gpkg_tag}")

    # Prepare PostgreSQL source geometry
    has_postgresql_fallback_layers = False

    # FIX 2026-01-16: Log diagnostic for PostgreSQL geometry preparation

    if 'postgresql' in provider_list and postgresql_available:

        # CRITICAL FIX v4.0.3 (2026-01-16): IGNORE stored postgresql_connection_available - may be stale!
        # The module-level postgresql_available flag is the source of truth (psycopg2 actually importable)
        task_parameters.get('infos', {}).get('postgresql_connection_available', 'NOT_SET')

        # Trust module-level flag, not stored config
        source_is_postgresql_with_connection = (
            param_source_provider_type == PROVIDER_POSTGRES and
            postgresql_available  # Module-level flag, NOT stored config
        )

        has_distant_postgresql_with_connection = False
        if layers_dict and 'postgresql' in layers_dict:
            for layer, layer_props in layers_dict['postgresql']:
                # ALSO ignore stored flag for distant layers
                if postgresql_available:
                    has_distant_postgresql_with_connection = True
                if layer_props.get('_postgresql_fallback', False):
                    has_postgresql_fallback_layers = True

        # CRITICAL FIX v2.7.2: ONLY prepare postgresql_source_geom if SOURCE is PostgreSQL
        if source_is_postgresql_with_connection:
            result['postgresql_source_geom'] = prepare_postgresql_geom_callback()
            pg_geom = result['postgresql_source_geom']
            if pg_geom:
                pass  # block was empty
            else:
                pass  # block was empty
        elif has_distant_postgresql_with_connection:
            pass  # block was empty
        else:
            if 'ogr' not in provider_list:
                provider_list.append('ogr')
    else:
        pass  # block was empty

    # CRITICAL FIX: If any PostgreSQL layer uses OGR fallback, we MUST prepare ogr_source_geom
    if has_postgresql_fallback_layers and 'ogr' not in provider_list:
        if logger:
            logger.info("PostgreSQL fallback layers detected - adding OGR to provider list")
        provider_list.append('ogr')

    # Prepare Spatialite source geometry (WKT string) with fallback to OGR
    if 'spatialite' in provider_list or postgresql_needs_wkt or ogr_needs_spatialite_geom:
        if logger:
            logger.debug(f"v2.7.3: Preparing Spatialite/WKT geometry (postgresql_wkt={postgresql_needs_wkt})")
            logger.info("Preparing Spatialite source geometry...")
            logger.info(f"  → Reason: spatialite={'spatialite' in provider_list}, "
                       f"postgresql_wkt={postgresql_needs_wkt}, ogr_spatialite={ogr_needs_spatialite_geom}")
            logger.info(f"  → Features in task: {len(task_parameters['task'].get('features', []))}")

        spatialite_success = False
        try:
            spatialite_geom = prepare_scoped_wkt()
            if spatialite_geom is not None:
                spatialite_success = True
                result['spatialite_source_geom'] = spatialite_geom
                wkt_preview = spatialite_geom[:150] if len(spatialite_geom) > 150 else spatialite_geom
                if logger:
                    logger.info(f"✓ Spatialite source geometry prepared: {len(spatialite_geom)} chars")
                    logger.debug(f"v2.7.3: WKT prepared OK ({len(spatialite_geom)} chars)")
                    logger.info(f"  → WKT preview: {wkt_preview}...")
            else:
                if logger:
                    logger.warning("Spatialite geometry preparation returned None")
                QgsMessageLog.logMessage(
                    "v2.7.3: WARNING - Spatialite geometry preparation returned None!",
                    "FilterMate", Qgis.MessageLevel.Warning
                )
        except SourceSelectionError:
            raise
        except Exception as e:
            if logger:
                logger.warning(f"Spatialite geometry preparation failed: {e}")
            QgsMessageLog.logMessage(
                f"v2.7.3: ERROR - Spatialite geometry preparation failed: {e}",
                "FilterMate", Qgis.MessageLevel.Critical
            )
            if logger:
                import traceback
                logger.debug(f"Traceback: {traceback.format_exc()}")

        # Fallback to OGR if Spatialite failed
        if not spatialite_success:
            if logger:
                logger.info("Falling back to OGR geometry preparation...")
            result['spatialite_fallback_mode'] = True
            try:
                ogr_geom = prepare_ogr_geom_callback()
                if ogr_geom is not None:
                    # CRITICAL FIX: Convert OGR layer geometry to WKT for Spatialite
                    if isinstance(ogr_geom, QgsVectorLayer):
                        all_geoms = []
                        for feature in layer_features(ogr_geom):
                            geom = feature.geometry()
                            if geom and not geom.isEmpty():
                                all_geoms.append(geom)

                        if all_geoms:
                            combined = QgsGeometry.collectGeometry(all_geoms)

                            # CRITICAL FIX: Prevent GeometryCollection from causing issues
                            combined_type = QgsWkbTypes.displayString(combined.wkbType())
                            if 'GeometryCollection' in combined_type:
                                if logger:
                                    logger.warning(f"OGR fallback: collectGeometry produced {combined_type} - converting")

                                has_polygons = any('Polygon' in QgsWkbTypes.displayString(g.wkbType()) for g in all_geoms)
                                has_lines = any('Line' in QgsWkbTypes.displayString(g.wkbType()) for g in all_geoms)
                                has_points = any('Point' in QgsWkbTypes.displayString(g.wkbType()) for g in all_geoms)

                                if has_polygons:
                                    converted = combined.convertToType(QgsWkbTypes.GeometryType.PolygonGeometry, True)
                                elif has_lines:
                                    converted = combined.convertToType(QgsWkbTypes.GeometryType.LineGeometry, True)
                                elif has_points:
                                    converted = combined.convertToType(QgsWkbTypes.GeometryType.PointGeometry, True)
                                else:
                                    converted = None

                                if converted and not converted.isEmpty():
                                    combined = converted
                                    if logger:
                                        logger.info(f"OGR fallback: Converted to {QgsWkbTypes.displayString(combined.wkbType())}")
                                else:
                                    if logger:
                                        logger.warning("OGR fallback: Conversion failed, keeping GeometryCollection")

                            wkt = combined.asWkt()
                            result['spatialite_source_geom'] = wkt.replace("'", "''")
                            if logger:
                                logger.info(f"✓ Converted OGR layer to WKT ({len(result['spatialite_source_geom'])} chars)")
                        else:
                            if logger:
                                logger.warning("OGR layer has no valid geometries for Spatialite fallback")
                            result['spatialite_source_geom'] = None
                    else:
                        result['spatialite_source_geom'] = ogr_geom
                        if logger:
                            logger.info("✓ Successfully used OGR geometry as fallback")
                else:
                    if logger:
                        logger.error("OGR fallback also failed - no geometry available")
                    result['success'] = False
                    return result
            except SourceSelectionError:
                raise
            except Exception as e2:
                if logger:
                    logger.error(f"OGR fallback failed: {e2}")
                result['success'] = False
                return result
            finally:
                result['spatialite_fallback_mode'] = False

    # Prepare OGR geometry if needed
    needs_ogr_geom = (
        'ogr' in provider_list or
        'spatialite' in provider_list or
        param_buffer_expression != '' or
        'postgresql' in provider_list
    )

    if needs_ogr_geom:
        if logger:
            logger.info("Preparing OGR/Spatialite source geometry...")
        if result['ogr_source_geom'] is None:
            result['ogr_source_geom'] = prepare_ogr_geom_callback()

        # DIAGNOSTIC v2.4.11: Log status of all source geometries after preparation
        if logger:
            logger.info("=" * 60)
            logger.info("📊 SOURCE GEOMETRY STATUS AFTER PREPARATION")
            logger.info("=" * 60)

            spatialite_status = "✓ READY" if result['spatialite_source_geom'] else "✗ NOT AVAILABLE"
            spatialite_len = len(result['spatialite_source_geom']) if result['spatialite_source_geom'] else 0
            logger.info(f"  Spatialite (WKT): {spatialite_status} ({spatialite_len} chars)")

            ogr_status = "✓ READY" if result['ogr_source_geom'] else "✗ NOT AVAILABLE"
            ogr_features = result['ogr_source_geom'].featureCount() if (result['ogr_source_geom'] and isinstance(result['ogr_source_geom'], QgsVectorLayer)) else 0
            logger.info(f"  OGR (Layer):      {ogr_status} ({ogr_features} features)")

            postgresql_status = "✓ READY" if result['postgresql_source_geom'] else "✗ NOT AVAILABLE"
            logger.info(f"  PostgreSQL (SQL): {postgresql_status}")

            # CRITICAL: If both Spatialite and OGR are not available, filtering will fail
            if not result['spatialite_source_geom'] and not result['ogr_source_geom']:
                logger.error("=" * 60)
                logger.error("❌ CRITICAL: NO SOURCE GEOMETRY AVAILABLE!")
                logger.error("=" * 60)
                logger.error("  → Both Spatialite (WKT) and OGR (Layer) geometries are None")
                logger.error("  → This will cause ALL layer filtering to FAIL")
                logger.error("  → Possible causes:")
                logger.error("    1. Source layer has no features")
                logger.error("    2. Source layer has no valid geometries")
                logger.error("    3. No features selected/filtered in source layer")
                logger.error("    4. Geometry preparation failed")
                logger.error("=" * 60)

            logger.info("=" * 60)

        # 2026-11-13: the source layer used to stand in for both, "EMERGENCY FALLBACK", whole: the targets were
        # filtered by every source feature where a selection or an expression kept some (and only when a logger
        # was given). A target of OGR or SpatiaLite needs one of them: refused, as a selection that cannot be read.
        # A PostgreSQL source of PostgreSQL targets needs neither.
        if not result['spatialite_source_geom'] and not result['ogr_source_geom'] \
                and ('ogr' in provider_list or 'spatialite' in provider_list):
            from ...adapters.backends.source_refusal import source_selection_refusal
            raise source_selection_refusal(source_layer.name() if source_layer else '', unreadable=True)

    return result
