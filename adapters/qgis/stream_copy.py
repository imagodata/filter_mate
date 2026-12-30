# -*- coding: utf-8 -*-
"""Local copy of a web service layer over the visible map, and the way back to the service (2026-11-22).

A WFS, OGC API Features or ArcGIS Feature Service layer is copied to a GeoPackage; a WMS, WMTS or XYZ layer to a
GeoTIFF (red, green, blue, alpha, with overviews). The copy is read in a background task, bounded in pixels,
features and time (``APP.OPTIONS.STREAM_COPY``), then the layer reads it: same layer, same style, same filter.

Agent copies are files of the project's store, in the temporary folder of QGIS, until the user saves them. Copies requested directly from the
dock keep their existing destination policy. The project file keeps the address of the service and record
(``filtermate/local_copy``): it opens anywhere, with or without FilterMate, and opened with FilterMate the layer
finds its copy again when the file is there (:func:`reattach_project`).

The pure rules (what can be copied, names, folders, estimate, record) are ``filtermate_core.domain.stream_copy``.
"""
from __future__ import annotations

import datetime
import logging
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Callable, Dict, List, Optional, Tuple

from qgis.core import QgsTask

try:
    from ...filtermate_core.domain import stream_copy as rules
    from ...filtermate_core.domain.source_capability import extent_expression, extent_subset_in, split_extent_subset
    from ...filtermate_core.filter.expression_combiner import closable
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain import stream_copy as rules
    from filtermate_core.domain.source_capability import extent_expression, extent_subset_in, split_extent_subset
    from filtermate_core.filter.expression_combiner import closable
from ...core.agent import undo_report
from ...core.agent.work_area import CUT_PROPERTY
from ..agent import data_store

try:
    from ...filtermate_core.domain.layer_facts import layer_features, until_canceled
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import layer_features, until_canceled

logger = logging.getLogger(__name__)


def _tr(text: str) -> str:
    try:
        from qgis.PyQt.QtCore import QCoreApplication
        translated = QCoreApplication.translate('StreamCopy', text)
        return translated if isinstance(translated, str) else text
    except ImportError:
        return text


# --- settings ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CopyLimits:
    max_pixels: int = rules.DEFAULT_MAX_PIXELS
    max_features: int = rules.DEFAULT_MAX_FEATURES
    timeout_seconds: float = rules.DEFAULT_TIMEOUT_SECONDS
    # 2026-11-29 (a metropolis of buildings copied for 605 s, "not complete"): what the chat does on its own. It copies
    # when the server holds at most ``auto_features`` of them in the area (never more than ``max_features``), and waits
    # for its service ``chat_seconds`` at most, where the dock keeps ``timeout_seconds``.
    auto_features: int = rules.DEFAULT_AUTO_FEATURES
    chat_seconds: float = rules.DEFAULT_CHAT_SECONDS
    # 2026-11-30: above ``auto_features``, up to this many, the chat copies the area in pieces (never more than
    # ``max_features``, never less than ``auto_features``: equal to it, nothing is copied in pieces).
    chat_max_features: int = rules.DEFAULT_CHAT_MAX_FEATURES


def copy_limits() -> CopyLimits:
    """``APP.OPTIONS.STREAM_COPY``: an unreadable value keeps its default, any other is brought within bounds."""
    try:
        from ...config.config import ENV_VARS, _get_option_value
        section = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('OPTIONS', {}).get('STREAM_COPY', {}) or {}
    except Exception:
        section = {}

    def value(key):
        try:
            return _get_option_value(section.get(key), None)
        except Exception:
            return None

    max_features = int(rules.bounded_number(value('max_features'), rules.DEFAULT_MAX_FEATURES, 1, 5_000_000))
    auto_features = min(max_features, int(rules.bounded_number(value('auto_features'), rules.DEFAULT_AUTO_FEATURES, 1,
                                                               5_000_000)))
    chat_max_features = int(rules.bounded_number(value('chat_max_features'), rules.DEFAULT_CHAT_MAX_FEATURES, 1,
                                                 5_000_000))
    return CopyLimits(
        int(rules.bounded_number(value('max_pixels'), rules.DEFAULT_MAX_PIXELS, rules.MIN_PIXELS, rules.MAX_PIXELS)),
        max_features,
        rules.bounded_number(value('timeout_seconds'), rules.DEFAULT_TIMEOUT_SECONDS, 10, 86400),
        auto_features,
        rules.bounded_number(value('chat_timeout_seconds'), rules.DEFAULT_CHAT_SECONDS, 10, 3600),
        min(max_features, max(auto_features, chat_max_features)))


# --- where ------------------------------------------------------------------------------------------------------

def _writable(folder: str) -> bool:
    """Whether ``folder`` can be written, or made in the nearest folder above it that exists: nothing is made here
    (a copy cancelled at its question leaves no empty folder next to the project)."""
    if os.path.isdir(folder):
        try:
            handle, probe = tempfile.mkstemp(prefix='.fm_write_', dir=folder)
            os.close(handle)
            os.remove(probe)
            return True
        except OSError:
            return False
    parent = os.path.dirname(os.path.abspath(folder))
    while parent and not os.path.isdir(parent):
        above = os.path.dirname(parent)
        if above == parent:
            return False
        parent = above
    return bool(parent) and os.access(parent, os.W_OK | os.X_OK)


def copy_folder(project=None) -> str:
    """Destination of a copy requested directly from the dock; agent plans use the project's store instead."""
    from qgis.core import QgsApplication, QgsProject
    project = project or QgsProject.instance()
    for folder in rules.folder_candidates(project.absoluteFilePath() or project.fileName(),
                                          QgsApplication.qgisSettingsDirPath()):
        if _writable(folder):
            return folder
    return ''


# --- the service, with or without its filter ----------------------------------------------------------------

# Providers whose filter QGIS writes in their source, as filter='...' (read in QGIS 3.44 on a WFS, 2026-11-22).
_FILTER_IN_SOURCE = ('wfs', 'oapif')


def filter_in_source(provider: str) -> bool:
    """Whether the filter of a layer of ``provider`` is one its web service applies."""
    return (provider or '').lower() in _FILTER_IN_SOURCE


def stream_base(source: str, provider: str) -> str:
    """The source of a service without its filter: the filter is the layer's, kept apart (``LocalCopy.subset``)."""
    if (provider or '').lower() not in _FILTER_IN_SOURCE:
        return source
    from qgis.core import QgsDataSourceUri
    uri = QgsDataSourceUri(source)
    for key in ('filter', 'subset'):
        uri.removeParam(key)
    uri.setSql('')  # sql= is no parameter of QgsDataSourceUri: removeParam leaves it
    return uri.uri(False)


def same_service(current_source: str, current_provider: str, planned_source: str, planned_provider: str) -> bool:
    """Whether a layer still reads the service a copy was planned on: the same provider, endpoint and type of features,
    not another service of the same kind (audit of 2026-11-24: the copy of the former service was applied), nor another
    layer of the same server (2026-12-28). A filter of the layer does not count: it is not in the endpoint. What is
    missing on either side is not compared."""
    if (current_provider or '').lower() != (planned_provider or '').lower():
        return False
    from qgis.core import QgsDataSourceUri
    current, planned = QgsDataSourceUri(current_source or ''), QgsDataSourceUri(planned_source or '')
    for key in ('url', 'typename'):
        first, second = current.param(key) or '', planned.param(key) or ''
        if first and second and first != second:
            return False
    return True


def stream_source_with(base: str, provider: str, subset: str) -> str:
    """The source a project file holds for the service filtered by ``subset``, as QGIS writes it itself."""
    if not subset or (provider or '').lower() not in _FILTER_IN_SOURCE:
        return base
    from qgis.core import QgsDataSourceUri
    uri = QgsDataSourceUri(base)
    uri.setParam('filter', subset)
    return uri.uri(False)


def _editing(layer) -> bool:
    try:
        return bool(getattr(layer, 'isEditable', lambda: False)())
    except RuntimeError:
        return False


def _opacity(layer) -> float:
    try:
        renderer = layer.renderer()
        return float(renderer.opacity()) if renderer is not None and hasattr(renderer, 'opacity') else -1.0
    except (RuntimeError, AttributeError, TypeError):
        return -1.0


# --- the record kept in the layer ----------------------------------------------------------------------------

def record_of(layer) -> Optional[rules.LocalCopy]:
    """The local copy ``layer`` reads now; None for a layer on its service, or whose source the user changed."""
    try:
        record = rules.LocalCopy.from_json(layer.customProperty(rules.PROPERTY))
        return record if record is not None and rules.is_copy_of(layer.source(), record) else None
    except RuntimeError:  # deleted by QGIS
        return None


def saved_record(layer) -> Optional[rules.LocalCopy]:
    """The copy a project file writes for ``layer``: the one it reads, or the one a filter of another layer clipped
    (its original source is the copy, in the registry of the derived sources)."""
    record = record_of(layer)
    if record is not None:
        return record
    try:
        stored = rules.LocalCopy.from_json(layer.customProperty(rules.PROPERTY))
    except RuntimeError:
        return None
    if stored is None:
        return None
    from .coverage_layers.snapshots import registry
    snapshot = registry().get(layer.id())
    return stored if snapshot is not None and rules.is_copy_of(snapshot.pristine_source, stored) else None


