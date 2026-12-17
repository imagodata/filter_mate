# -*- coding: utf-8 -*-
"""What the widgets of a panel show of a raster: bars, areas, the colours of the map. The pixels are read once, in the
background (``adapters/modules/raster_rows.py``): a figure is the same before Filter and after it."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QObject

from ...adapters.modules import raster_rows
from ...core.agent.widgets import range_edges
from ...core.modules import raster_filter
from ...core.modules.zone_values import SLOPE, VALUE, figures, places
from ..widgets.raster_controls import area_words


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


class RasterFigures(QObject):
    """Args: ``again`` is called when the pixels of a raster were read, for the widgets to ask again."""

    def __init__(self, again: Any, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.readings = raster_rows.RasterReadings(self)
        self.readings.ready.connect(again)
        self._said: Dict[Tuple[str, ...], Tuple[Any, Any]] = {}  # (what, for whom, raster) -> (read from, said)

    def forget(self) -> None:
        """Another project."""
        self.readings.forget()
        self._said.clear()

    def _of(self, what: str, whom: str, layer: Any, zones: Sequence[str], asked: Any, say: Callable[[Any], Any]) -> Any:
        """``say(reading)`` of the pixels of ``layer`` in ``zones``, worked out once for what was ``asked``. While a zone
        just drawn is read, what was said before stays: a widget does not empty and fill again."""
        key, reading = (what, whom, *raster_rows.base_of(layer)), self.readings.of(layer, zones)
        held = self._said.get(key)
        if reading is None:
            return held[1] if held is not None and self.readings.reading(layer, zones) else None
        if held is None or held[0][0] is not reading or held[0][1] != asked:
            held = self._said[key] = ((reading, asked), say(reading))
        return held[1]

    def range_bars(self, row: Mapping[str, Any], layer: Any, zones: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
        """As ``RowControl.set_bars`` takes them, of the pixels in ``zones``; None until they are read."""
        low, high = row["minimum"], row["maximum"]

        def say(reading: Any) -> Optional[Dict[str, Any]]:
            if not len(reading.values) and not zones or not high > low:
                return None
            counts = raster_filter.bins(reading.values, low, high, len(range_edges(low, high)) - 1)
            drawn, over = raster_filter.cut(counts)
            areas = ", ".join(area_words(reading.area(counts[index]), reading.sampled) for index in over)
            note = (_tr("Bar cut: {0}") if len(over) == 1 else _tr("Bars cut: {0}")).format(areas) \
                if areas.strip(", ") else ""
            return {"counts": drawn, "unknown": [], "outside": 0, "empty": 0, "note": note, "unit": reading.unit}
        return self._of("bars", row["id"], layer, zones, (low, high), say)

    def class_areas(self, row: Mapping[str, Any], layer: Any, zones: Sequence[str] = ()) -> Optional[Dict[Any, Any]]:
        """``{class: (pixels, its area in words)}`` of the whole raster, or of ``zones``."""
        def say(reading: Any) -> Dict[Any, Any]:
            found = raster_filter.classes(reading.values, row["values"])
            return {code: (count, area_words(reading.area(count), reading.sampled)) for code, count in found.items()}
        return self._of("classes", row["id"], layer, zones, tuple(row["values"]), say)

    def zone(self, row: Mapping[str, Any], layer: Any, chosen: Any) -> Optional[Dict[str, Any]]:
        """As ``ZoneValuesControl.set_zone`` takes it: the figures of the pixels that the choices of the duo keep
        (``chosen``, a ``RasterSelection``, None for no choice), their values and their slopes."""
        zones = chosen.zones if chosen is not None else ()

        def say(reading: Any) -> Dict[str, Any]:
            kept = raster_filter.holding(reading.values, chosen)
            values = figures(reading.values, kept, row.get("above"))
            ends = (float(reading.values[0]), float(reading.values[-1])) if len(reading.values) else (None, None)
            return {VALUE: values, SLOPE: figures(reading.slopes, kept), "zone": bool(zones), "unit": reading.unit,
                    "area": area_words(reading.area(values.count), reading.sampled),
                    "places": {VALUE: 0 if raster_rows.whole_numbers(layer) else places(*ends), SLOPE: 1}}
        return self._of("zone", row["id"], layer, zones, (chosen, row.get("above")), say)

    @staticmethod
    def range_colors(row: Mapping[str, Any], layer: Any) -> Optional[List[Optional[str]]]:
        edges = range_edges(row["minimum"], row["maximum"])
        return raster_rows.bin_colors(layer, list(zip(edges, edges[1:])))

    def kept(self, layer: Any, text: str) -> str:
        """The area the filter ``text`` of a panel keeps of ``layer``, "" when it is not known."""
        chosen = raster_filter.selection(text)
        if chosen is None:
            return ""
        return self._of("kept", layer.id(), layer, chosen.zones, chosen, lambda reading: area_words(
            reading.area(int(raster_filter.holding(reading.values, chosen).sum())), reading.sampled)) or ""
