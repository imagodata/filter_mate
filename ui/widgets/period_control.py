# -*- coding: utf-8 -*-
"""The dates of a field: a period in one click, a short row of bars, the first and the last day (the mockup of
16/12/2026)."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from qgis.PyQt.QtCore import QDate, QEvent, QLocale, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter
from qgis.PyQt.QtWidgets import QBoxLayout, QDateEdit, QHBoxLayout, QLabel, QSizePolicy, QToolTip, QWidget

from ...core.modules import periods
from .row_controls import RowControl, _tr, number_text, tick_font
from .segments import Segments
from .tab_chain import names_joined

BARS, GAP, AIR = 42, 2, 4  # px: the height of the bars, between two of them, above the names under them
EVERY = "all"
BETWEEN, CLOSE = 6, 3  # px on each side of what stands between the two days: « until », or a dash


def said_day(text: Any) -> str:
    """A day, in the order of the language of QGIS, its year in four figures."""
    day = QDate.fromString(periods.day_of(text) or "", Qt.DateFormat.ISODate)
    if not day.isValid():
        return str(text) if text else "—"
    shape = QLocale().dateFormat(QLocale.FormatType.ShortFormat)
    if "yyyy" not in shape:
        shape = shape.replace("yy", "yyyy")
    return QLocale().toString(day, shape)


def preset_words() -> Dict[str, str]:
    return {periods.DAYS: _tr("30 days"), periods.MONTHS: _tr("12 months"), periods.YEAR: _tr("This year")}


def said_period(row: Mapping[str, Any]) -> str:
    """The period a widget chose, in a few words; "" for none."""
    low, high = row.get("low"), row.get("high")
    if not low and not high:
        return ""
    preset = preset_words().get(row.get("preset", ""))
    if preset:
        return preset
    if low and high:
        return said_day(low) if low == high else f"{said_day(low)} – {said_day(high)}"
    return f"≥ {said_day(low)}" if low else f"≤ {said_day(high)}"


def said_start(text: str, unit: str) -> str:
    """What a bar stands for: a day, « Jan 2025 », « 2025 »."""
    day = QDate.fromString(text, Qt.DateFormat.ISODate)
    if unit == periods.DAY:
        return said_day(text)
    return str(day.year()) if unit == periods.YEARS else QLocale().toString(day, "MMM yyyy")


class DateBars(QWidget):
    """The bars, the names of the first and of the last one under them, and how many are older than both."""

    clicked = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_period_bars")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spans: Optional[periods.Spans] = None
        self.counts: List[int] = []
        self.kept: List[bool] = []
        self.older = 0
        self.color: Optional[str] = None  # that of its layer on the map, as the bars of a chart; None: the accent

    def show_dates(self, spans: Optional[periods.Spans], counts: List[int], older: int) -> None:
        self.spans, self.counts, self.older = spans, list(counts), older
        if len(self.kept) != len(self.counts):
            self.kept = [True] * len(self.counts)
        self.setAccessibleDescription(", ".join(self.words(index) for index, number in enumerate(counts) if number))
        self.update()

    def set_kept(self, kept: List[bool]) -> None:
        """The bars in the period chosen; the others are drawn pale."""
        self.kept = kept
        self.update()

    def words(self, index: int) -> str:
        return f"{said_start(self.spans.starts[index], self.spans.unit)} : {number_text(self.counts[index])}"

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(160, BARS + AIR + QFontMetrics(tick_font(self.font())).height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(60, self.sizeHint().height())

    def _step(self) -> float:
        return (self.width() + GAP) / max(1, len(self.counts))

    def bar_at(self, position: float) -> int:
        index = int(position // self._step())
        return index if 0 <= index < len(self.counts) else -1

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        index = self.bar_at(event.pos().x())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0 and event.pos().y() <= BARS:
            self.clicked.emit(index)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        index = self.bar_at(event.pos().x())
        if index >= 0 and event.pos().y() <= BARS:
            QToolTip.showText(self.mapToGlobal(event.pos()), self.words(index), self)
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        if self.spans is None:
            return
        from ..styles.mockup_design import plugin_is_dark, tokens
        colors = tokens(plugin_is_dark(self))
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        strong = QColor(self.color or colors["fm_accent"])
        pale = QColor(strong)
        pale.setAlphaF(0.3)
        most, step = max(self.counts, default=0), self._step()
        for index, number in enumerate(self.counts):
            if number:
                height = max(2.0, number / most * (BARS - 2))
                painter.setBrush(strong if self.kept[index] else pale)
                painter.drawRoundedRect(QRectF(index * step, BARS - 1 - height, max(1.0, step - GAP), height), 1, 1)
        painter.setBrush(QColor(colors["fm_text_muted"]))
        painter.drawRect(QRectF(0, BARS - 1, self.width(), 1))
        ticks = tick_font(self.font())
        painter.setFont(ticks)
        painter.setPen(QColor(colors["fm_text_muted"]))
        metrics = QFontMetrics(ticks)
        line = QRectF(0, BARS + AIR, self.width(), metrics.height())
        first, last = (said_start(start, self.spans.unit) for start in (self.spans.starts[0], self.spans.starts[-1]))
        painter.drawText(line, int(Qt.AlignmentFlag.AlignLeft), first)
        if len(self.counts) > 1:
            painter.drawText(line, int(Qt.AlignmentFlag.AlignRight), last)
        if self.older:
            middle = _tr("{n} before {date}").format(n=number_text(self.older), date=first)
            room = self.width() - 2 * (max(map(metrics.horizontalAdvance, (first, last))) + 8)
            if metrics.horizontalAdvance(middle) <= room:
                painter.drawText(line, int(Qt.AlignmentFlag.AlignHCenter), middle)
        painter.end()


class DayEdit(QDateEdit):
    """A day: the first or the last one of the field while none is chosen, « — » when the field is not read."""

    NONE = QDate(100, 1, 1)  # the first day Qt takes: it stands for no day, and is shown as « — »

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCalendarPopup(True)
        shape = QLocale().dateFormat(QLocale.FormatType.ShortFormat)
        self.setDisplayFormat(shape if "yyyy" in shape else shape.replace("yy", "yyyy"))
        self.setMinimumDate(self.NONE)  # 1752 otherwise: an older day would be shown as that one, and filtered by it
        self.first_step: Optional[Any] = None  # () -> the day a step from « — » goes to (``stepBy``)
        self.setSpecialValueText("—")
        self.setKeyboardTracking(False)
        self.setFixedHeight(30)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.show_day(None)
        calendar = self.calendarWidget()
        if calendar is not None:
            calendar.installEventFilter(self)

    def needs(self) -> int:
        """The width that shows a day whole, its year too, beside the arrow of the calendar."""
        return self.sizeHint().width() + 4  # its line keeps 2 px on each side of the text, that Qt leaves out

    def day(self) -> Optional[str]:
        """The day shown; None for none."""
        return None if self.date() == self.NONE else self.date().toString(Qt.DateFormat.ISODate)

    def show_day(self, text: Optional[str]) -> None:
        day = QDate.fromString(text or "", Qt.DateFormat.ISODate)
        day = day if day.isValid() and day > self.NONE else self.NONE
        if day != self.date():
            self.blockSignals(True)
            self.setDate(day)
            self.blockSignals(False)

    def stepBy(self, steps: int) -> None:  # noqa: N802 - Qt name
        """From « — », a step of the keyboard goes to today, or to the day ``first_step`` gives: the day after the one
        that stands for none would be written in the filter, in the year 100."""
        if self.date() != self.NONE:
            super().stepBy(steps)
        elif steps > 0:
            self.setDate(self.first_step() if self.first_step is not None else QDate.currentDate())

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        """Its calendar opens on this month while no day is shown, not on the year 100."""
        if event.type() == QEvent.Type.Show and self.date() == self.NONE:
            today = QDate.currentDate()
            QTimer.singleShot(0, lambda: watched.setCurrentPage(today.year(), today.month()))
        return super().eventFilter(watched, event)


class PeriodControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        column = self._column()
        column.setSpacing(6)
        words = preset_words()
        self.presets = Segments([(key, words[key], "") for key in periods.PRESETS] + [(EVERY, _tr("All"), "")], self)
        self.bars_view = DateBars(self)
        column.addWidget(self.presets)
        column.addWidget(self.bars_view)
        days = self.days = QHBoxLayout()
        days.setSpacing(BETWEEN)
        self.first, self.last = DayEdit(self), DayEdit(self)
        self.first.setObjectName("dateEdit_period_first")
        self.last.setObjectName("dateEdit_period_last")
        self.first.setAccessibleName(_tr("First day"))
        self.last.setAccessibleName(_tr("Last day"))
        self.until = QLabel(_tr("until"), self)
        self.until.setProperty("fm_muted", True)
        days.addWidget(self.first, 1)
        days.addWidget(self.until)
        days.addWidget(self.last, 1)
        column.addLayout(days)
        self._selection_note(column)
        self.presets.chosen.connect(self._preset)
        self.bars_view.clicked.connect(self._bar)
        # A step from « — » stays on its side of the other end: the two would change places, and the end chosen move
        self.first.first_step = lambda: self._beside(self.last, earlier=True)
        self.last.first_step = lambda: self._beside(self.first, earlier=False)
        self.first.dateChanged.connect(lambda _day: self._typed(self.first))
        self.last.dateChanged.connect(lambda _day: self._typed(self.last))
        self._show()

    def name_fields(self, name: str) -> None:
        self.presets.name_fields(name)
        self.bars_view.setAccessibleName(name)
        self.first.setAccessibleName(names_joined(_tr("First day"), name))
        self.last.setAccessibleName(names_joined(_tr("Last day"), name))

    def _fit_days(self) -> None:
        """« until » between the two days while it leaves them their width; else a dash, closer to them: in the third
        of a panels window of 1 140 px the last day read « 11 Dec 202 » (25/12/2026). Narrower still, one day under the
        other."""
        word, wide = _tr("until"), self.until.fontMetrics().horizontalAdvance
        room = self.width() - self.first.needs() - self.last.needs()
        short, under = wide(word) + 2 * BETWEEN > room, wide("–") + 2 * CLOSE > room
        self.until.setText("–" if short else word)
        self.days.setSpacing(CLOSE if short else BETWEEN)
        if self.until.isHidden() != under:
            self.until.setHidden(under)
            self.days.setDirection(QBoxLayout.Direction.TopToBottom if under else QBoxLayout.Direction.LeftToRight)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit_days()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "days"):
            self._fit_days()

    def set_dates(self, dates: Any) -> None:
        """What the other choices leave (``adapters/modules/facets.py:Dates``); None for a field without a date."""
        if dates is None:
            self.bars_view.show_dates(None, [], 0)
            self.note.setText(_tr("No date in this field."))
        else:
            self.bars_view.show_dates(dates.spans, dates.counts, dates.older)
            self.note.setText("")
        self.note.setVisible(bool(self.note.text()))
        self._show()

    def set_colors(self, colors: Any) -> None:
        """The colour the map draws its layer with (``[colour]``)."""
        color = colors[0] if colors else None
        if color != self.bars_view.color:
            self.bars_view.color = color
            self.bars_view.update()

    def set_unread(self, _note: str = "") -> None:
        """Its layer is not read: the days alone."""
        self.bars_view.show_dates(None, [], 0)
        self._show()

    def _show(self) -> None:
        row, spans = self.widget, self.bars_view.spans
        self.bars_view.setVisible(spans is not None)
        chosen = bool(row.get("low") or row.get("high"))
        self.presets.set_current(row.get("preset", "") if chosen else EVERY)
        self.first.show_day(row.get("low") or (spans.first if spans is not None else None))
        self.last.show_day(row.get("high") or (spans.last if spans is not None else None))
        if spans is not None:
            self.bars_view.set_kept([
                (not row.get("low") or periods.last_day(spans, index) >= row["low"])
                and (not row.get("high") or start <= row["high"]) for index, start in enumerate(spans.starts)])

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another choice, made elsewhere."""
        self.widget, self.applied = dict(row), dict(row)
        self._show()

    def _choose(self, low: Optional[str], high: Optional[str], preset: str = "") -> None:
        row = {key: value for key, value in self.widget.items() if key != "preset"}
        row.update(low=low, high=high)
        if preset and (low or high):
            row["preset"] = preset
        if row == self.widget:
            self._show()
            return
        self.widget = row
        self._show()
        self._emit()

    def _preset(self, key: str) -> None:
        self._choose(*periods.bounds(key, periods.today()), key if key != EVERY else "")

    def _bar(self, index: int) -> None:
        """The days of a bar; clicked again, every day."""
        spans = self.bars_view.spans
        low, high = spans.starts[index], periods.last_day(spans, index)
        taken = (self.widget.get("low"), self.widget.get("high")) == (low, high)
        self._choose(*((None, None) if taken else (low, high)))

    @staticmethod
    def _beside(other: DayEdit, earlier: bool) -> QDate:
        """Today, or the day of the other end when today is on the wrong side of it."""
        today = QDate.currentDate()
        if other.day() is None:
            return today
        return min(today, other.date()) if earlier else max(today, other.date())

    def _typed(self, box: DayEdit) -> None:
        """A day typed or picked in ``box``; the other end stays as it was chosen, open when it was not. At the first
        or the last day of the field, an end that was open stays open."""
        spans, row = self.bars_view.spans, self.widget
        low, high = row.get("low"), row.get("high")
        if box is self.first:
            low = box.day()
            low = None if spans is not None and low == spans.first and not row.get("low") else low
        else:
            high = box.day()
            high = None if spans is not None and high == spans.last and not row.get("high") else high
        if low and high and low > high:
            low, high = high, low
        self._choose(low, high)

    def flush(self) -> bool:
        for box in (self.first, self.last):
            box.interpretText()
        return super().flush()
