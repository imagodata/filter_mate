# -*- coding: utf-8 -*-
"""
Source side of a cross filter: turn the EXPLORING selection of the current
layer into a source geometry, and filter the source layer itself.

* :class:`VectorSourceJob` - geometries of the selected features.
* :class:`RasterSourceJob` - polygons of the selected pixels; the raster
  itself is then switched to a virtual raster keeping those pixels only.
* :class:`PointCloudSourceJob` - footprint of the points kept by the
  selection, which is applied as the layer's subset string beforehand.

Same threading rules as the target jobs: ``prepare`` (constructor) on the
main thread, ``compute`` in the task, ``apply`` on the main thread.
"""
import logging
import time
from typing import Iterable, List, Optional

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext, QgsCsException,
                       QgsGeometry, QgsRectangle)

try:
    from ....filtermate_core.domain.filter_state import LayerSnapshot
    from ....filtermate_core.domain.layer_kind import LayerKind
    from ....filtermate_core.domain.raster_filter_criteria import RasterSelection, RasterSelectionMode
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_state import LayerSnapshot
    from filtermate_core.domain.layer_kind import LayerKind
    from filtermate_core.domain.raster_filter_criteria import RasterSelection, RasterSelectionMode
from ...public_api.measures import needs_metric_crs
from .geometry_tools import WHOLE_SOURCE_METHODS, buffer_geometry, make_valid, transform_geometry, union_report
from .snapshots import registry, swap_source, take_snapshot
from .raster_materialization import _tr as raster_message

logger = logging.getLogger(__name__)


class SourceJob:
    kind = LayerKind.OTHER
    reports_progress = False  # calls ``progress`` while computing (see CrossFilterTask.run)

    def __init__(self, layer) -> None:
        self.layer_id = layer.id()
        self.layer_name = layer.name()
        self.crs = QgsCoordinateReferenceSystem(layer.crs())
        self.before: LayerSnapshot = take_snapshot(layer, self.kind)
        self.geometry = QgsGeometry()
        self.raw_geometry = QgsGeometry()
        self.message = ''
        self.elapsed = 0.0
        self.details: dict = {}
        self._drawn_in = None  # the UTM zone the distance was drawn in, when it was in one
        # Set by the task before compute(): receives the progress of the source geometry in percent.
        self.progress = None

    def compute(self, request, is_canceled, buffer: bool = True) -> QgsGeometry:
        """Return the buffered source geometry (layer CRS); ``buffer`` False (no target) returns it as read."""
        started = time.perf_counter()
        raw = self._raw_geometry(is_canceled)
        self.raw_geometry = raw
        self._computed = True
        self.geometry = self._buffer(raw, request) if buffer else raw
        self.elapsed = time.perf_counter() - started
        return self.geometry

    def _buffer(self, raw: QgsGeometry, request, around: Optional[QgsGeometry] = None) -> QgsGeometry:
        """Buffer in metres like the vector engine, even for a source CRS that is not in metres.

        Degrees, Web Mercator (which stretches the metre by 1 / cos(latitude): 73 m for 100 at 43 degrees) and the
        projections in feet are buffered in the UTM zone of the geometry; a CRS in metres, in its own plane.

        ``around``: geometry whose centroid picks the UTM zone (default ``raw``).
        """
        if not request.buffer_value or raw.isEmpty() or not needs_metric_crs(self.crs):
            return buffer_geometry(raw, request.buffer_value, request.buffer_segments, request.buffer_type)
        center = (around if around is not None and not around.isEmpty() else raw).centroid().asPoint()
        if not self.crs.isGeographic():  # the centre is in the units of the CRS: take it in degrees for the zone
            try:
                center = QgsCoordinateTransform(self.crs, QgsCoordinateReferenceSystem('EPSG:4326'),
                                                QgsCoordinateTransformContext()).transform(center)
            except QgsCsException:
                # Out of the domain of its CRS: no zone to take. The plane of the CRS (metres of Web Mercator, feet)
                # rather than a failed cross filter.
                logger.warning("FilterMate: the buffer of '%s' is taken in its own CRS: its centre has no position in "
                               "degrees", self.layer_name)
                return buffer_geometry(raw, request.buffer_value, request.buffer_segments, request.buffer_type)
        zone = min(60, max(1, int((center.x() + 180.0) / 6.0) + 1))
        metric = QgsCoordinateReferenceSystem(f"EPSG:{(32600 if center.y() >= 0 else 32700) + zone}")
        self._drawn_in = metric
        context = QgsCoordinateTransformContext()
        projected = transform_geometry(raw, self.crs, metric, context)
        buffered = buffer_geometry(projected, request.buffer_value, request.buffer_segments, request.buffer_type)
        return transform_geometry(buffered, metric, self.crs, context)

    def distance_note(self) -> str:
        """Why the distance is not the one asked, around features that go far out of their UTM zone; "" when it is
        (2026-12-28, result_notes.py)."""
        if self._drawn_in is None:
            return ''
        from ....core.geometry.crs_utils import approximate_ground
        from ..result_notes import approximate_distance_text
        ground = approximate_ground(self._drawn_in, self.raw_geometry.boundingBox(), self.crs)
        return approximate_distance_text(self._drawn_in, ground) if ground is not None else ''

    def _raw_geometry(self, is_canceled) -> QgsGeometry:
        raise NotImplementedError

    _QGIS_HANDLES = ('_layer', '_provider', '_virtual', '_base_keepalive', '_nodata_provider')

    def release(self) -> None:
        """Drop the QGIS objects owned by the job (see TargetJob.release)."""
        for name in self._QGIS_HANDLES:
            if hasattr(self, name):
                setattr(self, name, None)

    def apply(self, layer) -> Optional[LayerSnapshot]:
        """Filter the source layer itself (main thread); None when unchanged."""
        return None


