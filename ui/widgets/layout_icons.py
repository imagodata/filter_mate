# -*- coding: utf-8 -*-
"""The drawn thumbnails of the layouts of the panel: Classic, Hybrid, Separate panels (core/domain/layout_presets.py).

The page « + » and the menu « Placement ▸ » draw where a panel opens (ui/widgets/placement_icons.py); the layout, chosen
by its name only, said nothing to who had never seen the two others (audit of 23/12/2026, A5 and A7). The same small
dock, in the same colours: two sections with one bar of buttons under them (Classic), each with its own buttons in its
margin (Hybrid), the dock with a panel of its own under it, tabs at its top (Separate panels).
Their names and what each one is: ``words``, in ui/layout/layout_preset.py.
"""
from __future__ import annotations

from typing import Dict

from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap

from ...core.domain.layout_presets import CLASSIC, HYBRID, PANELS
from . import placement_icons as base

KEYS = (CLASSIC, HYBRID, PANELS)
SIZE = base.SIZE
WIDTH, HEIGHT = base.WIDTH, base.HEIGHT
_FAINT, _SOFT = 90, 150  # the sections, behind the buttons the layouts differ by


def pixmap(key: str, dark: bool = False) -> QPixmap:
    """The thumbnail of the layout ``key`` (one of ``KEYS``), ``SIZE`` on the screen.

    Raises:
        KeyError: A key that has no drawing (``custom``: a layout of the user's own is none of the three).
    """
    if key not in KEYS:
        raise KeyError(key)
    return base.thumbnail(lambda painter, colours: _draw(painter, key, colours), dark, framed=key != PANELS)


def icon(key: str, dark: bool = False) -> QIcon:
    """``pixmap`` as an icon, for a menu entry or a choice; it keeps its colours where the choice is greyed (the card
    of the setup once answered)."""
    return QIcon(pixmap(key, dark))


def _buttons(painter: QPainter, at: QRectF, count: int, colour: QColor, across: bool) -> None:
    """``count`` small buttons in a row (``across``) or one under the other, from the corner of ``at``."""
    for index in range(count):
        step = index * 4
        base.block(painter, QRectF(at.x() + (step if across else 0), at.y() + (0 if across else step), 2.5, 2.5),
                   colour)


def _draw(painter: QPainter, key: str, colours: Dict[str, QColor]) -> None:
    panel, other = colours["panel"], colours["other"]
    if key == CLASSIC:  # two sections, one bar of buttons under them
        base.block(painter, QRectF(3, 3, WIDTH - 6, 5.5), other, _FAINT)
        base.block(painter, QRectF(3, 10, WIDTH - 6, 5), other, _FAINT)
        _buttons(painter, QRectF(5, 16.5, 0, 0), 5, panel, across=True)
    elif key == HYBRID:  # each section with its buttons in its margin
        for top in (3, 12):
            _buttons(painter, QRectF(3, top, 0, 0), 2, panel, across=False)
            base.block(painter, QRectF(8, top, WIDTH - 11, 7), other, _FAINT)
    else:  # the dock, and under it a panel of its own with its tabs
        for top, height in ((0.5, 8), (10.5, 11)):
            painter.setPen(colours["edge"])
            painter.setBrush(colours["ground"])
            painter.drawRoundedRect(QRectF(0.5, top, WIDTH - 1, height), 2, 2)
            painter.setPen(Qt.PenStyle.NoPen)
        base.block(painter, QRectF(3, 2.5, WIDTH - 6, 4), other, _SOFT)
        for index in range(3):
            base.block(painter, QRectF(3 + index * 6, 12.5, 4.5, 2.5), panel, 255 if index == 0 else _SOFT)
        base.block(painter, QRectF(3, 16.5, WIDTH - 6, 3), other, _FAINT)
