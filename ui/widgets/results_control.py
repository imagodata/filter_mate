# -*- coding: utf-8 -*-
"""The features left, the first ones named with a few of their fields: « Café des Tilleuls 282  3.5  3 » (the mockup of
16/12/2026). A line clicked is shown by the card of a feature of the duo, or chosen here; a heading sorts."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from qgis.PyQt.QtCore import QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette
from qgis.PyQt.QtWidgets import QPushButton, QSizePolicy, QWidget

from ...core.modules.choosers import MOST_LINES, RELATED, TITLE
from .record_control import ViewSegments, Words, label_of, told
from .row_controls import RowControl, _tr, number_text
from .tab_chain import names_joined

LINE, GAP, EDGE = 24, 12, 4  # px: a line, between two columns, beside the words of a line
HEADING = 14  # letters of the heading of the linked features
MORE = 10  # the lines added at each « and 15 more »


def linked_heading(related: Mapping[str, Any]) -> str:
    """What the column of the linked features is called: the name given to it, the values it counts in a few letters,
    else the linked layer."""
    names = [str(value) for value in related.get("among") or ()]
    words = " / ".join(names)
    short = words if len(words) <= HEADING else f"{names[0]}…" if len(names) > 1 and len(names[0]) <= HEADING else ""
    return related.get("title") or short or related["layer_name"]


class LinesTable(QWidget):
    """Headings and lines; the first column takes the width the others leave."""

    line_clicked = pyqtSignal(int)
    heading_clicked = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_results_lines")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.headings: List[str] = []
        self.lines: List[List[str]] = []
        self.sorted_by, self.descending, self.current, self._under = 0, False, -1, -1

    def show_lines(self, headings: Sequence[str], lines: Sequence[Sequence[str]], sorted_by: int, descending: bool,
                   current: int) -> None:
        self.headings, self.lines = list(headings), [list(line) for line in lines]
        self.sorted_by, self.descending, self.current = sorted_by, descending, current
        self.setAccessibleDescription("; ".join(", ".join(line) for line in self.lines))
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(200, LINE * (len(self.lines) + 1) + 2)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(80, self.sizeHint().height())

    def _heading(self, index: int) -> str:
        return self.headings[index] + ((" ↓" if self.descending else " ↑") if index == self.sorted_by else "")

    def _bold(self) -> QFont:
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def columns(self) -> List[QRectF]:
        """Where each column stands, the first one from the left edge; a narrow table keeps a third of its width for
        the names."""
        bold, plain = QFontMetrics(self._bold()), QFontMetrics(self.font())
        widths = [max([bold.horizontalAdvance(self._heading(index))]
                      + [plain.horizontalAdvance(line[index]) for line in self.lines]) + GAP
                  for index in range(1, len(self.headings))]
        room = self.width() - 2 * EDGE
        most = room * 2 / 3
        if sum(widths) > most:
            widths = [width * most / sum(widths) for width in widths]
        first = room - sum(widths)
        found, left = [QRectF(EDGE, 0, max(0.0, first), LINE)], EDGE + first
        for width in widths:
            found.append(QRectF(left + GAP, 0, max(0.0, width - GAP), LINE))
            left += width
        return found

    def line_at(self, height: float) -> int:
        """The line at this height; -1 for the headings or none."""
        line = int(height // LINE) - 1
        return line if 0 <= line < len(self.lines) else -1

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        if not self.headings:
            return
        from ..styles.mockup_design import plugin_is_dark, tokens
        colors, columns = tokens(plugin_is_dark(self)), self.columns()
        painter = QPainter(self)
        text = self.palette().color(QPalette.ColorRole.WindowText)
        for number, line in enumerate([None, *self.lines], -1):
            top = (number + 1) * LINE
            if number >= 0 and number in (self.current, self._under):
                painter.fillRect(QRectF(0, top, self.width(), LINE),
                                 QColor(colors["fm_active" if number == self.current else "fm_group"]))
            painter.setFont(self._bold() if line is None else self.font())
            metrics = QFontMetrics(painter.font())
            for index, place in enumerate(columns):
                words = self._heading(index) if line is None else line[index]
                painter.setPen(text)
                side = Qt.AlignmentFlag.AlignRight if index else Qt.AlignmentFlag.AlignLeft
                painter.drawText(place.translated(0, top), int(side | Qt.AlignmentFlag.AlignVCenter),
                                 metrics.elidedText(words, Qt.TextElideMode.ElideRight, int(place.width()) + 1))
        painter.fillRect(QRectF(0, LINE - 1, self.width(), 1), QColor(colors["fm_field_border"]))
        if self.hasFocus():
            painter.setPen(QColor(colors["fm_accent"]))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))
        painter.end()

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        line = self.line_at(event.pos().y())
        if line >= 0:
            self.line_clicked.emit(line)
        elif event.pos().y() < LINE:
            index = next((index for index, place in enumerate(self.columns())
                          if place.left() - GAP <= event.pos().x() <= place.right() + GAP / 2), -1)
            if index >= 0:
                self.heading_clicked.emit(index)
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        under = self.line_at(event.pos().y())
        if under != self._under:
            self._under = under
            self.setToolTip(" · ".join(self.lines[under]) if under >= 0 else "")
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._under = -1
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        step = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(event.key())
        if step is None or not self.lines:
            super().keyPressEvent(event)
            return
        line = max(0, min(len(self.lines) - 1, self.current + step if self.current >= 0 else 0))
        if line != self.current:
            self.line_clicked.emit(line)


class ResultsControl(RowControl):
    asked = pyqtSignal(object, str)  # the key and the name of the line clicked, None for the one clicked again
    sorted = pyqtSignal(dict)  # the row as it is shown now: its order, how many lines
    turned = pyqtSignal(dict)  # the row as its other view, the card of a feature (``ViewSegments``)

    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self.results: Any = None
        self._name = ""  # the title of the widget, for a screen reader (``name_fields``)
        column = self._column()
        self.views = ViewSegments(self)
        column.addWidget(self.views)
        self.table = LinesTable(self)
        column.addWidget(self.table)
        self.more = QPushButton(self)
        self.more.setObjectName("pushButton_results_more")
        self.more.setProperty("fm_link", "true")
        self.more.setFlat(True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        column.addWidget(self.more)
        self._selection_note(column)
        self.table.line_clicked.connect(self._line)
        self.table.heading_clicked.connect(self._sort)
        self.more.clicked.connect(self._show_more)
        self.set_results(None, {}, None)

    def set_results(self, results: Any, words: Words, shown: Any, note: str = "") -> None:
        """Args:
            results: ``adapters/modules/facets.py:Results``; None when the layer is not read.
            words: How its fields are told.
            shown: The key of the feature the card of the duo shows, or chosen here; None for none.
            note: Why nothing is shown.
        """
        self.results = results
        lines = results.lines if results is not None else []
        row, fields = self.widget, (self.widget["field"], *self.widget["fields"])
        headings = [label_of(words, field) for field in fields]
        if row.get("related"):
            headings.append(linked_heading(row["related"]))
        sorted_by = (0 if row["sort"] == TITLE else len(headings) - 1 if row["sort"] == RELATED
                     else fields.index(row["sort"], 1))
        texts = [[told(words, field, value, not place) for place, (field, value) in enumerate(zip(fields, values))]
                 + [number_text(count) for count in values[len(fields):]] for _key, values in lines]
        current = next((index for index, (key, _values) in enumerate(lines) if key == shown), -1)
        self.table.show_lines(headings, texts, sorted_by, row["descending"], current)
        self.table.setVisible(bool(lines))
        others = results.count - len(lines) if results is not None else 0
        self.more.setText(_tr("and {} more").format(number_text(others)))
        self.more.setAccessibleName(names_joined(self.more.text(), self._name))
        self.more.setVisible(others > 0)
        self.more.setEnabled(row["lines"] < MOST_LINES)
        self.note.setText(note or ("" if lines else _tr("No feature is left.")))
        self.note.setVisible(bool(self.note.text()))

    def name_fields(self, name: str) -> None:
        self._name = name
        self.views.name_fields(name)
        self.table.setAccessibleName(name)
        self.more.setAccessibleName(names_joined(self.more.text(), name))

    def set_turns(self, turns: bool) -> None:
        self.views.setVisible(turns)

    def counted(self) -> str:
        """How many features are left; "" while they are not read."""
        return number_text(self.results.count) if self.results is not None else ""

    def set_unread(self, note: str = "") -> None:
        self.set_results(None, {}, None, note)

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another choice, made elsewhere; the host tells the line right after."""
        self.widget, self.applied = dict(row), dict(row)

    def _line(self, index: int) -> None:
        key, values = self.results.lines[index]
        if index == self.table.current:
            self.asked.emit(None, "")  # clicked again: none
        else:
            self.asked.emit(key, told({}, "", values[0], True))

    def _sort(self, index: int) -> None:
        """By the heading clicked; clicked again, the other way."""
        row = self.widget
        fields = (TITLE, *row["fields"], *([RELATED] if row.get("related") else ()))
        same = fields[index] == row["sort"]
        self._show_as(sort=fields[index], descending=not row["descending"] if same else index > 0)

    def _show_more(self) -> None:
        self._show_as(lines=min(MOST_LINES, self.widget["lines"] + MORE))

    def _show_as(self, **changes: Any) -> None:
        self.widget = dict(self.widget, **changes)
        self.applied = dict(self.widget)
        self.sorted.emit(dict(self.widget))
