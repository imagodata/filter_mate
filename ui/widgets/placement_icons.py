# -*- coding: utf-8 -*-
"""The drawn thumbnails of where a panel opens, in « Placement ▸ » and in the page « + ».

Lot 3 of the proposal of 21/12/2026 (docs/superpowers/specs/2026-12-21-panneaux-roles-tableau-de-bord-widgets-design.md,
§ 2): the forms the page « + » offered as words only are drawn, the same in the menu of a panel, to change them
afterwards. Each one is the dock seen small: one block on its whole height (alone), the panel above with FILTERING
under it, the two halves of a duo, the two halves chosen separately (a dashed line between them), the panels window
with its tiles. Drawn with ``QPainter`` in the colours of the dock (``mockup_design.tokens``), light or dark; no file.
"""
from __future__ import annotations

from typing import Callable, Dict

from qgis.PyQt.QtCore import QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from ...core.modules import ready_duos, roles
from ..styles.mockup_design import tokens

APART = ready_duos.APART  # the halves chosen separately: a form of the page « + » only
WIDTH, HEIGHT = 28, 22
SIZE = QSize(WIDTH, HEIGHT)
RATIO = 2.0  # drawn twice as fine: sharp on a screen of high density, scaled down elsewhere
# The forms of the page « + » (core/modules/ready_duos.py) as the placements they make
FORMS: Dict[str, str] = {ready_duos.SINGLE: roles.ALONE, ready_duos.ABOVE: roles.ABOVE, ready_duos.DUO: roles.DUO,
                         ready_duos.APART: APART, ready_duos.DASHBOARD: roles.WINDOW}
KEYS = (roles.ALONE, roles.ABOVE, roles.DUO, APART, roles.WINDOW)


def _colours(dark: bool) -> Dict[str, QColor]:
    found = tokens(dark)
    return {"edge": QColor(found["fm_group_border"]), "panel": QColor(found["fm_accent"]),
            "other": QColor(found["fm_text_muted"]), "ground": QColor(found["fm_bg"])}


def pixmap(key: str, dark: bool = False) -> QPixmap:
    """The thumbnail of ``key`` (one of ``KEYS``), ``SIZE`` on the screen.

    Raises:
        KeyError: A key that has no drawing.
    """
    if key not in KEYS:
        raise KeyError(key)
    return thumbnail(lambda painter, colours: _draw(painter, key, colours), dark)


def thumbnail(draw: Callable[[QPainter, Dict[str, QColor]], None], dark: bool = False, framed: bool = True) -> QPixmap:
    """A thumbnail of ``SIZE`` in the colours of the dock, what ``draw`` puts in it; ``framed``: the dock around it.
    The layouts of the panel are drawn with it too (ui/widgets/layout_icons.py)."""
    colours = _colours(dark)
    picture = QPixmap(int(WIDTH * RATIO), int(HEIGHT * RATIO))
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(RATIO, RATIO)
        if framed:
            painter.setPen(QPen(colours["edge"], 1.0))
            painter.setBrush(colours["ground"])
            painter.drawRoundedRect(QRectF(0.5, 0.5, WIDTH - 1, HEIGHT - 1), 3, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        draw(painter, colours)
    finally:
        painter.end()
    picture.setDevicePixelRatio(RATIO)
    return picture


def block(painter: QPainter, rect: QRectF, colour: QColor, alpha: int = 255) -> None:
    colour = QColor(colour)
    colour.setAlpha(alpha)
    painter.setBrush(colour)
    painter.drawRoundedRect(rect, 1.5, 1.5)


def _draw(painter: QPainter, key: str, colours: Dict[str, QColor]) -> None:
    panel, other = colours["panel"], colours["other"]
    if key == roles.ALONE:  # the panel on the whole height
        block(painter, QRectF(3, 3, WIDTH - 6, HEIGHT - 6), panel)
    elif key == roles.ABOVE:  # the panel, FILTERING under it
        block(painter, QRectF(3, 3, WIDTH - 6, 8), panel)
        block(painter, QRectF(3, 13, WIDTH - 6, HEIGHT - 16), other, 150)
    elif key == roles.DUO:  # two panels that open together
        block(painter, QRectF(3, 3, WIDTH - 6, 8), panel)
        block(painter, QRectF(3, 13, WIDTH - 6, HEIGHT - 16), panel, 140)
    elif key == APART:  # two halves, each chosen on its own
        block(painter, QRectF(3, 3, WIDTH - 6, 7), panel)
        block(painter, QRectF(3, 14, WIDTH - 6, HEIGHT - 17), panel, 140)
        pen = QPen(colours["edge"], 1.0)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawLine(3, 12, WIDTH - 3, 12)
        painter.setPen(Qt.PenStyle.NoPen)
    else:  # the panels window: its title, its tiles
        block(painter, QRectF(3, 3, WIDTH - 6, 2.5), other, 150)
        half = (WIDTH - 8) / 2
        for column in range(2):
            for line in range(2):
                block(painter, QRectF(3 + column * (half + 2), 7.5 + line * 6, half, 4.5), panel,
                       255 if (column + line) % 2 == 0 else 140)


def icon(key: str, dark: bool = False) -> QIcon:
    """``pixmap`` as an icon, for a menu entry or a button."""
    return QIcon(pixmap(key, dark))
