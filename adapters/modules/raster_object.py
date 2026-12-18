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
from typing import Any, Callable, List, NamedTuple, Optional, Sequence, Tuple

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


class Patch(NamedTuple):
    """What :func:`patch` finds under a click."""

    geometry: QgsGeometry  # empty on a pixel without a value, or none the choice keeps or is like
    truncated: bool = False  # it runs past the pixels read around the click: an outline cut there is no object


def patch(layer: Any, x: float, y: float, chosen: Any = None) -> Patch:
    """The patch under ``(x, y)`` (CRS of ``layer``): of the pixels ``chosen`` keeps (a ``RasterSelection``, its zones
    left out) when it keeps the one clicked, else of the pixels like it (:func:`_like`)."""
    from ..qgis.coverage_layers.raster_adapter import layer_object_geometry
    from . import raster_rows
    base = raster_rows._base_layer(layer)
    if base is None or not base.extent().contains(QgsPointXY(x, y)):
        return Patch(QgsGeometry())
    seeds = ((float(x), float(y)),)
    # Its zone left out (the object takes its place), the choice may keep every pixel: no choice then
    plain = replace(chosen, zones=(), segments=(), seeds=(), objects=(), similar=(), shape=False) \
        if chosen is not None else None
    if plain is not None and not plain.is_empty and not _keeps_none(plain):
        found = layer_object_geometry(base, replace(plain, seeds=seeds))
        if found.geometry is not None and not found.geometry.isEmpty():
            return Patch(found.geometry, bool(found.truncated))
    like = _like(base, layer, x, y)
    if like is None:
        return Patch(QgsGeometry())
    found = layer_object_geometry(base, replace(like, seeds=seeds))
    return Patch(found.geometry if found.geometry is not None else QgsGeometry(), bool(found.truncated))


def _keeps_none(chosen: Any) -> bool:
    from ...core.modules.raster_filter import keeps_none
    return keeps_none(chosen)


def _like(base: Any, layer: Any, x: float, y: float) -> Any:
    """The pixels like the one at ``(x, y)`` of ``base`` (the raster under the filter of ``layer``): of its class in a
    raster drawn in classes, within :data:`TOLERANCE` of its value in a raster of one band, of its colour on the three
    first bands of a picture; None without a value. The tolerance goes by the values around the click (the pixels the
    object is looked for in): of the whole raster, a valley and a summit would make every pixel alike."""
    from qgis.core import QgsPalettedRasterRenderer
    from ...core.modules.raster_filter import RasterSelection, RasterSelectionMode
    from ..qgis.coverage_layers.raster_adapter import OBJECT_WINDOW_START, band_statistics, raster_reference
    provider, point = base.dataProvider(), QgsPointXY(x, y)
    bands = list(range(1, min(base.bandCount(), 3) + 1)) if base.bandCount() >= 3 else [1]
    values = []
    for band in bands:
        value, known = provider.sample(point, band)
        if not known or value != value or value in (float("inf"), float("-inf")):  # NoData, NaN
            return None
        values.append(float(value))
    # Drawn in classes by the user: the reopened raster under a filter has the renderer QGIS gives it by default
    if isinstance(layer.renderer(), QgsPalettedRasterRenderer) and float(values[0]).is_integer():
        return RasterSelection(band=1, mode=RasterSelectionMode.CLASSES, classes=frozenset({int(values[0])}))
    extent = base.extent()
    cell = max(extent.width() / max(1, base.width()), extent.height() / max(1, base.height()))
    half = OBJECT_WINDOW_START * cell
    around = QgsRectangle(x - half, y - half, x + half, y + half).intersect(extent)
    tolerances = []
    for band in bands:
        try:
            stats = band_statistics(provider, band, around, 250000)
            low, high = float(stats.minimumValue), float(stats.maximumValue)
        except Exception:  # noqa: BLE001 - a provider without statistics: the span of a byte
            logger.debug("The values around a click were not read", exc_info=True)
            low, high = 0.0, 255.0
        span = high - low if high > low else 0.0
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
    """Exact enough that the pixel clicked keeps itself; in brackets when it is negative."""
    text = repr(float(value)) if float(value) != int(float(value)) else str(int(float(value)))
    return f"({text})" if text.startswith("-") else text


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


# The last window SAM encoded, on the main thread only: (what drew it, its window, its encoding). A click well inside it,
# at the same scale and in the same style, is decoded at once (``SegmentationController._serves``): a second roof of the
# same street costs no second encoding of some seconds.
_encoded: Optional[Tuple[Tuple[Any, ...], Any, Any]] = None


def forget_encoded() -> None:
    """The window kept goes (some ten megabytes): no panel outlines an object any more."""
    global _encoded
    _encoded = None


def _style_key(layer: Any) -> str:
    """How ``layer`` is drawn, as text: another style is another picture for SAM."""
    from qgis.PyQt.QtXml import QDomDocument
    renderer = layer.renderer()
    if renderer is None:
        return ""
    document = QDomDocument()
    parent = document.createElement("style")
    document.appendChild(parent)
    renderer.writeXml(document, parent)
    return document.toString()


