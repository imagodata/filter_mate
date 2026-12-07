# -*- coding: utf-8 -*-
"""
Point cloud capability detection.

Single module that knows about ``QgsPointCloudLayer``: it combines the
feature flag ``APP.OPTIONS.POINT_CLOUD.enabled``, the QGIS version floor
and the availability of the layer class. Every import is deferred and
guarded so the module loads without QGIS and degrades to "vector only"
under test mocks, where ``qgis.core.QgsPointCloudLayer`` is a MagicMock
instance rather than a type and ``Qgis.QGIS_VERSION_INT`` is not an int.

The flag and the version are re-read on every call (the flag can change
live); only the class resolution is cached, see :func:`reset_capability_cache`.
Since FilterMate 5 it also knows about ``QgsRasterLayer`` (flag
``APP.OPTIONS.RASTER.enabled``) and classifies any layer into a
:class:`~filtermate_core.domain.layer_kind.LayerKind`; the module keeps its historical
name because every caller already imports it. It also says which rasters and
point clouds the dock lists as targets of a vector source (options
``APP.OPTIONS.CROSS_FILTER.vector_source_raster_targets`` /
``vector_source_point_cloud_targets``).
"""
import functools
import logging
from typing import Any, Optional, Tuple

try:
    from ...filtermate_core.domain.layer_facts import provider_key_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import provider_key_of

logger = logging.getLogger(__name__)


def is_point_cloud_filtering_enabled() -> bool:
    """Return the live value of ``APP.OPTIONS.POINT_CLOUD.enabled`` (False by default)."""
    try:
        from ...config.config import ENV_VARS, _get_option_bool
        cfg = (
            ENV_VARS.get('CONFIG_DATA', {})
            .get('APP', {})
            .get('OPTIONS', {})
            .get('POINT_CLOUD', {})
        )
        return _get_option_bool(cfg.get('enabled'), False)
    except (ImportError, AttributeError, TypeError):
        return False


def is_raster_filtering_enabled() -> bool:
    """Return the live value of ``APP.OPTIONS.RASTER.enabled`` (False when unset)."""
    try:
        from ...config.config import ENV_VARS, _get_option_bool
        cfg = (
            ENV_VARS.get('CONFIG_DATA', {})
            .get('APP', {})
            .get('OPTIONS', {})
            .get('RASTER', {})
        )
        return _get_option_bool(cfg.get('enabled'), False)
    except (ImportError, AttributeError, TypeError):
        return False


def _cross_filter_option(name: str) -> bool:
    """Live value of ``APP.OPTIONS.CROSS_FILTER.<name>``, True when unset (both target options are on by default)."""
    try:
        from ...config.config import ENV_VARS, _get_option_bool
        cfg = (
            ENV_VARS.get('CONFIG_DATA', {})
            .get('APP', {})
            .get('OPTIONS', {})
            .get('CROSS_FILTER', {})
        )
        return _get_option_bool(cfg.get(name), True)
    except (ImportError, AttributeError, TypeError):
        return True


def is_vector_source_raster_targets_enabled() -> bool:
    """Live value of ``APP.OPTIONS.CROSS_FILTER.vector_source_raster_targets`` (True when unset)."""
    return _cross_filter_option('vector_source_raster_targets')


def is_vector_source_point_cloud_targets_enabled() -> bool:
    """Live value of ``APP.OPTIONS.CROSS_FILTER.vector_source_point_cloud_targets`` (True when unset)."""
    return _cross_filter_option('vector_source_point_cloud_targets')


def get_qgis_version_int() -> int:
    """Return ``Qgis.QGIS_VERSION_INT``, or 0 when QGIS is absent or the value is not an int."""
    try:
        from qgis.core import Qgis
    except Exception:
        return 0
    version = getattr(Qgis, 'QGIS_VERSION_INT', 0)
    if isinstance(version, bool) or not isinstance(version, int):
        return 0
    return version


@functools.lru_cache(maxsize=1)
def _resolve_point_cloud_class() -> Optional[type]:
    """Import ``QgsPointCloudLayer`` once; None when absent, not a real type or without subsets."""
    try:
        from qgis.core import QgsPointCloudLayer
    except Exception:
        return None
    if not isinstance(QgsPointCloudLayer, type):
        return None
    if not hasattr(QgsPointCloudLayer, 'setSubsetString'):
        return None
    return QgsPointCloudLayer


