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


def _option(box: Any) -> QStyleOptionButton:
    option = QStyleOptionButton()
    box.initStyleOption(option)
    return option


def _one_line(box: Any) -> int:
    """The height Qt gives the box when its text holds on one line: a short text looks as it did."""
    return box.QT.sizeHint(box).height()


def _first_line(box: Any, option: QStyleOptionButton, width: int) -> QRect:
    """The first line of the box: the mark is drawn in it, in the middle of its height."""
    height = max(box.fontMetrics().height(), box.style().subElementRect(box.MARK, option, box).height())
    return QRect(0, max(0, (_one_line(box) - height) // 2), max(1, width), height)


def _text_left(box: Any, option: QStyleOptionButton, width: int) -> int:
    """Where the text starts: after the mark, and after the icon when the box has one."""
    probe = QStyleOptionButton(option)
    probe.rect = _first_line(box, option, width)
    left = box.style().subElementRect(box.CONTENTS, probe, box).left()
    if not option.icon.isNull():
        left += option.iconSize.width() + ICON_GAP
    return left


def _text_rect(box: Any, option: QStyleOptionButton, width: int) -> QRect:
    left = min(_text_left(box, option, width), max(0, width - 1))
    first = _first_line(box, option, width)
    metrics = box.fontMetrics()
    room = QRect(0, 0, max(1, width - left), TALL)
    height = metrics.boundingRect(room, FLAGS, option.text).height() if option.text else metrics.height()
    return QRect(left, first.top() + max(0, (first.height() - metrics.height()) // 2), room.width(), height)


def _wrap(box: Any) -> None:
    """The box takes the width its column gives and asks for the height its text needs there."""
    policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    policy.setHeightForWidth(True)
    box.setSizePolicy(policy)


# --- what a layout asks -----------------------------------------------------------------------------------------

def _has_height_for_width(_box: Any) -> bool:
    return True


def _height_for_width(box: Any, width: int) -> int:
    text = _text_rect(box, _option(box), width)
    more = max(0, text.height() - box.fontMetrics().height())  # the lines after the first one
    return _one_line(box) + more


def _minimum_size_hint(box: Any) -> QSize:
    """A few words beside its mark: the width is never asked by the text, the column decides."""
    least = _text_left(box, _option(box), TALL) + box.fontMetrics().averageCharWidth() * LEAST_WORDS
    return QSize(min(least, box.QT.sizeHint(box).width()), _one_line(box))


def _hit_button(box: Any, position: QPoint) -> bool:
    """The whole box is clicked: Qt only takes its mark and one line of text."""
    return box.rect().contains(position)


# --- how it is drawn --------------------------------------------------------------------------------------------

def _paint(box: Any, _event: Any) -> None:
    painter = QStylePainter(box)
    option = _option(box)
    focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
    mark = QStyleOptionButton(option)  # the mark alone, on the first line, as the style and the sheet draw it
    mark.text = ""
    mark.icon = QIcon()
    mark.rect = _first_line(box, option, box.width())
    mark.state = option.state & ~QStyle.StateFlag.State_HasFocus
    painter.drawControl(box.CONTROL, mark)
    text = _text_rect(box, option, box.width())
    if not option.icon.isNull():
        size = option.iconSize
        at = QRect(text.left() - size.width() - ICON_GAP,
                   mark.rect.top() + (mark.rect.height() - size.height()) // 2, size.width(), size.height())
        option.icon.paint(painter, at, Qt.AlignmentFlag.AlignCenter,
                          QIcon.Mode.Normal if box.isEnabled() else QIcon.Mode.Disabled)
    if option.text:
        box.style().drawItemText(painter, text, FLAGS, option.palette, box.isEnabled(), option.text,
                                 box.foregroundRole())
    if focused and option.state & QStyle.StateFlag.State_KeyboardFocusChange:
        ring = QStyleOptionFocusRect()
        ring.initFrom(box)
        ring.rect = text.adjusted(-2, -1, 2, 1).intersected(box.rect())
        painter.drawPrimitive(QStyle.PrimitiveElement.PE_FrameFocusRect, ring)


# One base each, the class of Qt: a mixin beside it does not load where the widgets of Qt are stand-ins (the unit
# tests of the controllers), their class and a plain one having no common metaclass.

class WrappedCheckBox(QCheckBox):
    """A check box whose text wraps (see the head of this file)."""

    QT = QCheckBox
    CONTROL = QStyle.ControlElement.CE_CheckBox
    MARK = QStyle.SubElement.SE_CheckBoxIndicator
    CONTENTS = QStyle.SubElement.SE_CheckBoxContents

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        _wrap(self)

    hasHeightForWidth = _has_height_for_width  # noqa: N815 - Qt
    heightForWidth = _height_for_width  # noqa: N815 - Qt
    minimumSizeHint = _minimum_size_hint  # noqa: N815 - Qt
    hitButton = _hit_button  # noqa: N815 - Qt
    paintEvent = _paint  # noqa: N815 - Qt


class WrappedRadioButton(QRadioButton):
    """A radio button whose text wraps (see the head of this file)."""

    QT = QRadioButton
    CONTROL = QStyle.ControlElement.CE_RadioButton
    MARK = QStyle.SubElement.SE_RadioButtonIndicator
    CONTENTS = QStyle.SubElement.SE_RadioButtonContents

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        _wrap(self)

    hasHeightForWidth = _has_height_for_width  # noqa: N815 - Qt
    heightForWidth = _height_for_width  # noqa: N815 - Qt
    minimumSizeHint = _minimum_size_hint  # noqa: N815 - Qt
    hitButton = _hit_button  # noqa: N815 - Qt
    paintEvent = _paint  # noqa: N815 - Qt