def can_copy(layer) -> bool:
    """A layer of a web service FilterMate copies, on its service now."""
    try:
        return bool(rules.copy_kind(layer.providerType())) and layer.isValid()
    except (RuntimeError, AttributeError):
        return False


def is_local_copy(layer) -> bool:
    return record_of(layer) is not None


def is_rendered_map_copy(layer) -> bool:
    """Whether the current raster comes from a rendered web map, including a clipped copy."""
    record = saved_record(layer)
    return record is not None and record.kind == rules.KIND_IMAGE


# --- the plan: what will be read ------------------------------------------------------------------------------

@dataclass
class CopyPlan:
    """What a copy reads and writes; ``refusal`` says why it cannot be made ("" when it can)."""

    layer_id: str
    layer_name: str
    kind: str = ''
    refusal: str = ''
    source: str = ''
    provider: str = ''
    subset: str = ''
    crs: Any = None
    area: Any = None  # QgsRectangle, CRS of the layer: what is read (a web map: its grid, one cell of margin)
    requested: Any = None  # the area asked, kept in the record: Copy again starts from it, never from a grid
    columns: int = 0
    rows: int = 0
    resolution: float = 0.0
    estimate: Optional[rules.ImageEstimate] = None
    tiled: bool = False
    area_words: str = ''  # which area the cascade of the work area took, for the answer of the chat
    clipped: bool = False  # the filter of the layer held a cut by extent: the area was reduced to it
    work_area: str = ''  # the cut of the area asked, when it takes the place of the work area the layer is cut to
    server_filter: bool = False  # the filter of the layer is asked of the server: the copy holds what it keeps only
    wkb_type: Any = None
    fields: Any = None
    geojson: Any = None  # verified GetFeature response for a small WFS extent
    # 2026-11-30: what the server counted in the area when it is more than ``limits.auto_features``: the chat copies it
    # in pieces (0: one read).
    pieces_total: int = 0
    folder: str = ''
    path: str = ''
    limits: CopyLimits = field(default_factory=CopyLimits)

    def summary(self) -> str:
        """What the user reads before the copy starts."""
        place = os.path.dirname(self.path)
        if self.kind == rules.KIND_IMAGE and self.estimate is not None:
            unit = _crs_unit(self.crs)
            if data_store.is_managed(self.path):
                return _tr("Copy in the temporary folder of QGIS: {0} x {1} pixels, {2:.3g} {3} per pixel, {4} requests, "
                           "{5:.0f} MB at most. Save the project and its layers to keep it.").format(
                    self.estimate.columns, self.estimate.rows, self.resolution, unit, self.estimate.requests,
                    max(1.0, self.estimate.megabytes_at_most))
            return _tr("Copy of the visible map: {0} x {1} pixels, {2:.3g} {3} per pixel, {4} requests to the "
                       "service, {5:.0f} MB at most on disk.\n\nFolder: {6}").format(
                self.estimate.columns, self.estimate.rows, self.resolution, unit, self.estimate.requests,
                max(1.0, self.estimate.megabytes_at_most), place)
        most = f"{self.limits.max_features:,}".replace(",", "\u202f")
        if data_store.is_managed(self.path):
            return _tr("Copy of the visible features in the temporary folder of QGIS, {0} at most. Save the "
                       "project and its layers to keep it.").format(most)
        return _tr("Copy of the features of the visible map, {0} at most.\n\nFolder: {1}").format(most, place)


def _crs_unit(crs) -> str:
    try:
        from qgis.core import QgsUnitTypes
        return QgsUnitTypes.toAbbreviatedString(crs.mapUnits()) or _tr('map units')
    except Exception:
        return _tr('map units')


def _is_tiled(source: str) -> bool:
    lowered = (source or '').lower()
    return 'type=xyz' in lowered or 'tilematrixset=' in lowered


def _area_in_layer_crs(layer, extent, extent_crs):
    """``(area, '')`` the area asked in the CRS of ``layer``, or ``(None, why not)``.

    2026-11-29 (audit P8): an area that is empty or not finite (a map with nothing in it, the extent of a layer
    without a feature) was refused as one that "cannot be expressed in the coordinates of this layer", which sent
    the user to the CRS; each cause now says its own.
    """
    from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject, QgsRectangle
    area = QgsRectangle(extent)
    if not area.isFinite() or area.isNull() or area.isEmpty():
        return None, _tr("The area to copy is empty or not a finite extent (a map with nothing in it, a layer without "
                         "a feature): zoom to the place first, or give the area.")
    if extent_crs is not None and extent_crs.isValid() and layer.crs().isValid() and extent_crs != layer.crs():
        try:
            area = QgsCoordinateTransform(extent_crs, layer.crs(), QgsProject.instance()).transformBoundingBox(area)
        except QgsCsException:
            return None, _tr("The area cannot be expressed in the coordinates of this layer ({0}): it lies outside "
                             "where that system is defined.").format(layer.crs().authid() or layer.crs().description())
    if not area.isFinite() or area.isEmpty():
        return None, _tr("The area has no extent in the coordinates of this layer: give a larger one.")
    return area, ''


def plan_copy(layer, extent=None, extent_crs=None, screen_width: int = 0, project=None,
              with_folder: bool = True, in_memory: bool = False, server_filter: bool = False,
              work_area: str = '') -> CopyPlan:
    """What copying ``layer`` over ``extent`` (the visible map by default) would read and write. Main thread.

    Nothing is read from the service: the levels of a tile service are those its capabilities gave when the layer
    was opened. ``with_folder`` False: no folder of copies is chosen nor made (an export writes elsewhere).
    ``work_area``: the cut the agent added the layer under (``work_area_cut.kept_cut``), when the request names an area:
    an area that goes out of it takes its place, where the extent of a cross filter bounds the copy.
    """
    from qgis.core import QgsRectangle
    plan = CopyPlan(layer.id(), layer.name())
    plan.server_filter = bool(server_filter)
    if is_local_copy(layer):
        plan.refusal = _tr("This layer already reads its local copy: go back to the service first, or copy it "
                           "again.")
        return plan
    plan.kind = rules.copy_kind(layer.providerType())
    if not plan.kind:
        plan.refusal = _tr("Only a layer of a web service (WFS, OGC API Features, ArcGIS Feature Service, WMS, WMTS, "
                           "XYZ tiles) can be copied.")
        return plan
    forbidden = rules.forbidden_by(layer.source())
    if forbidden:
        plan.refusal = _tr("The terms of {0} forbid keeping its tiles: this layer is not copied. Another basemap "
                           "can be (IGN, Carto, OpenTopoMap...).").format(forbidden)
        return plan
    if not layer.isValid():
        plan.refusal = _tr("This layer cannot be read from its service now.")
        return plan
    from .coverage_layers.snapshots import registry
    if registry().is_derived(layer.id()):
        plan.refusal = _tr("This layer is filtered by another layer: unfilter it, then copy it.")
        return plan
    if _editing(layer) and with_folder:
        plan.refusal = _tr("This layer is being edited: save or discard the edits, then copy it.")
        return plan
    if extent is None:
        try:
            from qgis.utils import iface
            canvas = iface.mapCanvas()
            extent, extent_crs = canvas.extent(), canvas.mapSettings().destinationCrs()
            screen_width = screen_width or canvas.width()
        except Exception:
            plan.refusal = _tr("The visible map could not be read.")
            return plan
    area, problem = _area_in_layer_crs(layer, extent, extent_crs)
    if area is None:
        plan.refusal = problem
        return plan
    plan.requested = area
    plan.limits = copy_limits()
    plan.provider, plan.crs = layer.providerType(), layer.crs()
    plan.source = stream_base(layer.source(), plan.provider)
    if plan.kind == rules.KIND_IMAGE:
        from .coverage_layers.raster_materialization import web_map_grid
        full = QgsRectangle(layer.extent())
        try:
            native = [float(level) for level in layer.dataProvider().nativeResolutions()]
        except Exception:
            native = []
        screen = area.width() / screen_width if screen_width else 0.0
        plan.tiled = _is_tiled(plan.source)
        try:
            (x_min, y_min, x_max, y_max), plan.columns, plan.rows, plan.resolution = web_map_grid(
                (full.xMinimum(), full.yMinimum(), full.xMaximum(), full.yMaximum()),
                (area.xMinimum(), area.yMinimum(), area.xMaximum(), area.yMaximum()),
                plan.limits.max_pixels, rules.finest_resolutions(native, screen))
        except ValueError:
            plan.refusal = _tr("The visible map is outside what this service draws.")
            return plan
        plan.area = QgsRectangle(x_min, y_min, x_max, y_max)
        plan.estimate = rules.image_estimate(plan.columns, plan.rows, plan.resolution, plan.tiled)
    else:
        from .remote_materializer import supports_materialization
        if not supports_materialization(layer):
            plan.refusal = _tr("This version of QGIS cannot check what a service answers while it is read: update "
                               "QGIS to 3.26 or later to copy it.")
            return plan
        plan.subset = layer.subsetString()
        # A cross filter may have cut the service by an extent (intersects_bbox: a filter for the server, no SQL).
        # The copy holds what that extent holds, and takes the filter off: a GeoPackage reads it as no feature.
        rest, clip, clean = split_extent_subset(plan.subset)
        if not clean:
            plan.refusal = _tr("The filter of this layer mixes a cut by extent with other conditions in a way a "
                               "copy cannot keep: unfilter the layer, then copy it.")
            return plan
        bounds = split_extent_subset(work_area)[1] if work_area else None
        # Cut to its work area and to nothing else: that cut alone, or none left in the text (a cross filter in
        # « Replace » wrote a list of keys over it). The extent of a cross filter bounds the copy.
        alone = clip is None or (clip == bounds and plan.subset.lower().count('intersects_bbox(') == 1)
        if bounds is not None and alone and not QgsRectangle(*bounds).contains(area):
            # One layer holds one area: the one asked now.
            plan.work_area = extent_expression(area.xMinimum(), area.yMinimum(), area.xMaximum(), area.yMaximum()) or ''
            if plan.work_area:
                plan.subset = f"({closable(rest)}) AND {plan.work_area}" if rest else plan.work_area
                clip = None
        if clip is not None:
            from qgis.core import QgsRectangle as _Rect
            area = area.intersect(_Rect(*clip))
            if area.isNull() or area.isEmpty():
                plan.refusal = _tr("The area does not meet the extent this layer is cut by (a cross filter): copy "
                                   "another area, or unfilter the layer.")
                return plan
            plan.clipped = True
            plan.requested = area
        plan.area = area
        plan.wkb_type, plan.fields = layer.wkbType(), layer.fields()
    if not with_folder:
        return plan
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    if in_memory:
        plan.path = data_store.new_path(rules.file_name(layer.name(), plan.kind, stamp),
                                        plan.columns * plan.rows * 4 if plan.kind == rules.KIND_IMAGE else 0,
                                        project=project)
        plan.folder = os.path.dirname(plan.path)
        return plan
    plan.folder = copy_folder(project)
    if not plan.folder:
        plan.refusal = _tr("No folder can be written for the copy: neither next to the project nor in the QGIS "
                           "profile.")
        return plan
    # Two copies planned in the same second, of layers whose names read alike (Bâti, B_ti): never one file.
    plan.path = rules.free_path(os.path.join(plan.folder, rules.file_name(layer.name(), plan.kind, stamp)),
                                lambda path: os.path.exists(path) or path in _RESERVED)
    return plan


