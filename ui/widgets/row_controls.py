# -*- coding: utf-8 -*-
"""Registered Qt controls shared by dashboard cards and the rows of custom tabs.

Controls emit descriptions after a short pause. They never read a project or apply
filters: their host chooses whether and when to apply the emitted state.
"""
from __future__ import annotations

from copy import deepcopy
from html import escape
from math import atan2, degrees, floor, isfinite, log10
from typing import Any, Callable, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPen, QPixmap
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:  # QGIS < 3.34.2 (Qt5): QAction is in QtWidgets
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtWidgets import (
    QApplication, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

from ...core.modules.chart_picks import picked_bars
from ...core.modules.widget_types import (
    BARS, CATEGORIES, COLUMNS, DATE, EXTENT, HISTOGRAM, LAYER, PIE, SELECTION, SUMMARY, decimals, summary_keys,
)
from .coverage_panels.histogram_widget import RangeHistogramWidget
from .checkable_menu import CheckableMenu

APPLY_DELAY_MS = 400
VALUES_MAX_HEIGHT = 100
VALUES_LINES = 6  # the values a list shows before it scrolls
_VALUE_ROLE = Qt.ItemDataRole.UserRole
CHART_ROW = 16
# The colours of a chart the map gives none: on a light panel, and on a dark one (grey figures on #5f5f5f could not
# be read there).
CHART_ACCENT, CHART_MUTED = "#2f6db5", "#5f5f5f"
CHART_ACCENT_DARK, CHART_MUTED_DARK = "#5b9bdf", "#a3a3a3"
VALUE_DOT = 10  # the dot of a value drawn in the colour the map gives it
# A colour whose lightness is this close to the background's is outlined: a pale category stays a bar one can see.
FAINT_CONTRAST = 0.16
HISTOGRAM_HEIGHT = 64
RANGE_HISTOGRAM_HEIGHT = HISTOGRAM_HEIGHT + 11
RANGE_HISTOGRAM_MIN_WIDTH = 60


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def chart_formats():
    return ((BARS, _tr("Horizontal bars")), (COLUMNS, _tr("Vertical bars")),
            (HISTOGRAM, _tr("Histogram")), (PIE, _tr("Pie chart")))


def summary_scopes():
    return ((SELECTION, _tr("Follow selection")), (EXTENT, _tr("Map extent")),
            (LAYER, _tr("Entire filtered layer")))


def value_text(value: Any) -> str:
    return _tr("(empty)") if value is None else str(value)


def number_text(value: Optional[float]) -> str:
    """A figure as a panel shows it: thousands apart, and the decimals it needs (12, 12.5, 3.33, 0.004), never 12.00
    nor 0.00 for 0.004: two decimals from 1 on, three significant digits below."""
    if value is None or not isfinite(value):
        return "—"
    if float(value).is_integer() and abs(value) < 1e15:
        return f"{int(value):,}".replace(",", " ")
    size = abs(value)
    if size >= 1e15 or size < 1e-6:
        return f"{value:.3g}"
    places = 2 if size >= 1 else min(8, 2 - floor(log10(size)))
    return f"{value:,.{places}f}".rstrip("0").rstrip(".").replace(",", " ")


def lightness(color: QColor) -> float:
    """The perceived lightness of a colour, 0 (black) to 1 (white)."""
    return (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) / 255.0


def shades(color: QColor, count: int):
    """``count`` shades of one colour, from itself towards pale (towards dark for a pale colour): the slices of a
    pie whose layer has a single colour stay told apart, and stay its colour."""
    hue, saturation, light, _alpha = color.getHslF()
    end = 0.88 if light < 0.62 else 0.25
    result = []
    for index in range(count):
        step = index / count if count > 1 else 0.0
        shade = QColor()
        shade.setHslF(max(0.0, hue), saturation, light + (end - light) * step)
        result.append(shade)
    return result


def value_dot(color: Optional[str], ratio: float = 1.0) -> QIcon:
    """A round dot of ``color``; an empty icon of the same size without one, so that the texts stay aligned."""
    size = max(1, int(round(VALUE_DOT * ratio)))
    pixmap = QPixmap(size, size)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    if color:
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(color)
        painter.setBrush(fill)
        painter.setPen(QPen(fill.darker(130), 1))
        painter.drawEllipse(QRectF(0.5, 0.5, VALUE_DOT - 1, VALUE_DOT - 1))
        painter.end()
    return QIcon(pixmap)


def short_number(value: float) -> str:
    """A bound of a histogram, short: 1 200, 0.35, 1.2e+07."""
    if abs(value) >= 1e7:
        return f"{value:.2g}"
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", "\u202f")
    return f"{value:.3g}"


class ChartView(QWidget):
    """Clickable categorical bars and slices, and a brushable vertical histogram."""

    picked_changed = pyqtSignal(object)

    def __init__(self, mode: str, parent=None, *, shape: str = BARS) -> None:
        super().__init__(parent)
        self.mode = mode
        self.shape = shape
        self.bars = []
        self.colors = None  # the colour the map draws each bar with (None: none); None: the colours of the chart
        self.picked = None
        self.selected = None
        self._brush = self._brush_before = None
        self._brush_moved = False
        self.accent = QColor(CHART_ACCENT)
        self.muted = QColor(CHART_MUTED)
        font = self.font()
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * 0.85)  # a chart is small print, as the layer name beside it
            self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self.setToolTip(_tr("Click: select on the map · Ctrl+click: add or remove · Esc: clear") if mode == CATEGORIES
                        else _tr("Click or drag: select on the map · Esc: clear"))
        self._fit()

    def row(self) -> int:
        return max(CHART_ROW, self.fontMetrics().height() + 4)

    def set_bars(self, bars) -> None:
        bars = list(bars or [])
        if bars != self.bars:
            self._brush = self._brush_before = None  # changed bins may no longer match the held mouse indices
            self.colors = None  # they were those of the bars of before, in their order
        self.bars = bars
        self.selected = None  # selected counts belong to the preceding total layout until supplied again
        self._fit()
        self.update()

    def set_colors(self, colors) -> None:
        """The colour the map draws each bar with, in the order of the bars (``"#rrggbb"``, None for a bar the map
        gives no clear colour); None, or a list of another length: the colours of the chart itself."""
        colors = list(colors) if colors is not None and len(colors) == len(self.bars) else None
        if colors is not None and not any(colors):
            colors = None
        if colors != self.colors:
            self.colors = colors
            self.update()

    def bar_colors(self):
        """The colour each bar is drawn in, opaque: the map's where it gives one, else the chart's own.

        Without a colour of the map, as before: the accent (a wheel of hues for a pie), grey for the other values.
        With some: a bar the map gives none is grey. A pie whose slices would all be one colour (a layer drawn with
        a single symbol) is drawn in shades of it.
        """
        self._theme()
        pie = self.mode == CATEGORIES and self.shape == PIE
        given = self.colors or [None] * len(self.bars)
        known = [color for color, bar in zip(given, self.bars) if color and not bar.get("others")]
        result = []
        if not known:
            for index, bar in enumerate(self.bars):
                if bar.get("others"):
                    result.append(QColor(self.muted))
                elif pie:
                    result.append(QColor.fromHsv((max(0, self.accent.hue()) + index * 137) % 360, 165,
                                                 max(165, self.accent.value())))
                else:
                    result.append(QColor(self.accent))
            return result
        named = [index for index, bar in enumerate(self.bars) if not bar.get("others")]
        if pie and len(set(known)) == 1 and len(known) == len(named) > 1:
            tints = dict(zip(named, shades(QColor(known[0]), len(named))))
            return [tints.get(index, QColor(self.muted)) for index in range(len(self.bars))]
        greys = 0
        for color, bar in zip(given, self.bars):
            if color and not bar.get("others"):
                result.append(QColor(color))
            elif pie:
                result.append(QColor.fromHsv(0, 0, ((175, 120, 150, 95) if self._dark()
                                                    else (95, 150, 120, 175))[greys % 4]))  # greys told apart
                greys += 1
            else:
                result.append(QColor(self.muted))
        return result

    def _dark(self) -> bool:
        """Whether the chart stands on a dark panel: told by its text, which a style sheet always sets, while the
        background may be that of a parent."""
        return lightness(self.palette().text().color()) > 0.6

    def _background(self) -> QColor:
        window = self.palette().window().color()
        if (lightness(window) < 0.5) != self._dark():  # the palette does not hold the background a parent paints
            return QColor("#2b2b2b" if self._dark() else "#ffffff")
        return window

    def _theme(self) -> None:
        """The accent and the grey of the chart for the panel it stands on, light or dark."""
        dark = self._dark()
        self.accent = QColor(CHART_ACCENT_DARK if dark else CHART_ACCENT)
        self.muted = QColor(CHART_MUTED_DARK if dark else CHART_MUTED)

    def _faint(self, color: QColor) -> bool:
        return abs(lightness(color) - lightness(self._background())) < FAINT_CONTRAST

    def _fill(self, painter, rect, color: QColor, outline: bool) -> None:
        painter.fillRect(rect, color)
        if outline and rect.width() > 2 and rect.height() > 2:
            painter.setPen(QPen(self.muted, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))

    def set_picked(self, picked) -> None:
        """Draw a transient choice without emitting or changing the row description."""
        self.picked = deepcopy(picked) if picked else None
        self.update()

    def clear_pick(self):
        """An external selection retires this exploratory choice without starting another selection write."""
        self._brush = self._brush_before = None
        self.set_picked(None)

    def set_selection(self, counts):
        self.selected = list(counts) if counts is not None and len(counts) == len(self.bars) else None
        self.update()

    def _fill_rects(self):
        if self.mode != CATEGORIES or self.shape == COLUMNS:
            return self.bar_rects()
        label = int(self.width() * 0.38)
        room = max(4, self.width() - label - self.fontMetrics().horizontalAdvance("0000000") - 8)
        top = max((bar["count"] for bar in self.bars), default=0) or 1
        return [QRectF(label, index * self.row() + 3, max(1.0, room * bar["count"] / top), self.row() - 6)
                for index, bar in enumerate(self.bars)]

    def selection_rects(self):
        """Selected fills share the total scale and baseline; the category hit areas stay whole rows."""
        if self.selected is None:
            return []
        rectangles = self._fill_rects()
        for rect, bar, count in zip(rectangles, self.bars, self.selected):
            ratio = max(0, min(count, bar["count"])) / bar["count"] if bar["count"] else 0
            if self.mode == CATEGORIES and self.shape == BARS:
                rect.setWidth(rect.width() * ratio)
            else:
                rect.setTop(rect.bottom() - rect.height() * ratio)
        return rectangles

    def _choose(self, picked):
        if picked != self.picked:
            self.set_picked(picked)
            self.picked_changed.emit(deepcopy(self.picked))

    def bar_rects(self):
        """The hit areas shared with painting: category rows, or the histogram bars themselves."""
        if self.mode == CATEGORIES and self.shape == BARS:
            return [QRectF(0, index * self.row(), self.width(), self.row()) for index in range(len(self.bars))]
        top = max((bar["count"] for bar in self.bars), default=0) or 1
        step = self.width() / len(self.bars) if self.bars else 0
        return [QRectF(index * step + 1, HISTOGRAM_HEIGHT - HISTOGRAM_HEIGHT * bar["count"] / top,
                       max(1.0, step - 2), HISTOGRAM_HEIGHT * bar["count"] / top)
                for index, bar in enumerate(self.bars)]

    def bar_at(self, pos):
        pos = QPointF(pos)  # QHelpEvent supplies a QPoint, while the hit areas are QRectF.
        if self.mode == CATEGORIES and self.shape == PIE:
            circle, angles, legend = self._pie_layout()
            dx, dy = pos.x() - circle.center().x(), pos.y() - circle.center().y()
            if dx * dx + dy * dy <= (circle.width() / 2) ** 2:
                angle = (90 - degrees(atan2(-dy, dx))) % 360 * 16
                return next((i for i, (start, end) in enumerate(angles) if start <= angle < end), None)
            return next((i for i, rect in enumerate(legend) if rect.contains(pos.x(), pos.y())), None)
        if self.mode == CATEGORIES and self.shape == COLUMNS:
            step = self.width() / max(1, len(self.bars))
            if HISTOGRAM_HEIGHT <= pos.y() < self.height() and 0 <= pos.x() < self.width():
                index = int(pos.x() / step)
                return index if index < len(self.bars) else None
        return next((index for index, rect in enumerate(self.bar_rects()) if rect.contains(pos.x(), pos.y())), None)

    def _pie_layout(self):
        width, height = self.width(), self.height()
        diameter = max(0, min(int(width * 0.43) - 8, height - 4))
        circle = QRectF(2, (height - diameter) / 2, diameter, diameter)
        total, count = sum(bar["count"] for bar in self.bars) or 1, 0
        edges = [0]
        for bar in self.bars:
            count += bar["count"]
            edges.append(round(5760 * count / total))
        x = circle.right() + 8
        top = (height - len(self.bars) * self.row()) / 2
        legend = [QRectF(x, top + i * self.row(), max(0, width - x), self.row()) for i in range(len(self.bars))]
        return circle, list(zip(edges, edges[1:])), legend

    def highlighted(self):
        """The current bars represented by the choice, matched by value or exact numeric endpoints."""
        return picked_bars(self.bars, self.picked)

    def _category_pick(self, index, control):
        bar = self.bars[index]
        named = [item.get("value") for item in self.bars if not item.get("others")]
        old = self.picked
        if control and old:
            values, others = list(old.get("values", [])), bool(old.get("others"))
            frozen = list(old.get("named", named))
            if bar.get("others"):
                others = not others
                if others:
                    frozen = named
            elif bar.get("value") in values:
                values.remove(bar.get("value"))
            else:
                values.append(bar.get("value"))
            picked = dict(values=values, others=others, named=frozen) if values or others else None
        else:
            picked = dict(values=[] if bar.get("others") else [bar.get("value")],
                          others=bool(bar.get("others")), named=named)
            if old and old.get("values") == picked["values"] and old.get("others") == picked["others"]:
                picked = None
        self._choose(picked)

    @staticmethod
    def _position(event):
        return event.position() if hasattr(event, "position") else event.pos()

    def _brush_pick(self):
        first, last = self._brush
        return dict(low=float(self.bars[first]["low"]), high=float(self.bars[last]["high"]),
                    last=last == len(self.bars) - 1)

    def _extend_brush(self, pos):
        index = max(0, min(len(self.bars) - 1, int(pos.x() * len(self.bars) / max(1, self.width()))))
        first, last = self._brush
        self._brush_moved = self._brush_moved or index < first or index > last
        self._brush = (min(first, index), max(last, index))

    def mousePressEvent(self, event):  # noqa: N802 - Qt
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if self.bars:
            index = self.bar_at(self._position(event))
            if index is None:
                self._choose(None)
            elif self.mode == CATEGORIES:
                self._category_pick(index, bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
            else:
                self._brush, self._brush_before = (index, index), deepcopy(self.picked)
                self._brush_moved = False
                self._choose(self._brush_pick())
        event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt
        if self._brush is None:
            return super().mouseMoveEvent(event)
        self._extend_brush(self._position(event))
        self._choose(self._brush_pick())
        event.accept()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt
        if self._brush is None or event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        self._extend_brush(self._position(event))
        picked = self._brush_pick()
        if not self._brush_moved and picked == self._brush_before:
            picked = None
        self._brush = self._brush_before = None
        self._choose(picked)
        event.accept()

    def keyPressEvent(self, event):  # noqa: N802 - Qt
        if event.key() == Qt.Key.Key_Escape:
            self._brush = None
            self._choose(None)
            event.accept()
        else:
            super().keyPressEvent(event)

    def _fit(self) -> None:
        if self.mode == CATEGORIES and self.shape == BARS:
            self.setFixedHeight(max(1, len(self.bars)) * self.row() + 2)
        elif self.mode == CATEGORIES and self.shape == PIE:
            self.setFixedHeight(max(108, len(self.bars) * self.row() + 4))
        else:
            self.setFixedHeight(HISTOGRAM_HEIGHT + self.fontMetrics().height() + 4)

    def label(self, bar) -> str:
        if bar.get("others"):
            return _tr("others")
        if bar.get("label"):
            return bar["label"]
        return value_text(bar.get("value")) if self.mode == CATEGORIES else short_number(bar["low"])

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index = self.bar_at(event.pos())
            if index is not None:
                bar = self.bars[index]
                if self.mode == CATEGORIES:
                    original = _tr("others") if bar.get("others") else value_text(bar.get("value"))
                else:
                    original = f"{short_number(bar['low'])} – {short_number(bar['high'])}"
                label = f"{bar['label']} ({original})" if bar.get("label") and bar["label"] != original else original
                text = label + " · " + number_text(bar["count"])
                if self.selected is not None:
                    text = f"{label} · {number_text(self.selected[index])} / {number_text(bar['count'])}"
                QToolTip.showText(event.globalPos(), f"<qt>{escape(text)}</qt>", self)
                return True
        return super().event(event)

    def _paint_pie(self, painter, highlighted):
        circle, angles, legend = self._pie_layout()
        metrics = self.fontMetrics()
        colors = self.bar_colors()
        # Slices told apart by a thin line of the background: two neighbours may have the colour of one symbol.
        several = sum(1 for bar in self.bars if bar["count"]) > 1
        edge = QPen(self._background(), 1) if several else QPen(Qt.PenStyle.NoPen)
        for index, ((start, end), rect, bar) in enumerate(zip(angles, legend, self.bars)):
            color = colors[index]
            base = QColor(color)
            if self.selected is not None or self.picked is not None and index not in highlighted:
                base.setAlpha(90)
            painter.setPen(edge)
            painter.setBrush(base)
            painter.drawPie(circle, 1440 - start, start - end)
            if self.selected is not None and bar["count"]:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                span = round((end - start) * min(self.selected[index], bar["count"]) / bar["count"])
                painter.drawPie(circle, 1440 - start, -span)
            self._fill(painter, QRectF(rect.x(), rect.center().y() - 4, 8, 8), color, self._faint(color))
            painter.setPen(self.palette().text().color())
            count = number_text(bar["count"])
            count_width = metrics.horizontalAdvance(count)
            label_width = max(0, int(rect.width()) - count_width - 16)
            text = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, label_width)
            painter.drawText(QRectF(rect.x() + 12, rect.y(), label_width, rect.height()),
                             int(Qt.AlignmentFlag.AlignVCenter), text)
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), count)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self.palette().text().color())
        for index in highlighted:
            start, end = angles[index]
            painter.drawPie(circle, 1440 - start, start - end)
            painter.drawRect(legend[index].adjusted(0.5, 0.5, -0.5, -0.5))

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        self._theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.bars:
            painter.setPen(self.muted)
            painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "—")
            painter.end()
            return
        highlighted = set(self.highlighted())
        if self.mode == CATEGORIES and self.shape == PIE:
            self._paint_pie(painter, highlighted)
            painter.end()
            return
        top = max(bar["count"] for bar in self.bars) or 1
        width = self.width()
        metrics = self.fontMetrics()
        rectangles = self.bar_rects()
        fills, selection = self._fill_rects(), self.selection_rects()

        colors = self.bar_colors()
        mapped = self.colors is not None  # the bars take the colours of the map: each keeps its own when chosen

        def color(index, bar):
            result = QColor(colors[index] if mapped or self.picked is None else self.accent)
            if self.selected is not None or self.picked is not None and index not in highlighted:
                result.setAlpha(90)
            return result

        def outlined(index):
            return mapped and self._faint(colors[index])

        def selected_color(index):
            return colors[index] if mapped else self.accent

        if self.mode == CATEGORIES and self.shape == BARS:
            label_width = int(width * 0.38)
            count_width = metrics.horizontalAdvance("0000000")
            room = max(4, width - label_width - count_width - 8)
            line = self.row()
            for row, bar in enumerate(self.bars):
                y = rectangles[row].y()
                painter.setPen(self.muted if bar.get("others") else self.palette().text().color())
                text = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, label_width - 4)
                painter.drawText(QRectF(0, y, label_width - 4, line), int(Qt.AlignmentFlag.AlignVCenter), text)
                length = room * bar["count"] / top
                self._fill(painter, fills[row], color(row, bar), outlined(row))
                if selection:
                    painter.fillRect(selection[row], selected_color(row))
                if row in highlighted:
                    painter.setPen(self.accent)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rectangles[row].adjusted(0.5, 0.5, -0.5, -0.5))
                painter.setPen(self.muted)
                painter.drawText(QRectF(label_width + length + 4, y, count_width, line),
                                 int(Qt.AlignmentFlag.AlignVCenter), number_text(bar["count"]))
        else:
            for index, bar in enumerate(self.bars):
                self._fill(painter, fills[index], color(index, bar), outlined(index))
                if selection:
                    painter.fillRect(selection[index], selected_color(index))
                if index in highlighted:
                    painter.setPen(self.accent)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rectangles[index])
            painter.setPen(self.muted)
            baseline = QRectF(0, HISTOGRAM_HEIGHT + 2, width, metrics.height())
            if self.mode == CATEGORIES or any(bar.get("label") for bar in self.bars):
                step = width / len(self.bars)
                for index, bar in enumerate(self.bars):
                    label = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, max(0, int(step) - 3))
                    painter.drawText(QRectF(index * step, baseline.y(), step, baseline.height()),
                                     int(Qt.AlignmentFlag.AlignHCenter), label)
            else:
                painter.drawText(baseline, int(Qt.AlignmentFlag.AlignLeft), short_number(self.bars[0]["low"]))
                painter.drawText(baseline, int(Qt.AlignmentFlag.AlignRight), short_number(self.bars[-1]["high"]))
        painter.end()