def _supports_point_cloud_filtering(qgis_version_int: int, feature_enabled: bool, has_point_cloud_type: bool) -> bool:
    """Delegate the decision to the domain rule; no domain module means no support."""
    try:
        from ...filtermate_core.domain.point_cloud_support import supports_point_cloud_filtering
    except Exception as exc:
        logger.debug(f"point_cloud_support unavailable, point cloud filtering disabled: {exc}")
        return False
    return bool(supports_point_cloud_filtering(qgis_version_int, feature_enabled, has_point_cloud_type))


def get_point_cloud_layer_type() -> Optional[type]:
    """Return ``QgsPointCloudLayer`` when point cloud filtering is usable, else None.

    Usable means: flag ON, QGIS version at or above the domain floor, and a
    real ``QgsPointCloudLayer`` class exposing ``setSubsetString``.
    """
    enabled = is_point_cloud_filtering_enabled()
    if not enabled:
        return None
    layer_type = _resolve_point_cloud_class()
    if not _supports_point_cloud_filtering(get_qgis_version_int(), enabled, layer_type is not None):
        return None
    return layer_type


@functools.lru_cache(maxsize=1)
def _resolve_raster_class() -> Optional[type]:
    """Import ``QgsRasterLayer`` once; None when absent or not a real type."""
    try:
        from qgis.core import QgsRasterLayer
    except Exception:
        return None
    if not isinstance(QgsRasterLayer, type):
        return None
    return QgsRasterLayer


def _supports_raster_filtering(qgis_version_int: int, feature_enabled: bool, has_raster_type: bool) -> bool:
    try:
        from ...filtermate_core.domain.raster_support import supports_raster_filtering
    except Exception as exc:
        logger.debug(f"raster_support unavailable, raster filtering disabled: {exc}")
        return False
    return bool(supports_raster_filtering(qgis_version_int, feature_enabled, has_raster_type))


def get_raster_layer_type() -> Optional[type]:
    """Return ``QgsRasterLayer`` when raster exploring/filtering is usable, else None."""
    enabled = is_raster_filtering_enabled()
    if not enabled:
        return None
    layer_type = _resolve_raster_class()
    if not _supports_raster_filtering(get_qgis_version_int(), enabled, layer_type is not None):
        return None
    try:
        from qgis.core import QgsVectorLayer
        if layer_type is QgsVectorLayer:
            return None
    except Exception:
        return None
    return layer_type


# Value rasters may be analysed and filtered. Rendered services are available
# for colour picking in the dock, but must never be filter targets.
ANALYSIS_RASTER_PROVIDERS = ('gdal', 'virtualraster', 'postgresraster', 'wcs')
NON_ANALYSIS_RASTER_PROVIDERS = ('wms', 'arcgismapserver', 'grassraster')
RENDERED_RASTER_PROVIDERS = ('wms', 'arcgismapserver')
# 2026-11-15: a web map of the 'wms' provider (WMS, WMTS, XYZ tiles) is a filter target: it is captured in the
# area the source keeps, within a budget of pixels, then cut as a local raster is (RasterTargetJob). Its capture
# was read in real QGIS 3.22, 3.44 and 4.3. An ArcGIS MapServer and a GDAL description of a WMS are not captured:
# theirs was not read.
CAPTURED_TARGET_PROVIDERS = ('wms',)


def _renders_an_image(layer: Any) -> bool:
    """Use the shared, cached capability probe without reading any pixels."""
    from .source_capability_probe import capability_for_layer
    capability = capability_for_layer(layer)
    return capability is not None and not capability.has_raw_values


def exclude_non_analysis_rasters(combo: Any) -> None:
    """Hide unsupported providers, keeping value and rendered rasters in the dock.

    Remove obsolete service exclusions left by an earlier population pass.
    Target lists independently reject rendered layers, including GDAL WMS.
    """
    try:
        excluded = list(combo.excludedProviders()) if hasattr(combo, 'excludedProviders') else []
        admitted = ANALYSIS_RASTER_PROVIDERS + RENDERED_RASTER_PROVIDERS
        merged = [key for key in excluded if key not in admitted]
        merged.extend(key for key in NON_ANALYSIS_RASTER_PROVIDERS if key not in admitted and key not in merged)
        combo.setExcludedProviders(merged)
    except (AttributeError, TypeError, RuntimeError) as exc:
        logger.debug(f"Unsupported rasters not excluded from the layer combo box: {exc}")