class VectorSourceJob(SourceJob):
    """Selected features of a vector source (geometries read on the main thread)."""

    kind = LayerKind.VECTOR

    def __init__(self, layer, features: Iterable) -> None:
        super().__init__(layer)
        self._geometries: List[QgsGeometry] = []
        for feature in features or []:
            try:
                geometry = feature.geometry()
            except AttributeError:
                geometry = feature if isinstance(feature, QgsGeometry) else None
            if geometry is not None and not geometry.isEmpty():
                self._geometries.append(QgsGeometry(geometry))
        self.details['features'] = len(self._geometries)

    def parts(self, request) -> Optional[List[QgsGeometry]]:
        """The buffered selected features, for the vector targets (after :meth:`compute`); None when the union does.

        Intersect and Disjoint are tested against the union; the other
        predicates hold when ONE selected feature satisfies them
        (native:selectbylocation), not their union: a parcel containing one
        of three selected buildings is kept. A buffer can erase every
        feature: an empty list then matches nothing.
        """
        if len(self._geometries) < 2 or all(m in WHOLE_SOURCE_METHODS for m in request.methods):
            return None
        parts = (make_valid(self._buffer(g, request, around=self.raw_geometry)) for g in self._geometries)
        return [part for part in parts if not part.isEmpty()]

    def _united(self) -> QgsGeometry:
        """The union of the features read; what it had to repair or leave out is in ``details`` (said when it fails)."""
        union, report = union_report(self._geometries)
        if report.repaired or report.dropped or report.error:
            self.details.update(union_repaired=report.repaired, union_dropped=report.dropped, union_error=report.error)
        return union

    def _raw_geometry(self, is_canceled) -> QgsGeometry:
        return self._united()


