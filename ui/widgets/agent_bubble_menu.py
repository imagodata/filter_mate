# -*- coding: utf-8 -*-
"""The menu of the agent's mark, drawn as a speech bubble that points at the mark.

A ``QMenu`` keeps its keyboard, its tooltips and its actions; only its frame changes: rounded, with a tail toward
the mark (above it when there is room under the mark, below it otherwise), a soft shadow, and a header that says
what the agent does now. The header is painted, not an action, so ``actions()`` stays the list of what a click does.
"""
from __future__ import annotations

from typing import Dict, Optional

from qgis.PyQt.QtCore import QPoint, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QMenu, QWidget

from ..styles.mockup_design import tokens

SHADOW = 8  # px around the bubble, for its shadow
TAIL = 8  # px: the height of the tail
TAIL_HALF = 7  # px: half the width of the tail at its base
RADIUS = 12
INSET = 6  # px between the bubble and the rows
HEADER_FONT = 11


class BubbleMenu(QMenu):
    """A menu drawn as a bubble; ``open_from(anchor)`` places its tail on the anchor."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.header = ""
        self.header_color = ""
        self.tail_up = True  # the bubble hangs under its anchor
        self.tail_x = SHADOW + RADIUS + TAIL_HALF + 2
        self._palette: Dict[str, str] = tokens(False)
        self._apply_sheet()

    def set_look(self, palette: Dict[str, str]) -> None:
        self._palette = dict(palette)
        self._apply_sheet()
        self.update()

    def set_header(self, text: str, color: str = "") -> None:
        if (text, color) != (self.header, self.header_color):
            self.header, self.header_color = text, color
            self._apply_sheet()

    def _header_height(self) -> int:
        if not self.header:
            return 0
        return QFontMetrics(self._header_font()).height() + 10

    def _header_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(HEADER_FONT)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _apply_sheet(self) -> None:
        palette = self._palette
        # A style sheet pads a menu by its top padding at the bottom as well: the uneven part (the tail, the header)
        # goes in the contents margins, which the menu honors side by side.
        self.setContentsMargins(0, SHADOW + (TAIL if self.tail_up else 0) + self._header_height(), 0,
                                SHADOW + (0 if self.tail_up else TAIL))
        name = self.objectName()
        menu = f"QMenu#{name}" if name else "QMenu"
        self.setStyleSheet(
            f"{menu} {{ background: transparent; border: none; padding: {INSET}px {SHADOW + INSET}px;"
            f" color: {palette['fm_text']}; font-size: 13px; }}"
            f"{menu}::item {{ background: transparent; padding: 7px 14px; margin: 1px 0; border-radius: 8px; }}"
            f"{menu}::item:selected {{ background: {palette['fm_active']}; color: {palette['fm_text']}; }}"
            f"{menu}::item:disabled {{ color: {palette['fm_text_disabled']}; }}"
            f"{menu}::separator {{ height: 1px; background: {palette['fm_group_border']}; margin: 4px 10px; }}"
        )

    def setObjectName(self, name: str) -> None:  # noqa: N802 - Qt virtual name
        super().setObjectName(name)
        self._apply_sheet()  # the rules name the menu, so the dock's own QMenu rules do not win over them

    def open_from(self, anchor: QWidget) -> None:
        """Pop up under ``anchor`` with the tail on its center, or above it when the screen has no room under it."""
        origin = anchor.mapToGlobal(QPoint(0, 0))
        center_x = origin.x() + anchor.width() // 2
        screen = anchor.screen().availableGeometry() if hasattr(anchor, "screen") and anchor.screen() else None
        self.tail_up = True
        self._apply_sheet()
        size = self.sizeHint()
        if screen is not None and origin.y() + anchor.height() + size.height() - SHADOW > screen.bottom():
            self.tail_up = False
            self._apply_sheet()
            size = self.sizeHint()
        x = center_x - (SHADOW + RADIUS + TAIL_HALF + 2)  # the tail as near the corner as its base fits
        if screen is not None:
            x = max(screen.left(), min(x, screen.right() - size.width()))
        self.tail_x = max(SHADOW + RADIUS + TAIL_HALF, min(center_x - x, size.width() - SHADOW - RADIUS - TAIL_HALF))
        if self.tail_up:
            y = origin.y() + anchor.height() - SHADOW + 2
        else:
            y = origin.y() - size.height() + SHADOW - 2
        self.popup(QPoint(x, y))

    def bubble_path(self) -> QPainterPath:
        """The outline of the bubble with its tail, in the menu's coordinates."""
        body = QRectF(self.rect()).adjusted(SHADOW + 0.5, SHADOW + 0.5 + (TAIL if self.tail_up else 0),
                                            -SHADOW - 0.5, -SHADOW - 0.5 - (0 if self.tail_up else TAIL))
        path = QPainterPath()
        path.addRoundedRect(body, RADIUS, RADIUS)
        x = float(self.tail_x)
        if self.tail_up:
            tail = QPolygonF([QPointF(x - TAIL_HALF, body.top() + 1), QPointF(x, body.top() - TAIL),
                              QPointF(x + TAIL_HALF, body.top() + 1)])
        else:
            tail = QPolygonF([QPointF(x - TAIL_HALF, body.bottom() - 1), QPointF(x, body.bottom() + TAIL),
                              QPointF(x + TAIL_HALF, body.bottom() - 1)])
        tip = QPainterPath()
        tip.addPolygon(tail)
        tip.closeSubpath()
        return path.united(tip)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt virtual
        palette = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = self.bubble_path()
        dark = QColor(palette['fm_bg']).lightnessF() < 0.5
        painter.save()
        painter.translate(0, 2)
        for width, alpha in ((14, 10), (9, 14), (5, 20), (2, 26)):  # a soft shadow, thicker and fainter outward
            painter.setPen(QPen(QColor(0, 0, 0, alpha * (2 if dark else 1)), width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        painter.restore()
        painter.setPen(QPen(QColor(palette['fm_group_border_on' if dark else 'fm_group_border']), 1))
        painter.setBrush(QColor(palette['fm_list'] if dark else palette['fm_group_on']))
        painter.drawPath(path)
        if self.header:
            top = SHADOW + (TAIL if self.tail_up else 0) + INSET
            left = SHADOW + INSET + 14
            height = self._header_height()
            font = self._header_font()
            painter.setFont(font)
            dot = QColor(self.header_color or palette['fm_accent'])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot)
            painter.drawEllipse(QPointF(left + 3, top + height / 2.0 - 1), 3.5, 3.5)
            painter.setPen(QColor(palette['fm_text_muted']))
            text_rect = QRectF(left + 12, top, self.width() - left - 12 - SHADOW - INSET, height - 2)
            text = QFontMetrics(font).elidedText(self.header, Qt.TextElideMode.ElideRight, int(text_rect.width()))
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
            painter.setPen(QPen(QColor(palette['fm_group_border']), 1))
            painter.drawLine(QPointF(SHADOW + INSET + 8, top + height - 1.5),
                             QPointF(self.width() - SHADOW - INSET - 8, top + height - 1.5))
        painter.end()
        super().paintEvent(event)
