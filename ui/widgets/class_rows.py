# -*- coding: utf-8 -*-
"""The classes of a point cloud or of a raster, one row each: its colour on the map, its name, a bar as long as its
share and its count. A click anywhere on a row keeps its class, another one leaves it.

The rows are the checkable items of a ``QListWidget``: what reads or checks them (the presets, the pipettes, the agent,
a screen reader) goes on as with a list of boxes; only their drawing is the one of the mockup.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from qgis.PyQt.QtCore import QEvent, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QFrame, QListWidget, QListWidgetItem, QSizePolicy, QStyledItemDelegate,
)

from .class_colors import DEFAULT_CLASS_COLOR, class_color, format_count  # noqa: F401 - read from here too

CODE_ROLE = Qt.ItemDataRole.UserRole
COUNT_ROLE = int(Qt.ItemDataRole.UserRole) + 1
COLOR_ROLE = int(Qt.ItemDataRole.UserRole) + 2
NAME_ROLE = int(Qt.ItemDataRole.UserRole) + 3
SAID_ROLE = int(Qt.ItemDataRole.UserRole) + 4  # the count, as its row writes it

ROW, EDGE, GAP, DOT, BAR = 26, 4, 8, 10, 12
LEAST_BAR = 56  # px, for the longest bar: the names have what they need of the rest
MOST_ROWS = 9  # then the list scrolls
PALE = 70  # the bar of a class left out, of 255


def _checked(state: Any) -> bool:
    return state in (Qt.CheckState.Checked, getattr(Qt.CheckState.Checked, "value", 2))


class _RowDelegate(QStyledItemDelegate):
    def __init__(self, view: Any) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, _option: Any, _index: Any) -> QSize:  # noqa: N802 - Qt name
        return QSize(80, ROW)

    def editorEvent(self, event: Any, model: Any, _option: Any, index: Any) -> bool:  # noqa: N802 - Qt name
        """The whole row is the box; Space, as for a box."""
        kind = event.type()
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            return False
        if kind == QEvent.Type.MouseButtonRelease:
            if event.button() != Qt.MouseButton.LeftButton:
                return False
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            return event.button() == Qt.MouseButton.LeftButton  # the second click of a double one comes as a release
        elif kind != QEvent.Type.KeyPress or event.key() not in (Qt.Key.Key_Space, Qt.Key.Key_Select):
            return False
        state = index.data(Qt.ItemDataRole.CheckStateRole)
        return bool(model.setData(index, Qt.CheckState.Unchecked if _checked(state) else Qt.CheckState.Checked,
                                  Qt.ItemDataRole.CheckStateRole))

    def paint(self, painter: QPainter, option: Any, index: Any) -> None:
        view, rect = self._view, QRectF(option.rect).adjusted(0, 1, 0, -1)
        colors = view.colors()
        kept = _checked(index.data(Qt.ItemDataRole.CheckStateRole))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        if kept or index == view.hovered():
            painter.setBrush(QColor(colors["fm_strip_vector_bg" if kept else "fm_group"]))
            painter.drawRoundedRect(rect, 4, 4)
        color = QColor(index.data(COLOR_ROLE) or colors["fm_text_muted"])
        middle = rect.center().y()
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(rect.left() + EDGE, middle - DOT / 2, DOT, DOT), 2, 2)
        font = QFont(view.font())
        painter.setFont(font)
        left, right = rect.left() + EDGE + DOT + GAP, rect.right() - EDGE
        said = index.data(SAID_ROLE) or ""
        if said:
            painter.setPen(QColor(colors["fm_text_muted"]))
            painter.drawText(QRectF(right - view.said_width(), rect.top(), view.said_width(), rect.height()),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), said)
            right -= view.said_width() + GAP
        share = view.share(index.data(COUNT_ROLE))
        if view.most() > 0:
            start = max(left, min(left + view.name_width() + GAP, right - LEAST_BAR))
            if share > 0:
                bar = QColor(color)
                if view.any_kept() and not kept:
                    bar.setAlpha(PALE)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bar)
                painter.drawRoundedRect(QRectF(start, middle - BAR / 2, max(2.0, (right - start) * share), BAR), 2, 2)
            right = start - GAP
        if kept:
            font.setWeight(QFont.Weight.DemiBold)  # not by its ground alone, which a pale screen hides
            painter.setFont(font)
        painter.setPen(QColor(colors["fm_text"]))
        name = painter.fontMetrics().elidedText(str(index.data(NAME_ROLE) or ""), Qt.TextElideMode.ElideRight,
                                                max(0, int(right - left)))
        painter.drawText(QRectF(left, rect.top(), max(0.0, right - left), rect.height()),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), name)
        if view.hasFocus() and index == view.currentIndex():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors["fm_accent"]), 1))
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        painter.restore()


class ClassRows(QListWidget):
    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._most = 0
        self._more = 0  # rows shown beyond MOST_ROWS: a taller tile of the panels window offered them (show_more)
        self._said_width = self._name_width = 0
        self._hovered: Any = None
        self._colors: Optional[Dict[str, str]] = None
        self.setItemDelegate(_RowDelegate(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setProperty("fm_class_rows", "true")
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.itemChanged.connect(lambda _item: self.viewport().update())  # the bars of the other rows turn pale
        self._fit()

    def colors(self) -> Dict[str, str]:
        """The tokens of the theme, read once: each row paints with them, and the theme is read in the style sheets
        of the parents. Read again when the style changes, and at each show."""
        if self._colors is None:
            from ..styles.mockup_design import plugin_is_dark, tokens
            self._colors = tokens(plugin_is_dark(self))
        return self._colors

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self._colors = None
        super().changeEvent(event)

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt
        self._colors = None
        super().showEvent(event)

    # --- its rows ---------------------------------------------------------------------------

    def add(self, code: int, name: str, color: Optional[str], count: int = -1, said: str = "", tip: str = "") -> Any:
        """A row left out; ``count`` -1: unknown, no bar. ``said``: the count as it is written."""
        item = QListWidgetItem(f"{name}, {said}" if said else name)  # what a screen reader says: the drawing uses roles
        item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        item.setData(CODE_ROLE, int(code))
        item.setData(COUNT_ROLE, int(count))
        item.setData(NAME_ROLE, name)
        item.setData(SAID_ROLE, said)
        item.setToolTip(tip or name)
        item.setCheckState(Qt.CheckState.Unchecked)
        self._color(item, color)
        self.addItem(item)
        return item

    @staticmethod
    def _color(item: Any, color: Optional[str]) -> None:
        dot = QPixmap(DOT, DOT)
        dot.fill(QColor(color or DEFAULT_CLASS_COLOR))
        item.setIcon(QIcon(dot))
        item.setData(COLOR_ROLE, color or "")

    def set_color(self, row: int, color: Optional[str]) -> None:
        """Another colour for a row: no tick, so nothing is said to have changed."""
        blocked = self.blockSignals(True)
        self._color(self.item(row), color)
        self.blockSignals(blocked)
        self.viewport().update()

    def set_count(self, row: int, count: int, said: str = "", tip: str = "") -> None:
        """The count of a row, read after it was made (-1: unknown); ``settle`` once they all are."""
        item = self.item(row)
        blocked = self.blockSignals(True)
        name = item.data(NAME_ROLE)
        item.setText(f"{name}, {said}" if said else name)
        item.setData(COUNT_ROLE, int(count))
        item.setData(SAID_ROLE, said)
        item.setToolTip(tip or name)
        self.blockSignals(blocked)

    def set_most(self, count: int) -> None:
        """The count whose bar takes the whole width; 0: no bars."""
        self._most = max(0, int(count))

    def most(self) -> int:
        return self._most

    def share(self, count: Any) -> float:
        try:
            return min(1.0, max(0.0, int(count) / self._most)) if self._most else 0.0
        except (TypeError, ValueError):
            return 0.0

    def said_width(self) -> int:
        return self._said_width

    def name_width(self) -> int:
        """Of the longest name, kept or not: the bars all start at one place."""
        return self._name_width

    def any_kept(self) -> bool:
        return any(_checked(self.item(row).checkState()) for row in range(self.count()))

    def settle(self) -> None:
        """Its rows are there: as high as they are, and the counts in one column."""
        metrics = self.fontMetrics()
        self._said_width = max([metrics.horizontalAdvance(self.item(row).data(SAID_ROLE) or "") + 2
                                for row in range(self.count())] or [0])
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        self._name_width = max([metrics.horizontalAdvance(str(self.item(row).data(NAME_ROLE) or "")) + 2
                                for row in range(self.count())] or [0])
        self._fit()
        self.viewport().update()

    def _fit(self) -> None:
        self.setFixedHeight(max(1, min(MOST_ROWS + self._more, self.count())) * ROW + 2 * self.frameWidth())

    def hidden(self) -> int:
        """The rows it does not show: it scrolls to them."""
        return max(0, self.count() - MOST_ROWS - self._more)

    def beyond(self) -> int:
        """The rows beyond ``MOST_ROWS``, those it hides with nothing offered."""
        return max(0, self.count() - MOST_ROWS)

    def more(self) -> int:
        """The rows it shows beyond ``MOST_ROWS``."""
        return min(self._more, max(0, self.count() - MOST_ROWS))

    def show_more(self, rows: int) -> int:
        """Show ``rows`` rows beyond ``MOST_ROWS``, those it has at most; the rows it shows so."""
        rows = max(0, min(int(rows), self.count() - MOST_ROWS))
        if rows != self._more:
            self._more = rows
            self._fit()
        return rows

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(120, self.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(80, self.height())

    # --- the pointer ------------------------------------------------------------------------

    def hovered(self) -> Any:
        return self._hovered

    def _hover(self, index: Any) -> None:
        if index != self._hovered:
            self._hovered = index
            self.viewport().update()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().mouseMoveEvent(event)
        index = self.indexAt(event.pos())
        self._hover(index if index.isValid() else None)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().leaveEvent(event)
        self._hover(None)