class RemoteVectorSourceJob(VectorSourceJob):
    """Selected or filtered features of a web service source, read bounded in the task.

    2026-10-20: the API read a WFS source whole, on the main thread. The
    dock's rule applies (lot B, ``filter_executor.copy_remote_source``): the
    source must be selected or filtered, its rows are copied in the task
    within the remote materialization budgets, and an incomplete copy is
    refused (its missing geometries would change every predicate).
    """

    def __init__(self, layer, selected_only: bool = True) -> None:
        """Main thread: the refusals that need no read, and a snapshot the task reads (nothing fetched)."""
        from ....config.config import ENV_VARS
        from ...backends.ogr.filter_executor import _remote_message
        from ..remote_materializer import (
            _snapshot, is_partial_source, materialization_limits, supports_materialization,
        )
        super().__init__(layer, ())
        if not layer.isValid():  # its provider is gone (service down when the project opened)
            raise ValueError(_remote_message('read_error'))
        if not supports_materialization(layer):
            raise ValueError(_remote_message('unverified_filter'))
        # The selected features, as for a local source; else its filtered features.
        self._fids = list(layer.selectedFeatureIds()) if selected_only and layer.selectedFeatureCount() else []
        if not self._fids and not layer.subsetString():
            raise ValueError(_remote_message('unbounded_source'))
        if is_partial_source(layer):
            raise ValueError(_remote_message('incomplete_source'))
        from ..remote_materializer import is_extent_source
        if not self._fids and is_extent_source(layer):
            # Its filter is a cut by extent: features beside the source that cut it are kept. A selection is exact.
            raise ValueError(_remote_message('extent_source'))
        self._snapshot = _snapshot(layer)
        self._limits = materialization_limits(ENV_VARS)  # the dock's budgets (APP.OPTIONS.REMOTE_MATERIALIZATION)

    def _raw_geometry(self, is_canceled) -> QgsGeometry:
        from types import SimpleNamespace
        from qgis.core import QgsFeatureRequest
        from ...backends.ogr.filter_executor import _remote_message
        from ..remote_materializer import bounded_source_layer, read_bounded_features
        snapshot, self._snapshot = self._snapshot, None
        limits = self._limits
        request = QgsFeatureRequest()
        if self._fids:
            request.setFilterFids(self._fids)
        rows = []

        def consume(feature):
            rows.append(feature)
            return False  # a source copy lists no key for a service

        outcome = read_bounded_features(
            snapshot.source if self._fids else None, request, limits, SimpleNamespace(isCanceled=is_canceled),
            consume, lambda feature: feature.id(), source_uri=snapshot.uri,
            source_factory=None if self._fids else (lambda: bounded_source_layer(snapshot, limits)),
            provider_key=snapshot.provider)
        if outcome.reason == 'cancelled' or is_canceled():
            self.message = 'canceled'
        elif not outcome.complete:
            # A partial copy is never taken for the whole source.
            self.message = _remote_message(outcome.reason) + ' ' + _remote_message('incomplete_source')
        elif self._fids and {feature.id() for feature in rows} != set(self._fids):
            self.message = _remote_message('incomplete_source')
        if self.message:
            return QgsGeometry()
        self._geometries = [QgsGeometry(feature.geometry()) for feature in rows
                            if feature.hasGeometry() and not feature.geometry().isEmpty()]
        self.details['features'] = len(self._geometries)
        return self._united()

    def release(self) -> None:
        self._snapshot = None
        super().release()


