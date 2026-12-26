# -*- coding: utf-8 -*-
"""A choice among a few words, side by side in one frame: how to choose in EXPLORING, what a new filter does to the one
already set."""
from __future__ import annotations

from typing import Any, List, Mapping, Sequence, Tuple

from qgis.PyQt.QtCore import QEvent, Qt, pyqtSignal
from qgis.PyQt.QtGui import QFont, QFontMetrics
from qgis.PyQt.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QSizePolicy

from .tab_chain import names_joined

HEIGHT = 30
AROUND = 10  # beside a word, its border included
TIGHT = 6  # the least beside a word: its padding and its border (mockup.qss), when the words do not fit otherwise


def _shares(needs: Sequence[int], room: int) -> List[int]:
    """The width of each part: what it needs and an even share of what is left; where the room is short, every part
    that needs less than an even share of what the others leave keeps what it needs, the longer ones share the rest."""
    if not needs:
        return []
    total = sum(needs)
    if room >= total:
        return [need + (room - total) // len(needs) for need in needs]
    level, rest, left = 0, room, len(needs)
    for need in sorted(needs):
        if need * left <= rest:
            rest -= need
            left -= 1
        else:
            level = rest // left
            break
    return [min(need, level) for need in needs]


class Segments(QFrame):
    chosen = pyqtSignal(str)  # by the user

    def __init__(self, choices: Sequence[Tuple[str, str, str]], parent: Any = None) -> None:
        """``choices``: ``(key, word, tooltip)``."""
        super().__init__(parent)
        self.setObjectName("frame_segments")
        # Its look (mockup.qss) reads this, not its name: a control that renames it keeps it (22/12/2026, « One ·
        # Several · Expression » of a panel took the padding of a frame and lost the foot of its words).
        self.setProperty("fm_segments", "true")
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)
        self._group = QButtonGroup(self)
        self._buttons, self._words = {}, {}
        self._name = ""  # the widget it chooses for, said after each word by a screen reader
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

    def name_fields(self, name: str) -> None:
        self._name = name
        for key, button in self._buttons.items():
            button.setAccessibleName(names_joined(self._words[key], name))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._share()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._share()

    def _share(self) -> None:
        """Each word its room: four equal parts cut « Remplacer » in a narrow dock and left room around « Ajouter ».

        Where they do not all fit, the room beside each word shrinks to its padding and border first, then the
        longest words only end with « … », the short ones staying whole: at 306 px under QGIS 4.4 the four words of
        FILTERING in French were cut alike, « Rempla… Affi… Ajou… Excl… » (20/12/2026). The tooltip says what each
        does."""
        if not getattr(self, "_buttons", None):  # an event of the frame before its words
            return
        measured = {}
        for key, button in self._buttons.items():
            font = QFont(button.font())
            font.setWeight(QFont.Weight.DemiBold)  # as the chosen one is written (mockup.qss)
            metrics = QFontMetrics(font)
            measured[key] = metrics, metrics.horizontalAdvance(self._words[key])
        row = self.layout()
        margins = row.contentsMargins()
        room = max(1, self.width() - margins.left() - margins.right() - row.spacing() * (len(measured) - 1))
        around = AROUND if sum(width for _metrics, width in measured.values()) + AROUND * len(measured) <= room \
            else TIGHT
        parts = _shares([width + around for _metrics, width in measured.values()], room)
        for place, (key, button) in enumerate(self._buttons.items()):
            metrics, width = measured[key]
            part = parts[place]
            row.setStretch(place, max(1, part))
            word = self._words[key]
            if part < width + around:
                word = metrics.elidedText(word, Qt.TextElideMode.ElideRight, max(1, part - around))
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
            self._buttons[key].setAccessibleName(names_joined(word, self._name))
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