def _is_raster_instance(layer: Any) -> bool:
    """Test the raster class regardless of the dock feature flag."""
    raster_type = _resolve_raster_class()
    if raster_type is None or layer is None:
        return False
    try:
        from qgis.core import QgsVectorLayer
        return raster_type is not QgsVectorLayer and isinstance(layer, raster_type)
    except (ImportError, TypeError, RuntimeError):
        return False


def is_unsupported_raster(layer: Any) -> bool:
    """True for a raster unavailable even for colour picking in the dock."""
    if not _is_raster_instance(layer):
        return False
    try:
        return provider_key_of(layer).lower() not in ANALYSIS_RASTER_PROVIDERS + RENDERED_RASTER_PROVIDERS
    except (TypeError, RuntimeError, AttributeError):
        return False


def is_non_analysis_raster(layer: Any) -> bool:
    """True for an unsupported or rendered raster: never a filter target.

    Unlike dock availability, this decision ignores feature flags. WCS has
    raw values; GDAL WMS and tile services only have rendered colours.
    """
    if not _is_raster_instance(layer):
        return False
    try:
        return provider_key_of(layer).lower() not in ANALYSIS_RASTER_PROVIDERS or _renders_an_image(layer)
    except (TypeError, RuntimeError, AttributeError):
        return False


def is_captured_target_raster(layer: Any) -> bool:
    """True for a web map a filter cuts from a bounded capture (WMS, WMTS, XYZ tiles)."""
    if not _is_raster_instance(layer):
        return False
    try:
        return provider_key_of(layer).lower() in CAPTURED_TARGET_PROVIDERS
    except (TypeError, RuntimeError, AttributeError):
        return False


def is_untargetable_raster(layer: Any) -> bool:
    """True for a raster that is never a filter target: unsupported, or rendered and not captured.

    The rule of the lists of targets, of the API and of the jobs, and of EXPORTING of the panel (which writes a web
    map as it draws over the visible map); export_layers keeps ``is_non_analysis_raster``.
    """
    return is_non_analysis_raster(layer) and not is_captured_target_raster(layer)


def is_raster_layer(layer: Any) -> bool:
    """True for an enabled raster, including rendered services for colour picking."""
    layer_type = get_raster_layer_type()
    if layer is None or layer_type is None:
        return False
    try:
        return isinstance(layer, layer_type) and not is_unsupported_raster(layer)
    except (TypeError, RuntimeError, AttributeError):
        return False


def get_layer_kind(layer: Any) -> Any:
    """Classify ``layer`` as a :class:`LayerKind` (VECTOR, RASTER, POINT_CLOUD or OTHER).

    Raster and point cloud layers are only recognized when their feature flag
    is on; otherwise they are OTHER, which callers treat as "not handled".
    """
    try:
        from ...filtermate_core.domain.layer_kind import LayerKind
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.layer_kind import LayerKind
    if layer is None:
        return LayerKind.OTHER
    if any(base.__name__ == 'QgsVectorTileLayer' for base in type(layer).__mro__): return LayerKind.VECTOR_TILE
    try:
        from qgis.core import QgsVectorLayer
        if isinstance(QgsVectorLayer, type) and isinstance(layer, QgsVectorLayer):
            return LayerKind.VECTOR
    except Exception as exc:
        logger.debug(f"[FM5] vector layer test failed: {exc}")
    if is_point_cloud_layer(layer):
        return LayerKind.POINT_CLOUD
    if is_raster_layer(layer):
        return LayerKind.RASTER
    return LayerKind.OTHER


def layer_kind_by_class(layer: Any) -> Any:
    """Kind from the layer class only, ignoring the dock options (Processing, REST API).

    Rendered services are RASTER too; target admission checks their capability.
    Vector tiles are VECTOR_TILE, as in :func:`get_layer_kind` (targets only).
    """
    try:
        from ...filtermate_core.domain.layer_kind import LayerKind
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.layer_kind import LayerKind
    if layer is not None and any(base.__name__ == 'QgsVectorTileLayer' for base in type(layer).__mro__):
        return LayerKind.VECTOR_TILE
    try:
        from qgis.core import QgsRasterLayer, QgsVectorLayer
    except Exception:
        return LayerKind.OTHER
    try:
        if isinstance(QgsVectorLayer, type) and isinstance(layer, QgsVectorLayer):
            return LayerKind.VECTOR
        if isinstance(QgsRasterLayer, type) and isinstance(layer, QgsRasterLayer):
            return LayerKind.OTHER if is_unsupported_raster(layer) else LayerKind.RASTER
        point_cloud_type = _resolve_point_cloud_class()
        if point_cloud_type is not None and isinstance(layer, point_cloud_type):
            return LayerKind.POINT_CLOUD
    except (TypeError, RuntimeError, AttributeError):
        pass
    return LayerKind.OTHER


