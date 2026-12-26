# -*- coding: utf-8 -*-
"""Images of the map for the agent (view_map): the map as the user sees it. Main thread only; nothing in the project
changes.
"""
from __future__ import annotations

import base64
import logging
import math
from typing import Any, Dict, Tuple

logger = logging.getLogger('FilterMate.MapImages')

JPEG_QUALITY = 85


def _main_thread_wait(loop) -> None:
    """Run ``loop``; on the main thread without user input (a click must not start a tool meanwhile)."""
    from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QThread
    application = QCoreApplication.instance()
    if application is not None and QThread.currentThread() is application.thread():
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
    else:
        loop.exec()


def render(settings) -> Any:
    """The map of ``settings`` as a QImage, rendered and waited for."""
    from qgis.core import QgsMapRendererSequentialJob
    from qgis.PyQt.QtCore import QEventLoop
    job = QgsMapRendererSequentialJob(settings)
    loop = QEventLoop()
    job.finished.connect(loop.quit)
    job.start()
    if job.isActive():
        _main_thread_wait(loop)
    job.waitForFinished()
    return job.renderedImage()


def jpeg_base64(image) -> str:
    """``image`` (QImage) as JPEG, base64."""
    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "JPEG", JPEG_QUALITY):
        raise RuntimeError("the image could not be encoded")
    buffer.close()
    return base64.b64encode(bytes(data)).decode("ascii")


def _extent_in(crs, extent_wkt: str, extent_crs: str):
    """The bounding box of ``extent_wkt`` (in ``extent_crs``, or ``crs``) in ``crs``."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject
    from .work_area import wkt_geometry
    geometry = wkt_geometry(extent_wkt)
    if geometry is None or geometry.isNull() or geometry.isEmpty():
        raise ValueError("the extent could not be read")
    source = QgsCoordinateReferenceSystem(extent_crs) if extent_crs else crs
    if not source.isValid():
        raise ValueError(f"unknown CRS {extent_crs!r}")
    rectangle = geometry.boundingBox()
    if source != crs:
        rectangle = QgsCoordinateTransform(source, crs, QgsProject.instance()).transformBoundingBox(rectangle)
    if rectangle.isEmpty() or not all(math.isfinite(v) for v in (rectangle.xMinimum(), rectangle.yMaximum())):
        raise ValueError("the extent is empty")
    return rectangle


def map_image(extent_wkt: str = '', crs: str = '', width: int = 1024, most: int = 0) -> Tuple[str, Dict[str, Any]]:
    """The map as the user sees it (or the layers checked in the layer tree without a map window), JPEG base64.

    Args:
        most: The longest image wanted, in characters of base64 (0: any): beyond, the same map in fewer pixels.

    Returns:
        ``(image, info)``: ``info`` holds width, height, extent_wkt, crs and scale.
    """
    from qgis.core import QgsMapSettings, QgsProject
    from qgis.PyQt.QtCore import QSize, Qt
    from qgis.PyQt.QtGui import QColor
    try:
        from qgis.utils import iface
        canvas = iface.mapCanvas() if iface is not None else None
    except ImportError:
        canvas = None
    project = QgsProject.instance()
    if canvas is not None:
        settings = QgsMapSettings(canvas.mapSettings())
        extent = canvas.extent()
    else:
        settings = QgsMapSettings()
        layers = project.layerTreeRoot().checkedLayers()
        destination = project.crs()
        if not destination.isValid():  # a project without a CRS: the one of the extent, or of the first layer
            from qgis.core import QgsCoordinateReferenceSystem
            destination = QgsCoordinateReferenceSystem(crs) if crs else (layers[0].crs() if layers else destination)
        settings.setDestinationCrs(destination)
        settings.setLayers(layers)
        settings.setTransformContext(project.transformContext())
        settings.setBackgroundColor(QColor(255, 255, 255))
        extent = None
    if extent_wkt:
        extent = _extent_in(settings.destinationCrs(), extent_wkt, crs)
    if extent is None or extent.isEmpty():
        raise ValueError("no extent to draw: give extent_wkt (there is no map window)")
    width = max(128, min(int(width), 1600))
    height = max(64, min(1600, int(round(width * extent.height() / extent.width())))) if extent.width() > 0 else width
    settings.setOutputSize(QSize(width, height))
    settings.setExtent(extent)
    image = render(settings)
    rendered, data = image.width(), jpeg_base64(image)
    while most and len(data) > most:
        image = image.scaledToWidth(int(image.width() * 0.8), Qt.TransformationMode.SmoothTransformation)
        data = jpeg_base64(image)
    shown = settings.visibleExtent()
    info = {'width': image.width(), 'height': image.height(), 'extent_wkt': shown.asWktPolygon(),
            'crs': settings.destinationCrs().authid(), 'scale': round(settings.scale() * rendered / image.width())}
    return data, info
