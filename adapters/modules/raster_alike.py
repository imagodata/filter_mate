# -*- coding: utf-8 -*-
"""The objects of an orthophoto like the one clicked, for the card « Similar objects » of a duo (the mockup of
16/12/2026, ``core/modules/similar_objects.py``).

Two ways, as the clicked object is outlined (``raster_object``):

- SAM 2.1, when its model is here and the clicked object was not outlined by its colour (:func:`start`): it redraws in
  the background the colour patches near the object and the places whose features look like it, and keeps those of its
  area, its shape and its look, each with how much it looks like it (:class:`AlikeTask`, the search of EXPLORING,
  ``segmentation.SimilarObjectsTask``);
- the colour, without it (:func:`colour_search`): the patches of the colour under the click of the area and the shape
  of the object, found at once, which say nothing of how much they look like it.

Both look in the map in view, and read the raster the user opened, not what a filter of FilterMate shows in its place.
"""
from __future__ import annotations

import logging
import math
import sys
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from qgis.core import QgsApplication, QgsGeometry

from ...core.modules import similar_objects
from ..qgis.coverage_layers.segmentation import (
    PROMPT_BOX_FILL, SimilarObjectsTask, feature_candidate_points, image_to_rgb, plan_window, pooled_features,
    raster_look, render_drawing, similar_candidate_points,
)
from . import raster_object

logger = logging.getLogger("FilterMate.Modules")

# The ratios of EXPLORING (DEFAULT_SIMILAR_RATIO of ui/widgets/coverage_panels/raster_exploring_panel.py, « same
# shape » checked there): an object of half to twice the area of the clicked one, as compact within the same ratios
RATIO = (0.5, 2.0)
SHAPE = True


def _clicked(shape: Any, at: Any) -> Tuple[float, float]:
    """Where the colour of the object is read: where it was clicked, else a point inside it."""
    if at is not None:
        return float(at[0]), float(at[1])
    point = shape.pointOnSurface().asPoint()
    return point.x(), point.y()


def _described(layer: Any, objects: Iterable[Tuple[Any, Optional[float]]]) -> List[Dict[str, Any]]:
    """``objects`` (their geometry in the CRS of ``layer``, their score) as the card holds them, in their order: each
    kept as a zone of ``layer`` is (``zoned_selection.zone_text``: as fine as its pixels, its area in square metres
    measured as the clicked object's), at most ``similar_objects.MAX_FOUND``. One beside the layer is left out."""
    from ..qgis.coverage_layers.zoned_selection import zone_text
    found: List[Dict[str, Any]] = []
    crs = layer.crs()
    for shape, score in objects:
        wkt, area = zone_text(shape, crs, layer)
        if wkt:
            found.append({"wkt": wkt, "area": area, "score": score})
            if len(found) >= similar_objects.MAX_FOUND:
                break
    return found


# --- the colour --------------------------------------------------------------------------------------------------


def colour_search(layer: Any, reference: str, at: Any, visible: Any) -> List[Dict[str, Any]]:
    """The objects like ``reference`` (WKT in the CRS of ``layer``, clicked at ``at``, ``[x, y]`` or None) in the map in
    view ``visible`` (a rectangle in the same CRS), by their colour, on the main thread, the nearest first, without a
    score: the patches of the pixels like the one clicked (``raster_object._like``) of the area and the shape of the
    object (:data:`RATIO`, :data:`SHAPE`), each outlined as the clicked object was (:func:`_outlined`)."""
    from ..qgis.coverage_layers.geometry_tools import compactness
    from ..qgis.coverage_layers.raster_adapter import similar_area_bounds
    from ..qgis.coverage_layers.segmentation import is_similar, similar_patches
    from . import raster_rows
    shape = QgsGeometry.fromWkt(reference)
    base = raster_rows._base_layer(layer)
    if shape.isEmpty() or base is None:
        return []
    criterion = raster_object._like(base, layer, *_clicked(shape, at))
    bounds = similar_area_bounds([shape.area()], RATIO)
    if criterion is None or bounds is None:
        return []
    area, compact = shape.area(), compactness(shape)
    patches = [part for part in similar_patches(base, criterion, shape, visible, bounds[0], bounds[1], sys.maxsize)
               if is_similar(part, area, compact, RATIO, SHAPE)]
    return _described(layer, ((found, None) for found in _outlined(base, criterion, patches)
                              if is_similar(found, area, compact, RATIO, SHAPE)))