class RasterSourceJob(SourceJob):
    """Pixels kept by a :class:`RasterSelection` of a raster source."""

    kind = LayerKind.RASTER
    reports_progress = True

    def __init__(self, layer, selection: RasterSelection, max_pixels=None, filter_source: bool = True,
                 analysis_source=None, zone: Optional[QgsGeometry] = None) -> None:
        """``max_pixels``: ``CROSS_FILTER.raster_source_max_pixels`` as read from the config or an API call
        (see :func:`raster_adapter.source_max_pixels`), the default when None.
        ``analysis_source`` is a local (path, provider) rendered color capture
        in layer CRS, used for geometry only; rendered service layers stay unchanged.
        ``zone``: polygon drawn with the Zone tool (layer CRS): only the pixels inside it are kept."""
        super().__init__(layer)
        from .raster_adapter import source_max_pixels
        self._zone = zone if zone is not None and not zone.isEmpty() else None
        if selection.zones:
            from .zoned_selection import crossed
            held = crossed(selection.zones)
            self._zone = held if self._zone is None else held.intersection(self._zone)
        self.selection = selection
        self._max_pixels = source_max_pixels(max_pixels)
        self._filter_source = filter_source
        self._extent = QgsRectangle(layer.extent())
        self._width, self._height = layer.width(), layer.height()
        self._crs_wkt = layer.crs().toWkt()
        self._virtual = None
        self._nodata_provider = None
        self._nodata_bands: List[int] = []
        self._band_count = layer.bandCount()
        try:
            from ....filtermate_core.domain.source_capability import classify
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify
        from .raster_materialization import is_wcs, raster_reads_remotely
        capability = classify(self.before.base_provider, self.before.base_source, is_raster=True)
        self._rendered = not capability.has_raw_values
        self._remote = raster_reads_remotely(self.before.base_provider, self.before.base_source)
        self._analysis_source = analysis_source
        self._read_source = self.before.base_source
        self._read_provider = self.before.base_provider
        self._is_wcs = is_wcs(self._read_provider, self._read_source)
        self._capture_outputs = []
        self._provider = None
        self._object_providers = {}
        self._deferred_provider = bool(analysis_source or self._remote)
        if not self._deferred_provider:
            self._prepare_provider(layer)
        self._derived_uri = ''
        self._nodata = None
        # The clip of the source itself, prepared in the task (prepare_apply), applied on the main thread.
        self._clip_job = None
        self._clip_prepared = False
        if self.clips_source and not self.clip_refusal:
            from .target_appliers import RasterTargetJob
            self._clip_job = RasterTargetJob(layer, None)

    def _prepare_provider(self, layer):
        """Build expression/terrain providers in the worker for remote inputs."""
        from .raster_adapter import raster_reference, referenced_bands, selection_virtual_layer
        if self.selection.mode is RasterSelectionMode.EXPRESSION:
            self._virtual = selection_virtual_layer(layer, self.selection, self._read_source, self._read_provider)
            provider = self._virtual.dataProvider() if self._virtual is not None else None
            # The virtual raster has no NoData: the pixels without a value in a band the
            # expression reads are dropped from the raster it reads (raster_adapter.expression_mask).
            base = self._base_layer(layer)
            self._nodata_bands = [band for band in referenced_bands(self.selection.expression, raster_reference(layer))
                                  if band <= base.bandCount()]
            if self._nodata_bands:
                self._nodata_provider = base.dataProvider().clone()
        else:
            # Read the original pixels, not a previously masked derived source.
            base = self._base_layer(layer)
            provider = base.dataProvider() if base is not None else layer.dataProvider()
        self._provider = provider.clone() if provider is not None else None
        self._object_providers = {}  # expression -> cloned provider of its virtual raster (object detection)
        if self.selection.seeds:
            from .raster_adapter import object_virtual_layers
            self._object_virtuals = object_virtual_layers(layer, self.selection, self._read_source, self._read_provider)
            self._object_providers = {expression: virtual.dataProvider().clone()
                                      for expression, virtual in self._object_virtuals.items() if virtual is not None}
            if any(c.mode is not RasterSelectionMode.EXPRESSION for c in self.selection.objects):
                base = self._base_layer(layer)
                self._object_base = (base.dataProvider() if base is not None else layer.dataProvider()).clone()

    def _prepare_remote(self, is_canceled):
        """Open private inputs and materialize WCS before any pixel selection."""
        import threading
        if threading.current_thread() is threading.main_thread():
            raise RuntimeError(raster_message('remote raster selection must run in a worker thread'))
        from qgis.core import QgsRasterLayer
        from .raster_materialization import materialize_raster, raster_reads_remotely
        if is_canceled():
            raise RuntimeError(raster_message('raster selection canceled'))
        if self._rendered and self._analysis_source is None:
            raise RuntimeError(raster_message('rendered color selection requires a local rendered capture'))
        source, provider = self._analysis_source or (self._read_source, self._read_provider)
        if self._analysis_source and (provider != 'gdal' or raster_reads_remotely(provider, source)):
            raise RuntimeError(raster_message('raster analysis requires a local GDAL capture'))
        capture = self._remote and not self._rendered and self._analysis_source is None
        if capture:
            # 2026-10-20: the provider alone, as for a remote target (_ProviderLayer):
            # a QgsRasterLayer read the whole coverage once more for its renderer.
            from .target_appliers import _ProviderLayer
            base = _ProviderLayer.open(provider, source, self.layer_name)
        else:
            base = QgsRasterLayer(source, self.layer_name, provider)
        if not base.isValid():
            raise RuntimeError(raster_message('raster selection source could not be opened'))
        native_size = base.width(), base.height()
        if capture:
            source = materialize_raster(base, max_pixels=self._max_pixels, is_canceled=is_canceled)
            self._capture_outputs.append(source)
            provider = 'gdal'
            base = QgsRasterLayer(source, self.layer_name, provider)
            if not base.isValid():
                raise RuntimeError(raster_message('local raster capture could not be opened'))
        self._read_source, self._read_provider = source, provider
        self._base_keepalive = base
        self._extent = QgsRectangle(base.extent())
        self._width, self._height = base.width(), base.height()
        self._band_count = base.bandCount()
        self._crs_wkt = base.crs().toWkt()
        self.crs = QgsCoordinateReferenceSystem(base.crs())
        self.details['capture_grid'] = '{}x{}'.format(self._width, self._height)
        self.details['capture_resampled'] = (self._width, self._height) != native_size
        if self._rendered:
            self.details['rendered_colors'] = True
        self.details['capture_cell_size'] = (self._extent.width() / max(1, self._width),
                                             self._extent.height() / max(1, self._height))
        self._prepare_provider(base)
        self._deferred_provider = False

    def _base_layer(self, layer):
        if self._read_source != self.before.base_source or not self.before.derived:
            return layer
        from qgis.core import QgsRasterLayer
        base = QgsRasterLayer(self._read_source, f"{self.layer_name}_base", self.before.base_provider)
        self._base_keepalive = base
        return base if base.isValid() else layer

    def _raw_geometry(self, is_canceled) -> QgsGeometry:
        from .raster_adapter import _decimation, gdal_cell_reader, segments_geometry, selection_geometry
        if self.selection.segments and (getattr(self, '_rendered', False) or not self.clips_source):
            pass  # validated polygons: nothing is read from the raster unless it is masked by them
        elif getattr(self, '_deferred_provider', False):
            self._prepare_remote(is_canceled)
        if self.selection.segments:
            result = segments_geometry(self.selection, self._extent, self._width, self._height)
            self.details.update(kept_pixels=result.kept_pixels, total_pixels=result.total_pixels, cell_size=result.cell_size)
            if self._zone is not None and not result.geometry.isEmpty():
                self.details['zone'] = True
                return result.geometry.intersection(self._zone)
            return result.geometry
        if self._provider is None:
            self.message = 'raster provider unavailable'
            return QgsGeometry()
        if is_canceled():
            self.message = 'canceled'
            return QgsGeometry()
        cell_reader = None
        if (self.selection.mode is not RasterSelectionMode.EXPRESSION and self._read_provider == 'gdal'
                and _decimation(self._width, self._height, self._max_pixels) > 1):
            # Over the pixel limit: cells read by GDAL, alike from every tile.
            cell_reader = gdal_cell_reader(self._read_source, self._provider)
        result = selection_geometry(self._provider, self.selection, self._extent, self._width, self._height,
                                    self._crs_wkt, max_pixels=self._max_pixels,
                                    nodata_provider=getattr(self, '_nodata_provider', None),
                                    nodata_bands=getattr(self, '_nodata_bands', ()), is_canceled=is_canceled,
                                    progress=getattr(self, 'progress', None), provider_for=self._object_provider,
                                    cell_reader=cell_reader)
        if result.canceled or is_canceled():  # the final union cannot be interrupted: its result is dropped
            self.message = 'canceled'
            return QgsGeometry()
        self.details.update(kept_pixels=result.kept_pixels, total_pixels=result.total_pixels, cell_size=result.cell_size,
                            grid=f"{result.grid[0]}x{result.grid[1]}", tiles=result.tiles, vertices=result.vertices)
        if result.coarse:
            self.details['decimation'] = result.decimation  # over raster_source_max_pixels: cells of k x k pixels
        if result.smoothing:
            self.details['smoothing'] = result.smoothing  # majority radius (cells) of the densest tile
        if result.blocks:
            self.details['blocks'] = result.blocks  # block side (cells) a dense tile was read on
        if self._zone is not None and result.geometry is not None and not result.geometry.isEmpty():
            self.details['zone'] = True
            return result.geometry.intersection(self._zone)
        return result.geometry

    def _object_provider(self, criterion):
        """Provider an object of the selection is read from: its own virtual raster for an expression."""
        if criterion.mode is RasterSelectionMode.EXPRESSION:
            return self._object_providers.get(criterion.expression)
        return getattr(self, '_object_base', None) or self._provider

    @property
    def clip_refusal(self) -> str:
        """Why the source cannot be masked by its selection ('' when it can, or is not masked)."""
        if self.clips_source and self.before.base_provider != 'gdal' and not getattr(self, '_remote', False):
            return (f"the source cannot be masked: its provider ({self.before.base_provider}) is not a GDAL file; "
                    "its pixels are still used as the selection")
        return ''

    @property
    def outputs(self) -> List[str]:
        """Cache files written for the clip of the source (settled once applied)."""
        return (list(getattr(self, '_capture_outputs', ()))
                + (list(self._clip_job.outputs) if getattr(self, '_clip_job', None) is not None else []))

    def prepare_apply(self, is_canceled) -> None:
        """Clip of the source by its selection, computed off the main thread (the task, after compute()).

        The geometry checks and the simplification of a heavy cutline are done
        here: :meth:`apply` only switches the layer to the VRT.
        """
        try:
            from ....filtermate_core.domain.cross_filter import CrossFilterRequest, TargetSpec
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.cross_filter import CrossFilterRequest, TargetSpec
        job = getattr(self, '_clip_job', None)
        if job is None or self._clip_prepared or self.raw_geometry.isEmpty() or is_canceled():
            return
        request = CrossFilterRequest(self.layer_id, LayerKind.RASTER, targets=(TargetSpec(self.layer_id, LayerKind.RASTER),))
        if getattr(self, '_remote', False):
            job._analysis_source = (self._read_source, self._read_provider)
        job.compute(self.raw_geometry, self.crs, QgsCoordinateTransformContext(), request, is_canceled)
        self._clip_prepared = True

    def release(self) -> None:
        job = getattr(self, '_clip_job', None)
        if job is not None:
            job.release()
        self._clip_job = None
        super().release()

    @property
    def clips_source(self) -> bool:
        """Whether :meth:`apply` masks the source with the selection geometry (computed in the task when it runs)."""
        return bool(self._filter_source and not getattr(self, '_rendered', False)
                    and (getattr(self, '_remote', False) or self._band_count > 1
                         or self.selection.mode is RasterSelectionMode.EXPRESSION
                         or self.selection.derivative.is_terrain or self.selection.seeds or self.selection.segments))

    def apply(self, layer) -> Optional[LayerSnapshot]:
        if getattr(self, '_rendered', False):
            return None
        if not self._filter_source or (self.selection.mode is RasterSelectionMode.EXPRESSION and self._virtual is None):
            return None
        if self.clips_source:
            # Multiband (RGB...), expression, terrain derivative or detected objects (the
            # raster calculator has neither a slope nor a connected patch): keep every
            # band, mask outside the selected area with a clipped VRT (a virtual raster has one band).
            return self._apply_clip(layer)
        from .raster_adapter import selection_virtual_uri, set_user_nodata
        nodata = -9999.0
        base = self._base_layer(layer)
        try:
            provider = base.dataProvider()
            if provider.sourceHasNoDataValue(self.selection.band):
                nodata = float(provider.sourceNoDataValue(self.selection.band))
        except Exception as exc:
            logger.debug(f"[FM5] source NoData value unreadable: {exc}")
        uri, nodata = selection_virtual_uri(self.before.base_source, self.before.base_provider, base, self.selection, nodata)
        if not swap_source(layer, uri, 'virtualraster'):
            self.message = 'virtual raster of the selection could not be opened'
            return None
        if nodata is not None:
            set_user_nodata(layer, nodata)
        return self._record(layer, 'virtualraster', nodata=nodata)

    def _apply_clip(self, layer) -> Optional[LayerSnapshot]:
        if self.clip_refusal:  # checked before anything is read
            self.message = self.clip_refusal
            return None
        if not getattr(self, '_clip_prepared', False):
            # Synchronous API call (operations, no task): read and clipped in the caller's thread.
            if not getattr(self, '_computed', False) and self._provider is not None:
                self.raw_geometry = self._raw_geometry(lambda: False)
            self.prepare_apply(lambda: False)
        if self.raw_geometry.isEmpty():
            self.message = self.message or 'no pixel is selected: the source is left as it is'
            return None
        from . import cache
        job = self._clip_job
        try:
            if not job.outcome.success:
                self.message = self.message or job.outcome.message or 'the source could not be masked'
                return None
            after = job.apply(layer)
            if after is None:
                self.message = job.outcome.message or 'the masked source could not be opened'
            return after
        finally:
            # Not a target of the task: its VRT is released for the cache cleaner here.
            cache.settle(job.outputs)

    def _record(self, layer, provider: str, nodata=None) -> LayerSnapshot:
        import json
        after = LayerSnapshot(self.layer_id, self.kind.value, source=layer.source(), provider=provider,
                              derived=True, original_source=self.before.base_source,
                              original_provider=self.before.base_provider, nodata=nodata,
                              selection=json.dumps(self.selection.to_dict()),
                              enriched_source=self.before.enriched_source,
                              enriched_provider=self.before.enriched_provider)
        registry().record(after, layer)
        layer.triggerRepaint()
        return after


