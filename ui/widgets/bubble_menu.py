# -*- coding: utf-8 -*-
"""The menus of FilterMate drawn as speech bubbles (the AGENT panel first, 5.1.4; then the rest of the dock).

A ``QMenu`` keeps its keyboard, its tooltips and its actions; only its frame changes: rounded, a soft shadow, and,
for a menu opened from a button, a tail toward that button (above the menu when it hangs under the button, below it
when it opens above). Submenus get the same bubble without a tail, also those a menu makes each time it opens.

* ``bubble(menu, anchor)`` dresses any existing menu: ``anchor`` the button that opens it, or ``CURSOR`` for a menu
  opened at the pointer (a right click), whose tail points at the pointer; without a palette the colors are those of
  the plugin theme of the dock that holds it, read each time it opens.
* ``BubbleMenu`` is the menu of the agent's mark: it places itself with ``open_from`` and has a header that says
  what the agent does now. The header is painted, not an action, so ``actions()`` stays the list of what a click does.

The look is a ``_Look`` object, child of the menu, that paints the bubble under the rows (an event filter on the
paint event) and points the tail when the menu shows. A menu opened from a button keeps a band as tall as the tail
above and below its rows, transparent on the side the tail is not: the tail can change side when the menu shows,
where its size and its rows are already laid out.
"""
from __future__ import annotations

from typing import Dict, Optional

from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt
from qgis.PyQt.QtGui import (
    QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen, QPolygonF,
)
from qgis.PyQt.QtWidgets import QMenu, QStyle, QWidget

from ..styles.mockup_design import plugin_is_dark, tokens

SHADOW = 8  # px around the bubble, for its shadow
TAIL = 8  # px: the height of the tail
TAIL_HALF = 7  # px: half the width of the tail at its base
RADIUS = 12
SUB_RADIUS = 10  # a submenu, without a tail
NEAR = SHADOW + TAIL + 4  # px: a menu this close to the pointer was opened at the pointer
INSET = 6  # px between the bubble and the rows
HEADER_FONT = 11
LOOK_NAME = "fm_bubble_look"
CURSOR = "cursor"  # the anchor of a menu opened at the pointer


def screen_area(point: QPoint) -> Optional[QRect]:
    """The usable rectangle of the screen ``point`` is on; None when Qt knows no screen. Not ``QWidget.screen()``,
    which QGIS 3.22 on Qt 5.12 does not have."""
    screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else None


def look_of(menu: QMenu) -> Optional["_Look"]:
    """The bubble look of ``menu``, None when it has none (its own child, not one of a submenu)."""
    return next((child for child in menu.children() if isinstance(child, _Look)), None)


def bubble(menu: QMenu, anchor=None, palette: Optional[Dict[str, str]] = None) -> Optional["_Look"]:
    """Draw ``menu`` as a bubble, with a tail toward ``anchor`` (the button that opens it, or ``CURSOR``) when given.
    Without ``palette`` the colors follow the plugin theme of the dock, read when the menu opens. Again on a menu
    already dressed, it only takes the colors of ``palette``."""
    try:
        look = look_of(menu)
        if look is None:
            look = _Look(menu, anchor, palette)
        elif palette is not None:
            look.set_palette(palette)
            look.follows_theme = False  # colors given: the panel's own (the agent's accent), not the dock's theme
        return look
    except Exception:  # noqa: BLE001 - a look is never worth a menu that does not open: it stays a plain menu
        import logging
        logging.getLogger(__name__).debug("Bubble menu: not dressed", exc_info=True)
        return None