class RowControl(QWidget):
    """Editable row state and delayed changes, without any dashboard card or agent."""

    changed = pyqtSignal(object)
    inline = False

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.widget = dict(widget)
        self.applied = dict(widget)
        self.low = self.high = self.values = self.chart = self.histogram = self.note = self.value = None
        self.bars = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(APPLY_DELAY_MS)
        self._timer.timeout.connect(self._emit)

    def _column(self) -> QVBoxLayout:
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        return column

    def _emit(self) -> None:
        self.applied = dict(self.widget)
        self.changed.emit(dict(self.widget))

    def flush(self) -> bool:
        """Apply now what waits for the pause (tests, and a widget about to go); True when something was."""
        if self.histogram is not None and self.histogram.range() != self._histogram_range():
            self._on_histogram()  # a handle still held; before the boxes, which would put it back
        for box in (self.low, self.high):
            if box is not None:
                box.interpretText()  # a value typed without Enter
        if not self._timer.isActive():
            return False
        self._timer.stop()
        self._emit()
        return True

    def set_value(self, text: str) -> None:
        if self.value is not None:
            self.value.setText(text)

    def set_selection(self, counts=None, note=""):
        if self.chart is not None:
            self.chart.set_selection(counts)
        if self.note is not None:
            self.note.setText(note)
            self.note.setVisible(bool(note))

    def set_colors(self, colors) -> None:
        """The colours the map draws the bars of a chart with, in their order; a row without a chart has none."""
        if self.chart is not None:
            self.chart.set_colors(colors)

    def _selection_note(self, column):
        self.note = QLabel("", self)
        self.note.setObjectName("label_agent_widget_note")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.note.hide()
        column.addWidget(self.note)

    def set_bars(self, bars) -> None:
        """The bars of a chart; for a range ``{"counts", "unknown", "outside", "empty"}`` (the bars, those not known,
        the features left out of them), or None: then its boxes alone."""
        self.bars = bars
        if self.chart is not None:
            self.chart.set_bars(bars)
        elif self.histogram is not None:
            if bars:
                self.histogram.set_histogram(bars["counts"], self.widget["minimum"], self.widget["maximum"])
                self.histogram.set_unknown(bars["unknown"])  # set_histogram keeps the range of the handles
            self.histogram.setVisible(bool(bars))
            parts = []
            if bars and bars["outside"]:
                parts.append(_tr("{} outside the range").format(number_text(bars["outside"])))
            if bars and bars["empty"]:
                parts.append(_tr("{} without value").format(number_text(bars["empty"])))
            self.note.setText(" · ".join(parts))
            self.note.setVisible(bool(parts))


