# -*- coding: utf-8 -*-
"""The widgets of a raster in a panel: a range of its values over the bars of its pixels, and the classes of a land cover
with the colour and the name its legend gives them, and the area of each."""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel

from ...core.modules.raster_filter import area_text
from .row_controls import ClassesControl, RangeControl, number_text


def area_words(square_metres: Optional[float], about: bool = False) -> str:
    """« 5,5 ha », « ≈ 12,4 km² »; "" for an area that is not known."""
    number, unit = area_text(square_metres)
    return f"{'≈ ' if about else ''}{number_text(float(number))} {unit}" if number else ""


class PixelRangeControl(RangeControl):
    """A range with its two ends written under the bars, as EXPLORING writes them, and between them the bars cut."""

    def __init__(self, widget: Dict[str, Any], parent: Any = None) -> None:
        super().__init__(widget, parent)
        self.ends: Tuple[QLabel, ...] = ()
        if self.note is None:
            return
        column, line = self.layout(), QHBoxLayout()
        place = column.indexOf(self.note)
        column.removeWidget(self.note)
        self.ends = tuple(QLabel(number_text(widget[end]), self) for end in ("minimum", "maximum"))
        for label in self.ends:
            label.setObjectName("label_agent_widget_note")
            label.hide()
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line.addWidget(self.ends[0])
        line.addWidget(self.note, 1)
        line.addStretch(0)
        line.addWidget(self.ends[1])
        column.insertLayout(place, line)

    def set_bars(self, bars: Any) -> None:
        super().set_bars(bars)
        for label in self.ends:
            label.setVisible(bool(bars))
        if bars and bars.get("unit"):
            self.ends[1].setText(f"{number_text(self.widget['maximum'])}\u00a0{bars['unit']}")


class SurfacesControl(ClassesControl):
    def _class_names(self, codes: Any) -> Tuple[Dict[Any, Tuple[str, str]], list]:
        labels = self.widget.get("labels") or {}
        names = {code: str(labels.get(str(code)) or code) for code in codes}
        return {code: (name, f"{name} ({code})") for code, name in names.items()}, ["#808080"] * len(codes)

    def set_bars(self, bars: Any) -> None:
        """``{code: (pixels, area in words)}`` of the whole raster, whatever filters it; None until it is read."""
        found = bars or {}
        if found == (self.bars or {}):
            return
        self.bars = dict(found)
        for row, code in enumerate(self.widget["values"]):
            pixels, area = found.get(code, (-1, ""))
            tip = self._names[code][1]
            self.values.set_count(row, pixels, area if pixels > 0 else "", f"{tip}\n{area}" if area else tip)
        self.values.set_most(max([0, *(pixels for pixels, _area in found.values())]))
        self.values.settle()