class _Look(QObject):
    """The frame of one menu: its margins, its sheet, its painting and its tail."""

    def __init__(self, menu: QMenu, anchor=None, palette: Optional[Dict[str, str]] = None,
                 tail: Optional[bool] = None) -> None:
        super().__init__(menu)
        self.setObjectName(LOOK_NAME)
        self.menu = menu
        self.anchor = anchor
        self.has_tail = anchor is not None if tail is None else bool(tail)  # a band for it above and below the rows
        self.tail_shown = self.has_tail
        self.tail_up = True  # the bubble hangs under what opened it
        self.tail_x = SHADOW + RADIUS + TAIL_HALF + 2
        self.header = ""
        self.header_color = ""
        self.follows_theme = palette is None  # the colors of the dock's theme, read again when the menu opens
        self.palette: Dict[str, str] = dict(palette or self.theme())
        menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.installEventFilter(self)
        self.apply()

    # --- the frame ------------------------------------------------------------------------------------------------

    def theme(self) -> Dict[str, str]:
        """The tokens of the plugin theme of the dock that holds the menu (its parent, else its button)."""
        holder = self.menu.parentWidget() or (self.anchor if isinstance(self.anchor, QWidget) else None)
        try:
            return tokens(bool(plugin_is_dark(holder))) if holder is not None else tokens(False)
        except Exception:  # noqa: BLE001 - a look is never worth an error: the light theme
            return tokens(False)

    @property
    def radius(self) -> int:
        return RADIUS if self.has_tail or self.header else SUB_RADIUS

    def header_font(self) -> QFont:
        font = QFont(self.menu.font())
        font.setPixelSize(HEADER_FONT)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def header_height(self) -> int:
        return QFontMetrics(self.header_font()).height() + 10 if self.header else 0

    def apply(self) -> None:
        """Margins and sheet. A style sheet pads a menu by its top padding at the bottom as well: the uneven part (the
        header) goes in the contents margins, which the menu honors side by side."""
        band = TAIL if self.has_tail else 0
        self.menu.setContentsMargins(0, SHADOW + band + self.header_height(), 0, SHADOW + band)
        palette = self.palette
        name = self.menu.objectName()
        selector = f"QMenu#{name}" if name else "QMenu"
        self.menu.setStyleSheet(
            f"{selector} {{ background: transparent; border: none; padding: {INSET}px {SHADOW + INSET}px;"
            f" color: {palette['fm_text']}; font-size: 13px; }}"
            f"{selector}::item {{ background: transparent; padding: 7px 24px 7px 14px; margin: 1px 0;"
            f" border-radius: 8px; }}"
            f"{selector}::item:selected {{ background: {palette['fm_active']}; color: {palette['fm_text']}; }}"
            f"{selector}::item:disabled {{ color: {palette['fm_text_disabled']}; }}"
            f"{selector}::separator {{ height: 1px; background: {palette['fm_group_border']}; margin: 4px 10px; }}"
            # A row ticked that has an icon shows it in a frame (the mode in force, the model chosen): a sheet must
            # draw that frame itself.
            f"{selector}::icon:checked {{ background: {palette['fm_active']}; border: 1px solid"
            f" {palette['fm_active_border']}; border-radius: 4px; }}"
        )

    def set_palette(self, palette: Dict[str, str]) -> None:
        if dict(palette) != self.palette:
            self.palette = dict(palette)
            self.apply()
            self.menu.update()

    def set_header(self, text: str, color: str = "") -> None:
        if (text, color) != (self.header, self.header_color):
            self.header, self.header_color = text, color
            self.apply()

    # --- what it reacts to ---------------------------------------------------------------------------------------

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt name
        if watched is self.menu:
            kind = event.type()
            if kind == QEvent.Type.Paint:
                self.paint()  # under the rows, which the menu paints next on a transparent ground
            elif kind == QEvent.Type.Show:
                if self.follows_theme:
                    self.set_palette(self.theme())
                self.dress_submenus()
                if self.anchor is not None:
                    self.point_at(self.anchor)
        return False

    def dress_submenus(self) -> None:
        """The submenus of the rows as bubbles too, with the colors of this one; made now, they are dressed before
        they can show (a menu may make its submenus each time it opens)."""
        for action in self.menu.actions():
            sub = action.menu()
            if sub is not None and sub is not self.menu:
                look = look_of(sub)
                if look is None:
                    look = _Look(sub, None, self.palette)
                else:
                    look.set_palette(self.palette)
                look.follows_theme = False  # the colors of the menu it opens from

    def point_at(self, anchor) -> None:
        """Turn the tail toward ``anchor`` (a widget, or ``CURSOR``: the pointer) from where the menu was put, and
        bring the menu so close that the tail touches it; no tail when the menu is beside it. A tail that would fall
        on a rounded corner moves the menu sideways instead (a menu at the pointer starts at the pointer)."""
        frame = self.menu.geometry()
        try:
            if anchor == CURSOR:
                pointer = QCursor.pos()
                # Opened elsewhere than at the pointer (the Menu key, Shift+F10, a point given to popup): the menu
                # stays where it was put, with no tail. It was brought to the mouse, away from what it is the menu of.
                if not frame.adjusted(-NEAR, -NEAR, NEAR, NEAR).contains(pointer):
                    self.tail_shown = False
                    return
                button = QRect(pointer, QSize(1, 1))
            else:
                button = QRect(anchor.mapToGlobal(QPoint(0, 0)), anchor.size())
        except RuntimeError:  # the anchor went away
            return
        below = frame.top() >= button.bottom() - SHADOW - TAIL
        above = frame.bottom() <= button.top() + SHADOW + TAIL
        lowest = SHADOW + self.radius + TAIL_HALF
        center = button.center().x() - frame.x()
        shift = lowest - center if center < lowest else (frame.width() - lowest) - center if center > frame.width() - lowest else 0
        self.tail_shown = self.has_tail and (below or above) and abs(shift) <= frame.width() // 2
        if not self.tail_shown:
            return
        self.tail_up = below
        self.tail_x = center + shift
        if below:  # the tip at the anchor: the shadow band and the empty tail band are transparent
            y = button.bottom() + 2 - SHADOW
        else:
            y = button.top() - 2 - frame.height() + SHADOW
        x = frame.x() - shift
        area = screen_area(button.center())
        if area is not None and frame.width() - 2 * SHADOW <= area.width():
            # The bubble stays on the screen (its shadow may hang out of it): near an edge the tail leaves the centre
            # of the anchor instead, as far as the rounded corner lets it.
            bounded = max(area.left() - SHADOW, min(x, area.right() + 1 + SHADOW - frame.width()))
            if bounded != x:
                self.tail_x = max(lowest, min(frame.width() - lowest, button.center().x() - bounded))
                x = bounded
        self.menu.move(x, y)

    # --- the drawing ---------------------------------------------------------------------------------------------

    def body(self) -> QRectF:
        band = TAIL if self.has_tail else 0
        return QRectF(self.menu.rect()).adjusted(SHADOW + 0.5, SHADOW + band + 0.5, -SHADOW - 0.5, -SHADOW - band - 0.5)

    def path(self) -> QPainterPath:
        """The outline of the bubble with its tail, in the menu's coordinates."""
        body = self.body()
        outline = QPainterPath()
        outline.addRoundedRect(body, self.radius, self.radius)
        if not self.tail_shown:
            return outline
        x = float(self.tail_x)
        if self.tail_up:
            tip = QPolygonF([QPointF(x - TAIL_HALF, body.top() + 1), QPointF(x, body.top() - TAIL),
                             QPointF(x + TAIL_HALF, body.top() + 1)])
        else:
            tip = QPolygonF([QPointF(x - TAIL_HALF, body.bottom() - 1), QPointF(x, body.bottom() + TAIL),
                             QPointF(x + TAIL_HALF, body.bottom() - 1)])
        tail = QPainterPath()
        tail.addPolygon(tip)
        tail.closeSubpath()
        return outline.united(tail)

    def paint(self) -> None:
        palette = self.palette
        painter = QPainter(self.menu)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outline = self.path()
        dark = QColor(palette['fm_bg']).lightnessF() < 0.5
        painter.save()
        painter.translate(0, 2)
        for width, alpha in ((14, 10), (9, 14), (5, 20), (2, 26)):  # a soft shadow, thicker and fainter outward
            painter.setPen(QPen(QColor(0, 0, 0, alpha * (2 if dark else 1)), width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(outline)
        painter.restore()
        painter.setPen(QPen(QColor(palette['fm_group_border_on' if dark else 'fm_group_border']), 1))
        painter.setBrush(QColor(palette['fm_list'] if dark else palette['fm_group_on']))
        painter.drawPath(outline)
        if self.header:
            self._paint_header(painter)
        painter.end()

    def _paint_header(self, painter: QPainter) -> None:
        palette = self.palette
        top = self.body().top() + INSET - 0.5
        left = SHADOW + INSET + 14
        height = self.header_height()
        font = self.header_font()
        direction = self.menu.layoutDirection()
        # The rows start on the right in a right-to-left language: the dot and the text do too, as they lead them.
        painter.setLayoutDirection(direction)
        painter.setFont(font)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.header_color or palette['fm_accent']))
        dot = left + 3.0
        painter.drawEllipse(QPointF(self.menu.width() - dot if direction == Qt.LayoutDirection.RightToLeft else dot,
                                    top + height / 2.0 - 1), 3.5, 3.5)
        painter.setPen(QColor(palette['fm_text_muted']))
        width = self.menu.width() - left - 12 - SHADOW - INSET
        text = QFontMetrics(font).elidedText(self.header, Qt.TextElideMode.ElideRight, int(width))
        logical = QRect(int(left + 12), int(top), int(width), int(height - 2))
        visual = QStyle.visualRect(direction, self.menu.rect(), logical)
        painter.drawText(QRectF(visual), int(Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter), text)
        painter.setPen(QPen(QColor(palette['fm_group_border']), 1))
        painter.drawLine(QPointF(SHADOW + INSET + 8, top + height - 1.5),
                         QPointF(self.menu.width() - SHADOW - INSET - 8, top + height - 1.5))