def _outlined(base: Any, criterion: Any, patches: Iterable[Any]) -> Iterator[Any]:
    """Each of ``patches`` outlined as ``raster_object.patch`` outlines the clicked object: from a point inside it, at
    the native resolution of ``base``, with the cells of its outline the patches of the visible map leave out (its
    corners); one that runs past the pixels read is left out. One at a time: the card takes the first ones only."""
    from dataclasses import replace
    from ..qgis.coverage_layers.raster_adapter import layer_object_geometry
    for part in patches:
        point = part.pointOnSurface().asPoint()
        found = layer_object_geometry(base, replace(criterion, seeds=((point.x(), point.y()),)))
        if found.geometry is not None and not found.geometry.isEmpty() and not found.truncated:
            yield found.geometry


# --- SAM 2.1 -----------------------------------------------------------------------------------------------------


def object_mask(rings: Sequence[Sequence[Tuple[float, float]]], window: Any) -> Any:
    """The pixels of ``window`` whose centre is inside the polygon of ``rings`` (map coordinates; a ring inside another
    is a hole), as SAM gives a mask: ``size x size`` booleans, the first row at the top.

    Each side of a ring crosses the rows whose centre it spans, a centre on its upper end included, one on its lower end
    not; a centre is inside when an odd number of crossings lies on its left, one on it included.
    """
    import numpy as np
    size = window.size
    crossings = np.zeros((size, size + 1), dtype=np.int32)  # by row, the crossings by the first column on their right
    for ring in rings:
        pixels = [window.to_pixel(x, y) for x, y in ring]
        for (column0, row0), (column1, row1) in zip(pixels, pixels[1:] + pixels[:1]):
            if row0 == row1:
                continue  # along a row: it crosses none
            low, high = min(row0, row1), max(row0, row1)
            rows = np.arange(max(0, math.ceil(low - 0.5)), min(size, math.ceil(high - 0.5)))
            if not rows.size:
                continue
            columns = column0 + (rows + 0.5 - row0) * (column1 - column0) / (row1 - row0)
            np.add.at(crossings, (rows, np.clip(np.ceil(columns - 0.5), 0, size).astype(int)), 1)
    return np.cumsum(crossings[:, :size], axis=1) % 2 == 1


def _rings(shape: Any) -> List[List[Tuple[float, float]]]:
    """The rings of the polygons of ``shape``, their outer rings and their holes alike."""
    parts = shape.asGeometryCollection() if shape.isMultipart() else [shape]
    return [[(point.x(), point.y()) for point in ring] for part in parts if not part.isEmpty()
            for ring in part.asPolygon()]


def _held(key: Tuple[Any, ...], cell: float, box: Tuple[float, float, float, float]) -> Optional[Tuple[Any, Any]]:
    """``(window, encoding)`` of the window SAM encoded last (``raster_object._encoded``) when it serves: drawn from
    the same source, in the same style, by the same model (``key``), at ``cell``, the box ``(x_min, y_min, x_max,
    y_max)`` of the object inside it; None else. Main thread."""
    held = raster_object._encoded
    if held is None or held[0] != key:
        return None
    window = held[1]
    if abs(window.cell - cell) > 1e-9 * cell or not (window.contains(box[0], box[1]) and window.contains(box[2], box[3])):
        return None
    return window, held[2]


def ranked(wkts: Sequence[str], features: Dict[str, Any], reference: Any) -> List[Tuple[str, Optional[float]]]:
    """``(WKT, score)`` of the objects SAM kept, the most alike first: the cosine of their features (``features``, by
    WKT) with those of the clicked object (``reference``); None when either is unknown, after the others. Equals stay in
    the order of the search."""
    import numpy as np
    scores: List[Optional[float]] = []
    for wkt in wkts:
        vector = features.get(wkt)
        scores.append(None if vector is None or reference is None
                      else max(-1.0, min(1.0, float(np.dot(vector, reference)))))
    order = sorted(range(len(wkts)), key=lambda index: (scores[index] is None, -(scores[index] or 0.0), index))
    return [(wkts[index], scores[index]) for index in order]