class PointCloudSourceJob(SourceJob):
    """Points kept by the selection (the layer subset, unless ``selection`` is given)."""

    kind = LayerKind.POINT_CLOUD

    def __init__(self, layer, resolution: float = 2.0, before: Optional[LayerSnapshot] = None,
                 zone: Optional[QgsGeometry] = None, selection: Optional[str] = None) -> None:
        """Footprint of the points kept by the subset of ``layer``, within ``zone`` when one was drawn.

        Args:
            zone: Polygon drawn with the Zone tool (layer CRS): the footprint is read inside its
                bounding box and cut to it, so a polygon or a circle applies exactly to the targets
                (the subset string of the cloud itself only knows its X / Y bounds).
            selection: Subset of the points the targets are related to, when it is not the subset
                of ``layer`` (2026-11-12: under AND NOT the layer keeps every point but the
                selection; see cross_filter.selection_subset). None: the subset of ``layer``.
        """
        super().__init__(layer)
        if before is not None:
            # Snapshot taken before the controller applied the selection subset.
            self.before = before
        from .point_cloud_footprint import layer_resolution
        self._resolution = layer_resolution(resolution, self.crs)
        self._zone = zone if zone is not None and not zone.isEmpty() else None
        self._layer = None
        self._error = ''
        self._pending_remote = None
        if layer.providerType() == 'vpc':
            self._error = "a virtual point cloud (VPC) cannot be a source: its points are read tile by tile"
            return
        # The task reads its own copy of the layer (same source, subset of the selection):
        # the live layer may change (preview, removal) while the task runs, and
        # it is never read from the task thread.
        from .point_cloud_footprint import index_ready, open_point_cloud
        from .pdal_cli import is_remote_source
        subset = layer.subsetString() if selection is None else selection
        if is_remote_source(layer.source()):
            if self._zone is None:
                from .target_appliers import translate
                self._error = translate('PointCloudSource', 'Draw a useful selection zone before reading a remote point cloud')
                return
            self._pending_remote = (layer.source(), f'{layer.name()}_footprint', layer.providerType(), subset)
            return  # opening a remote private layer can fetch its header: worker only
        copy = open_point_cloud(layer.source(), f"{layer.name()}_footprint", layer.providerType())
        # Spelled in parentheses: QGIS caches the decoded blocks under the
        # subset text, and the statistics task of the project layer may have
        # cached unfiltered blocks under its spelling (see open_point_cloud).
        # The line break keeps a final "--" comment out of the parenthesis.
        self._subset = f"({subset}\n)" if subset else ''
        if not copy.isValid() or not index_ready(copy):
            self._error = "the point cloud could not be read (not indexed yet?)"
        elif subset and not copy.setSubsetString(self._subset):
            self._error = f"the selection was rejected by the point cloud: {subset[:120]}"
        else:
            self._layer = copy

    def _raw_geometry(self, is_canceled) -> QgsGeometry:
        if is_canceled():
            self.message = 'canceled'
            return QgsGeometry()
        if self._error:
            self.message = self._error
            return QgsGeometry()
        if self._pending_remote is not None:
            try:
                from .point_cloud_footprint import index_ready, open_point_cloud
                source, name, provider, subset = self._pending_remote
                self._layer = open_point_cloud(source, name, provider)
                self._subset = f'({subset}\n)' if subset else ''
                if not self._layer.isValid() or not index_ready(self._layer):
                    from .target_appliers import translate
                    self.message = translate('PointCloudSource', 'The remote point cloud could not be read')
                    return QgsGeometry()
                if subset and not self._layer.setSubsetString(self._subset):
                    from .target_appliers import translate
                    self.message = translate('PointCloudSource', 'The remote point cloud rejected the selection')
                    return QgsGeometry()
                return self._footprint(is_canceled)
            finally:
                self._layer = None  # destroy the worker-owned layer on its creating thread
        return self._footprint(is_canceled)

    def _footprint(self, is_canceled):
        from .point_cloud_footprint import footprint_geometry, selection_check
        try:
            result = footprint_geometry(self._layer, self._resolution, is_canceled=is_canceled,
                                        check=selection_check(self._subset),
                                        extent=self._zone.boundingBox() if self._zone is not None else None)
        except RuntimeError as exc:
            self.message = str(exc)
            return QgsGeometry()
        if is_canceled():
            self.message = 'canceled'
            return QgsGeometry()
        self.details.update(points_read=result.points_read, cell_size=result.cell_size)
        if result.truncated:
            self.details['truncated'] = True
            logger.warning(f"[FM5] footprint of '{self.layer_name}' read the maximum of {result.points_read} points: "
                           f"it may miss areas, use a coarser resolution")
        if result.coarse:
            # Wider than the resolution asked for: the footprint covers more than the points.
            self.details['coarse'] = True
        if self._zone is not None and result.geometry is not None and not result.geometry.isEmpty():
            self.details['zone'] = True
            return result.geometry.intersection(self._zone)
        return result.geometry

    def apply(self, layer) -> Optional[LayerSnapshot]:
        after = take_snapshot(layer, self.kind)
        return None if after.same_state(self.before) else after


