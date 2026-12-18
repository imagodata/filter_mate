# -*- coding: utf-8 -*-
"""A choice among a few words, side by side in one frame: how to choose in EXPLORING, what a new filter does to the one
already set."""
from __future__ import annotations

from typing import Any, List, Mapping, Sequence, Tuple

from qgis.PyQt.QtCore import QEvent, Qt, pyqtSignal
from qgis.PyQt.QtGui import QFont, QFontMetrics
from qgis.PyQt.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QSizePolicy

HEIGHT = 30
AROUND = 10  # beside a word, its border included


class Segments(QFrame):
    chosen = pyqtSignal(str)  # by the user

    def __init__(self, choices: Sequence[Tuple[str, str, str]], parent: Any = None) -> None:
        """``choices``: ``(key, word, tooltip)``."""
        super().__init__(parent)
        self.setObjectName("frame_segments")
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)
        self._group = QButtonGroup(self)
        self._buttons, self._words = {}, {}
        for key, word, tip in choices:
            button = QPushButton(word.replace("&", "&&"), self)
            self._words[key] = word
            button.setObjectName("pushButton_segment_" + key)
            button.setProperty("fm_segment", "true")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            button.setToolTip(tip or word)
            button.setAccessibleName(word)
            button.clicked.connect(lambda _checked=False, name=key: self.chosen.emit(name))
            self._group.addButton(button)
            self._buttons[key] = button
            row.addWidget(button, 1)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._share()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._share()

    def _share(self) -> None:
        """Each word its room: four equal parts cut « Remplacer » in a narrow dock and left room around « Ajouter ».
        Where they do not all fit, the long ones end with « … »; the tooltip says what each does."""
        if not getattr(self, "_buttons", None):  # an event of the frame before its words
            return
        measured = {}
        for key, button in self._buttons.items():
            font = QFont(button.font())
            font.setWeight(QFont.Weight.DemiBold)  # as the chosen one is written (mockup.qss)
            metrics = QFontMetrics(font)
            measured[key] = metrics, metrics.horizontalAdvance(self._words[key]) + AROUND
        row = self.layout()
        margins, total = row.contentsMargins(), sum(width for _metrics, width in measured.values())
        room = max(1, self.width() - margins.left() - margins.right() - row.spacing() * (len(measured) - 1))
        for place, (key, button) in enumerate(self._buttons.items()):
            metrics, width = measured[key]
            part = width + (room - total) // len(measured) if room >= total else width * room // total
            row.setStretch(place, max(1, part))
            word = self._words[key]
            if room < total:
                word = metrics.elidedText(word, Qt.TextElideMode.ElideRight, max(1, part - AROUND))
            word = word.replace("&", "&&")
            if button.text() != word:
                button.setText(word)

    def keys(self) -> List[str]:
        return list(self._buttons)

    def button(self, key: str) -> Any:
        return self._buttons.get(key)

    def current(self) -> str:
        return next((key for key, button in self._buttons.items() if button.isChecked()), "")

    def set_current(self, key: str) -> None:
        """Without a signal; a key no segment has leaves none of them pressed."""
        if self.current() == key:
            return
        self._group.setExclusive(False)
        for name, button in self._buttons.items():
            button.setChecked(name == key)
        self._group.setExclusive(True)

    def set_pressed(self, keys: Sequence[str]) -> None:
        """Several of them, without a signal: more than one value of a short list."""
        self._group.setExclusive(len(keys) == 1)
        for name, button in self._buttons.items():
            button.setChecked(name in keys)

    def set_words(self, words: Mapping[str, str]) -> None:
        """Other words for some of them: the same values, counted again."""
        changed = {key: word for key, word in words.items() if key in self._buttons and self._words[key] != word}
        for key, word in changed.items():
            self._words[key] = word
            self._buttons[key].setToolTip(word)
            self._buttons[key].setAccessibleName(word)
            self._buttons[key].setText(word.replace("&", "&&"))
        if changed:
            self._share()

    def set_order(self, order: Sequence[str]) -> None:
        row = self.layout()
        if [key for key in order if key in self._buttons] == self.keys():
            return
        self._buttons = {key: self._buttons[key] for key in list(dict.fromkeys(list(order) + self.keys()))
                         if key in self._buttons}
        for button in self._buttons.values():
            row.removeWidget(button)
            row.addWidget(button, 1)
        previous = None
        for button in self._buttons.values():
            if previous is not None:
                self.setTabOrder(previous, button)
            previous = button
        self._share()
