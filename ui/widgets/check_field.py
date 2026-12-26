# -*- coding: utf-8 -*-
"""A choice of several among many, in the room of one field.

Closed, it says what is checked (« Arbres, Lieux +2 »); open, it shows the boxes under it, and stays open while they
are checked. What it opens is a widget made elsewhere (the layers to filter, the features of EXPLORING): it keeps its
own signals, and the field only says what that widget holds.
"""
from __future__ import annotations

from typing import Any, Callable, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPalette, QPen
from qgis.PyQt.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLineEdit, QSizePolicy, QStyle, QStyleOptionComboBox, QStylePainter,
    QVBoxLayout, QWidget,
)

from .tab_chain import KeyedButton, names_joined

TOOLTIP_LINES = 20
HIDDEN_NAMES = TOOLTIP_LINES - 2  # after how many there are, before how many are left
NEAR = 2  # px between the field and what it opens
RADIUS = 6
MOST_NAMES = 12  # written in a field, however wide
DOT, DOT_GAP = 8, 5  # px: the colour of a value before its name
OPENS = (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_F4)


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def said_hidden(count: int) -> str:
    """Nothing is ticked, and something is still chosen: what « Exclude » hid, that the next Filter starts from. ""
    for nothing hidden."""
    if not count:
        return ""
    from ..controllers.target_counts import number
    if count == 1:
        return _tr("One hidden by the filter")
    return _tr("{count} hidden by the filter").format(count=number(count))


def hidden_lines(count: int, names: Sequence[str]) -> List[str]:
    """The tooltip of what is said by ``said_hidden``: ``names`` are those of the first ones."""
    left = count - len(names)
    return [said_hidden(count), *names, *([f"+{left}"] if left > 0 else [])] if count else []


def shown_names(names: Sequence[str], width: int, measure: Callable[[str], int], each: int = 0) -> Tuple[int, str]:
    """``(how many names, the text)``: as many as ``width`` holds, then how many are left (« Arbres, Lieux +2 »). The
    first one is always there: the caller cuts it when it is too long by itself. ``each``: px a name takes besides."""
    names = [str(name) for name in names]
    for count in range(min(len(names), MOST_NAMES), 0, -1):
        left = len(names) - count
        text = ", ".join(names[:count]) + (f" +{left}" if left else "")
        if count == 1 or measure(text) + each * count <= width:
            return count, text
    return 0, ""


def fitted_names(names: Sequence[str], width: int, metrics: Any, each: int = 0) -> str:
    """``shown_names`` in ``width`` px; one name too long by itself is cut with « … », and how many are left after it
    stays readable. ``metrics``: of the font they are written in."""
    count, text = shown_names(names, width, metrics.horizontalAdvance, each)
    room = max(0, width - each * count)
    if not count or metrics.horizontalAdvance(text) <= room:
        return text
    first = str(names[0])
    tail = text[len(first):]
    return metrics.elidedText(first, Qt.TextElideMode.ElideRight, max(0, room - metrics.horizontalAdvance(tail))) + tail


def tooltip_lines(lines: Sequence[str]) -> str:
    """One name a line, and how many are left past the first ones."""
    left = len(lines) - TOOLTIP_LINES
    return "\n".join([str(line) for line in lines[:TOOLTIP_LINES]] + ([f"+{left}"] if left > 0 else []))


def closed_text(combo: Any, option: QStyleOptionComboBox, names: Sequence[str]) -> str:
    """What a closed list writes of the ``names`` checked in it: what its field holds, beside its icon if any. Qt
    cuts there a text too long in the middle of a letter, with nothing to tell there is more."""
    width = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                         QStyle.SubControl.SC_ComboBoxEditField, combo).width() - 2
    if not option.currentIcon.isNull():
        width -= option.iconSize.width() + 4  # as QCommonStyle draws the label of a combo box
    return fitted_names(names, width, option.fontMetrics)


