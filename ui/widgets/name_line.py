# -*- coding: utf-8 -*-
"""The name of a list one can type in: read from its beginning, and the one the list holds.

Qt leaves the cursor of such a list at the end of the text a program writes in it, and scrolls the line to its cursor:
a layer « Quartiers de la commune, contours relevés en 2024 puis corrigés » read « une, contours relevés en 2024 puis
corrigés » in the list of the source layer, the first field of the dock, and the layers a project names alike at their
end could not be told apart (seen on 24/12/2026).

The cursor goes back to the beginning each time the name is written by program or the keyboard leaves the line, and a
name longer than its room is drawn cut with « … » while the keyboard is elsewhere. That text is only drawn: the list,
its tooltip and what is searched read the whole name.

Letters typed to find a layer, and that chose none, leave with the keyboard: « li » stayed in the field, or the name of
a layer passed on the way, while the source was still the layer before. So they do when another window of QGIS takes the
keyboard, from the panels window or a dock out of the window of QGIS; not while the user is in another application, who
comes back to them (25/12/2026).
"""
from __future__ import annotations

from typing import Any, Optional
import unicodedata

from qgis.PyQt.QtCore import QEvent, QObject, QPointF, QRect, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QPainter, QTextLayout, QTextOption
from qgis.PyQt.QtWidgets import QApplication, QStyle, QStyleOptionFrame

_KEPT = "_fm_name_line"
MARGIN = 2  # px Qt leaves on each side of the text of a line
CLOSED_MS = 200  # how often a list or a menu open as the keyboard left is looked at again, until it is closed


def reads_leftwards(text: str) -> bool:
    """The name is written from right to left, whatever the language of the window: as its first letter is."""
    for letter in text:
        way = unicodedata.bidirectional(letter)
        if way in ("L", "R", "AL"):
            return way != "L"
    return False


