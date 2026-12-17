# -*- coding: utf-8 -*-
"""Groups of EXPLORING shown as one card of the mockup: its title has no box, and a click on it folds the card."""
from __future__ import annotations

from typing import Any

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt

PRESS = (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)


def card_text(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def band_height() -> int:
    """Of the title of a group: a click there is for the title."""
    from ..layout.mockup_layout import BAND
    return BAND


class CardTitles(QObject):
    """The groups stay what they are (checked, folded, their fields): the box QGIS checks is not drawn, that is all."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self.on = False
        self._pressed: Any = None

    def dress(self, group: Any, on: bool) -> None:
        if group.isCheckable():
            group.setProperty("fm_choice", "true" if on else "false")
        else:
            group.setProperty("fm_row_group", True if on else None)  # as the cards of FILTERING
        group.style().unpolish(group)
        group.style().polish(group)
        group.update()
        if on:
            group.installEventFilter(self)
        else:
            group.removeEventFilter(self)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        """A click on the title folds the card, it does not uncheck its group."""
        kind = event.type()
        if not self.on:
            return False
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if event.button() == Qt.MouseButton.LeftButton and event.pos().y() <= band_height():
                self._pressed = watched
                return True
        elif kind == QEvent.Type.MouseButtonRelease and self._pressed is watched:
            self._pressed = None
            if event.pos().y() <= band_height() and watched.rect().contains(event.pos()):
                self.fold(watched)
            return True
        elif kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and event.key() in PRESS:
            # a button of the card lets Return go up to the group: it folds only for a key of its own
            if kind == QEvent.Type.KeyPress and not event.isAutoRepeat() and watched.hasFocus():
                self.fold(watched)
            return True
        return False

    @staticmethod
    def fold(group: Any) -> None:
        if hasattr(group, "setCollapsed"):
            group.setCollapsed(not group.isCollapsed())
