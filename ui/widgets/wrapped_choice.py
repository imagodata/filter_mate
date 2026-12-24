# -*- coding: utf-8 -*-
"""A check box and a radio button whose text goes to the next line.

Qt writes the text of a check box on one line and cuts it flat where the widget ends: « Conserver l'historique des
filtres dans le p », « Tableau de bord : sur la page de la fenêtre des pannea » were read in a dock of 327 px (audit
of 23/12/2026, A5 and B4). A sentence of another language is longer still. Here the box stays a ``QCheckBox`` or a
``QRadioButton`` (its text, its group, its signals, its style sheet): only how it is drawn and how high it asks to
be change. The mark stands on the first line; the text wraps under itself, beside the mark.

The width is never asked by the text: the box takes what its column gives, as a label that wraps does.
"""
from typing import Any

from qgis.PyQt.QtCore import QPoint, QRect, QSize, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QCheckBox, QRadioButton, QSizePolicy, QStyle, QStyleOptionButton, QStyleOptionFocusRect, QStylePainter,
)

LEAST_WORDS = 8  # characters: the narrowest text a box asks for, beside its mark
ICON_GAP = 4  # px between the icon of a box and its text, as Qt leaves it
TALL = 100000  # px: taller than any text, to measure one


def _int(flag: Any) -> int:
    """A flag of Qt as the number ``drawText`` takes: PyQt6 does not mix the alignment and the text flags."""
    return int(getattr(flag, "value", flag))


FLAGS = (_int(Qt.AlignmentFlag.AlignLeft) | _int(Qt.AlignmentFlag.AlignTop) | _int(Qt.TextFlag.TextWordWrap)
         | _int(Qt.TextFlag.TextShowMnemonic))


class _Wrapped:
    """What a wrapped check box and a wrapped radio button share. The class of Qt comes second in their bases."""

    CONTROL = None  # the element the style draws: the mark, and nothing of the text once it is taken out
    MARK = None  # where the style puts the mark
    CONTENTS = None  # where the style starts the text

    def _wrap(self) -> None:
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _option(self) -> QStyleOptionButton:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return option

    def _one_line(self) -> int:
        """The height Qt gives the box when its text holds on one line: a short text looks as it did."""
        return super().sizeHint().height()

    def _first_line(self, option: QStyleOptionButton, width: int) -> QRect:
        """The first line of the box: the mark is drawn in it, in the middle of its height."""
        height = max(self.fontMetrics().height(),
                     self.style().subElementRect(self.MARK, option, self).height())
        return QRect(0, max(0, (self._one_line() - height) // 2), max(1, width), height)

    def _text_left(self, option: QStyleOptionButton, width: int) -> int:
        """Where the text starts: after the mark, and after the icon when the box has one."""
        probe = QStyleOptionButton(option)
        probe.rect = self._first_line(option, width)
        left = self.style().subElementRect(self.CONTENTS, probe, self).left()
        if not option.icon.isNull():
            left += option.iconSize.width() + ICON_GAP
        return left

    def _text_rect(self, option: QStyleOptionButton, width: int) -> QRect:
        left = min(self._text_left(option, width), max(0, width - 1))
        first = self._first_line(option, width)
        metrics = self.fontMetrics()
        room = QRect(0, 0, max(1, width - left), TALL)
        height = metrics.boundingRect(room, FLAGS, option.text).height() if option.text else metrics.height()
        return QRect(left, first.top() + max(0, (first.height() - metrics.height()) // 2), room.width(), height)

    # --- what a layout asks -------------------------------------------------------------------------------------

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt
        option = self._option()
        text = self._text_rect(option, width)
        more = max(0, text.height() - self.fontMetrics().height())  # the lines after the first one
        return self._one_line() + more

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        """As wide as its text on one line, as Qt says it: the layout gives less and the text wraps."""
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        option = self._option()
        least = self._text_left(option, TALL) + self.fontMetrics().averageCharWidth() * LEAST_WORDS
        return QSize(min(least, super().sizeHint().width()), self._one_line())

    def hitButton(self, position: QPoint) -> bool:  # noqa: N802 - Qt
        """The whole box is clicked: Qt only takes its mark and one line of text."""
        return self.rect().contains(position)

    # --- how it is drawn ----------------------------------------------------------------------------------------

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt
        painter = QStylePainter(self)
        option = self._option()
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        mark = QStyleOptionButton(option)  # the mark alone, on the first line, as the style and the sheet draw it
        mark.text = ""
        mark.icon = QIcon()
        mark.rect = self._first_line(option, self.width())
        mark.state = option.state & ~QStyle.StateFlag.State_HasFocus
        painter.drawControl(self.CONTROL, mark)
        text = self._text_rect(option, self.width())
        if not option.icon.isNull():
            size = option.iconSize
            at = QRect(text.left() - size.width() - ICON_GAP,
                       mark.rect.top() + (mark.rect.height() - size.height()) // 2, size.width(), size.height())
            option.icon.paint(painter, at, Qt.AlignmentFlag.AlignCenter,
                              QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled)
        if option.text:
            self.style().drawItemText(painter, text, FLAGS, option.palette, self.isEnabled(), option.text,
                                      self.foregroundRole())
        if focused and option.state & QStyle.StateFlag.State_KeyboardFocusChange:
            ring = QStyleOptionFocusRect()
            ring.initFrom(self)
            ring.rect = text.adjusted(-2, -1, 2, 1).intersected(self.rect())
            painter.drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect, ring)


class WrappedCheckBox(_Wrapped, QCheckBox):
    """A check box whose text wraps (``_Wrapped``)."""

    CONTROL = QStyle.ControlElement.CE_CheckBox
    MARK = QStyle.SubElement.SE_CheckBoxIndicator
    CONTENTS = QStyle.SubElement.SE_CheckBoxContents

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self._wrap()


class WrappedRadioButton(_Wrapped, QRadioButton):
    """A radio button whose text wraps (``_Wrapped``)."""

    CONTROL = QStyle.ControlElement.CE_RadioButton
    MARK = QStyle.SubElement.SE_RadioButtonIndicator
    CONTENTS = QStyle.SubElement.SE_RadioButtonContents

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self._wrap()