def paint_closed(combo: Any, names: Sequence[str]) -> None:
    """A closed list drawn as Qt does, but for its ``names``: see ``closed_text``."""
    painter = QStylePainter(combo)
    painter.setPen(combo.palette().color(QPalette.ColorRole.Text))
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    option.currentText = closed_text(combo, option, names)
    painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
    painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class _Popup(QFrame):
    """What the field opens. It closes on a click elsewhere, with Escape, F4 and the field itself."""

    def __init__(self, field: "CheckField") -> None:
        super().__init__(field, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self._field = field
        self.setObjectName("frame_check_popup")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # its corners are round
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(9, 8, 9, 8)
        self.column.setSpacing(6)
        self.foot = QWidget(self)
        self.foot.setObjectName("widget_check_popup_foot")
        row = QHBoxLayout(self.foot)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.buttons = []
        for text, on in ((QCoreApplication.translate("AgentWidgets", "All"), True),
                         (QCoreApplication.translate("AgentWidgets", "None"), False)):
            button = KeyedButton(text, self.foot)
            button.setObjectName("pushButton_agent_widget_tick")  # the small button of the widgets (mockup.qss)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, on=on: self._field.all_wanted.emit(on))
            row.addWidget(button)
            self.buttons.append(button)
        row.addStretch(1)
        self.column.addWidget(self.foot)

    def place(self) -> None:
        """Under the field and as wide; over it when there is more room there, and never out of the screen."""
        from .bubble_menu import screen_area
        field = self._field
        top = field.mapToGlobal(QPoint(0, 0))
        area = screen_area(top) or QRect(top, QSize(10000, 10000))
        self.layout().activate()
        hint = self.sizeHint()
        width = min(max(field.width(), hint.width()), area.width())
        under, over = area.bottom() - (top.y() + field.height() + NEAR), top.y() - NEAR - area.top()
        below = hint.height() <= under or under >= over
        height = min(hint.height(), max(60, under if below else over))
        x = min(max(top.x(), area.left()), area.right() + 1 - width)
        self.setGeometry(x, top.y() + field.height() + NEAR if below else top.y() - NEAR - height, width, height)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        """Qt paints no background, of a style sheet or not, in a window that lets the screen through."""
        from ..styles.mockup_design import plugin_is_dark, tokens
        colors = tokens(plugin_is_dark(self._field))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(colors["fm_field_hover"]), 1))
        painter.setBrush(QColor(colors["fm_field"]))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        painter.end()

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if not self.rect().contains(event.pos()):  # on the field: it closes, and is not opened again by this click
            at = self._field.mapFromGlobal(self.mapToGlobal(event.pos()))
            self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay, self._field.rect().contains(at))
        super().mousePressEvent(event)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F4) or (
                event.key() == Qt.Key.Key_Up and event.modifiers() & Qt.KeyboardModifier.AltModifier):
            self.hide()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # of the search: it is no answer to a dialog
            event.accept()
            return
        if event.key() == Qt.Key.Key_Down and isinstance(self.focusWidget(), QLineEdit):
            self.focusNextChild()  # from the search to what it found
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event: Any) -> bool:
        try:
            if event.type() == QEvent.Type.LayoutRequest and self.isVisible():
                self.place()  # a layer came or went: as high as its list
            return super().event(event)
        except RuntimeError:  # freed by Python with an event still to come: raised here, it ends QGIS under PyQt5
            return False

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().hideEvent(event)
        try:
            self._field.update()
            self._field.closed.emit()
        except RuntimeError:  # the dock is being deleted with its list open
            pass


