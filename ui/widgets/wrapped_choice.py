# -*- coding: utf-8 -*-
"""A check box and a radio button whose text goes to the next line.

Qt writes the text of a check box on one line and cuts it flat where the widget ends: « Conserver l'historique des
filtres dans le p », « Tableau de bord : sur la page de la fenêtre des pannea » were read in a dock of 327 px (audit
of 23/12/2026, A5 and B4). A sentence of another language is longer still. Here the box stays a ``QCheckBox`` or a
``QRadioButton`` (its text, its group, its signals, its style sheet): only how it is drawn and how high it asks to
be change. The mark stands on the first line; the text wraps under itself, beside the mark.

The width is never asked by the text: the box takes what its column gives, as a label that wraps does. Where the
language is written from the right (Arabic), the mark stands on the right and the text beside it, on its left.
"""
from typing import Any, Tuple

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


WRAP = _int(Qt.AlignmentFlag.AlignTop) | _int(Qt.TextFlag.TextWordWrap) | _int(Qt.TextFlag.TextShowMnemonic)
FLAGS = WRAP | _int(Qt.AlignmentFlag.AlignLeft)  # from the left; ``_flags`` for the side of a box


def _from_the_right(option: QStyleOptionButton) -> bool:
    return option.direction == Qt.LayoutDirection.RightToLeft


def _flags(option: QStyleOptionButton) -> int:
    """The text against its mark: from the right where the language is written from the right, as Qt draws a box."""
    return WRAP | _int(Qt.AlignmentFlag.AlignRight if _from_the_right(option) else Qt.AlignmentFlag.AlignLeft)


def _option(box: Any) -> QStyleOptionButton:
    option = QStyleOptionButton()
    box.initStyleOption(option)
    return option


def _one_line(box: Any) -> int:
    """The height Qt gives the box when its text holds on one line: a short text looks as it did. Worked out as
    ``QCheckBox.sizeHint`` does, for one line: the hint of Qt counts the lines of a text that holds a line break,
    which the lines after the first one count already (``_height_for_width``)."""
    option = _option(box)
    height = box.style().itemTextRect(box.fontMetrics(), QRect(), _int(Qt.TextFlag.TextShowMnemonic), False,
                                      "x").height()
    if not option.icon.isNull():
        height = max(height, option.iconSize.height())
    return box.style().sizeFromContents(box.CONTENTS_TYPE, option, QSize(0, height), box).height()


def _first_line(box: Any, option: QStyleOptionButton, width: int) -> QRect:
    """The first line of the box: the mark is drawn in it, in the middle of its height."""
    height = max(box.fontMetrics().height(), box.style().subElementRect(box.MARK, option, box).height())
    return QRect(0, max(0, (_one_line(box) - height) // 2), max(1, width), height)


def _beside(box: Any, option: QStyleOptionButton) -> int:
    """What the mark, and the icon when the box has one, take of its width."""
    probe = QStyleOptionButton(option)
    probe.direction = Qt.LayoutDirection.LeftToRight  # measured from the left: the same width on the other side
    probe.rect = _first_line(box, option, TALL)
    taken = box.style().subElementRect(box.CONTENTS, probe, box).left()
    if not option.icon.isNull():
        taken += option.iconSize.width() + ICON_GAP
    return taken


def _text_span(box: Any, option: QStyleOptionButton, width: int) -> Tuple[int, int]:
    """Where the text starts and how wide it may be: beside the mark and the icon, which stand on the side the
    language is written from (the style mirrors them, the text must leave them their room)."""
    taken = min(_beside(box, option), max(0, width - 1))
    room = max(1, width - taken)
    return (0 if _from_the_right(option) else taken), room


def _text_rect(box: Any, option: QStyleOptionButton, width: int) -> QRect:
    left, wide = _text_span(box, option, width)
    first = _first_line(box, option, width)
    metrics = box.fontMetrics()
    room = QRect(0, 0, wide, TALL)
    height = metrics.boundingRect(room, FLAGS, option.text).height() if option.text else metrics.height()
    return QRect(left, first.top() + max(0, (first.height() - metrics.height()) // 2), wide, height)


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
    least = _beside(box, _option(box)) + box.fontMetrics().averageCharWidth() * LEAST_WORDS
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
        beside = text.right() + 1 + ICON_GAP if _from_the_right(option) else text.left() - size.width() - ICON_GAP
        at = QRect(beside, mark.rect.top() + (mark.rect.height() - size.height()) // 2, size.width(), size.height())
        option.icon.paint(painter, at, Qt.AlignmentFlag.AlignCenter,
                          QIcon.Mode.Normal if box.isEnabled() else QIcon.Mode.Disabled)
    if option.text:
        box.style().drawItemText(painter, text, _flags(option), option.palette, box.isEnabled(), option.text,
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
    CONTENTS_TYPE = QStyle.ContentsType.CT_CheckBox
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
    CONTENTS_TYPE = QStyle.ContentsType.CT_RadioButton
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