class RangeControl(RowControl):
    """Two numeric bounds and the histogram and handles they share."""

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        column = self._column()
        if widget["maximum"] > widget["minimum"]:
            column.addWidget(self._build_histogram())
            self.note = QLabel(self)
            self.note.setObjectName("label_agent_widget_note")
            self.note.setTextFormat(Qt.TextFormat.PlainText)
            self.note.hide()
            column.addWidget(self.note)
        column.addLayout(self._build_range())

    def _spin(self) -> QDoubleSpinBox:
        widget = self.widget
        places = decimals(widget)
        box = QDoubleSpinBox(self)
        box.setDecimals(places)
        box.setRange(widget["minimum"], widget["maximum"])  # rounded to the decimals: see _bound
        box.setSingleStep(max((widget["maximum"] - widget["minimum"]) / 100.0, 10.0 ** -places))
        box.setKeyboardTracking(False)
        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return box

    def _bound(self, box: QDoubleSpinBox) -> float:
        """The value of ``box``; at either end, the end of the field itself: the box shows it rounded, and 0.125
        written 0.13 would leave out the feature of the minimum."""
        if box.value() <= box.minimum():
            return self.widget["minimum"]
        if box.value() >= box.maximum():
            return self.widget["maximum"]
        return box.value()

    def _build_histogram(self) -> RangeHistogramWidget:
        """The bars of the field, the handles on the bounds; hidden until bars are read (set_bars)."""
        widget = self.widget
        self.histogram = RangeHistogramWidget(self)
        self.histogram.setObjectName("widget_agent_range_histogram")
        # Neither its width (280 px wished, 200 at least) nor its height (90 px wished) comes from the histogram.
        self.histogram.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.histogram.setMinimumWidth(RANGE_HISTOGRAM_MIN_WIDTH)
        self.histogram.setFixedHeight(RANGE_HISTOGRAM_HEIGHT)
        self.histogram.set_decimals(decimals(widget))  # 0 for whole numbers: the handles stop on them
        self.histogram.set_histogram([], widget["minimum"], widget["maximum"])  # its bounds first: set_range clamps
        self.histogram.set_range(widget["low"], widget["high"])
        self.histogram.rangeChanged.connect(self._on_histogram)
        self.histogram.hide()
        return self.histogram

    def _histogram_range(self) -> tuple:
        """The range the histogram holds when it shows the state of the widget: None for a bound at an end."""
        widget = self.widget
        return (None if widget["low"] <= widget["minimum"] else widget["low"],
                None if widget["high"] >= widget["maximum"] else widget["high"])

    def _build_range(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.low, self.high = self._spin(), self._spin()
        self.low.setObjectName("doubleSpinBox_agent_widget_low")
        self.high.setObjectName("doubleSpinBox_agent_widget_high")
        self.low.setValue(self.widget["low"])
        self.high.setValue(self.widget["high"])
        self.low.valueChanged.connect(self._on_range)
        self.high.valueChanged.connect(self._on_range)
        row.addWidget(QLabel(_tr("from"), self))
        row.addWidget(self.low, 1)
        row.addWidget(QLabel(_tr("to"), self))
        row.addWidget(self.high, 1)
        return row

    def _on_range(self, _value: float = 0.0) -> None:
        # Only the bound moved is written: the other one keeps its value, which its box shows rounded.
        moved, other = (self.high, self.low) if self.sender() is self.high else (self.low, self.high)
        key, other_key = ("high", "low") if moved is self.high else ("low", "high")
        self.widget[key] = self._bound(moved)
        if self.widget["low"] > self.widget["high"]:  # the bound moved past the other one drags it along
            other.blockSignals(True)
            other.setValue(moved.value())
            other.blockSignals(False)
            self.widget[other_key] = self.widget[key]
        if self.histogram is not None:
            self.histogram.set_range(self.widget["low"], self.widget["high"])  # emits nothing
        self._timer.start()

    def _on_histogram(self, _low: float = 0.0, _high: float = 0.0) -> None:
        """A handle dropped: the bound it moved is written in its box, then read as a typed bound is (_bound: a value
        the box shows as an end is the end of the field itself, 0.1232 shown 0.123 keeps the feature of 0.1234). A
        value typed without Enter in a box is taken first; the bound dropped past the other one drags it along."""
        dropped, before = self.histogram.range(), self._histogram_range()
        for box in (self.low, self.high):
            box.interpretText()  # may move the handles (_on_range): ``dropped`` keeps where they were dropped
        moved = [index for index in (0, 1) if dropped[index] != before[index]]
        boxes, keys = (self.low, self.high), ("low", "high")
        ends = (self.widget["minimum"], self.widget["maximum"])
        for index in moved:
            box = boxes[index]
            box.blockSignals(True)  # written here: no second start of the timer
            box.setValue(ends[index] if dropped[index] is None else dropped[index])
            box.blockSignals(False)
            self.widget[keys[index]] = self._bound(box)
        if moved and self.widget["low"] > self.widget["high"]:
            other = 1 if moved[-1] == 0 else 0
            boxes[other].blockSignals(True)
            boxes[other].setValue(boxes[moved[-1]].value())
            boxes[other].blockSignals(False)
            self.widget[keys[other]] = self.widget[keys[moved[-1]]]
        self.histogram.set_range(self.widget["low"], self.widget["high"])  # an end shown at the end itself
        if moved:
            self._timer.start()


class ValuesControl(RowControl):
    """Ticked field values and their All / None buttons."""

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self._column().addWidget(self._build_values())

    def _build_values(self) -> QWidget:
        box = QWidget(self)
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.values = QListWidget(box)
        self.values.setObjectName("listWidget_agent_widget_values")
        self.values.setMaximumHeight(VALUES_MAX_HEIGHT)
        self.values.setIconSize(QSize(VALUE_DOT, VALUE_DOT))
        chosen = self.widget["chosen"]
        for value in self.widget["values"]:
            item = QListWidgetItem(value_text(value), self.values)
            item.setData(_VALUE_ROLE, value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value in chosen else Qt.CheckState.Unchecked)
        self._fit_values()
        self.values.itemChanged.connect(self._on_values)
        self._values_menu = CheckableMenu(self.values, self._on_values)
        buttons = QHBoxLayout()
        for text, state in ((_tr("All"), Qt.CheckState.Checked), (_tr("None"), Qt.CheckState.Unchecked)):
            button = QPushButton(text, box)
            button.setObjectName("pushButton_agent_widget_tick")
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, state=state: self._tick_all(state))
            buttons.addWidget(button)
        buttons.addStretch(1)
        if len(self.widget["values"]) > 6:
            search = QLineEdit(box)
            search.setObjectName("lineEdit_widget_value_search")
            search.setPlaceholderText(_tr("Find a value"))
            search.setAccessibleName(search.placeholderText())
            search.setClearButtonEnabled(True)
            search.textChanged.connect(self._search)
            column.addWidget(search)
        column.addWidget(self.values)
        column.addLayout(buttons)
        return box

    def set_colors(self, colors) -> None:
        """A dot before each value, in the colour the map draws it with (in the order of the values; None: no dot).
        No colour at all: no dot, and the texts where they were."""
        colors = list(colors) if colors is not None and len(colors) == self.values.count() else []
        if colors == getattr(self, "_dots", []):
            return
        self._dots = colors
        ratio = self.devicePixelRatioF()
        shown = any(colors)
        self.values.blockSignals(True)  # an icon is no tick: itemChanged must not start a filter
        for index in range(self.values.count()):
            self.values.item(index).setIcon(value_dot(colors[index], ratio) if shown else QIcon())
        self.values.blockSignals(False)
        self._fit_values()  # a line with a dot is taller

    def _fit_values(self) -> None:
        """Whole lines: with the dot of a value, or under a style with more room, a line is taller than the 100 px
        of the list divided by six, which would cut the last one shown."""
        line = self.values.sizeHintForRow(0)
        if line > 0:
            frame = 2 * self.values.frameWidth()
            lines = max(VALUES_LINES, (VALUES_MAX_HEIGHT - frame) // line)  # short lines: as many as 100 px hold
            self.values.setMaximumHeight(lines * line + frame)

    def showEvent(self, event):  # noqa: N802 - Qt
        super().showEvent(event)
        self._fit_values()  # the style of the dock is applied by now

    def changeEvent(self, event):  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and getattr(self, "values", None):
            self._fit_values()

    def _search(self, text):
        needle = text.strip().casefold()
        for index in range(self.values.count()):
            item = self.values.item(index)
            item.setHidden(needle not in item.text().casefold())

    def _tick_all(self, state) -> None:
        self.values.blockSignals(True)
        for row in range(self.values.count()):
            self.values.item(row).setCheckState(state)
        self.values.blockSignals(False)
        self._on_values()

    def _on_values(self, _item=None) -> None:
        self.widget["chosen"] = [self.values.item(row).data(_VALUE_ROLE) for row in range(self.values.count())
                                 if self.values.item(row).checkState() == Qt.CheckState.Checked]
        self._timer.start()


class FigureLabel(QLabel):
    """The figure of a stat widget, large and bold; with a selection (« 12 / 224 », the text its host gives) the part
    selected large, the total after it smaller and muted. Its text stays the plain text given: hosts and checks read
    it as before."""

    SCALE = 1.6
    PART = " / "

    def _fonts(self):
        large = QFont(self.font())
        if large.pointSizeF() > 0:
            large.setPointSizeF(large.pointSizeF() * self.SCALE)
        else:
            large.setPixelSize(round(large.pixelSize() * self.SCALE))
        large.setBold(True)
        return large, QFont(self.font())

    def _parts(self):
        text = self.text()
        head, _sep, tail = text.partition(self.PART)
        return head, (self.PART.strip() + " " + tail) if tail else ""

    def sizeHint(self):  # noqa: N802 - Qt
        large, small = self._fonts()
        head, tail = self._parts()
        width = QFontMetrics(large).horizontalAdvance(head) + (
            QFontMetrics(small).horizontalAdvance(" " + tail) if tail else 0)
        return QSize(width + 2, QFontMetrics(large).height() + 2)

    def minimumSizeHint(self):  # noqa: N802 - Qt
        return QSize(0, self.sizeHint().height())

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt
        large, small = self._fonts()
        head, tail = self._parts()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        text = self.palette().color(QPalette.ColorRole.WindowText)
        muted = QColor(text)
        muted.setAlpha(170)
        baseline = (self.height() + QFontMetrics(large).ascent() - QFontMetrics(large).descent()) // 2
        painter.setFont(large)
        painter.setPen(muted if head == "—" else text)
        room = self.width()
        head_text = QFontMetrics(large).elidedText(head, Qt.TextElideMode.ElideRight, room)
        painter.drawText(0, baseline, head_text)
        if tail:
            painter.setFont(small)
            painter.setPen(muted)
            left = QFontMetrics(large).horizontalAdvance(head_text) + QFontMetrics(small).horizontalAdvance(" ")
            painter.drawText(left, baseline, QFontMetrics(small).elidedText(tail, Qt.TextElideMode.ElideRight,
                                                                             max(0, room - left)))
        painter.end()


class StatControl(RowControl):
    """A number that its host reads, shown inline in the dashboard header."""

    inline = True

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.value = FigureLabel("—", self)
        self.value.setObjectName("label_agent_widget_value")
        # Said once a selection is shown: the figure is then « selected / total ».
        self.caption = QLabel(_tr("selected / total"), self)
        self.caption.setObjectName("label_agent_widget_caption")
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.caption.setEnabled(False)  # the muted text of the palette, in both themes
        self.caption.hide()
        column = self._column()
        column.setSpacing(0)
        column.addWidget(self.value)
        column.addWidget(self.caption)
        self._selection_note(column)

    def set_value(self, text: str) -> None:
        super().set_value(text)
        self.caption.setVisible(FigureLabel.PART in text)
        self.value.updateGeometry()
        self.value.update()


class ChartControl(RowControl):
    """Bars supplied by the host, without reading its layer here."""

    picked_changed = pyqtSignal(object)

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.chart = ChartView(widget["mode"], self, shape=widget.get("shape", BARS))
        self.chart.setObjectName("widget_agent_chart")
        self.chart.picked_changed.connect(self.picked_changed.emit)
        column = self._column()
        column.addWidget(self.chart)
        self._selection_note(column)

    @property
    def picked(self):
        return self.chart.picked

    def clear_pick(self):
        self.chart.clear_pick()


def statistic_names() -> Dict[str, str]:
    """The words of the statistics of a summary widget (``widget_types.STATISTICS``), as its table and its editor
    say them."""
    return {
        "count": _tr("Count"), "sum": _tr("Sum"), "mean": _tr("Mean"), "median": _tr("Median"),
        "stdev": _tr("Standard deviation"), "stdev_sample": _tr("Sample standard deviation"),
        "min": _tr("Minimum"), "max": _tr("Maximum"), "range": _tr("Range"), "minority": _tr("Minority"),
        "majority": _tr("Majority"), "variety": _tr("Distinct values"), "q1": _tr("First quartile"),
        "q3": _tr("Third quartile"), "iqr": _tr("Interquartile range"), "missing": _tr("Missing (NULL)"),
        "distinct": _tr("Distinct values"), "min_length": _tr("Minimum length"), "max_length": _tr("Maximum length"),
        "mean_length": _tr("Mean length"),
    }


def duration_text(seconds: Optional[float]) -> str:
    """The span of dates of a summary: whole days, else days and hours, minutes, seconds."""
    if seconds is None or not isfinite(seconds):
        return "\u2014"
    whole = int(round(abs(seconds)))
    days, rest = divmod(whole, 86400)
    clock = "{:02d}:{:02d}:{:02d}".format(rest // 3600, rest % 3600 // 60, rest % 60)
    if not days:
        return clock
    said = _tr("{} days").format(number_text(days)) if days != 1 else _tr("1 day")
    return said if not rest else said + " " + clock


def statistic_text(value: Any, key: str, value_type: str) -> str:
    """A statistic of a summary as its table shows it: a figure as ``number_text``, a text as it is, a date as QGIS
    read it, the span of dates as ``duration_text``."""
    if value is None:
        return "\u2014"
    if value_type == DATE and key == "range":
        return duration_text(value)
    if isinstance(value, str):
        return value if value else _tr("(empty)")
    return number_text(value)


class SummaryTable(QWidget):
    """Statistics in two columns, as the Statistical Summary panel of QGIS: the name on the left, muted, the value on
    the right; rows told apart by a faint band, no frame. Its colors are read from the palette as it paints (the
    light and dark themes); a value too long is elided, its whole text in the tooltip. Copy puts the table on the
    clipboard, a tab between name and value."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        copy = QAction(_tr("Copy statistics"), self)
        copy.triggered.connect(self.copy)
        self.addAction(copy)

    def line(self) -> int:
        return self.fontMetrics().height() + 6

    def set_rows(self, rows) -> None:
        """``rows``: ``(name, value text)`` in the order to show them."""
        rows = [(str(name), str(value)) for name, value in rows]
        if rows != self.rows:
            self.rows = rows
            self.setFixedHeight(max(1, len(rows)) * self.line())
            self.updateGeometry()
            self.update()

    def sizeHint(self):  # noqa: N802 - Qt
        return QSize(180, max(1, len(self.rows)) * self.line())

    def minimumSizeHint(self):  # noqa: N802 - Qt
        return QSize(60, max(1, len(self.rows)) * self.line())

    def copy(self) -> None:
        QApplication.clipboard().setText("\n".join(f"{name}\t{value}" for name, value in self.rows))

    def _columns(self, metrics, value):
        """The width of the name and of the value of a row: the value whole when it fits in three fifths (a pixel or
        two more than its integer advance, else Qt elides a text of fractional width), else elided there."""
        room = max(0, self.width() - 12)
        value_width = min(metrics.horizontalAdvance(value) + 3, int(room * 0.6))
        return max(0, room - value_width - 8), value_width

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self.rows:
            index = int(event.pos().y() // self.line())
            if 0 <= index < len(self.rows):
                name, value = self.rows[index]
                QToolTip.showText(event.globalPos(), f"<qt>{escape(name)} \u00b7 {escape(value)}</qt>", self)
                return True
        return super().event(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        text = self.palette().color(QPalette.ColorRole.WindowText)
        muted, band = QColor(text), QColor(text)
        muted.setAlpha(190)  # the names stay readable on the dark theme too
        band.setAlpha(14)
        plain, strong = QFont(self.font()), QFont(self.font())
        strong.setWeight(QFont.Weight.DemiBold)
        line, width = self.line(), self.width()
        for index, (name, value) in enumerate(self.rows):
            top = index * line
            if index % 2 == 0:
                painter.fillRect(QRectF(0, top, width, line), band)
            painter.setFont(strong)
            name_width, value_width = self._columns(painter.fontMetrics(), value)
            shown = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideMiddle, value_width)
            painter.setPen(text)
            painter.drawText(QRectF(width - 6 - value_width, top, value_width, line),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), shown)
            painter.setFont(plain)
            painter.setPen(muted)
            painter.drawText(QRectF(6, top, name_width, line), int(Qt.AlignmentFlag.AlignVCenter),
                             painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, name_width))
        painter.end()


class SummaryControl(RowControl):
    """Several statistics of one field, as the Statistical Summary panel of QGIS, read by its host
    (``set_statistics``); with a selection, those of the selection and a note of how many features it holds."""

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.table = SummaryTable(self)
        self.table.setObjectName("widget_agent_summary")
        self.reading = None
        column = self._column()
        column.addWidget(self.table)
        self._selection_note(column)
        self.set_statistics(None)

    def set_statistics(self, shown) -> None:
        """``shown``: ``{"reading", "note"}``, the reading of ``agent_widgets.summary_statistics`` to show (None:
        not read) and what to say under it; None before the first reading."""
        reading = (shown or {}).get("reading") or {}
        self.reading = reading or None
        value_type, values = reading.get("type", ""), reading.get("statistics") or {}
        names = statistic_names()
        self.table.set_rows((names.get(key, key), statistic_text(values.get(key), key, value_type))
                            for key in summary_keys(self.widget, value_type))
        note = (shown or {}).get("note") or reading.get("reason") or ""
        self.note.setText(note)
        self.note.setVisible(bool(note))

    def shown(self) -> Dict[str, str]:
        """``{statistic name: value text}`` as the table shows them (checks, copy)."""
        return dict(self.table.rows)


_BUILDERS: Dict[str, Callable[[Dict[str, Any], Any], QWidget]] = {}


def register(kind: str, builder: Callable[[Dict[str, Any], Any], QWidget]) -> None:
    """Register a control builder once; a type name has one renderer."""
    if not isinstance(kind, str) or not kind or kind in _BUILDERS:
        raise ValueError(f"Invalid or already registered control kind: {kind!r}")
    if not callable(builder):
        raise ValueError("A control builder must be callable.")
    _BUILDERS[kind] = builder


def build(widget: Dict[str, Any], parent: Optional[QWidget] = None) -> QWidget:
    """Draw a row, preserving an unknown type as a plain explanation for this version."""
    name = widget.get("kind")
    builder = _BUILDERS.get(name) if isinstance(name, str) else None
    if builder is not None:
        return builder(widget, parent)
    label = QLabel(_tr("Unknown kind in this version"), parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def kinds() -> Tuple[str, ...]:
    """Rendered kind names in registration order."""
    return tuple(_BUILDERS)


register("range", RangeControl)
register("values", ValuesControl)
register("stat", StatControl)
register("chart", ChartControl)
register(SUMMARY, SummaryControl)


def _spatial_control(widget, parent):
    from .spatial_row import SpatialRow
    return SpatialRow(widget, parent)


# A spatial list of 5.1.5 (``cross``) is read as a spatial filter before a row reaches a control: only the
# spatial filter is drawn.
register("spatial", _spatial_control)
