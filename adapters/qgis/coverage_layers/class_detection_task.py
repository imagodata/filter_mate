# -*- coding: utf-8 -*-
"""The objects of a class in the visible map, found by FLAIR off the main thread for the raster EXPLORING panel."""
import logging
from typing import Any, List, Optional

from qgis.core import QgsTask
from qgis.PyQt.QtCore import QCoreApplication

from . import class_detection, flair_model
from .segmentation import SAME_OBJECT_IOU, ModelDownloadTask, SegmentationWindow, image_to_rgba, open_drawing, overlap, render_drawing

logger = logging.getLogger(__name__)


class DetectorDownloadTask(ModelDownloadTask):
    """Fetch the FLAIR model file, once the user asked for it (see :class:`segmentation.ModelDownloadTask`)."""

    def _title(self) -> str:
        return QCoreApplication.translate('DetectorDownloadTask', 'FilterMate: downloading the FLAIR model')

    def _model(self) -> Any:
        return flair_model

    def _forget(self) -> None:
        class_detection._provider = None


class ClassDetectionTask(QgsTask):
    """Classify the pixels of an area and keep the patches of one class as polygons. Worker thread.

    Args:
        look: How the raster is drawn (:func:`segmentation.raster_look`, read on the main thread).
        grid: Cells read (:func:`class_detection.plan_grid`).
        code: Index of the class (``flair_model.CLASSES``).
        unit: Map units in a metre on the ground.
        native: Pixel of the raster in metres, 0 when unknown (a service).
        raster: :func:`class_detection.raster_cells` of the raster, read past the area at its edges.
        existing: WKT of the objects already in the panel: not proposed again.
        callback: ``callback(task, success)`` on the main thread; ``task.wkts`` holds the objects (layer CRS),
            ``task.hidden_share`` the part under a mosaic, ``task.coarse`` an image of plain blocks, ``task.failed`` of ``task.tiles`` the tiles not read,
            ``task.error`` a failure.
    """

    def __init__(self, source: str, provider_key: str, look: dict, model: Any, grid: Any, code: int, unit: float,
                 native: float, callback: Any, existing: Optional[List[str]] = None,
                 raster: Any = None) -> None:
        super().__init__(QCoreApplication.translate('ClassDetectionTask', 'FilterMate: finding the objects of a class'),
                         QgsTask.Flag.CanCancel)
        self.source, self.provider_key, self.look = source, provider_key, look
        self.model, self.grid, self.code, self.unit, self.native = model, grid, int(code), float(unit), float(native)
        self.callback, self.existing = callback, list(existing or ())
        self.wkts: List[str] = []
        self.hidden_share, self.coarse, self.failed, self.tiles, self.error = 0.0, False, 0, 0, ''
        self.raster = raster
        self.stopped = False  # as SegmentationEmbedTask

    def _given_up(self) -> bool:
        return self.stopped or self.isCanceled()

    def run(self) -> bool:
        from qgis.core import QgsGeometry
        pipe = None
        try:
            if self._given_up():
                return False
            pipe = open_drawing(self.source, self.provider_key, self.look)
            self.look = None
            if pipe is None:
                raise RuntimeError('the layer could not be opened')

            def read(x_min, y_max, cell, size):
                return image_to_rgba(render_drawing(pipe, SegmentationWindow(x_min, y_max, cell, size), self._given_up, True))

            result = class_detection.classify(self.model, read, self.grid, flair_model.CELL_METRES,
                                              self.native <= class_detection.HIDDEN_MAX_CELL, self._given_up, self.setProgress,
                                              raster=self.raster, fine=self.native > 0)
            self.hidden_share, self.coarse = result.hidden_share, result.coarse
            self.failed, self.tiles = result.failed, result.tiles
            if result.canceled:
                return False
            if result.failed == result.tiles:
                raise RuntimeError(result.error)
            least = (class_detection.POOL_MIN_AREA if flair_model.CLASSES[self.code] == 'swimming_pool'
                     else class_detection.MIN_AREA) * self.unit ** 2
            drawn = [(geometry, geometry.boundingBox()) for geometry in map(QgsGeometry.fromWkt, self.existing)
                     if not geometry.isEmpty()]
            objects = class_detection.class_objects(result, self.code, least, self._given_up)
            for geometry in sorted(objects, key=lambda item: item.area(), reverse=True):
                if self._given_up():
                    return False
                box = geometry.boundingBox()
                if not any(box.intersects(other_box) and overlap(geometry, other) >= SAME_OBJECT_IOU
                           for other, other_box in drawn):
                    self.wkts.append(geometry.asWkt())
            return not self._given_up()
        except Exception as exc:  # the model is third party code: its failure is told, not raised in a task
            self.error = str(exc) or type(exc).__name__
            logger.warning(f"[FM5] objects of a class not found: {exc}", exc_info=True)
            return False
        finally:
            pipe = read = None  # noqa: F841 - its provider goes in the thread that made it

    def finished(self, result: bool) -> None:
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, bool(result))
