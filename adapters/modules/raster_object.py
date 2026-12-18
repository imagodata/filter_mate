# -*- coding: utf-8 -*-
"""The object a click falls on in a raster, for the margin of a duo ("Outline an object", the mockup of 16/12/2026):
its outline becomes the zone of the duo.

Two ways, the engines of EXPLORING:

- SAM 2.1, when its model and onnxruntime are on the machine (``segmentation.find_provider``): it sees the raster as it
  is drawn, in a window around the click, rendered and encoded in a task (:class:`SamTask`, the steps of
  ``segmentation.SegmentationEmbedTask``), the click decoded as EXPLORING decodes one (``predict_click``);
- the colour, without it (:func:`patch`): the patch under the click of the pixels the panels keep, when they keep the
  one clicked, else of the pixels like it (its value, its class or its colour), read at once around the click
  (``raster_adapter.object_geometry``).

Both read the raster the user opened, not what a filter of FilterMate shows in its place: a new object is no part of
the zone before it.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Callable, List, Optional, Sequence

from qgis.core import QgsApplication, QgsGeometry, QgsPointXY, QgsRectangle, QgsTask
from qgis.PyQt.QtCore import QCoreApplication

logger = logging.getLogger("FilterMate.Modules")

TOLERANCE = 12.0  # percent of the span of a band: the pixels "like" the one clicked, as the pipette of EXPLORING


def model() -> Optional[Any]:
    """SAM 2.1 when it can run here (opened at its first use); None: the colour outlines the objects."""
    from ..qgis.coverage_layers.segmentation import find_provider
    return find_provider()


def ready() -> bool:
    """Whether :func:`model` would give SAM, without making it."""
    from ..qgis.coverage_layers.segmentation import model_state
    try:
        return model_state().ready
    except Exception:  # noqa: BLE001 - the margin must not break for the model
        logger.debug("The state of the model of segmentation was not read", exc_info=True)
        return False


# --- the colour --------------------------------------------------------------------------------------------------


def patch(layer: Any, x: float, y: float, chosen: Any = None) -> QgsGeometry:
    """The patch under ``(x, y)`` (CRS of ``layer``): of the pixels ``chosen`` keeps (a ``RasterSelection``, its zones
    left out) when it keeps the one clicked, else of the pixels like it; an empty geometry on a pixel without a value.
    """
    from ..qgis.coverage_layers.raster_adapter import layer_object_geometry
    from . import raster_rows
    base = raster_rows._base_layer(layer)
    if base is None or not base.extent().contains(QgsPointXY(x, y)):
        return QgsGeometry()
    seeds = ((float(x), float(y)),)
    # Its zone left out (the object takes its place), the choice may keep every pixel: no choice then
    plain = replace(chosen, zones=(), segments=(), seeds=(), objects=(), similar=(), shape=False) \
        if chosen is not None else None
    if plain is not None and not plain.is_empty and not _keeps_none(plain):
        found = layer_object_geometry(base, replace(plain, seeds=seeds)).geometry
        if found is not None and not found.isEmpty():
            return found
    like = _like(base, x, y)
    if like is None:
        return QgsGeometry()
    found = layer_object_geometry(base, replace(like, seeds=seeds)).geometry
    return found if found is not None else QgsGeometry()


def _keeps_none(chosen: Any) -> bool:
    from ...core.modules.raster_filter import keeps_none
    return keeps_none(chosen)


def _like(base: Any, x: float, y: float) -> Any:
    """The pixels like the one at ``(x, y)``: of its class in a raster of classes, within :data:`TOLERANCE` of its
    value in a raster of one band, of its colour on the three first bands of a picture; None without a value."""
    from qgis.core import QgsPalettedRasterRenderer
    from ...core.modules.raster_filter import RasterSelection, RasterSelectionMode
    from ..qgis.coverage_layers.raster_adapter import band_range, raster_reference
    provider, point = base.dataProvider(), QgsPointXY(x, y)
    bands = list(range(1, min(base.bandCount(), 3) + 1)) if base.bandCount() >= 3 else [1]
    values = []
    for band in bands:
        value, known = provider.sample(point, band)
        if not known or value != value:  # NoData, or NaN
            return None
        values.append(float(value))
    if isinstance(base.renderer(), QgsPalettedRasterRenderer) and float(values[0]).is_integer():
        return RasterSelection(band=1, mode=RasterSelectionMode.CLASSES, classes=frozenset({int(values[0])}))
    tolerances = []
    for band in bands:
        low, high, _mean = band_range(base, band)
        span = high - low if low is not None and high is not None and high > low else 255.0
        tolerances.append(TOLERANCE * span / 100.0)
    if len(bands) == 1:
        return RasterSelection(band=1, minimum=values[0] - tolerances[0], maximum=values[0] + tolerances[0])
    return RasterSelection(band=1, mode=RasterSelectionMode.EXPRESSION,
                           expression=colour_expression(raster_reference(base), bands, values, tolerances))


def colour_expression(reference: str, bands: Sequence[int], values: Sequence[float],
                      tolerances: Sequence[float]) -> str:
    """The pixels within ``tolerances`` of ``values`` on each of ``bands``, as the pipette of EXPLORING writes them
    (``raster_exploring_panel.color_similarity_expression``)."""
    return " AND ".join(f'abs("{reference}@{band}" - {_number(value)}) <= {_number(tolerance)}'
                        for band, value, tolerance in zip(bands, values, tolerances))


def _number(value: float) -> str:
    """Exact enough that the pixel clicked keeps itself."""
    return repr(float(value)) if float(value) != int(float(value)) else str(int(float(value)))


# --- SAM 2.1 -----------------------------------------------------------------------------------------------------


def alpha_band(layer: Any, base: Any) -> Optional[int]:
    """The alpha band the renderer of ``layer`` reads on its original source ``base``; None when ``base`` is the layer
    (``SegmentationController._original_alpha_band``: a filter of FilterMate draws a source of its own, with an alpha
    band the original has not)."""
    if base is layer:
        return None
    from ..qgis.coverage_layers.snapshots import registry
    alpha = registry().original_alpha_band(layer.id())
    if alpha is None:  # not known (a project of an older version)
        renderer = base.renderer()
        alpha = renderer.alphaBand() if renderer is not None and hasattr(renderer, "alphaBand") else -1
    return alpha


class SamTask(QgsTask):
    """The object SAM sees under a click: the window around it drawn as the layer is, encoded, then the click decoded.
    Made on the main thread, read in a worker; ``done(task, result)`` on the main thread, ``task.geometry`` the object
    (CRS of the layer, inside the raster), empty when SAM sees none there.
    """

    def __init__(self, layer: Any, x: float, y: float, visible_side: float, sam: Any,
                 done: Callable[["SamTask", bool], None]) -> None:
        super().__init__(QCoreApplication.translate("SegmentationEmbedTask", "FilterMate: preparing the segmentation"),
                         QgsTask.Flag.CanCancel)
        from ..qgis.coverage_layers.segmentation import plan_window, raster_look
        from . import raster_rows
        base = raster_rows._base_layer(layer)
        if base is None:
            raise RuntimeError("the raster cannot be read")
        extent = base.extent()
        native = max(extent.width() / base.width(), extent.height() / base.height()) \
            if base.width() > 0 and base.height() > 0 else 0.0
        self.window = plan_window(x, y, (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()),
                                  native, visible_side, int(sam.input_size))  # ValueError: no cell size
        self.layer_id, self.x, self.y, self.sam, self._done = layer.id(), float(x), float(y), sam, done
        self.source, self.provider_key = base.source(), base.providerType()
        self.look = raster_look(layer, alpha_band(layer, base))  # as the user sees it, read on its original source
        self.extent, self.crs_wkt = QgsRectangle(extent), layer.crs().toWkt()
        self.geometry, self.failure, self.damaged = QgsGeometry(), "", False

    def run(self) -> bool:
        from ..qgis.coverage_layers.segmentation import (
            SegmentationSession, image_to_rgb, open_drawing, render_drawing,
        )
        pipe = None
        try:
            pipe = open_drawing(self.source, self.provider_key, self.look)
            self.look = None
            if pipe is None:
                raise RuntimeError("the layer could not be opened")
            image = render_drawing(pipe, self.window, self.isCanceled)
            if self.isCanceled():
                return False
            session = SegmentationSession(self.sam, self.window, self.sam.embed(image_to_rgb(image)), confirm_click=True)
            if self.isCanceled() or not session.add_point(self.x, self.y, True):
                return False
            session.predict()
            self.geometry = _under(session.geometry(self.crs_wkt), self.x, self.y, self.extent, self.window.cell)
            return not self.isCanceled()
        except Exception as exc:  # noqa: BLE001 - the model is third party code: its failure is told, not raised
            from ..qgis.coverage_layers import sam_model
            self.failure, self.damaged = str(exc) or type(exc).__name__, isinstance(exc, sam_model.ModelLoadError)
            logger.warning("An object was not outlined by SAM", exc_info=True)
            return False
        finally:
            pipe = None  # noqa: F841 - its provider goes in the thread that made it

    def finished(self, result: bool) -> None:
        done, self._done, self.sam = self._done, None, None
        if done is not None:
            done(self, bool(result))


def _under(geometry: Any, x: float, y: float, extent: QgsRectangle, cell: float) -> QgsGeometry:
    """The parts of ``geometry`` under ``(x, y)``, or the nearest one within two pixels (``cell``) of it, whose outline
    was simplified: SAM may give detached specks beside the object (``SegmentationController._geometry``); inside the
    raster, where its window may run past it."""
    from ..qgis.coverage_layers.raster_adapter import geometry_parts
    if geometry is None or geometry.isEmpty():
        return QgsGeometry()
    where = QgsGeometry.fromPointXY(QgsPointXY(x, y))
    parts: List[QgsGeometry] = geometry_parts(geometry)
    held = [part for part in parts if part.intersects(where)]
    if not held and parts:
        nearest = min(parts, key=lambda part: part.distance(where))
        held = [nearest] if nearest.distance(where) <= 2.0 * cell else []
    if not held:
        return QgsGeometry()
    return QgsGeometry.unaryUnion(held).intersection(QgsGeometry.fromRect(extent))


def start(layer: Any, x: float, y: float, visible_side: float, sam: Any,
          done: Callable[[SamTask, bool], None]) -> SamTask:
    """Outline with SAM the object under ``(x, y)`` (CRS of ``layer``) in the background."""
    task = SamTask(layer, x, y, visible_side, sam, done)
    QgsApplication.taskManager().addTask(task)
    return task
