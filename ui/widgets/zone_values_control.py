# -*- coding: utf-8 -*-
"""« Values of the zone »: the lowest, the middle and the highest value of a raster in the zone drawn for its panel, the
area they cover, and the value under the pointer (the mockup of 16/12/2026). The host reads them."""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from qgis.PyQt.QtCore import QRect, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPalette
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...core.modules.zone_values import SLOPE, VALUE, Figures
from .row_controls import FigureLabel, RowControl, _tr, number_text, share_text
from .segments import Segments

ENDS = ("low", "middle", "high")


def fixed_text(value: Optional[float], places: int, unit: str = "") -> str:
    """« 3,0 m »: as many decimals for the figures read together; "—" for none."""
    from .row_controls import GROUP, _decimals
    if value is None or value != value:  # a pixel that holds no number
        return "—"
    # + 0.0: a value rounded to nothing is « 0.0 », never « -0.0 »
    number = _decimals(f"{round(value, places) + 0.0:,.{places}f}".replace(",", GROUP))
    return number + (unit if unit == "°" else f" {unit}" if unit else "")


class _Figure(FigureLabel):
    SCALE = 1.23  # 16 px beside a text of 13


class PointerLine(QWidget):
    """The value under the pointer of the map, on a quiet ground, after the pipette that names it."""

    HEIGHT, ICON, SIDE = 28, 15, 8

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_zone_pointer")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._text = ""

    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.setAccessibleName(text)
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(80, self.HEIGHT)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        from ..styles.mockup_design import plugin_is_dark, render_icon, tokens
        dark, middle = plugin_is_dark(self), self.height() // 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens(dark)["fm_bg"]))
        painter.drawRoundedRect(QRectF(self.rect()), 4, 4)
        icon = render_icon("class_pipette", dark)
        if icon is not None:
            icon.paint(painter, QRect(self.SIDE, middle - self.ICON // 2, self.ICON, self.ICON))
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        left = self.SIDE + self.ICON + 6
        room = QRect(left, 0, max(0, self.width() - left - self.SIDE), self.height())
        painter.drawText(room, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         painter.fontMetrics().elidedText(self._text, Qt.TextElideMode.ElideRight, room.width()))
        painter.end()


class ZoneValuesControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self._shown: Optional[Mapping[str, Any]] = None
        self._under: Optional[Mapping[str, Any]] = None
        column = self._column()
        column.setSpacing(8)
        self.segments = Segments(((VALUE, _tr("Value"), ""), (SLOPE, _tr("Slope"), _tr("In degrees"))), self)
        self.segments.set_current(widget.get("quantity") or VALUE)
        self.segments.chosen.connect(self._choose)
        column.addWidget(self.segments)
        line, self.figures = QHBoxLayout(), {}
        line.setSpacing(8)
        for end, name in zip(ENDS, (_tr("Lowest"), _tr("Median"), _tr("Highest"))):
            part, figure, label = QVBoxLayout(), _Figure("—", self), self._label("label_zone_" + end, name, muted=True)
            part.setSpacing(0)
            figure.setObjectName("label_zone_figure_" + end)
            figure.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            part.addWidget(figure)
            part.addWidget(label)
            line.addLayout(part, 1)
            self.figures[end] = figure
        column.addLayout(line)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.area, self.share = self._label("label_zone_area"), self._label("label_zone_share")
        self.share.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self.area, 1)
        line.addWidget(self.share, 1)
        column.addLayout(line)
        self._selection_note(column)
        self.pointer = PointerLine(self)
        column.addWidget(self.pointer)
        self._draw()

    def _label(self, name: str, text: str = "", muted: bool = False) -> QLabel:
        label = QLabel(text, self)
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setIndent(0)  # under its figure, not beside it: the sheet of the dock pads every label
        label.setStyleSheet("padding: 0px;")
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if muted:
            label.setProperty("fm_muted", True)
        return label

    def _choose(self, quantity: str) -> None:
        if quantity == self.widget.get("quantity"):
            return
        self.widget["quantity"] = quantity
        self._draw()
        self._emit()

    def set_zone(self, shown: Optional[Mapping[str, Any]]) -> None:
        """What the choices of the panel keep of the raster (``RasterFigures.zone``); None until its pixels are read."""
        if shown != self._shown:
            self._shown = shown
            self._draw()

    def set_under(self, under: Optional[Mapping[str, Any]]) -> None:
        """``{VALUE: …, SLOPE: …}`` under the pointer, None off the map and off the raster."""
        if under != self._under:
            self._under = under
            self._point()

    def _said(self, value: Optional[float]) -> str:
        shown, quantity = self._shown or {}, self.widget.get("quantity") or VALUE
        unit = "°" if quantity == SLOPE else shown.get("unit") or ""
        return fixed_text(value, (shown.get("places") or {}).get(quantity, 1), unit)

    def _draw(self) -> None:
        shown, quantity = self._shown or {}, self.widget.get("quantity") or VALUE
        found = shown.get(quantity) or Figures(None, None, None, 0)
        for end in ENDS:
            self.figures[end].setText(self._said(getattr(found, end)))
        self.area.setText(shown.get("area") or "")
        above, share = self.widget.get("above"), shown[VALUE].share if VALUE in shown else None
        self.share.setText("" if above is None or share is None or quantity != VALUE else _tr(
            "{share} from {value} up").format(share=share_text(share * found.count, found.count),
                                              value=number_text(above) + (f" {shown['unit']}" if shown.get("unit") else "")))
        for label in (self.area, self.share):
            label.setVisible(bool(self.area.text() or self.share.text()))
        # The pixels left are those with a value: a slope is read from its neighbours, and an edge has none
        left = shown[VALUE].count if VALUE in shown else found.count
        self.note.setText(_tr("No pixel is left.") if shown and not left else
                          _tr("The whole raster: no zone is drawn.") if shown and not shown.get("zone") else "")
        self.note.setVisible(bool(self.note.text()))
        self._point()

    def _point(self) -> None:
        quantity = self.widget.get("quantity") or VALUE
        value = (self._under or {}).get(quantity)
        self.pointer.set_text(_tr("Move the pointer over the map") if value is None else
                              f"{_tr('Slope') if quantity == SLOPE else _tr('Value')} {self._said(value)}")
