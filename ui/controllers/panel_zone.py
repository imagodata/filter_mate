# -*- coding: utf-8 -*-
"""The zone of a duo that reads a raster: drawn with the tool of FilterMate (those of QGIS select features), and its
outline on the map as long as a panel in view keeps it (the mockup of 16/12/2026)."""
from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from qgis.core import QgsGeometry, QgsWkbTypes
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

from ..tools.zone_tools import SHAPE_FREEHAND, SHAPE_POLYGON, SHAPE_RADIUS, SHAPE_RECTANGLE, ShapeZoneTool

COLOR = "#c2185b"


def shape_names() -> Tuple[Tuple[str, str], ...]:
    """The shapes of the Zone button of EXPLORING, in its words."""
    def said(text: str) -> str:
        return QCoreApplication.translate("CoverageDockExtras", text)
    return ((SHAPE_RECTANGLE, said("Rectangle")), (SHAPE_POLYGON, said("Polygon")), (SHAPE_FREEHAND, said("Freehand")),
            (SHAPE_RADIUS, said("Radius")))


class PanelZone(QObject):
    drawn = pyqtSignal(object)  # its polygon, in the CRS of the map

    def __init__(self, canvas: Any, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self._tool: Optional[ShapeZoneTool] = None
        self._bands: List[Any] = []
        self._shown: Any = ()
        self.shape = SHAPE_RECTANGLE

    def is_on(self) -> bool:
        return self._tool is not None and self._canvas.mapTool() is self._tool

    def start(self, shape: str = "") -> None:
        """Take the tool, drawing ``shape`` (the last one by default)."""
        self.shape = shape or self.shape
        if self._tool is None:
            self._tool = ShapeZoneTool(self._canvas, self.shape, COLOR)
            self._tool.zoneDrawn.connect(self.drawn)
        else:
            self._tool.set_shape(self.shape)
        if not self.is_on():
            self._canvas.setMapTool(self._tool)

    def show(self, zones: Sequence[Tuple[str, Any]]) -> None:
        """The outlines of ``zones``, ``(polygon, its CRS)``, and no other."""
        # The map CRS too: a band keeps the points it was given
        wanted = (self._canvas.mapSettings().destinationCrs().authid(),
                  tuple((wkt, crs.authid() or crs.toWkt()) for wkt, crs in zones)) if zones else ()
        if wanted == self._shown:
            return
        self._clear()
        for wkt, crs in zones:
            band = QgsRubberBand(self._canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
            band.setStrokeColor(QColor(COLOR))
            band.setFillColor(QColor(0, 0, 0, 0))
            band.setWidth(2)
            band.setLineStyle(Qt.PenStyle.DashLine)
            band.setToGeometry(QgsGeometry.fromWkt(wkt), crs)
            self._bands.append(band)
        self._shown = wanted

    def _clear(self) -> None:
        bands, self._bands, self._shown = self._bands, [], ()
        for band in bands:
            self._canvas.scene().removeItem(band)

    def teardown(self) -> None:
        try:
            self._clear()
            if self.is_on():
                self._canvas.unsetMapTool(self._tool)
            if self._tool is not None:
                self._tool.zoneDrawn.disconnect(self.drawn)
        except (RuntimeError, TypeError):  # the map is gone with QGIS
            pass
        self._tool = None