class FixedGeometrySourceJob(SourceJob):
    """A stored clip geometry (project reopened): no selection to read, nothing to filter on the source."""

    kind = LayerKind.OTHER

    def __init__(self, layer, geometry_wkt: str) -> None:
        super().__init__(layer)
        self._wkt = geometry_wkt

    def _raw_geometry(self, is_canceled) -> QgsGeometry:
        return QgsGeometry.fromWkt(self._wkt)


def apply_stored_selection(layer, snapshot: LayerSnapshot) -> Optional[LayerSnapshot]:
    """Rebuild the virtual raster of a stored raster source selection (main thread)."""
    import json
    from .raster_adapter import selection_virtual_uri, set_user_nodata
    try:
        selection = RasterSelection.from_dict(json.loads(snapshot.selection))
    except (TypeError, ValueError, KeyError):
        return None
    if selection.seeds or selection.segments:
        return None  # a detected object is a clip of the source, not a formula (never stored as one)
    uri, nodata = selection_virtual_uri(snapshot.base_source, snapshot.base_provider, layer, selection)
    if not swap_source(layer, uri, 'virtualraster'):
        return None
    if nodata is not None:
        set_user_nodata(layer, nodata)
    after = LayerSnapshot(layer.id(), LayerKind.RASTER.value, source=layer.source(), provider='virtualraster',
                          derived=True, original_source=snapshot.base_source, original_provider=snapshot.base_provider,
                          nodata=nodata, selection=snapshot.selection)
    registry().record(after, layer)
    layer.triggerRepaint()
    return after