_RESERVED = set()  # the files of the copies under way


# --- the copy ---------------------------------------------------------------------------------------------------

@dataclass
class CopyResult:
    record: Optional[rules.LocalCopy] = None
    error: str = ''
    notes: List[str] = field(default_factory=list)


class StreamCopyTask(QgsTask):
    """Read the service over the area of the plan into the file of the plan; ``callback(task)`` on the main thread."""

    def __init__(self, plan: CopyPlan, layer, callback: Optional[Callable[['StreamCopyTask'], None]] = None) -> None:
        super().__init__(_tr("FilterMate: local copy of {0}").format(plan.layer_name), QgsTask.Flag.CanCancel)
        from .source_capability_probe import capture_network_manager
        capture_network_manager()  # the tiles QGIS asks in a thread of its own are heard on the main thread
        self.plan = plan
        self.callback = callback
        self.restore: Optional[rules.LocalCopy] = None  # the copy to read again when this one does not end well
        self.result = CopyResult()
        if plan.path:
            _RESERVED.add(plan.path)
        self._stop = threading.Event()
        self._feedback = None
        self._snapshot = None
        self.pieces = 0  # the pieces a copy in pieces read (plan.pieces_total)
        if plan.kind == rules.KIND_FEATURES:
            from qgis.core import QgsFeedback
            from .remote_materializer import unfiltered_snapshot
            self._feedback = QgsFeedback()
            # The whole service over the area, not only what its filter keeps: the filter is put back on the copy.
            self._snapshot = unfiltered_snapshot(layer)
            if plan.server_filter:
                # The agent counted what the filter keeps in the area and copies that, not the whole area: the filter
                # goes to the server (the cut by extent a cut layer holds is the area of the plan, not a filter).
                from dataclasses import replace
                self._snapshot = replace(self._snapshot, subset=split_extent_subset(layer.subsetString())[0])

    def cancel(self) -> None:
        self._stop.set()
        if self._feedback is not None:
            self._feedback.cancel()
        super().cancel()

    @property
    def stopped(self) -> bool:
        """Whether cancel() was called; also once the task ended, whose QGIS object may be gone."""
        return self._stop.is_set()

    def _canceled(self) -> bool:
        return self.stopped or self.isCanceled()

    @until_canceled
    def run(self) -> bool:
        try:
            if self.plan.kind == rules.KIND_IMAGE:
                self.result.record = self._copy_image()
            elif self.plan.geojson is not None:
                self.result.record = self._copy_geojson()
            else:
                self.result.record = self._copy_features()
            return self.result.record is not None
        except Exception as exc:  # the message is ours (no provider text: it may hold a key)
            if self._canceled():
                self.result.error = _tr("the copy was canceled")
            else:
                self.result.error = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else _tr(
                    "the copy failed ({0})").format(type(exc).__name__)
            logger.info("FilterMate local copy of '%s' failed: %s", self.plan.layer_name, exc, exc_info=True)
            _remove(self.plan.path)
            return False
        finally:
            self._snapshot = None

    def _record(self, **values) -> rules.LocalCopy:
        area = self.plan.requested or self.plan.area  # the area asked: each Copy again would grow by the margin
        crs = (self.plan.crs.authid() or self.plan.crs.toWkt()) if self.plan.crs is not None else ''
        return rules.LocalCopy(
            kind=self.plan.kind, stream_source=self.plan.source, stream_provider=self.plan.provider,
            path=self.plan.path, extent=(area.xMinimum(), area.yMinimum(), area.xMaximum(), area.yMaximum()), crs=crs,
            captured=datetime.datetime.now().isoformat(timespec='seconds'), subset=self.plan.subset,
            server_filter=bool(self.plan.server_filter and self.plan.kind == rules.KIND_FEATURES), **values)

    def _copy_image(self) -> rules.LocalCopy:
        from .coverage_layers.raster_materialization import materialize_web_map
        from .coverage_layers.target_appliers import _ProviderLayer
        plan = self.plan
        base = _ProviderLayer.open(plan.provider, plan.source, plan.layer_name)
        if not base.isValid():
            raise RuntimeError(_tr("the service could not be opened"))
        if not data_store.is_managed(plan.path):
            os.makedirs(plan.folder, exist_ok=True)
        self.setProgress(1)
        path, unread = materialize_web_map(base, plan.area, plan.columns, plan.rows, self._canceled,
                                           timeout=plan.limits.timeout_seconds, destination=plan.path,
                                           max_budget=rules.MAX_PIXELS)
        self.setProgress(90)
        _build_overviews(path)
        notes = (_tr("{0} request(s) of the service were not answered: the image may have holes.").format(unread),) \
            if unread else ()
        return self._record(complete=not unread, resolution=plan.resolution, holes=unread, notes=notes)

    def _copy_geojson(self) -> rules.LocalCopy:
        from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter, QgsVectorLayer
        plan = self.plan
        snapshot = geojson_snapshot(plan.geojson, plan.layer_name, plan.area, plan.crs, plan.wkb_type,
                                    canceled=self._canceled)
        count = snapshot.featureCount()
        if not count:
            raise ValueError('No feature from the WFS response intersects the requested bounds')
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'GPKG'
        options.layerName = os.path.splitext(os.path.basename(plan.path))[0]
        options.layerOptions = ['FID=fm_fid', 'GEOMETRY_NAME=fm_geom']
        status, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(snapshot, plan.path, QgsCoordinateTransformContext(),
                                                               options)
        if status != QgsVectorFileWriter.WriterError.NoError:
            raise RuntimeError(_tr("the local copy could not be written (the disk may be full): nothing was kept"))
        stored = QgsVectorLayer(plan.path, plan.layer_name, 'ogr')
        if not stored.isValid() or stored.featureCount() != count:
            raise ValueError('The GeoPackage does not contain every verified feature')
        return self._record(complete=True, features=count)

    def _copy_features(self) -> rules.LocalCopy:
        from qgis.core import (QgsCoordinateTransformContext, QgsFeatureRequest, QgsFields, QgsVectorFileWriter,
                               QgsWkbTypes)
        try:
            from ...filtermate_core.domain.materialization import MaterializationLimits
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.materialization import MaterializationLimits
        from .remote_materializer import _bbox_source, bounded_rectangle, read_bounded_features
        plan = self.plan
        snapshot = self._snapshot
        rect = bounded_rectangle(plan.area)
        limits = MaterializationLimits(max_features=plan.limits.max_features,
                                       timeout_seconds=float(plan.limits.timeout_seconds))
        if not data_store.is_managed(plan.path):
            os.makedirs(plan.folder, exist_ok=True)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'GPKG'
        options.layerName = os.path.splitext(os.path.basename(plan.path))[0]
        names = [name.lower() for name in snapshot.fields.names()]
        layer_options = []
        if 'fid' in names:  # a field of the service named fid would clash with the key of the GeoPackage
            layer_options.append('FID=fm_fid')
        if 'geom' in names:  # nor one named geom with its geometry column
            layer_options.append('GEOMETRY_NAME=fm_geom')
        if layer_options:
            options.layerOptions = layer_options

        def open_writer():
            made = QgsVectorFileWriter.create(plan.path, QgsFields(snapshot.fields), plan.wkb_type, plan.crs,
                                              QgsCoordinateTransformContext(), options)  # an existing file is replaced
            if made is None or made.hasError() != QgsVectorFileWriter.WriterError.NoError:
                message = made.errorMessage() if made is not None else ''
                made = None
                raise RuntimeError(_tr("the GeoPackage could not be written: {0}").format(message[:200]))
            return made

        writers = [open_writer()]
        # collect_materialization swallows what keep raises: a refused addFeature is flagged here instead, and read
        # once the read ended (audit of 2026-11-24: a full disk accused the service).
        written = [0]
        shaped = [0]  # of them, those that have a geometry
        unwritten = []
        total = max(1, plan.pieces_total or plan.limits.max_features)

        def write(feature) -> None:
            if writers[0].addFeature(feature):
                written[0] += 1
                shaped[0] += 1 if feature.hasGeometry() and not feature.geometry().isEmpty() else 0
                if written[0] % 500 == 0:
                    self.setProgress(min(99.0, 100.0 * written[0] / total))
            else:
                unwritten.append(True)

        def keep(feature) -> bool:
            write(feature)
            return False  # nothing to collect: the feature is in the file

        def restart() -> None:
            """What a paged read wrote before it failed is thrown away: the file is written again from nothing, by a
            read without paging (read_bounded_features)."""
            writers[0] = None  # closed before it is replaced
            writers[0] = open_writer()
            written[0] = shaped[0] = 0
            unwritten.clear()

        cut = None
        try:
            if plan.pieces_total:
                outcome, cut = self._read_pieces(snapshot, rect, write, written)
            else:
                outcome = read_bounded_features(
                    None, QgsFeatureRequest().setFilterRect(rect), limits, self._feedback, keep,
                    key=lambda feature: None, source_uri=snapshot.uri,
                    source_factory=lambda: _bbox_source(snapshot, limits, rect=rect), provider_key=snapshot.provider,
                    restart=restart)
        finally:
            writers[0] = None  # flushed and closed here, in this thread
        if outcome.reason == 'cancelled' or self._canceled():
            raise RuntimeError(_tr("the copy was canceled"))
        if written[0] and not shaped[0] and QgsWkbTypes.geometryType(plan.wkb_type) != QgsWkbTypes.GeometryType.NullGeometry:
            # 2026-11-29: a copy of features with no geometry was handed back as a success, and a cross filter then found
            # "no geometry" in its source. A layer that has geometries and a copy that has none is no copy of it.
            raise RuntimeError(f"the service gave {written[0]} features without any geometry: nothing was kept")
        if unwritten:
            # The service answered: the disk (full, unwritable) is at fault, not it (audit of 2026-11-24).
            raise RuntimeError(_tr("the local copy could not be written (the disk may be full): nothing was kept"))
        if outcome.reason == 'unverified_filter' and not written[0]:
            # Nothing arrived and the read could not be verified: a cut answer reads the same as no feature.
            raise RuntimeError(_tr("the service gave no feature over the visible map, or its answer could not be "
                                   "read: nothing was kept"))
        if outcome.reason not in ('', 'feature_limit', 'timeout', 'unverified_filter'):
            raise RuntimeError(_tr("the service could not be read to the end: nothing was kept"))
        if plan.pieces_total and written[0] > plan.pieces_total:
            # The pieces gave more than the server counted in the area: a feature of an edge written twice (values that
            # differ between two answers), or a service that changed during the copy. Never a copy that may hold one
            # feature twice.
            raise RuntimeError(_more_than_counted())
        notes = []
        if outcome.reason == 'feature_limit':
            notes.append(_tr("The visible map holds more than {0} features: only the first {0} were copied. Zoom in, "
                             "or raise STREAM_COPY > max_features.").format(plan.limits.max_features))
        elif outcome.reason == 'timeout':
            notes.append(_tr("The service was read for {0:.0f} s, the most allowed: the copy holds {1} features and "
                             "is not complete.").format(plan.limits.timeout_seconds, written[0]))
        complete = outcome.reason in ('', 'unverified_filter')
        told = outcome.announced
        if told is not None and written[0] < told and complete:
            # The service said it holds more than it gave (audit of 2026-11-24: 50 rows read of 5 000
            # announced, called complete): the copy is kept, but not called complete.
            complete = False
            notes.append(_tr("The service announced {0} features but only {1} were read: the copy is not "
                             "complete.").format(told, written[0]))
        elif cut is not None and complete:
            complete = False  # a piece the server cut short: what it lacked may be anywhere in it
            notes.append(_tr("The service announced {0} features but only {1} were read: the copy is not "
                             "complete.").format(*cut))
        if plan.clipped:
            notes.append(_tr("The layer was cut by the extent of a cross filter: the copy holds that extent, and "
                             "the cut is no longer a filter of the layer."))
        if plan.server_filter:
            notes.append(_tr("The copy holds only what the filter of the layer kept: clearing the filter does not bring "
                             "the rest back, going back to the service does."))
        return self._record(complete=complete, features=written[0], notes=tuple(notes))

    def _read_pieces(self, snapshot, area, write, written) -> Tuple[Any, Optional[Tuple[int, int]]]:
        """The area read piece by piece (``rules.pieces``), each piece written by ``write`` once it was read to its end.

        Returns ``(outcome, cut)``: ``outcome`` as one read gives it, its ``announced`` what the server counted in the
        whole area (the copy holds less: not complete); ``cut`` ``(announced, read)`` of a piece the server cut short,
        else None. Stop and the bound of time are checked before each count and each piece; a piece is written whole
        or not at all, so that a read asked again without paging (``restart``) starts from nothing.

        Raises:
            RuntimeError: The area cannot be cut in pieces, a piece gave more than counted, or Stop during a count.
        """
        from qgis.core import QgsFeatureRequest, QgsRectangle
        try:
            from ...filtermate_core.domain.materialization import MaterializationLimits, MaterializationOutcome
            from ...filtermate_core.filter.pk_formatter import is_null_value
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.materialization import MaterializationLimits, MaterializationOutcome
            from filtermate_core.filter.pk_formatter import is_null_value
        from .remote_materializer import _bbox_source, bounded_rectangle, read_bounded_features
        from .service_area import count_in
        plan = self.plan
        total, cap = plan.pieces_total, plan.limits.auto_features
        deadline = time.monotonic() + plan.limits.timeout_seconds
        seen = rules.SeenFeatures()
        held = []  # the features of the piece being read, written when it ends well
        fetched = 0
        cut = None

        def count_of(box) -> Optional[int]:
            if self._canceled():
                raise RuntimeError(_tr("the copy was canceled"))
            if time.monotonic() >= deadline - 1.0:
                raise _OutOfTime()
            try:
                return count_in(snapshot, QgsRectangle(*box), snapshot.subset)
            except (ValueError, RuntimeError):
                return None

        def keep(feature) -> bool:
            geometry = feature.geometry() if feature.hasGeometry() else None
            values = [None if is_null_value(value) else value for value in feature.attributes()]
            if seen.take(rules.feature_identity(values, bytes(geometry.asWkb()) if geometry is not None else b"")):
                held.append(feature)
            return False

        def restart() -> None:
            held.clear()
            seen.piece_dropped()

        whole = (area.xMinimum(), area.yMinimum(), area.xMaximum(), area.yMaximum())
        try:
            for box, count in rules.pieces(whole, total, count_of, cap, max_counts=rules.count_budget(total, cap)):
                remaining = deadline - time.monotonic()
                if self._canceled():
                    return MaterializationOutcome(fetched=fetched, reason='cancelled'), None
                if remaining <= 1.0:
                    return MaterializationOutcome(fetched=fetched, reason='timeout'), None
                # More than twice its count from a piece is no answer to trust, and would be held in memory.
                limits = MaterializationLimits(max_features=min(plan.limits.max_features, 2 * count + 100),
                                               timeout_seconds=min(plan.limits.chat_seconds, remaining))
                rect = bounded_rectangle(QgsRectangle(*box))
                outcome = read_bounded_features(
                    None, QgsFeatureRequest().setFilterRect(rect), limits, self._feedback, keep,
                    key=lambda feature: None, source_uri=snapshot.uri,
                    source_factory=lambda limits=limits, rect=rect: _bbox_source(snapshot, limits, rect=rect),
                    provider_key=snapshot.provider, restart=restart)
                fetched += outcome.fetched
                if outcome.reason == 'feature_limit':
                    raise RuntimeError(_more_than_counted())
                if outcome.reason in ('cancelled', 'timeout'):
                    return MaterializationOutcome(fetched=fetched, reason=outcome.reason), None
                if outcome.reason:  # an error, or nothing read where the server counted features
                    return MaterializationOutcome(fetched=fetched, reason='read_error'), None
                for feature in held:
                    write(feature)
                held.clear()
                seen.piece_written()
                self.pieces += 1
                self.setProgress(min(99.0, 100.0 * written[0] / max(1, total)))
                if cut is None and outcome.announced is not None and outcome.fetched < outcome.announced:
                    cut = (outcome.announced, outcome.fetched)
        except rules.PiecesError as exc:
            if exc.reason == rules.NOT_COUNTED:
                raise RuntimeError(_tr("the service did not say how many features a part of the area holds: nothing "
                                       "was kept")) from None
            raise RuntimeError(_tr("more than {0} features lie in too small a part of the area to copy it in pieces: "
                                   "nothing was kept. Copy a smaller area, or filter the layer.").format(cap)) from None
        except _OutOfTime:
            return MaterializationOutcome(fetched=fetched, reason='timeout'), None
        return MaterializationOutcome(complete=True, fetched=fetched, announced=total), cut

    def finished(self, result: bool) -> None:  # main thread
        _RESERVED.discard(self.plan.path)
        if result and self._stop.is_set():  # cancelled after the read ended (overviews): cancelled all the same
            result, self.result.record = False, None
        if not result:
            self.result.error = self.result.error or _tr("the copy was canceled")
            _remove(self.plan.path)
        if self.callback is None:
            if result:  # the plugin stopped meanwhile: nobody reads this copy
                _remove(self.plan.path)
            return
        try:
            self.callback(self)
        except Exception:
            logger.exception("FilterMate local copy: the end of the copy was not handled")


