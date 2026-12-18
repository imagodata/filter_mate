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
    """The polygons of the pixels a selection keeps in a raster; made on the main thread, read in a worker."""

    def __init__(self, layer: Any, selection: Any, name: str, done: Callable[["ChoiceTask", bool], None]) -> None:
        super().__init__(name, QgsTask.Flag.CanCancel)
        from ..qgis.coverage_layers.source_jobs import RasterSourceJob
        self.layer_id, self.name, self.crs, self._done = layer.id(), name, layer.crs(), done
        self.job = RasterSourceJob(layer, selection, filter_source=False)  # its provider cloned here, read there
        self.geometry = QgsGeometry()
        self.failure = ""

    def run(self) -> bool:
        try:
            self.job.progress = self.setProgress
            self.geometry = self.job.compute(None, self.isCanceled, buffer=False)
            self.failure = "" if self.isCanceled() else self.job.message
            return not self.isCanceled() and not self.failure
        except Exception as exc:  # noqa: BLE001 - whatever the provider raises: the user is told the layer is not made
            logger.warning("The choice of a raster could not be read for a layer", exc_info=True)
            self.failure = str(exc) or type(exc).__name__
            return False

    def finished(self, result: bool) -> None:
        try:
            self.job.release()
        finally:
            self._done(self, result)


def start(layer: Any, selection: Any, name: str, done: Callable[[ChoiceTask, bool], None]) -> ChoiceTask:
    """Read the pixels ``selection`` keeps in ``layer`` in the background; ``done(task, result)`` on the main thread."""
    task = ChoiceTask(layer, selection, name, done)
    QgsApplication.taskManager().addTask(task)
    return task


def layer_of(task: ChoiceTask) -> Tuple[Optional[QgsVectorLayer], Optional[float]]:
    """The layer in memory of what ``task`` read, and its area in square metres (None when unknown); no layer when the
    choice keeps no pixel."""
    from ..qgis.coverage_layers.segmentation import ground_area
    geometry = QgsGeometry(task.geometry) if task.geometry is not None else QgsGeometry()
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
    if not made.dataProvider().addFeatures([feature]):
        return None, None
    made.updateExtents()
    made.renderer().setSymbol(QgsFillSymbol.createSimple({"color": FILL, "outline_color": LINE,
                                                         "outline_width": "0.5"}))
    return made, area
