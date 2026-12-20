# -*- coding: utf-8 -*-
"""The items of a list of boxes said in the language of the user, the list holding what it held.

The relations of FILTERING are read by their names of the catalog everywhere: the engines, the favourites, the project,
the agent, a hundred places that ask the list what is checked. Its lines and its field showed « Intersect » in every
language, beside « Intersecte » in the band of a duo of panels (seen on 18 and 20/12/2026). Only what is drawn changes
here: the lines of the list, by their delegate, and what the closed list writes of the boxes checked, written again each
time QGIS writes it.
"""
from __future__ import annotations

from typing import Any, Callable

from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QFontMetrics
from qgis.PyQt.QtWidgets import QStyledItemDelegate


class _Words(QStyledItemDelegate):
    """The lines of the list: their boxes as before, their words translated."""

    def __init__(self, word: Callable[[str], str], parent: Any) -> None:
        super().__init__(parent)
        self._word = word

    def displayText(self, value: Any, locale: Any) -> str:  # noqa: N802 - Qt name
        return self._word(super().displayText(value, locale))

    def paint(self, painter: Any, option: Any, index: Any) -> None:
        option.showDecorationSelected = False  # as the delegate of QGIS for its lists of boxes
        super().paint(painter, option, index)


class ShownWords(QObject):
    """``combo``: a ``QgsCheckableComboBox``; ``word(name)``: how an item is said. ``checkedItems`` and the texts of
    its items stay the names."""

    def __init__(self, combo: Any, word: Callable[[str], str]) -> None:
        super().__init__(combo)
        self._combo, self._word, self._writing = combo, word, False
        self._lines = _Words(word, self)  # kept here: a delegate its view alone holds loses what Python gave it
        combo.view().setItemDelegate(self._lines)
        line = combo.lineEdit()
        if line is not None:
            line.textChanged.connect(self.write)
        combo.installEventFilter(self)
        self.write()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.FontChange):
            QTimer.singleShot(0, self.write)  # once QGIS has written the names for the room of now
        return False

    def said(self) -> str:
        """What the closed list says: the boxes checked, else what it says of none."""
        combo = self._combo
        checked = [str(name) for name in combo.checkedItems() or ()]
        if checked:
            separator = combo.separator() if hasattr(combo, "separator") else ", "
            return separator.join(self._word(name) for name in checked)
        default = str(combo.defaultText() or "") if hasattr(combo, "defaultText") else ""
        return self._word(default) if default else ""

    def write(self, *_args: Any) -> None:
        """QGIS wrote the names in the field (a box checked, another width, another default): the words instead."""
        if self._writing:
            return
        try:
            line = self._combo.lineEdit()
            if line is None:
                return
            text = QFontMetrics(self._combo.font()).elidedText(self.said(), Qt.TextElideMode.ElideRight,
                                                              line.rect().width())
            if text != line.text():
                self._writing = True
                try:
                    line.setText(text)
                finally:
                    self._writing = False
        except RuntimeError:  # the list went away
            pass