def geojson_snapshot(window, name, area, crs, wkb_type, *, canceled=None):
    """Open a bounded WFS response in QGIS and retain the features whose bounds match the request."""
    from uuid import uuid4
    from osgeo import gdal
    from qgis.core import QgsMemoryProviderUtils, QgsVectorLayer, QgsWkbTypes

    # OGR can keep an input file locked on Windows after QGIS releases the layer.
    incoming = f'/vsimem/filtermate_wfs_{uuid4().hex}.geojson'
    gdal.FileFromMemBuffer(incoming, window.content)
    source = None
    try:
        source = QgsVectorLayer(incoming, name, 'ogr')
        if not source.isValid():
            raise ValueError('QGIS could not open the WFS GeoJSON response')
        count = source.featureCount()
        if (source.crs() != crs or count != window.count
                or QgsWkbTypes.geometryType(source.wkbType()) != QgsWkbTypes.geometryType(wkb_type)):
            logger.debug('WFS GeoJSON check: CRS=%s/%s, count=%s/%s, geometry=%s/%s',
                         source.crs().authid(), crs.authid(), count,
                         window.count, source.wkbType(), wkb_type)
            raise ValueError('QGIS could not verify the geometry, coordinate system and count of the WFS response')
        inside = []
        for feature in layer_features(source):
            if canceled is not None and canceled():
                raise RuntimeError(_tr("the copy was canceled"))
            geometry = feature.geometry()
            if geometry.isEmpty():
                raise ValueError('The WFS response contains a feature without geometry')
            if geometry.boundingBox().intersects(area):
                inside.append(feature)
        snapshot = QgsMemoryProviderUtils.createMemoryLayer(name, source.fields(), source.wkbType(), source.crs())
        snapshot.dataProvider().addFeatures(inside)
    finally:
        del source
        gdal.Unlink(incoming)
    if not snapshot.isValid() or snapshot.featureCount() != len(inside):
        raise ValueError('QGIS could not verify the subset for the requested bounds')
    return snapshot