class CheckField(QComboBox):
    """A combo box without rows of its own. ``all_wanted(bool)``: the buttons « All » and « None » of its popup."""

    all_wanted = pyqtSignal(bool)
    opening = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, parent: Any, name: str, label: str) -> None:
        super().__init__(parent)
        self._names: Sequence[str] = ()
        self._lines: Sequence[str] = ()
        self._in_use = True
        self._nothing = ""
        self._dots: Sequence[Optional[str]] = ()
        self._content: Any = None
        self._focus: Any = None
        self.setObjectName(name)
        self.setAccessibleName(label)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # not the wheel: it scrolls the panel
        self.popup = _Popup(self)

    # --- what it opens ------------------------------------------------------------------------

    def set_content(self, content: Any, focus: Any = None) -> None:
        """``focus``: the part of it the keyboard goes to when it opens."""
        self._content, self._focus = content, focus
        self.popup.column.insertWidget(0, content, 1)
        content.show()

    def holds(self, content: Any) -> bool:
        return content is not None and self._content is content and content.parentWidget() is self.popup

    def let_go(self) -> None:
        """What it opened goes back to another layout: the caller puts it there."""
        self.popup.hide()
        if self._content is not None:
            try:
                self.popup.column.removeWidget(self._content)
            except RuntimeError:
                pass  # the dock threw it away to make another one
        self._content = self._focus = None

    def showPopup(self) -> None:  # noqa: N802 - Qt name
        if self._content is None or self.popup.isVisible():
            return
        self.opening.emit()
        self.popup.place()
        self.popup.show()
        (self._focus or self._content).setFocus(Qt.FocusReason.PopupFocusReason)
        self.update()

    def hidePopup(self) -> None:  # noqa: N802 - Qt name
        self.popup.hide()
        super().hidePopup()

    # --- what it says -------------------------------------------------------------------------

    def name_fields(self, name: str) -> None:
        """What a screen reader calls it, and the buttons of what it opens."""
        self.setAccessibleName(name)
        for button in self.popup.buttons:
            button.setAccessibleName(names_joined(button.text(), name))

    def names(self) -> list:
        return list(self._names)

    def set_names(self, names: Sequence[str], lines: Sequence[str] = (), in_use: bool = True,
                  dots: Sequence[Optional[str]] = (), nothing: str = "") -> None:
        """``lines``: each of them with more words, for the tooltip. ``in_use`` False: drawn pale, they do not count.
        ``dots``: the colour of each on the map. ``nothing``: said without a name, in place of « Nothing chosen »."""
        names, lines, dots = tuple(names), tuple(lines) or tuple(names), tuple(dots)
        if (names, lines, in_use, dots, nothing) == (self._names, self._lines, self._in_use, self._dots, self._nothing):
            return
        self._names, self._lines, self._in_use, self._nothing = names, lines, in_use, nothing
        self._dots = dots if len(dots) == len(names) and any(dots) else ()
        self.setToolTip(tooltip_lines(lines))
        self.setAccessibleDescription(", ".join((names or lines)[:TOOLTIP_LINES]))
        self.update()

    def text(self, width: Optional[int] = None) -> str:
        """What is written in ``width`` px (by default, those of the field)."""
        if width is None:
            width = self._text_rect().width()
        if not self._names:
            said = self.fontMetrics().elidedText(self._nothing, Qt.TextElideMode.ElideRight, width)
            return said or _tr("Nothing chosen")
        return fitted_names(self._names, width, self.fontMetrics(), DOT + DOT_GAP if self._dots else 0)

    def _option(self) -> QStyleOptionComboBox:
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = ""
        if self.popup.isVisible():
            option.state |= QStyle.StateFlag.State_HasFocus
        return option

    def _text_rect(self) -> QRect:
        return self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, self._option(),
                                           QStyle.SubControl.SC_ComboBoxEditField, self).adjusted(1, 0, -1, 0)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        from ..styles.mockup_design import plugin_is_dark, tokens
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, self._option())
        rect = self._text_rect()
        colors = tokens(plugin_is_dark(self))
        painter.setPen(QColor(colors["fm_text_disabled" if not self.isEnabled() else
                                     "fm_text" if self._names and self._in_use else "fm_text_muted"]))
        painter.setFont(self.font())
        text = self.text(rect.width())
        if self._dots:
            self._paint_dots(painter, rect, text)
        else:
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)

    def _paint_dots(self, painter: Any, rect: QRect, text: str) -> None:
        """Each name after its colour. ``text`` is cut as a whole when its only name is too long."""
        metrics, pen = self.fontMetrics(), painter.pen()
        count, whole = shown_names(self._names, rect.width(), metrics.horizontalAdvance, DOT + DOT_GAP)
        tail = whole[len(", ".join(self._names[:count])):]
        parts = [text] if count == 1 else [name + (", " if at < count - 1 else tail)
                                           for at, name in enumerate(self._names[:count])]
        left = rect.x()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for part, color in zip(parts, self._dots):
            if color:
                painter.setPen(QPen(QColor(color).darker(130), 1))
                painter.setBrush(QColor(color))
                painter.drawEllipse(QRectF(left + 0.5, rect.center().y() - DOT / 2 + 1, DOT - 1, DOT - 1))
            left += DOT + DOT_GAP
            painter.setPen(pen)
            painter.drawText(QRect(left, rect.y(), max(0, rect.right() - left + 1), rect.height()),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), part)
            left += metrics.horizontalAdvance(part)

    # --- the mouse and the keyboard -----------------------------------------------------------

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.key() in OPENS and not event.isAutoRepeat():
            self.showPopup()
            event.accept()
            return
        event.ignore()  # it has no row for a letter to find

    def wheelEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        event.ignore()