class AlikeTask(SimilarObjectsTask):
    """The objects like ``reference`` that SAM draws in the map in view. Made on the main thread, run in a worker;
    ``done(task, result)`` on the main thread, ``task.found`` the objects, the most alike first, as a card holds them.

    The window around the object is the one SAM encoded last, when it holds the object at the scale of the map in view
    and was drawn in the same style (``raster_object._encoded``: often the click that outlined it); else it is drawn and
    encoded first, and kept in its place. The object is laid on its pixels (:func:`object_mask`): its features are what
    the others are compared with. The candidates are the colour patches near it, read here, then the places of its
    window whose features look most like it.

    ``stopped`` is set instead of a cancel while it waits in the queue of QGIS (``SegmentationController._stop``): its
    run reads it first, and between its steps.

    Raises:
        RuntimeError: The raster cannot be read again.
        ValueError: The object cannot be read, or the raster has no size of a pixel.
    """

    appearance_min = similar_objects.LEAST / 100.0  # the least likeness of the card: its slider shows the rest

    def __init__(self, layer: Any, reference: str, at: Any, visible: Any, visible_side: float, sam: Any,
                 done: Callable[["AlikeTask", bool], None]) -> None:
        from . import raster_rows
        base = raster_rows._base_layer(layer)
        if base is None:
            raise RuntimeError("the raster cannot be read")
        shape = QgsGeometry.fromWkt(reference)
        if shape.isEmpty():
            raise ValueError("the object cannot be read")
        extent = base.extent()
        bounds = (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        native = max(extent.width() / base.width(), extent.height() / base.height()) \
            if base.width() > 0 and base.height() > 0 else 0.0
        box = shape.boundingBox()
        centre, side = box.center(), max(float(visible_side), max(box.width(), box.height()) / PROMPT_BOX_FILL)
        window = plan_window(centre.x(), centre.y(), bounds, native, side, int(sam.input_size))  # ValueError: no cell
        key = (base.source(), base.providerType(), raster_object._style_key(layer), id(sam))
        held = _held(key, window.cell, (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()))
        window, embedding = held if held is not None else (window, None)
        super().__init__(base.source(), base.providerType(), None, layer.crs(), sam, bounds, window.cell,
                         _colour_points(base, layer, shape, at, visible), reference, RATIO, SHAPE, None,
                         click_window=window, click_embedding=embedding,
                         look=raster_look(layer, raster_object.alpha_band(layer, base)))
        self.window, self.key, self.visible, self.layer, self._done = window, key, visible, layer, done
        self.found: List[Dict[str, Any]] = []
        self.click_encoded = False

    @property
    def failure(self) -> str:
        """Why it failed, "" else."""
        return self.error

    @property
    def damaged(self) -> bool:
        """The files of the model were refused: downloading them again can repair them."""
        return self.model_damaged

    def _search(self, pipe: Any) -> bool:
        if self.click_embedding is None:
            image = render_drawing(pipe, self.window, self._given_up)
            if self._given_up():
                return False
            self.click_window, self.click_embedding = self.window, self.model.embed(image_to_rgb(image))
            self.encoded, self.click_encoded = self.encoded + 1, True
        shape = QgsGeometry.fromWkt(self.reference_wkt)
        self.reference_features = pooled_features(self.click_embedding, object_mask(_rings(shape), self.window))
        try:  # after the colour patches, as measured: their objects are drawn first
            self.points += feature_candidate_points(self.click_embedding, self.window, self.reference_features,
                                                    self.visible, shape)
        except Exception:  # noqa: BLE001 - the colour patches are enough to search
            logger.warning("No place was proposed by the features of SAM", exc_info=True)
        return super()._search(pipe)

    def finished(self, result: bool) -> None:
        if self.click_encoded and self.click_embedding is not None and not self.stopped:
            raster_object._encoded = (self.key, self.window, self.click_embedding)
        if result:
            try:
                self.found = _described(self.layer, ((QgsGeometry.fromWkt(wkt), score) for wkt, score
                                                     in ranked(self.wkts, self.features, self.reference_features)))
            except Exception as exc:  # noqa: BLE001 - a layer gone meanwhile: told, and ``done`` still hears of it
                logger.warning("The similar objects found were not measured", exc_info=True)
                self.error, result = str(exc) or type(exc).__name__, False
        done, self._done = self._done, None
        self.model, self.click_embedding, self.layer = None, None, None
        if done is not None:
            done(self, bool(result))


def _colour_points(base: Any, layer: Any, shape: Any, at: Any, visible: Any) -> List[Tuple[float, float]]:
    """A point in each colour patch near the object ``shape``, nearest first, for SAM to redraw
    (``segmentation.similar_candidate_points``); none when the raster cannot be read here. Main thread."""
    try:
        criterion = raster_object._like(base, layer, *_clicked(shape, at))
        return [] if criterion is None else similar_candidate_points(base, criterion, shape, visible)
    except Exception:  # noqa: BLE001 - what the provider of the raster raises: the features of SAM still propose places
        logger.warning("No colour patch was proposed to SAM", exc_info=True)
        return []


def start(layer: Any, reference: str, at: Any, visible: Any, visible_side: float, sam: Any,
          done: Callable[[AlikeTask, bool], None]) -> AlikeTask:
    """Look with SAM in the background for the objects like ``reference`` (WKT in the CRS of ``layer``, clicked at
    ``at``) in the map in view ``visible`` (a rectangle in the same CRS, whose shortest side is ``visible_side``)."""
    task = AlikeTask(layer, reference, at, visible, visible_side, sam, done)
    QgsApplication.taskManager().addTask(task)
    return task