class _OutOfTime(Exception):
    """The bound of time of a copy in pieces passed while its area was being counted."""


def _more_than_counted() -> str:
    return _tr("the service gave more features than it counted in the area: nothing was kept")


def _remove(path: str) -> None:
    from ..agent import data_store
    if data_store.is_managed(path):
        data_store.discard(path)
        return
    for suffix in ('', '-wal', '-shm', '.aux.xml', '.ovr', '.msk'):
        try:
            os.remove(path + suffix)
        except OSError:
            pass


def _build_overviews(path: str) -> None:
    """Overviews inside the GeoTIFF, so that the copy draws fast when the map is zoomed out (best effort)."""
    try:
        from osgeo import gdal
    except ImportError:
        return
    dataset = None
    try:
        gdal.SetThreadLocalConfigOption('COMPRESS_OVERVIEW', 'LZW')
        dataset = gdal.Open(path, gdal.GA_Update)
        if dataset is None:
            return
        size, factors, factor = max(dataset.RasterXSize, dataset.RasterYSize), [], 2
        while size / factor >= 256 and len(factors) < 10:
            factors.append(factor)
            factor *= 2
        if factors:
            dataset.BuildOverviews('AVERAGE', factors)
    except Exception as exc:
        logger.debug(f"FilterMate local copy: no overviews for {path}: {exc}")
    finally:
        dataset = None
        try:
            gdal.SetThreadLocalConfigOption('COMPRESS_OVERVIEW', None)
        except Exception as exc:  # a cleanup: the overviews are written or not
            logger.debug(f"FilterMate local copy: COMPRESS_OVERVIEW not reset: {exc}")


# --- switching ----------------------------------------------------------------------------------------------------

def _copy_source(record: rules.LocalCopy) -> Tuple[str, str]:
    if record.kind == rules.KIND_IMAGE:
        return record.path, 'gdal'
    # Its table keeps its name when the project saves the file under another one (``_2``, the first being taken)
    source = data_store.vector_source(record.path)
    return (source if '|' in source
            else f"{record.path}|layername={os.path.splitext(os.path.basename(record.path))[0]}"), 'ogr'


def switch_to_copy(layer, record: rules.LocalCopy, subset: Optional[str] = None,
                   look_of_record: bool = False) -> List[str]:
    """``layer`` reads its copy now, with its style and its filter (``subset``, its own when None); returns what the
    user should know.

    ``look_of_record``: the opacity of the record, not of the layer (a project just read: the renderer the project
    wrote is the one of the copy, which the provider of the service does not take, and QGIS made a new one).

    Raises:
        RuntimeError: Edits under way, or a copy that cannot be opened: the layer stays on its service.
    """
    from .coverage_layers.snapshots import swap_source
    if _editing(layer):
        raise RuntimeError(_tr("{0} is being edited: it stays on its service. Save or discard the edits, then copy "
                               "it again.").format(layer.name()))
    if subset is None:
        subset = layer.subsetString() if hasattr(layer, 'subsetString') else ''
    if record.kind == rules.KIND_FEATURES and subset:
        # 2026-11-29 (audit P1): the cut by extent of a cross filter is for the server. On a GeoPackage
        # ``intersects_bbox`` is "no such function": the layer read no feature and said nothing.
        rest, clip, clean = split_extent_subset(subset)
        if not clean:
            raise RuntimeError(_tr("The filter of {0} mixes a cut by extent with other conditions a copy cannot "
                                   "keep: it stays on its service. Unfilter it, then copy it again.").format(
                                       layer.name()))
        if clip is not None:
            subset = rest
    # A web map opened offline is invalid: its renderer, if any, is a default one, not the user's.
    opacity = _opacity(layer) if layer.isValid() and not look_of_record else -1.0
    source, provider = _copy_source(record)
    if not swap_source(layer, source, provider):
        raise RuntimeError(_tr("the copy could not be opened: the layer still reads its service"))
    if opacity < 0 <= record.opacity:  # a web map opened offline: no renderer had the opacity to carry
        opacity = record.opacity
    if opacity >= 0 and record.kind == rules.KIND_IMAGE:
        try:
            layer.renderer().setOpacity(opacity)
        except (AttributeError, RuntimeError):
            pass
    notes = list(record.notes)
    if subset and hasattr(layer, 'setSubsetString') and layer.subsetString() != subset:
        if not layer.setSubsetString(subset):
            notes.append(_tr("Its filter could not be put on the copy (the GeoPackage reads another language): "
                             "filter it again."))
    layer.setCustomProperty(rules.PROPERTY, record.replaced(opacity=opacity).to_json())
    _MISSING.discard(layer.id())
    install()
    _hear_commits(layer)
    layer.triggerRepaint()
    return notes


def service_keeps_subset(subset: str) -> bool:
    """Whether a filter set on the local copy can go back on the service.

    A filter written for the GeoPackage of the copy (``json_each``, a ``fid`` list, SQLite constructs) is not
    QGIS and the service does not read it: put back as it is, the layer reads everything with the filter text
    still displayed (audit of 2026-11-24). Only what parses as QGIS goes back; the rest is filtered again.
    Pure apart from the QGIS parse (the bench reads it in QGIS).
    """
    if not subset:
        return True
    try:
        from qgis.core import QgsExpression
        return bool(QgsExpression(subset).isValid())
    except (RuntimeError, AttributeError):
        return False