class SamTask(QgsTask):
    """The object SAM sees under a click: the window around it drawn as the layer is, encoded, then the click decoded.
    Made on the main thread, read in a worker; ``done(task, result)`` on the main thread, ``task.geometry`` the object
    (CRS of the layer, inside the raster), empty when SAM sees none there.

    ``stopped`` is set instead of a cancel while it waits in the queue of QGIS (``SegmentationController._stop``): its
    run reads it first, and between its steps.
    """

    def __init__(self, layer: Any, x: float, y: float, visible_side: float, sam: Any,
                 done: Callable[["SamTask", bool], None]) -> None:
        super().__init__(QCoreApplication.translate("SegmentationEmbedTask", "FilterMate: preparing the segmentation"),
                         QgsTask.Flag.CanCancel)
        from ..qgis.coverage_layers.segmentation import plan_window, raster_look, well_inside
        from . import raster_rows
        base = raster_rows._base_layer(layer)
        if base is None:
            raise RuntimeError("the raster cannot be read")
        extent = base.extent()
        bounds = (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        native = max(extent.width() / base.width(), extent.height() / base.height()) \
            if base.width() > 0 and base.height() > 0 else 0.0
        self.window = plan_window(x, y, bounds, native, visible_side, int(sam.input_size))  # ValueError: no cell size
        self.layer_id, self.x, self.y, self.sam, self._done = layer.id(), float(x), float(y), sam, done
        self.source, self.provider_key = base.source(), base.providerType()
        self.key = (self.source, self.provider_key, _style_key(layer), id(sam))
        self.embedding, self.encoded = None, False
        held = _encoded
        if (held is not None and held[0] == self.key and abs(held[1].cell - self.window.cell) <= 1e-9 * self.window.cell
                and well_inside(held[1], x, y, bounds)):
            self.window, self.embedding = held[1], held[2]
        self.look = None if self.embedding is not None else raster_look(layer, alpha_band(layer, base))
        self.extent, self.crs_wkt = QgsRectangle(extent), layer.crs().toWkt()
        self.geometry, self.failure, self.damaged, self.stopped = QgsGeometry(), "", False, False

    def _given_up(self) -> bool:
        return self.stopped or self.isCanceled()

    def run(self) -> bool:
        from ..qgis.coverage_layers.segmentation import (
            SegmentationSession, image_to_rgb, open_drawing, render_drawing,
        )
        pipe = None
        try:
            if self._given_up():
                return False
            if self.embedding is None:
                pipe = open_drawing(self.source, self.provider_key, self.look)
                self.look = None
                if pipe is None:
                    raise RuntimeError("the layer could not be opened")
                image = render_drawing(pipe, self.window, self._given_up)
                if self._given_up():
                    return False
                self.embedding, self.encoded = self.sam.embed(image_to_rgb(image)), True
            session = SegmentationSession(self.sam, self.window, self.embedding, confirm_click=True)
            if self._given_up() or not session.add_point(self.x, self.y, True):
                return False
            session.predict()
            self.geometry = _under(session.geometry(self.crs_wkt), self.x, self.y, self.extent, self.window.cell)
            return not self._given_up()
        except Exception as exc:  # noqa: BLE001 - the model is third party code: its failure is told, not raised
            from ..qgis.coverage_layers import sam_model
            self.failure, self.damaged = str(exc) or type(exc).__name__, isinstance(exc, sam_model.ModelLoadError)
            logger.warning("An object was not outlined by SAM", exc_info=True)
            return False
        finally:
            pipe = None  # noqa: F841 - its provider goes in the thread that made it

    def finished(self, result: bool) -> None:
        global _encoded
        if self.encoded and self.embedding is not None and not self.stopped:
            _encoded = (self.key, self.window, self.embedding)
        done, self._done, self.sam, self.embedding = self._done, None, None, None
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


OUTLINE = "#ffe100"  # the yellow of the mockup, around an object on the picture
MARGIN = 1.3  # the square around an object: this many times its longest side
LEAST_SIDE = 8.0  # metres at least, or pixels of the raster: a small object is seen with what is around it


def _picture_settings(layer: Any, shape: Any, side: int) -> Any:
    """What draws the square of ``layer`` around ``shape`` (its CRS), ``side`` pixels wide: as a preview, so that a
    stretch of the layer « updated » to what the map shows is not computed again on this square, nor kept."""
    from qgis.core import Qgis, QgsMapSettings
    from qgis.PyQt.QtCore import QSize
    from qgis.PyQt.QtGui import QColor
    box, extent = shape.boundingBox(), layer.extent()
    cell = max(extent.width() / max(1, layer.width()), extent.height() / max(1, layer.height()))
    half = max(box.width(), box.height(), LEAST_SIDE * cell if layer.crs().isGeographic() else LEAST_SIDE) * MARGIN / 2
    centre = box.center()
    settings = QgsMapSettings()
    settings.setLayers([layer])
    settings.setDestinationCrs(layer.crs())
    settings.setOutputSize(QSize(side, side))
    settings.setExtent(QgsRectangle(centre.x() - half, centre.y() - half, centre.x() + half, centre.y() + half))
    settings.setBackgroundColor(QColor(0, 0, 0, 0))
    preview = getattr(getattr(Qgis, "MapSettingsFlag", None), "RenderPreviewJob", None) \
        or getattr(QgsMapSettings, "RenderPreviewJob", None)  # QGIS 3.22 has both, later ones the first
    if preview is not None:
        settings.setFlag(preview, True)
    return settings


def _outline_on(image: Any, settings: Any, shape: Any, side: int) -> Any:
    """``image``, the square drawn by ``settings``, with the outline of ``shape`` over it in yellow."""
    from qgis.PyQt.QtCore import QPointF, Qt
    from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
    image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(OUTLINE))
        pen.setWidthF(max(1.5, side / 64))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        to_pixel = settings.mapToPixel()
        for part in shape.asGeometryCollection() if shape.isMultipart() else [shape]:
            for ring in part.asPolygon() if not part.isEmpty() else []:
                painter.drawPolygon(QPolygonF([QPointF(*_xy(to_pixel.transform(point))) for point in ring]))
    finally:
        painter.end()
    return image


