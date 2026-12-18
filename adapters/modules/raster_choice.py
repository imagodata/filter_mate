# -*- coding: utf-8 -*-
"""What the panels choose of a raster, written to a layer of its own: one multipolygon of the pixels kept, with its area.

The pixels are read in the background, as the source of a cross filter of FILTERING is (``RasterSourceJob``): the
range, the classes and the zone of the panels are the selection its polygons are drawn from. The raster itself is not
touched (``filter_source=False``).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional, Tuple

from qgis.core import QgsApplication, QgsFeature, QgsFillSymbol, QgsGeometry, QgsTask, QgsVectorLayer

logger = logging.getLogger("FilterMate.Modules")

LINE = "194,24,91,255"  # the colour of the zones of the panels (ui/controllers/panel_zone.py)
FILL = "194,24,91,48"


class ChoiceTask(QgsTask):
    """The polygons of the pixels a selection keeps in a raster; made on the main thread, read in a worker.

    ``stopped`` is set instead of a cancel while it waits in the queue of QGIS (``SegmentationController._stop``): its
    run reads it first, and as it reads.
    """

    def __init__(self, layer: Any, selection: Any, name: str, done: Callable[["ChoiceTask", bool], None]) -> None:
        super().__init__(f"FilterMate: {name}", QgsTask.Flag.CanCancel)
        from ..qgis.coverage_layers import cache
        from ..qgis.coverage_layers.source_jobs import RasterSourceJob
        self.layer_id, self.name, self.crs, self.selection, self._done = layer.id(), name, layer.crs(), selection, done
        # Its provider cloned here, read there; the pixels as many as FILTERING reads of a raster source
        self.job = RasterSourceJob(layer, selection, cache._config_value("raster_source_max_pixels", None),
                                   filter_source=False)
        _within_zone(self.job, selection)
        self.geometry = QgsGeometry()
        self.failure, self.stopped = "", False

    def _given_up(self) -> bool:
        return self.stopped or self.isCanceled()

    def run(self) -> bool:
        try:
            if self._given_up():
                return False
            self.job.progress = self.setProgress
            self.geometry = self.job.compute(None, self._given_up, buffer=False)
            self.failure = "" if self._given_up() else self.job.message
            return not self._given_up() and not self.failure
        except Exception as exc:  # noqa: BLE001 - whatever the provider raises: the user is told the layer is not made
            logger.warning("The choice of a raster could not be read for a layer", exc_info=True)
            self.failure = str(exc) or type(exc).__name__
            return False
        finally:
            self.job.progress = None  # no cycle between the task and its job

    def finished(self, result: bool) -> None:
        try:
            self.job.release()
            self.job.geometry = self.job.raw_geometry = QgsGeometry()
        finally:
            try:
                self._done(self, result)
            finally:
                self.geometry = QgsGeometry()  # a polygon of many vertices: not held once its layer is made


def _within_zone(job: Any, selection: Any) -> None:
    """Read the pixels under the zone of the panels only, when there is one: the cells of the raster that the zone may
    hold, not the whole raster cut afterwards (a zone of a hectare on a model of the terrain of a département)."""
    from ..qgis.coverage_layers.zoned_selection import crossed, grown, window
    if not selection.zones or selection.segments or selection.seeds or getattr(selection, "objects", ()):
        return  # polygons already drawn; or an object grown from a click, that may pass beside the zone to reach it
    cells = window(job._extent, job._width, job._height, crossed(selection.zones))
    if cells is not None:
        # A cell more around them: the slope of a pixel at the edge of the zone is read on its neighbours
        around, _, _ = grown(cells, job._extent)
        job._extent, job._width, job._height = around.extent, around.width, around.height


def start(layer: Any, selection: Any, name: str, done: Callable[[ChoiceTask, bool], None]) -> ChoiceTask:
    """Read the pixels ``selection`` keeps in ``layer`` in the background; ``done(task, result)`` on the main thread."""
    task = ChoiceTask(layer, selection, name, done)
    QgsApplication.taskManager().addTask(task)
    return task


def layer_of(task: ChoiceTask) -> Tuple[Optional[QgsVectorLayer], Optional[float]]:
    """The layer in memory of what ``task`` read, and its area in square metres (None when unknown); no layer when the
    choice keeps no pixel. Its polygon is the one Filter draws of the raster: the islands of a few pixels sieved and the
    outline of a large choice smoothed, its area a little apart from the count of the pixels the cards say."""
    from ..qgis.coverage_layers.segmentation import ground_area
    from ..qgis.coverage_layers.zoned_selection import _polygons
    geometry = QgsGeometry(task.geometry) if task.geometry is not None else QgsGeometry()
    if not geometry.isNull() and not geometry.isEmpty():
        # Its polygons alone: cut by a zone it touches, a selection is a collection with a line or a point in it
        geometry = _polygons(geometry)
    if geometry.isNull() or geometry.isEmpty():
        return None, None
    geometry.convertToMultiType()
    authid = task.crs.authid() if task.crs is not None else ""
    made = QgsVectorLayer("MultiPolygon?field=area_m2:double(20,2)" + (f"&crs={authid}" if authid else ""), task.name,
                          "memory")
    if task.crs is not None and task.crs.isValid():
        made.setCrs(task.crs)  # a CRS without authid (a custom one) too
    area = ground_area(geometry, task.crs)
    feature = QgsFeature(made.fields())
    feature.setAttributes([round(area, 2) if area is not None else None])
    feature.setGeometry(geometry)
    added = made.dataProvider().addFeatures([feature])
    if not (added[0] if isinstance(added, tuple) else added) or made.featureCount() < 1:  # PyQGIS: (ok, features)
        logger.warning(f"The polygon of the choice of '{task.name}' was refused by its layer in memory")
        return None, None
    made.updateExtents()
    made.renderer().setSymbol(QgsFillSymbol.createSimple({"color": FILL, "outline_color": LINE,
                                                         "outline_width": "0.5"}))
    return made, area