PROFILE_COPY_MAX_AGE_DAYS = 30
_COPY_GRACE_SECONDS = 60.0  # a file being written is not pruned, even unreferenced
_COPY_EXTENSIONS = (".gpkg", ".tif", ".tiff", ".vrt", ".ovr", ".aux.xml", ".qmd", ".qlr", ".qml")


def _is_managed_copy_name(name: str) -> bool:
    """Whether the prune may touch this file: only what a copy is made of, never a foreign file."""
    return (name or "").lower().endswith(_COPY_EXTENSIONS)


def _delete_copy_files(path: str) -> None:
    """Remove a copy and its sidecars (.ovr, .aux.xml, .qmd, after the full name as GDAL writes them); failures
    are logged, never raised. A copy of the agent's store goes the same way: its folder goes with the project."""
    for candidate in [path] + ([path + suffix for suffix in (".ovr", ".aux.xml", ".qmd")] if path else []):
        try:
            if candidate and os.path.isfile(candidate):
                os.remove(candidate)
        except OSError as exc:
            logger.warning(f"FilterMate local copy: {candidate} not removed: {exc}")


def prune_copies(project=None) -> int:
    """Delete the copies no layer reads any more; returns how many files went.

    The rule, decided with the user (audit of 2026-11-24): a copy is deleted when its layer goes back to its
    service; what is left (layer removed, copy interrupted, snapshot restored) is pruned when a project opens.
    In the folder of the project, what no layer of the project references goes; in the profile, what no loaded
    layer references and older than ``PROFILE_COPY_MAX_AGE_DAYS`` goes (a missing copy falls back to its
    service, so nothing is lost). Files written less than a minute ago are never touched.
    """
    from qgis.core import QgsApplication, QgsProject
    project = project or QgsProject.instance()
    referenced = set()
    for layer in list(project.mapLayers().values()):
        try:
            record = record_of(layer)
        except Exception:
            # Fail closed per layer (2026-11-26): an unreadable layer may still read a copy, and skipping it
            # would leave its file unreferenced for the prune below. What its own source names stays kept.
            try:
                source = layer.source() or ""
            except Exception:
                source = ""
            if isinstance(source, str) and source:
                referenced.add(os.path.normcase(os.path.abspath(source)))
                referenced.add(os.path.normcase(os.path.splitext(os.path.abspath(source))[0]))
            continue
        if record is not None and record.path:
            referenced.add(os.path.normcase(os.path.abspath(record.path)))
            stem, _extension = os.path.splitext(os.path.abspath(record.path))
            referenced.add(os.path.normcase(stem))
    now = 0.0
    try:
        import time
        now = time.time()
    except Exception as exc:
        logger.debug("FilterMate local copy: current time unavailable for pruning: %s", exc)

    def _stale(path: str, folder: str, by_age: bool) -> bool:
        key = os.path.normcase(os.path.abspath(path))
        if key in referenced or os.path.normcase(os.path.splitext(key)[0]) in referenced:
            return False
        if now and now - os.path.getmtime(path) < _COPY_GRACE_SECONDS:
            return False
        if not by_age:
            return True
        try:
            age_days = (now - os.path.getmtime(path)) / 86400.0 if now else 0.0
        except OSError:
            return False
        return age_days > PROFILE_COPY_MAX_AGE_DAYS

    def _prune_folder(folder: str, by_age: bool) -> int:
        gone = 0
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return 0
        for name in names:
            if not _is_managed_copy_name(name):
                continue
            path = os.path.join(folder, name)
            try:
                if not os.path.isfile(path) or not _stale(path, folder, by_age):
                    continue
                os.remove(path)
                gone += 1
            except OSError as exc:
                logger.warning(f"FilterMate local copy: {path} not pruned: {exc}")
        return gone

    deleted = 0
    try:
        folder = rules.project_folder(project.absoluteFilePath() or project.fileName())
    except Exception:
        folder = ""
    if folder:
        deleted += _prune_folder(folder, by_age=False)
    try:
        root = os.path.join(QgsApplication.qgisSettingsDirPath(), *rules.PROFILE_PARTS)
    except Exception:
        root = ""
    if root:
        try:
            tags = sorted(os.listdir(root))
        except OSError:
            tags = []
        for tag in tags:
            tag_dir = os.path.join(root, tag)
            if os.path.isdir(tag_dir):
                deleted += _prune_folder(tag_dir, by_age=True)
                try:
                    if not os.listdir(tag_dir):
                        os.rmdir(tag_dir)
                except OSError:
                    pass
    if deleted:
        logger.info(f"FilterMate local copies: {deleted} file(s) no layer reads pruned")
    return deleted


def for_service(layer, record: rules.LocalCopy, subset: str) -> str:
    """``subset``, the filter of the copy ``layer`` reads, as the service takes it back.

    The cut by extent the layer had before its copy (its work area, a cross filter) was taken off the copy (it is no SQL):
    it is the layer's again on its service, which is never read whole for that. A layer that held none comes back as it
    was; once its filter changed on the copy, to its work area (2026-12-25: a list of keys had taken the place of the
    cut, and nothing bounds the filter that replaced it)."""
    if record.kind != rules.KIND_FEATURES or extent_subset_in(subset):
        return subset
    cut = extent_subset_in(record.subset)
    if not cut and (not subset or subset != record.subset):
        from .work_area_cut import cut_of_service
        cut = cut_of_service(layer)
    if not cut:
        return subset
    return f"({closable(subset)}) AND {cut}" if subset else cut


def switch_to_stream(layer, keep_record: bool = False) -> List[str]:
    """``layer`` reads its service again; the file of the copy is left where it is. Returns notes.

    ``keep_record``: the record stays in the layer, so that the copy is read again (the plugin unloaded, then loaded
    again: :func:`reattach_project`)."""
    from .coverage_layers.snapshots import swap_source
    record = record_of(layer)
    if record is None:
        raise RuntimeError(_tr("This layer does not read a local copy."))
    from .coverage_layers.snapshots import registry
    if registry().is_derived(layer.id()):
        raise RuntimeError(_tr("This layer is filtered by another layer: unfilter it, then go back to its service."))
    if _editing(layer):
        raise RuntimeError(_tr("This layer is being edited: save or discard the edits, then go back to its service."))
    subset = layer.subsetString() if hasattr(layer, 'subsetString') else ''
    # The service without a filter of its own: the filter the layer has now goes on it, or none. A filter set
    # on the copy in the language of the copy (json_each, fid) does not go: the service would read everything
    # with the filter text still displayed (audit of 2026-11-24).
    if not service_keeps_subset(subset):
        subset = ''
        dropped = True
    else:
        dropped = False
    subset = for_service(layer, record, subset)
    if not swap_source(layer, stream_base(record.stream_source, record.stream_provider), record.stream_provider):
        raise RuntimeError(_tr("The service could not be opened: the layer still reads its copy."))
    notes = []
    if dropped:
        # The existing string: from the layer's side the filter is not back on the service either way.
        notes.append(_tr("Its filter could not be put back on the service: filter it again."))
    if hasattr(layer, 'setSubsetString') and layer.subsetString() != subset:
        if not layer.setSubsetString(subset):
            notes.append(_tr("Its filter could not be put back on the service: filter it again."))
    if not keep_record:
        # The file is read by nothing any more: it goes now, not at the next opening (audit of 2026-11-24:
        # copies were never deleted). On unload (keep_record) it stays for the reattach.
        if layer.customProperty(data_store.PERSISTENT_PROPERTY) is not True:
            _delete_copy_files(record.path)
        layer.removeCustomProperty(rules.PROPERTY)
        layer.removeCustomProperty(data_store.PERSISTENT_PROPERTY)
    layer.triggerRepaint()
    return notes


def copy_text(record: rules.LocalCopy) -> str:
    """One line for the dock and the messages: when, how much, how complete."""
    when = record.captured.replace('T', ' ')[:16]
    if record.kind == rules.KIND_FEATURES:
        text = _tr("Local copy of {0}: {1} features").format(when, record.features)
    else:
        text = _tr("Local copy of {0}: still image").format(when)
    return text + ('' if record.complete else _tr(" (incomplete)"))


# --- the project file ---------------------------------------------------------------------------------------

_HOOKED: List[Tuple[Any, Callable]] = []
# The layers whose copy was not found when their project was read (a drive not there that day): their record is
# kept in the project file, the copy is looked for again next time.
_MISSING = set()


def install(project=None) -> None:
    """Write the service, not the copy, in the project file; find the copies again when a project is read."""
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    if any(hooked is project for hooked, _slot in _HOOKED):
        return

    def written(layer, element, document, project=project):
        rewrite_saved_layer(project, layer, element, document)

    project.writeMapLayer.connect(written)
    project.readProject.connect(_on_read_project)
    from . import work_area_cut
    project.layersAdded.connect(work_area_cut.follow_layers)
    work_area_cut.follow_layers(project.mapLayers().values())
    project.layersAdded.connect(_hear_layers)
    _hear_layers(project.mapLayers().values())
    _HOOKED.append((project, written))


