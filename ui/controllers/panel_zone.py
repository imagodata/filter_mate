# -*- coding: utf-8 -*-
"""The zone of a duo that reads a raster: drawn with the tool of FilterMate (those of QGIS select features), and its
outline on the map as long as a panel in view keeps it; the line of the section of a point cloud a panel in view
shows; the point clicked for the pipette of a duo, or for the place of its section (the mockup of 16/12/2026)."""
from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from qgis.core import QgsGeometry, QgsWkbTypes
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

from ..tools.zone_tools import SHAPE_FREEHAND, SHAPE_POLYGON, SHAPE_RADIUS, SHAPE_RECTANGLE, ShapeZoneTool

COLOR = "#c2185b"
HALO = "#ffffff"
OBJECT = "#ffe100"  # the yellow of the mockup, around an object clicked in an orthophoto
OBJECT_HALO = "#1f1f1f"
ALIKE = "#ff5fb0"  # the pink of the mockup, around the objects kept like it
TICK = 0.012  # of the length of a section: the stops at its ends, as wide as its strip at least


def cut_shape(where: Any, half: float) -> str:
    """The line of a section and the stops at its ends, in the coordinates of its cloud.

    Args:
        where: ``core.modules.cloud_cut.Line``.
        half: Half the width of its strip.
    """
    stop = max(half, where.length * TICK)
    return ("MULTILINESTRING(({w} {n}, {e} {n}), ({w} {s}, {w} {t}), ({e} {s}, {e} {t}))").format(
        w=repr(where.west), e=repr(where.east), n=repr(where.north), s=repr(where.north - stop),
        t=repr(where.north + stop))


def shape_names() -> Tuple[Tuple[str, str], ...]:
    """The shapes of the Zone button of EXPLORING, in its words."""
    def said(text: str) -> str:
        return QCoreApplication.translate("CoverageDockExtras", text)
    return ((SHAPE_RECTANGLE, said("Rectangle")), (SHAPE_POLYGON, said("Polygon")), (SHAPE_FREEHAND, said("Freehand")),
            (SHAPE_RADIUS, said("Radius")))


class PanelZone(QObject):
    drawn = pyqtSignal(object)  # its polygon, in the CRS of the map
    clicked = pyqtSignal(object)  # a point, in the CRS of the map

    def __init__(self, canvas: Any, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self._tool: Optional[ShapeZoneTool] = None
        self._pointer: Any = None  # the tool that gives a point clicked
        self._bands: List[Any] = []
        self._shown: Any = ()
        self._lines: List[Any] = []
        self._cuts: Any = ()
        self._marks: List[Any] = []  # the outlines of the objects clicked
        self._objects: Any = ()
        self.shape = SHAPE_RECTANGLE

    def is_on(self, pointing: bool = False) -> bool:
        """Whether the map holds the tool that draws a zone, or (``pointing``) the one that gives a point."""
        tool = self._pointer if pointing else self._tool
        return tool is not None and self._canvas.mapTool() is tool

    def holds_map(self) -> bool:
        """Whether the tool of the map is one of these two."""
        return self.is_on() or self.is_on(True)

    def put_away(self) -> None:
        """The map is left without the tool it holds, when it is one of these two."""
        for tool in (self._tool, self._pointer):
            if tool is not None and self._canvas.mapTool() is tool:
                self._canvas.unsetMapTool(tool)

    def point(self) -> None:
        """Take the tool that gives the point clicked, marked on the map until the tool is put away."""
        if self._pointer is None:
            from ..tools.pixel_picker_tool import PixelPickerTool
            self._pointer = PixelPickerTool(self._canvas, COLOR)
            self._pointer.picked.connect(self._picked)
        if not self.is_on(True):
            self._canvas.setMapTool(self._pointer)

    def _picked(self, point: Any, _extend: bool = False) -> None:
        self.clicked.emit(point)

    def unmark(self) -> None:
        """No mark where the map was clicked: what was asked shows there by itself (the line of a section)."""
        if self._pointer is not None:
            self._pointer.clear_marker()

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

    def show_cuts(self, cuts: Sequence[Tuple[str, Any]]) -> None:
        """The lines of the sections ``cuts``, ``(``cut_shape``, its CRS)``, and no other."""
        wanted = (self._canvas.mapSettings().destinationCrs().authid(),
                  tuple((wkt, crs.authid() or crs.toWkt()) for wkt, crs in cuts)) if cuts else ()
        if wanted == self._cuts:
            return
        self._clear_cuts()
        for wkt, crs in cuts:
            for color, width in ((HALO, 4), (COLOR, 2)):  # read on a dark ground as on a light one
                band = QgsRubberBand(self._canvas, QgsWkbTypes.GeometryType.LineGeometry)
                band.setStrokeColor(QColor(color))
                band.setWidth(width)
                band.setToGeometry(QgsGeometry.fromWkt(wkt), crs)
                self._lines.append(band)
        self._cuts = wanted

    def show_objects(self, objects: Sequence[Tuple[Any, ...]]) -> None:
        """The outlines of the objects clicked in orthophotos, ``(polygon, its CRS)``, and of those kept like them,
        ``(polygon, its CRS, ALIKE)``; no other."""
        objects = [(entry[0], entry[1], entry[2] if len(entry) > 2 else OBJECT) for entry in objects]
        wanted = (self._canvas.mapSettings().destinationCrs().authid(),
                  tuple((wkt, crs.authid() or crs.toWkt(), shade) for wkt, crs, shade in objects)) if objects else ()
        if wanted == self._objects:
            return
        self._clear_objects()
        for wkt, crs, shade in objects:
            for color, width in ((OBJECT_HALO, 4), (shade, 2)):  # read on a roof as on a lawn
                band = QgsRubberBand(self._canvas, QgsWkbTypes.GeometryType.PolygonGeometry)
                band.setStrokeColor(QColor(color))
                band.setFillColor(QColor(0, 0, 0, 0))
                band.setWidth(width)
                band.setToGeometry(QgsGeometry.fromWkt(wkt), crs)
                self._marks.append(band)
        self._objects = wanted

    def object_count(self) -> int:
        return len(self._marks) // 2

    def _clear_objects(self) -> None:
        bands, self._marks, self._objects = self._marks, [], ()
        for band in bands:
            self._canvas.scene().removeItem(band)

    def cut_count(self) -> int:
        return len(self._lines) // 2

    def _clear(self) -> None:
        bands, self._bands, self._shown = self._bands, [], ()
        for band in bands:
            self._canvas.scene().removeItem(band)

    def _clear_cuts(self) -> None:
        bands, self._lines, self._cuts = self._lines, [], ()
        for band in bands:
            self._canvas.scene().removeItem(band)

    def teardown(self) -> None:
        try:
            self._clear()
            self._clear_cuts()
            self._clear_objects()
            for tool in (self._tool, self._pointer):
                if tool is not None and self._canvas.mapTool() is tool:
                    self._canvas.unsetMapTool(tool)
            if self._tool is not None:
                self._tool.zoneDrawn.disconnect(self.drawn)
            if self._pointer is not None:
                self._pointer.picked.disconnect(self._picked)
        except (RuntimeError, TypeError):  # the map is gone with QGIS
            pass
        self._tool = self._pointer = None
