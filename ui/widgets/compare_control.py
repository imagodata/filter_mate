# -*- coding: utf-8 -*-
"""A figure beside that of the whole layer: « Average rating 3.8, all 3.4 » over a line with a mark for all the
features and a dot for those chosen (the mockup of 16/12/2026, « Compare with the city »)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPalette
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from .row_controls import FigureLabel, RowControl, _tr, number_text, percent_text

LINE, MARK, DOT = 2, 14, 8  # px: the thickness of the line, the height of the mark, the width of the dot


class CompareLine(QWidget):
    """The line: ``share`` and ``whole`` are places on it, 0 to 1; None draws nothing there."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_compare_line")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.share: Optional[float] = None
        self.whole: Optional[float] = None

    def place(self, share: Optional[float], whole: Optional[float]) -> None:
        self.share, self.whole = share, whole
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(80, MARK + 2)

    def at(self, place: float) -> float:
        """The pixel of a place of the line, the dot whole at both ends."""
        return DOT / 2 + max(0.0, min(1.0, place)) * max(0.0, self.width() - DOT)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        from ..styles.mockup_design import plugin_is_dark, tokens
        colors, middle = tokens(plugin_is_dark(self)), self.height() / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["fm_field_border"]))
        painter.drawRect(QRectF(0, middle - LINE / 2, self.width(), LINE))
        if self.whole is not None:
            painter.setBrush(self.palette().color(QPalette.ColorRole.WindowText))
            painter.drawRect(QRectF(self.at(self.whole) - 1, middle - MARK / 2, 2, MARK))
        if self.share is not None:
            painter.setBrush(QColor(colors["fm_accent"]))
            painter.drawEllipse(QPointF(self.at(self.share), middle), DOT / 2, DOT / 2)
        painter.end()


class BesideLabel(FigureLabel):
    """« 3.8 all 3.4 », the first one bold, both at the size of the text."""

    SCALE = 1.0

    def _parts(self):
        head, tail = super()._parts()
        return head, tail


class CompareControl(RowControl):
    """The figure, its name at the left and the line under both."""

    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        column = self._column()
        column.setSpacing(2)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        self.name = QLabel(self)
        self.name.setObjectName("label_widget_figure_name")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name.hide()
        heading.addWidget(self.name, 1)
        self.value = BesideLabel("—", self)
        self.value.setObjectName("label_agent_widget_value")
        self.value.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        heading.addWidget(self.value)
        column.addLayout(heading)
        self.line = CompareLine(self)
        column.addWidget(self.line)
        self._selection_note(column)

    def set_name(self, text: str) -> bool:
        self.name.setText(text)
        self.name.setToolTip(text)
        self.name.setVisible(bool(text))
        return True

    def set_value(self, text: str) -> None:
        """The figure alone: its layer was not read with the others, there is nothing to compare."""
        super().set_value(text)
        self.line.place(None, None)
        self._fit()

    def set_figure(self, figure) -> None:
        if figure.part is not None:
            value, whole, said = figure.part, figure.whole_part, percent_text
        else:
            value, whole, said = figure.value, figure.whole, number_text
        head = said(value)
        tail = "" if whole is None or value == whole else _tr("all: {}").format(said(whole))
        self.value.set_figure(head, tail, f"{head} {tail}".strip())
        self.line.place(*(self._place(number, figure) for number in (value, whole)))
        self._fit()

    @staticmethod
    def _place(number: Optional[float], figure) -> Optional[float]:
        if number is None or figure.low is None or figure.high is None or figure.high <= figure.low:
            return None
        return (number - figure.low) / (figure.high - figure.low)

    def _fit(self) -> None:
        self.value.updateGeometry()
        self.value.update()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(60, QFontMetrics(self.font()).height() + MARK + 6)