def uninstall() -> None:
    from . import work_area_cut
    work_area_cut.unfollow_all()
    for layer_id in list(_HEARD):
        _unhear(layer_id)
    for project, slot in list(_HOOKED):
        for signal, connected in ((getattr(project, 'writeMapLayer', None), slot),
                                  (getattr(project, 'readProject', None), _on_read_project),
                                  (getattr(project, 'layersAdded', None), work_area_cut.follow_layers),
                                  (getattr(project, 'layersAdded', None), _hear_layers)):
            try:
                signal.disconnect(connected)
            except (TypeError, RuntimeError, AttributeError):
                pass
    _HOOKED.clear()


def rewrite_saved_layer(project, layer, element, document) -> None:
    """The layer as written in the project file: its service, and the record of its copy with a relative path.

    Also called at the end of the hook of the derived sources (a copy clipped by another layer), so the service is
    written whichever hook runs last.
    """
    if layer.customProperty(data_store.PERSISTENT_PROPERTY) is True:
        record = saved_record(layer)
        if record is not None:
            from .coverage_layers.snapshots import _set_custom_property
            _set_custom_property(element, document, rules.PROPERTY,
                                 record.with_path(project.pathResolver().writePath(record.path)).to_json())
        return
    try:
        from .coverage_layers.snapshots import (
            _remove_custom_property, _set_custom_property, _set_text, _set_tree_layer_source)
        record = saved_record(layer)
        if record is None:
            if layer.customProperty(rules.PROPERTY) is not None and layer.id() not in _MISSING:
                # The record of a copy the layer no longer reads (its source changed since): not written, so that
                # opening the project never puts the layer back on that copy.
                layer.removeCustomProperty(rules.PROPERTY)
                _remove_custom_property(element, rules.PROPERTY)
            return
        wanted = layer.subsetString() if hasattr(layer, 'subsetString') and record_of(layer) is not None else ''
        # A filter set on the copy in the language of the copy (json_each, fid, SQLite constructs) never goes on
        # the service in the project file either: the layer would read everything with the filter text still
        # displayed (audit of 2026-11-24). The service is written without it; the record keeps it for the copy.
        subset = for_service(layer, record, wanted if service_keeps_subset(wanted) else '')
        base = stream_base(record.stream_source, record.stream_provider)
        source = stream_source_with(base, record.stream_provider, subset)
        _set_text(element, document, 'datasource', source)
        _set_text(element, document, 'provider', record.stream_provider)
        _set_tree_layer_source(document, layer.id(), source, record.stream_provider)
        opacity = _opacity(layer) if record.kind == rules.KIND_IMAGE else -1.0
        # With the cut its service had (2026-12-25: saving the project lost it, and « back to its service » read it whole).
        current = record.replaced(subset=for_service(layer, record, wanted),
                                  opacity=opacity if opacity >= 0 else record.opacity)
        if record_of(layer) is not None:
            layer.setCustomProperty(rules.PROPERTY, current.to_json())  # the record in memory follows the layer
        stored = current.with_path(project.pathResolver().writePath(record.path))
        _set_custom_property(element, document, rules.PROPERTY, stored.to_json())
    except Exception as exc:
        logger.warning(f"FilterMate local copy of '{getattr(layer, 'id', lambda: '?')()}' not written as its "
                       f"service: {exc}")


def _on_read_project(*_args) -> None:
    try:
        _reattached, missing = reattach_project()
    except Exception as exc:
        logger.warning(f"FilterMate local copies not found again: {exc}")
        return
    if missing:
        try:
            from ...infrastructure.feedback import show_warning
            show_warning(_tr("The local copy of {0} was not found: these layers read their web service. Their copy "
                             "is looked for again the next time the project is opened.").format(", ".join(missing)))
        except Exception as exc:  # no message bar here: the log says it
            logger.debug(f"FilterMate local copies: missing ones not shown: {exc}")


def reattach_project(project=None) -> Tuple[int, List[str]]:
    """The layers of a project just read that had a copy read it again; returns (count, names whose copy is gone).

    Runs before the derived filters are replayed (1.5 s after the project is read): a copy clipped by another layer
    is clipped again from its copy.
    """
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    reattached, missing = 0, []
    _MISSING.clear()
    for layer in list(project.mapLayers().values()):
        try:
            raw = layer.customProperty(rules.PROPERTY)
        except RuntimeError:
            continue
        stored = rules.LocalCopy.from_json(raw)
        if stored is None:
            continue
        record = stored.with_path(project.pathResolver().readPath(stored.path))
        if rules.is_copy_of(layer.source(), record):
            if record.path != stored.path:
                layer.setCustomProperty(rules.PROPERTY, record.to_json())
            continue  # already on it
        if layer.providerType().lower() != record.stream_provider.lower():
            # The user changed its source since. (Its text alone proves nothing: QGIS 4 writes the source of a WMS
            # layer again in its own order.)
            layer.removeCustomProperty(rules.PROPERTY)
            continue
        if not data_store.exists(record.path):
            missing.append(layer.name())
            _MISSING.add(layer.id())  # its record is kept: the copy is looked for again next time
            continue
        try:
            # Its filter as the project wrote it: in the source of a WFS (a project written with FilterMate off holds
            # the filter set then), in the record for a service that does not write it there, and in the record as
            # well for a filter set on the copy that the service does not read (json_each, SQLite): the project holds
            # the service without it, the copy reads it again from the record (audit of 2026-11-24).
            if record.stream_provider.lower() in _FILTER_IN_SOURCE:
                subset = layer.subsetString()
                if not split_extent_subset(subset)[0] and record.subset and not service_keeps_subset(record.subset):
                    subset = record.subset
            else:
                subset = record.subset
            switch_to_copy(layer, record, subset=subset, look_of_record=True)
            reattached += 1
        except RuntimeError:
            missing.append(layer.name())
            _MISSING.add(layer.id())
    if reattached or missing:
        logger.info(f"FilterMate local copies: {reattached} found again, missing for {missing}")
    try:
        prune_copies(project)
    except Exception as exc:
        logger.warning(f"FilterMate local copies not pruned: {exc}")
    return reattached, missing


def evict_service_cache() -> bool:
    """Forget what QGIS cached of the services, so that reading one again reads it anew.

    "Copy again" was served by the network cache of QGIS when the server sends no cache headers: no GetFeature
    went out and the old data came back with today's date (audit of 2026-11-24). The disk cache has no
    per-endpoint eviction, so the whole cache goes; a copy made again is an explicit read anew, worth it.
    Main thread (the copy task has not started yet).
    """
    try:
        from qgis.core import QgsNetworkAccessManager
        manager = QgsNetworkAccessManager.instance()
        cache = manager.cache() if manager is not None else None
    except (RuntimeError, AttributeError):
        return False
    if cache is None:
        return False
    try:
        cache.clear()
    except (RuntimeError, AttributeError):
        return False
    logger.info("FilterMate local copy: the network cache was forgotten before reading the service again")
    return True


def recopy_plan(layer, in_memory: bool = False) -> Tuple[CopyPlan, Optional[rules.LocalCopy]]:
    """The plan of a new copy of a layer on its copy, over the same area and, for a web map, the same detail; and
    the copy it read, to read again when the new one is not made (cancelled, refused, failed).

    The layer is on its service when the plan can be made (the plan reads the service as the layer opens it), on
    its copy again when it cannot.

    Raises:
        RuntimeError: The layer cannot go back to its service (edits, a filter of another layer).
    """
    record = record_of(layer)
    if record is None:
        return plan_copy(layer, in_memory=in_memory), None
    if hasattr(layer, 'subsetString'):
        record = record.replaced(subset=for_service(layer, record, layer.subsetString()))
    from qgis.core import QgsCoordinateReferenceSystem, QgsRectangle
    # This is a temporary return: cancellation or failure still needs the old
    # file, and a new plan must choose another path even within the same second.
    switch_to_stream(layer, keep_record=True)
    crs = QgsCoordinateReferenceSystem(record.crs) if record.crs else layer.crs()
    area = QgsRectangle(*record.extent)
    # A WMS draws at any resolution: twice the detail of a screen as wide as the first copy gives its resolution.
    width = int(round(area.width() / (2 * record.resolution))) if record.resolution > 0 else 0
    plan = plan_copy(layer, area, crs, width, in_memory=in_memory or data_store.is_managed(record.path),
                     server_filter=record.server_filter)  # a copy of what a filter kept is copied again under it
    if plan.refusal:
        back_to(layer, record)
        return plan, record
    # After the plan read the service (snapshots, counts) and before the task does: the task must read the
    # service anew, not the cache.
    evict_service_cache()
    return plan, record


def discard(record: Optional[rules.LocalCopy], project=None) -> None:
    """Remove the file of a copy nothing reads (replaced by a new one, or made for a layer that changed); a file
    another layer of the project reads or names (Duplicate Layer copies the record) is kept."""
    if record is None or not record.path:
        return
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    if record.path in data_store.store_for(project).protected:
        return  # an explicit project save made this dataset permanent
    for layer in project.mapLayers().values():
        try:
            other = rules.LocalCopy.from_json(layer.customProperty(rules.PROPERTY))
            if rules.is_copy_of(layer.source(), record) or (other is not None and rules.same_path(other.path, record.path)):
                return
        except RuntimeError:
            continue
    _remove(record.path)


