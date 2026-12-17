# -*- coding: utf-8 -*-
"""What the widgets of a panel show of a raster: bars, areas, the colours of the map. The pixels are read once, in the
background (``adapters/modules/raster_rows.py``): a figure is the same before Filter and after it."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from qgis.PyQt.QtCore import QCoreApplication, QObject

from ...adapters.modules import raster_rows
from ...core.agent.widgets import range_edges
from ...core.modules import raster_filter
from ..widgets.raster_controls import area_words


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


class RasterFigures(QObject):
    """Args: ``again`` is called when the pixels of a raster were read, for the widgets to ask again."""

    def __init__(self, again: Any, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.readings = raster_rows.RasterReadings(self)
        self.readings.ready.connect(again)

    def range_bars(self, row: Mapping[str, Any], layer: Any) -> Optional[Dict[str, Any]]:
        """As ``RowControl.set_bars`` takes them; None until the pixels are read."""
        reading = self.readings.of(layer)
        if reading is None or not len(reading.values) or not row["maximum"] > row["minimum"]:
            return None
        steps = len(range_edges(row["minimum"], row["maximum"])) - 1
        counts = raster_filter.bins(reading.values, row["minimum"], row["maximum"], steps)
        drawn, over = raster_filter.cut(counts)
        note = ""
        if over:
            areas = ", ".join(area_words(reading.area(counts[index]), reading.sampled) for index in over)
            note = (_tr("Bar cut: {0}") if len(over) == 1 else _tr("Bars cut: {0}")).format(areas) if areas.strip(", ") \
                else ""
        return {"counts": drawn, "unknown": [], "outside": 0, "empty": 0, "note": note}

    def class_areas(self, row: Mapping[str, Any], layer: Any) -> Optional[Dict[Any, Any]]:
        """``{class: (pixels, its area in words)}`` of the whole raster."""
        reading = self.readings.of(layer)
        if reading is None:
            return None
        found = raster_filter.classes(reading.values, row["values"])
        return {code: (count, area_words(reading.area(count), reading.sampled)) for code, count in found.items()}

    @staticmethod
    def range_colors(row: Mapping[str, Any], layer: Any) -> Optional[List[Optional[str]]]:
        edges = range_edges(row["minimum"], row["maximum"])
        return raster_rows.bin_colors(layer, list(zip(edges, edges[1:])))

    def kept(self, layer: Any, text: str) -> str:
        """The area the filter ``text`` of a panel keeps of ``layer``, "" when it is not known."""
        chosen, reading = raster_filter.selection(text), self.readings.of(layer)
        if chosen is None or reading is None:
            return ""
        if chosen.mode.value == "classes":
            count = sum(raster_filter.classes(reading.values, chosen.classes).values())
        else:
            count = raster_filter.within(reading.values, chosen.minimum, chosen.maximum)
        return area_words(reading.area(count), reading.sampled)