class NameLine(QObject):
    """Shows the line of ``combo``, a list one can type in, from its first letter."""

    def __init__(self, combo: Any) -> None:
        super().__init__(combo)
        self._combo, self._edit = combo, combo.lineEdit()
        self._typing = False
        self._at_start = False  # Qt drew the line where it now stands: a click falls on the letter it shows
        self._edit.textEdited.connect(self._typed)  # said before textChanged
        self._edit.textChanged.connect(self._written)
        self._edit.cursorPositionChanged.connect(self._moved)
        self._edit.installEventFilter(self)
        combo.installEventFilter(self)  # the keyboard is its own, and it tells the line past the filters of that one
        self._chosen, self._away = QTimer(self), QTimer(self)
        for timer, slot in ((self._chosen, self._start), (self._away, self._left)):
            timer.setSingleShot(True)
            timer.timeout.connect(slot)
        self._waits = False  # the keyboard left with the window: for another one of QGIS, or another application
        # A line taken in what is found, a whole name typed: that list is still open, and writes the name after this
        combo.activated.connect(lambda _row=None: self._chosen.start(0))
        self._start()

    # --- the cursor and the text --------------------------------------------------------------

    def _start(self) -> None:
        try:
            self._edit.setCursorPosition(0)
        except RuntimeError:  # the line went away with the dock
            pass

    def _typed(self, _text: str) -> None:
        self._typing = True

    def _written(self, _text: str) -> None:
        typing, self._typing = self._typing, False
        found = self._combo.completer()
        if typing or (found is not None and found.popup() is not None and found.popup().isVisible()):
            return  # by the user: letters, or the arrows in what is found, and letters again after them
        self._start()  # by the list, which takes a layer: the keyboard may well be in the line

    def _moved(self, _before: int, now: int) -> None:
        self._at_start = False
        if now and not self._edit.hasFocus():  # the same name written again: the text did not change
            self._start()

    def _wait(self, on: bool) -> None:
        """Hears which window has the keyboard, only from when that of the line loses it to when one of QGIS has it."""
        if on == self._waits:
            return
        self._waits, app = on, QApplication.instance()
        if on:
            app.focusWindowChanged.connect(self._window_changed)
        else:
            app.focusWindowChanged.disconnect(self._window_changed)

    def _window_changed(self, window: Any) -> None:
        """``window`` has the keyboard, None for that of another application. The line may be in it: ``_left`` looks."""
        try:
            if window is not None:
                self._wait(False)
                self._away.start(0)
        except RuntimeError:  # the line went away with the dock
            pass

    def _left(self) -> None:
        """The keyboard is elsewhere: the line says the name the list holds. Not ``editingFinished``: it comes while
        what is found is still open, whose line may be taken after it, and once only for the same letters."""
        try:
            if self._combo.hasFocus():
                return
            if QApplication.activePopupWidget() is not None:
                self._away.start(CLOSED_MS)
                return
            name = self._combo.itemText(self._combo.currentIndex())
            if self._edit.text() != name:
                self._combo.setEditText(name)
            self._start()
        except RuntimeError:  # the line went away with the dock
            pass

    # --- what is drawn ------------------------------------------------------------------------

    def _room(self) -> QRect:
        edit = self._edit
        option = QStyleOptionFrame()
        option.initFrom(edit)
        option.rect = edit.contentsRect()
        rect = edit.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, edit)
        margins = edit.textMargins()
        return rect.adjusted(margins.left() + MARGIN, margins.top(), -margins.right() - MARGIN, -margins.bottom())

    def shown(self) -> Optional[str]:
        """The name as it is drawn cut; None when Qt draws the line: the name fits, or the keyboard is in it."""
        edit = self._edit
        text, room, metrics = edit.text(), self._room().width(), edit.fontMetrics()
        if edit.hasFocus() or metrics.horizontalAdvance(text) <= room:
            return None
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, room))

    def _draw(self, text: str) -> None:
        from ..styles.mockup_design import plugin_is_dark, tokens
        edit, room = self._edit, self._room()
        leftwards = reads_leftwards(text)  # else « … » goes to the wrong end of it
        option = QTextOption()
        option.setTextDirection(Qt.LayoutDirection.RightToLeft if leftwards else Qt.LayoutDirection.LeftToRight)
        written = QTextLayout(text, edit.font())  # as Qt writes the line: drawText puts some fonts one pixel lower
        written.setTextOption(option)
        written.beginLayout()
        written.createLine()
        written.endLayout()
        width = written.lineAt(0).naturalTextWidth()
        top = edit.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle).y()  # the cursor is as high as the line
        painter = QPainter(edit)
        # not of the palette: it does not hold the colours a style sheet gives a line without the keyboard, or greyed
        painter.setPen(QColor(tokens(plugin_is_dark(edit))["fm_text" if edit.isEnabled() else "fm_text_disabled"]))
        written.draw(painter, QPointF(room.right() + 1 - width if leftwards else room.x(), top))
        painter.end()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        try:
            if watched is self._edit:
                if event.type() in (QEvent.Type.Resize, QEvent.Type.FontChange, QEvent.Type.StyleChange):
                    self._at_start = False  # Qt places the line as it draws it
                return event.type() == QEvent.Type.Paint and self._paint()
            if event.type() == QEvent.Type.FocusOut:
                if event.reason() == Qt.FocusReason.ActiveWindowFocusReason:
                    self._wait(True)  # Qt says which window has the keyboard after this
                else:
                    self._away.start(0)
        except RuntimeError:  # the line went away with the dock
            pass
        return False

    def _paint(self) -> bool:
        text = self.shown()
        if text is None:
            self._at_start = False
            return False
        if not self._at_start:  # Qt scrolls a line as it draws it: once more, from where the cursor is now
            self._at_start = True
            self._edit.update()
            return False
        self._draw(text)
        return True


def read_from_start(combo: Any) -> Optional[NameLine]:
    """The line of ``combo`` shown from its first letter, once for its life; None when one cannot type in it."""
    kept = getattr(combo, _KEPT, None)
    if isinstance(kept, NameLine):
        return kept
    if combo.lineEdit() is None:
        return None
    line = NameLine(combo)
    setattr(combo, _KEPT, line)
    return line