def back_to(layer, record: rules.LocalCopy) -> None:
    """``layer`` reads ``record`` again (a new copy that was not made); a copy that cannot be opened leaves it on
    its service."""
    try:
        switch_to_copy(layer, record, subset=record.subset)
    except RuntimeError as exc:
        logger.warning(f"FilterMate local copy of '{layer.name()}' not read again: {exc}")


# --- the edits saved in a layer that read a copy --------------------------------------------------------------------

_SAVED: Dict[str, int] = {}  # layer id -> a count that grows with each save of edits heard in it
_HEARD: Dict[str, List[Any]] = {}  # layer id -> [layer, {signal: its slot}, whether the save under way has edits]
# What a save says as it writes, even one of which a part fails. « Automatic transaction groups » says none of them (the
# edits are written as they are made): the two signals around the save tell it, and « Buffered transaction groups » never
# sends the first of those (measured on QGIS 3.44 and 4.4).
_WRITES = ('committedFeaturesAdded', 'committedFeaturesRemoved', 'committedGeometriesChanges',
           'committedAttributeValuesChanges', 'committedAttributesAdded', 'committedAttributesDeleted')


def _written(layer_id: str, *_args) -> None:
    _SAVED[layer_id] = _SAVED.get(layer_id, 0) + 1


def _commit_starts(layer_id: str, *_args) -> None:
    if layer_id in _HEARD:
        _HEARD[layer_id][2] = _HEARD[layer_id][0].isModified()


def _commit_ends(layer_id: str) -> None:
    if layer_id in _HEARD and _HEARD[layer_id][2]:
        _HEARD[layer_id][2] = False  # else the next save would count too in a mode that does not say it starts
        _written(layer_id)


def _hear_commits(layer) -> None:
    """Count the edits saved in ``layer``, whoever saves them: the undo of its copy would take them off the map without a
    word (2026-12-28). Marked as QGIS saves them, not read from the date of a file."""
    _unhear(layer.id())
    if not hasattr(layer, 'afterCommitChanges'):  # a web map
        return
    slots = {signal: partial(_written, layer.id()) for signal in _WRITES}
    slots.update(beforeCommitChanges=partial(_commit_starts, layer.id()), afterCommitChanges=partial(_commit_ends, layer.id()))
    for signal, slot in slots.items():
        getattr(layer, signal).connect(slot)
    _HEARD[layer.id()] = [layer, slots, False]


def _hear_layers(layers) -> None:
    """Those that read a copy, or did: the ones of a project just read, a duplicate, one an undo brings back."""
    for layer in layers:
        try:
            if layer.id() in _HEARD or record_of(layer) is not None:
                _hear_commits(layer)
        except (AttributeError, RuntimeError):
            continue


def _unhear(layer_id: str) -> None:
    layer, slots, _edits = _HEARD.pop(layer_id, (None, {}, False))
    for signal, slot in slots.items():
        try:
            getattr(layer, signal).disconnect(slot)
        except (TypeError, RuntimeError):  # deleted by QGIS, or not connected any more
            pass


# --- the undo of a turn of the agent (adapters/agent/turn_checkpoint.py) ------------------------------------------

def leave_copy(layer) -> List[str]:
    """``layer`` reads its service again and its record goes, but the file of the copy stays: the undo, or the redo, of
    the turn reads it again (a file of the agent goes with its project). Returns notes, raises as
    :func:`switch_to_stream`."""
    notes = switch_to_stream(layer, keep_record=True)
    layer.removeCustomProperty(rules.PROPERTY)
    layer.removeCustomProperty(data_store.PERSISTENT_PROPERTY)
    return notes


def what_it_reads(layer) -> Dict[str, Any]:
    """What the undo of a turn puts back of a vector layer of a service: its local copy (the record; "" on its service),
    the work area kept with it, its filter; and the count of the edits saved in it until then."""
    record = record_of(layer)
    return {'copy': record.to_json() if record is not None else '',
            'area': str(layer.customProperty(CUT_PROPERTY) or ''), 'filter': layer.subsetString() or '',
            'saved': _SAVED.get(layer.id(), 0)}


def _copy_in(state: Dict[str, Any]) -> Optional[rules.LocalCopy]:
    record = rules.LocalCopy.from_json(state['copy'])  # its project may have been saved since: its file moved
    return record.with_path(data_store.store_for().resolve(record.path)) if record is not None else None


def _same_copy(first: Optional[rules.LocalCopy], second: Optional[rules.LocalCopy]) -> bool:
    return first is second if first is None or second is None else rules.same_path(first.path, second.path)


def reads_another(first: Dict[str, Any], second: Dict[str, Any]) -> bool:
    """Whether two states of a layer (:func:`what_it_reads`) are of another source: its service, a copy, another copy. The
    text of the record says nothing: a copy again that was not made writes it anew, under the filter of then."""
    return not _same_copy(_copy_in(first), _copy_in(second))


def how_it_stands(layer, wanted: Dict[str, Any], left_as: Dict[str, Any]) -> str:
    """Whether ``layer`` can read what ``wanted`` says again: ``ready`` when it still is as ``left_as`` says, ``there``
    when it reads that already (its filter is then the caller's to put back), else why it stays (``undo_report``)."""
    now, back = record_of(layer), _copy_in(wanted)
    if _same_copy(now, back):
        return 'there'
    if not _same_copy(now, _copy_in(left_as)) or (layer.subsetString() or '') not in (left_as['filter'], wanted['filter']) \
            or now is None and not same_service(layer.source(), layer.providerType(), back.stream_source,
                                                back.stream_provider):
        return undo_report.CHANGED
    if _SAVED.get(layer.id(), 0) != left_as['saved']:
        return undo_report.SAVED
    if back is not None and not data_store.exists(back.path):
        return undo_report.GONE if now is None else undo_report.REPLACED
    return undo_report.EDITING if _editing(layer) else 'ready'


def read_again(layer, wanted: Dict[str, Any], left_as: Dict[str, Any]) -> str:
    """``layer`` reads what ``wanted`` says (:func:`what_it_reads`), its filter included, when it still is as ``left_as``
    says.

    The source and its filter go together: a filter written for the service is no SQL for the copy, and the service
    without its own is read whole (2026-12-27: the undo of a copy put the cut of the work area on the GeoPackage, which
    refused it at each click).

    Returns:
        ``done``; ``there`` when it already reads that; else why it stays as it is (``undo_report``).
    """
    stands = how_it_stands(layer, wanted, left_as)
    now, back = record_of(layer), _copy_in(wanted)
    before, subset = layer.subsetString() or '', wanted['filter']
    area_moves = wanted['area'] != left_as['area'] == str(layer.customProperty(CUT_PROPERTY) or '')
    if stands == 'there' and area_moves and before in (left_as['filter'], subset):  # else the user filtered it since
        _put_area(layer, wanted['area'])
    if stands != 'ready':
        return stands
    saved_with_project = layer.customProperty(data_store.PERSISTENT_PROPERTY)
    try:
        if back is None:
            leave_copy(layer)
        else:
            switch_to_copy(layer, back, subset=subset)
    except RuntimeError as exc:  # it reads what it read
        logger.warning(f"FilterMate local copy: the source of '{layer.name()}' not put back: {exc}")
        return undo_report.UNOPENED
    if (layer.subsetString() or '') != subset and not layer.setSubsetString(subset):
        logger.warning(f"FilterMate local copy: '{layer.name()}' did not take its filter back with its source")
        try:  # never a service left without the filter it had
            leave_copy(layer) if now is None else switch_to_copy(layer, now, subset=before)
        except RuntimeError as exc:
            logger.warning(f"FilterMate local copy: '{layer.name()}' keeps its new source: {exc}")
            return undo_report.BARE
        if now is not None and saved_with_project is True:  # else the way back of the dock deletes that file
            layer.setCustomProperty(data_store.PERSISTENT_PROPERTY, True)
        return (undo_report.REFUSED if (layer.subsetString() or '') == before or layer.setSubsetString(before)
                else undo_report.BARE)
    if back is not None and back.path in data_store.store_for().protected:  # a project save made this dataset permanent
        layer.setCustomProperty(data_store.PERSISTENT_PROPERTY, True)
    if area_moves:
        _put_area(layer, wanted['area'])
    return 'done'


def _put_area(layer, text: str) -> None:
    """The work area kept with ``layer`` (``work_area_cut``), as it was."""
    from .work_area_cut import follow
    if text:
        layer.setCustomProperty(CUT_PROPERTY, text)
        follow(layer)
    else:
        layer.removeCustomProperty(CUT_PROPERTY)


__all__ = ['CopyLimits', 'CopyPlan', 'CopyResult', 'StreamCopyTask', 'can_copy', 'copy_folder', 'copy_limits',
           'copy_text', 'how_it_stands', 'install', 'is_local_copy', 'leave_copy', 'plan_copy', 'read_again',
           'reads_another', 'reattach_project', 'record_of', 'recopy_plan', 'rewrite_saved_layer', 'switch_to_copy',
           'switch_to_stream', 'uninstall', 'what_it_reads']