def is_coverage_layer(layer: Any) -> bool:
    """True for a usable raster or point cloud layer (non-vector FilterMate layer)."""
    return is_point_cloud_layer(layer) or is_raster_layer(layer)


def is_listed_coverage_target(layer: Any, vector_source: bool) -> bool:
    """True for a raster / a point cloud the dock lists as a target of the source (a web map of tiles included).

    Under a vector source, rasters and point clouds also need their option
    ``APP.OPTIONS.CROSS_FILTER.vector_source_raster_targets`` /
    ``vector_source_point_cloud_targets``. The REST API, Processing and the
    agent name their targets: these options are not theirs.
    """
    if is_point_cloud_layer(layer):
        return not vector_source or is_vector_source_point_cloud_targets_enabled()
    if is_raster_layer(layer) and not is_untargetable_raster(layer):
        return not vector_source or is_vector_source_raster_targets_enabled()
    return False


def is_listed_rendered_raster(layer: Any, vector_source: bool) -> bool:
    """True for a rendered raster that is no target (ArcGIS MapServer, GDAL WMS), shown greyed among the targets.

    It is listed, never checkable, where the rasters of values are listed,
    so that a web basemap missing from the targets says why. A WMS, a WMTS and
    XYZ tiles are targets since 2026-11-15 (``is_captured_target_raster``).
    """
    return (is_raster_layer(layer) and is_untargetable_raster(layer)
            and (not vector_source or is_vector_source_raster_targets_enabled()))


def is_unlisted_vector_source_target(layer: Any) -> bool:
    """True for a raster / point cloud the dock does not list under a vector source.

    A rendered raster, or one whose CROSS_FILTER option was turned off after
    it was checked: it is not clipped. Vector and vector tile layers never are.
    """
    return is_coverage_layer(layer) and not is_listed_coverage_target(layer, True)


def get_filterable_layer_types() -> Tuple[type, ...]:
    """Return the layer classes FilterMate can filter, as real types only.

    ``(QgsVectorLayer,)`` by default, plus ``QgsPointCloudLayer`` and
    ``QgsRasterLayer`` when their filtering is usable, ``()`` when ``qgis.core`` cannot
    provide a real ``QgsVectorLayer`` type.
    """
    try:
        from qgis.core import QgsVectorLayer
    except Exception:
        return ()
    if not isinstance(QgsVectorLayer, type):
        return ()
    types = [QgsVectorLayer]
    point_cloud_type = get_point_cloud_layer_type()
    if point_cloud_type is not None and point_cloud_type is not QgsVectorLayer:
        types.append(point_cloud_type)
    raster_type = get_raster_layer_type()
    if raster_type is not None and raster_type is not QgsVectorLayer:
        types.append(raster_type)
    return tuple(types)


def is_point_cloud_layer(layer: Any) -> bool:
    """True when ``layer`` is a ``QgsPointCloudLayer`` and point cloud filtering is usable."""
    if layer is None:
        return False
    layer_type = get_point_cloud_layer_type()
    if layer_type is None:
        return False
    try:
        return isinstance(layer, layer_type)
    except TypeError:
        return False


def get_current_layer_combo_filters() -> Optional[Any]:
    """Return the ``QgsMapLayerProxyModel`` filters for the current-layer combo box.

    ``HasGeometry`` alone, or ``HasGeometry | PointCloudLayer`` when point
    cloud filtering is usable; None when the proxy model cannot be imported.
    """
    try:
        try:
            from qgis.gui import QgsMapLayerProxyModel
        except ImportError:
            from qgis.core import QgsMapLayerProxyModel
        flags = QgsMapLayerProxyModel.Filter.HasGeometry
        if get_point_cloud_layer_type() is not None:
            flags = flags | QgsMapLayerProxyModel.Filter.PointCloudLayer
        if get_raster_layer_type() is not None:
            flags = flags | QgsMapLayerProxyModel.Filter.RasterLayer
        return flags
    except (ImportError, AttributeError, TypeError):
        return None


def reset_capability_cache() -> None:
    """Clear the cached class resolution (tests, plugin reload)."""
    _resolve_point_cloud_class.cache_clear()
    _resolve_raster_class.cache_clear()
