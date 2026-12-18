# -*- coding: utf-8 -*-
"""The value of a raster under the pointer of the map, said by the widgets « Values of the zone » in view. The raster read
is the one the user opened: a pixel that the filter hides says its value too."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from qgis.core import QgsCoordinateTransform, QgsCsException, QgsPointXY, QgsProject
from qgis.PyQt.QtCore import QEvent, QObject, QTimer

from ...adapters.modules import raster_rows
from ...core.modules.zone_values import SLOPE, VALUE, ZONE_VALUES

logger = logging.getLogger("FilterMate.Modules")

PAUSE_MS = 50  # the pointer moves faster than it is read


class ZonePointer(QObject):
    """Args: ``hosts`` gives the panels, ``layer_of`` the raster of a row."""

    def __init__(self, hosts: Any, layer_of: Any, canvas: Any, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._hosts, self._layer_of, self._canvas = hosts, layer_of, canvas
        self._point: Optional[QgsPointXY] = None
        self._bases: Dict[Tuple[str, str], Any] = {}  # the rasters under the filters, opened once
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PAUSE_MS)
        self._timer.timeout.connect(self._say)
        self._viewport = canvas.viewport()
        self._viewport.installEventFilter(self)
        canvas.xyCoordinates.connect(self._moved)

    def teardown(self) -> None:
        self._timer.stop()
        self.forget()
        for run in (lambda: self._canvas.xyCoordinates.disconnect(self._moved),
                    lambda: self._viewport.removeEventFilter(self)):
            try:
                run()
            except (RuntimeError, TypeError):  # gone already
                pass

    def forget(self) -> None:
        """The files opened are let go: their layers changed, or left the project."""
        self._bases.clear()

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Leave:
            self._point = None
            self._timer.start()
        return False

    def _moved(self, point: QgsPointXY) -> None:
        self._point = QgsPointXY(point)
        if not self._timer.isActive():
            self._timer.start()

    def _cards(self) -> List[Tuple[Any, Any]]:
        """The cards in view, each with its panel: one that is going says nothing of the others."""
        found = []
        for host in self._hosts():
            try:
                if hasattr(host, "control") and host.in_view():
                    found += [(host, row) for row in host.widgets() if row.get("kind") == ZONE_VALUES]
            except (AttributeError, RuntimeError):  # a panel on its way out
                logger.debug("The cards of a panel were not read", exc_info=True)
        return found

    def _say(self) -> None:
        for host, row in self._cards():
            try:
                layer = self._layer_of(row) if self._point is not None else None
                slope = (row.get("quantity") or VALUE) == SLOPE
                host.control(row["id"]).set_under(self._read(layer, slope) if layer is not None else None)
            except (AttributeError, KeyError, RuntimeError):  # a card or a layer is going
                logger.debug("The value under the pointer was not read", exc_info=True)

    def _read(self, layer: Any, slope: bool = True) -> Optional[Dict[str, Optional[float]]]:
        """The value under the pointer, and its ``slope`` for a card that shows it (nine pixels read)."""
        from ...adapters.qgis.coverage_layers.raster_adapter import RasterDerivative, terrain_values_at
        point, crs = self._point, self._canvas.mapSettings().destinationCrs()
        if crs != layer.crs():
            try:
                point = QgsCoordinateTransform(crs, layer.crs(), QgsProject.instance()).transform(point)
            except QgsCsException:
                return None
        base = self._base(layer)
        if base is None or not base.extent().contains(point):
            return None
        value, known = base.dataProvider().sample(point, 1)
        if not known:
            return None
        return {VALUE: value, SLOPE: terrain_values_at(base, point, 1).get(RasterDerivative.SLOPE_DEGREES)
                if slope else None}

    def _base(self, layer: Any) -> Any:
        key = raster_rows.base_of(layer)
        if key == (layer.source(), layer.providerType()):
            return layer
        if key not in self._bases:
            self._bases[key] = raster_rows.opened(*key)
        return self._bases[key]