def draw_picture(layer: Any, wkt: str, side: int, done: Callable[[Optional[Any]], None]) -> Optional[Any]:
    """Draw in the background the square of ``layer`` as it is drawn around the object ``wkt`` (its CRS), ``side``
    pixels wide, its outline in yellow over it: ``done(image)`` on the main thread, None when it cannot be drawn. The
    job, to keep until then; None without an object (``done`` is not called).

    A large object on a raster without overviews reads many pixels: not on the thread of the interface."""
    from qgis.core import QgsMapRendererParallelJob
    shape = QgsGeometry.fromWkt(wkt) if wkt else QgsGeometry()
    if shape.isEmpty() or side <= 0:
        return None
    settings = _picture_settings(layer, shape, side)
    job = QgsMapRendererParallelJob(settings)

    def finished() -> None:
        image = None
        try:
            drawn = job.renderedImage()
            if not drawn.isNull():
                image = _outline_on(drawn, settings, shape, side)
        except Exception:  # noqa: BLE001 - a provider that cannot draw here: no picture, the card stays
            logger.debug("The picture of an object was not drawn", exc_info=True)
        try:
            job.finished.disconnect(finished)  # no cycle left between the job and this function
        except (RuntimeError, TypeError):
            pass
        try:
            done(image)
        except Exception:  # noqa: BLE001 - within a signal of Qt: a failure would stop QGIS with a dialog
            logger.warning("The picture of an object was not shown", exc_info=True)
    job.finished.connect(finished)
    job.start()
    return job


def _xy(point: Any) -> Tuple[float, float]:
    return point.x(), point.y()


def picture_key(layer: Any, wkt: str, side: int) -> Tuple[Any, ...]:
    """What makes another picture: another object, another source, another style (its renderer, its pipe of
    brightness, hue and resampling, its opacity), another size."""
    opacity = getattr(layer, "opacity", None)
    return (layer.id(), layer.source(), wkt, _style_key(layer), _pipe_key(layer),
            opacity() if callable(opacity) else 1.0, side)


def _pipe_key(layer: Any) -> str:
    """The filters of the pipe of ``layer`` that change its picture (brightness, hue, resampling), as text."""
    from qgis.PyQt.QtXml import QDomDocument
    document = QDomDocument()
    parent = document.createElement("pipe")
    document.appendChild(parent)
    for name in ("brightnessFilter", "hueSaturationFilter", "resampleFilter"):
        found = getattr(layer, name, None)
        part = found() if callable(found) else None
        if part is not None:
            part.writeXml(document, parent)
    return document.toString()


def objects_layer(raster: Any, objects: Sequence[Tuple[str, Optional[float]]], name: str) -> Optional[Any]:
    """A layer in memory of the objects ``(WKT in the CRS of raster, area in m²)`` outlined in ``raster``, drawn in the
    yellow of their outline; None when none of them is a polygon its layer takes."""
    from qgis.core import QgsFeature, QgsFillSymbol, QgsVectorLayer
    crs = raster.crs()
    made = QgsVectorLayer("MultiPolygon?field=area_m2:double(20,2)" + (f"&crs={crs.authid()}" if crs.authid() else ""),
                          name, "memory")
    if crs.isValid():
        made.setCrs(crs)  # a CRS without authid (a custom one) too
    features = []
    for wkt, area in objects:
        shape = QgsGeometry.fromWkt(wkt or "")
        if shape.isNull() or shape.isEmpty():
            continue
        shape.convertToMultiType()
        feature = QgsFeature(made.fields())
        feature.setAttributes([round(float(area), 2) if area is not None else None])  # a number of Python: 3.28
        feature.setGeometry(shape)
        features.append(feature)
    if not features:
        return None
    made.dataProvider().addFeatures(features)
    if made.featureCount() < len(features):  # PyQGIS answers (True, …) whatever it refused
        logger.warning(f"The objects of '{raster.name()}' were refused by their layer in memory")
        return None
    made.updateExtents()
    made.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "255,225,0,40", "outline_color": OUTLINE,
                                                         "outline_width": "0.6"}))
    return made