class BubbleMenu(QMenu):
    """The menu of the agent's mark: a bubble with a header; ``open_from(anchor)`` places its tail on the anchor."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._look = _Look(self, None, None, tail=True)

    # The state of the look, read by the panel and the tests as the menu's own.
    header = property(lambda self: self._look.header)
    tail_x = property(lambda self: self._look.tail_x)

    @property
    def tail_up(self) -> bool:
        return self._look.tail_up

    @tail_up.setter
    def tail_up(self, value: bool) -> None:
        self._look.tail_up = bool(value)

    def set_look(self, palette: Dict[str, str]) -> None:
        self._look.follows_theme = False
        self._look.set_palette(palette)
        self.update()

    def set_header(self, text: str, color: str = "") -> None:
        self._look.set_header(text, color)

    def _apply_sheet(self) -> None:
        self._look.apply()

    def setObjectName(self, name: str) -> None:  # noqa: N802 - Qt virtual name
        super().setObjectName(name)
        if getattr(self, "_look", None) is not None:
            self._look.apply()  # the rules name the menu, so the dock's own QMenu rules do not win over them

    def bubble_path(self) -> QPainterPath:
        return self._look.path()

    def open_from(self, anchor: QWidget) -> None:
        """Pop up under ``anchor`` with the tail on its center, or above it when the screen has no room under it."""
        look = self._look
        origin = anchor.mapToGlobal(QPoint(0, 0))
        center_x = origin.x() + anchor.width() // 2
        screen = screen_area(QPoint(center_x, origin.y()))
        size = self.sizeHint()
        look.tail_up = not (screen is not None
                            and origin.y() + anchor.height() + size.height() - SHADOW - TAIL > screen.bottom())
        x = center_x - (SHADOW + RADIUS + TAIL_HALF + 2)  # the tail as near the corner as its base fits
        if screen is not None:
            x = max(screen.left(), min(x, screen.right() - size.width()))
        lowest = SHADOW + RADIUS + TAIL_HALF
        look.tail_x = max(lowest, min(center_x - x, size.width() - lowest))
        look.tail_shown = True
        if look.tail_up:
            y = origin.y() + anchor.height() - SHADOW + 2
        else:
            y = origin.y() - size.height() + SHADOW - 2
        self.popup(QPoint(x, y))
