# -*- coding: utf-8 -*-
"""Registered Qt controls shared by dashboard cards and the rows of custom tabs.

Controls emit descriptions after a short pause. They never read a project or apply
filters: their host chooses whether and when to apply the emitted state.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import (
    QDoubleSpinBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ...core.modules.widget_types import CATEGORIES, decimals
from .coverage_panels.histogram_widget import RangeHistogramWidget
from .checkable_menu import CheckableMenu

APPLY_DELAY_MS = 400
VALUES_MAX_HEIGHT = 100
_VALUE_ROLE = Qt.ItemDataRole.UserRole
CHART_ROW = 16
HISTOGRAM_HEIGHT = 64
RANGE_HISTOGRAM_HEIGHT = HISTOGRAM_HEIGHT + 11
RANGE_HISTOGRAM_MIN_WIDTH = 60


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def value_text(value: Any) -> str:
    return _tr("(empty)") if value is None else str(value)


def number_text(value: Optional[float]) -> str:
    if value is None:
        return "—"
    if float(value).is_integer() and abs(value) < 1e15:
        return f"{int(value):,}".replace(",", " ")
    return f"{value:,.2f}".replace(",", " ")


def short_number(value: float) -> str:
    """A bound of a histogram, short: 1 200, 0.35, 1.2e+07."""
    if abs(value) >= 1e7:
        return f"{value:.2g}"
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", "\u202f")
    return f"{value:.3g}"


class ChartView(QWidget):
    """Bars drawn by hand: one row per value (categories), or a histogram."""

    def __init__(self, mode: str, parent=None) -> None:
        super().__init__(parent)
        self.mode = mode
        self.bars = []
        self.accent = QColor("#2f6db5")
        self.muted = QColor("#5f5f5f")
        font = self.font()
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * 0.85)  # a chart is small print, as the layer name beside it
            self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._fit()

    def row(self) -> int:
        return max(CHART_ROW, self.fontMetrics().height() + 4)

    def set_bars(self, bars) -> None:
        self.bars = list(bars or [])
        self._fit()
        self.update()

    def _fit(self) -> None:
        if self.mode == CATEGORIES:
            self.setFixedHeight(max(1, len(self.bars)) * self.row() + 2)
        else:
            self.setFixedHeight(HISTOGRAM_HEIGHT + self.fontMetrics().height() + 4)

    def label(self, bar) -> str:
        if bar.get("others"):
            return _tr("others")
        return value_text(bar.get("value"))

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.bars:
            painter.setPen(self.muted)
            painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "—")
            painter.end()
            return
        top = max(bar["count"] for bar in self.bars) or 1
        width = self.width()
        metrics = self.fontMetrics()
        if self.mode == CATEGORIES:
            label_width = int(width * 0.38)
            count_width = metrics.horizontalAdvance("0000000")
            room = max(4, width - label_width - count_width - 8)
            line = self.row()
            for row, bar in enumerate(self.bars):
                y = row * line
                painter.setPen(self.muted if bar.get("others") else self.palette().text().color())
                text = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, label_width - 4)
                painter.drawText(QRectF(0, y, label_width - 4, line), int(Qt.AlignmentFlag.AlignVCenter), text)
                length = room * bar["count"] / top
                color = QColor(self.muted if bar.get("others") else self.accent)
                painter.fillRect(QRectF(label_width, y + 3, max(1.0, length), line - 6), color)
                painter.setPen(self.muted)
                painter.drawText(QRectF(label_width + length + 4, y, count_width, line),
                                 int(Qt.AlignmentFlag.AlignVCenter), number_text(bar["count"]))
        else:
            step = width / len(self.bars)
            for index, bar in enumerate(self.bars):
                height = HISTOGRAM_HEIGHT * bar["count"] / top
                painter.fillRect(QRectF(index * step + 1, HISTOGRAM_HEIGHT - height, max(1.0, step - 2), height),
                                 self.accent)
            painter.setPen(self.muted)
            baseline = QRectF(0, HISTOGRAM_HEIGHT + 2, width, metrics.height())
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
        chosen = self.widget["chosen"]
        for value in self.widget["values"]:
            item = QListWidgetItem(value_text(value), self.values)
            item.setData(_VALUE_ROLE, value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value in chosen else Qt.CheckState.Unchecked)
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
        column.addWidget(self.values)
        column.addLayout(buttons)
        return box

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


class StatControl(RowControl):
    """A number that its host reads, shown inline in the dashboard header."""

    inline = True

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.value = QLabel("—", self)
        self.value.setObjectName("label_agent_widget_value")
        self._column().addWidget(self.value)


class ChartControl(RowControl):
    """Bars supplied by the host, without reading its layer here."""

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.chart = ChartView(widget["mode"], self)
        self.chart.setObjectName("widget_agent_chart")
        self._column().addWidget(self.chart)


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


def _spatial_control(widget, parent):
    from .spatial_row import SpatialRow
    return SpatialRow(widget, parent)


# A spatial list of 5.1.5 (``cross``) is read as a spatial filter before a row reaches a control: only the
# spatial filter is drawn.
register("spatial", _spatial_control)
