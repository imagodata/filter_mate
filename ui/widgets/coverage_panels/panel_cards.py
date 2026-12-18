# -*- coding: utf-8 -*-
"""The groups of a raster or of a point cloud in EXPLORING as the cards of the mockup.

The groups of which one only is in use become one card, « Choose »: its line of words names them, and the one in use is
shown alone, as the three groups of a vector layer are (``ui/layout/native_duo.py``). Each group keeps its own line of
words, so that none of them moves while it is clicked. The groups stay what they are, checked or not, with their
fields: the pipettes of the margin, the agent and the saved projects go on driving them.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Sequence, Tuple

from ..card_titles import CardTitles, card_tr


class PanelCards(CardTitles):
    """``words``: ``(key, word, tooltip)`` of each group of ``groups``; ``current()`` the key of the one in use,
    ``offered(key)`` whether the layer has it, ``choose(key)`` puts another one in use, as a click on its box does;
    ``titled()`` writes the titles again."""

    def __init__(self, panel: Any, words: Callable[[], Sequence[Tuple[str, str, str]]], groups: Dict[str, Any],
                 current: Callable[[], str], offered: Callable[[str], bool], choose: Callable[[str], None],
                 titled: Callable[[], None]) -> None:
        super().__init__(panel)
        self._panel, self._words, self._groups = panel, words, groups
        self._current, self._offered, self._choose, self._titled = current, offered, choose, titled
        self._segments: Dict[str, Any] = {}
        self._said: Any = None
        self._order: Dict[str, int] = {}

    def set_on(self, on: bool) -> None:
        if on == self.on:
            return
        self.on = on
        for group in self._groups.values():
            self.dress(group, on)
        if not on:
            self._drop()
        self._titled()
        self.sync()

    def set_order(self, names: Sequence[str]) -> None:
        """The words in the order of the groups ``names`` (their object names); empty: their own."""
        order = {key: names.index(group.objectName()) for key, group in self._groups.items()
                 if group.objectName() in names}
        if order != self._order:
            self._order = order
            if self.on:
                self._write([key for key in self._groups if self._offered(key)])

    def choices(self) -> Dict[Any, str]:
        """``{word: object name of its group}``, of every line of words."""
        return {line.button(key): self._groups[key].objectName() for line in self._segments.values()
                for key in line.keys()}

    def segments(self, key: str) -> Any:
        return self._segments.get(key)

    def sync(self) -> None:
        """The group in use alone, with the cards; all of those the layer has without them."""
        current = self._current()
        offered = [key for key in self._groups if self._offered(key)]
        if self.on:
            self._write(offered)
        for key, group in self._groups.items():
            shown = key in offered and (not self.on or key == current)
            if group.isHidden() == shown:
                group.setVisible(shown)
            if shown and group.isVisible() and hasattr(group, "setCollapsed"):
                # QGIS hides and shows what a group holds only while the group itself is shown: one unfolded out of
                # sight came back empty. The same state again: no signal.
                group.setCollapsed(group.isCollapsed())

    def _write(self, offered: Sequence[str]) -> None:
        """The line of words of each group: those of the groups the layer has, none when there is one only."""
        from ..segments import Segments
        words = sorted((word for word in self._words() if word[0] in offered),
                       key=lambda word: self._order.get(word[0], len(self._order)))
        if self._segments and self._said is not None and sorted(words) == sorted(self._said):
            if words != self._said:  # the same ones, moved: the one that holds the keyboard keeps it
                self._said = words
                for line in self._segments.values():
                    line.set_order([word[0] for word in words])
        else:
            self._drop()
            self._said = words
            if len(words) > 1:
                for key in offered:
                    line = Segments(words, self._groups[key])
                    line.set_current(key)
                    line.chosen.connect(lambda wanted, own=key: self._picked(own, wanted))
                    self._groups[key].body.insertWidget(0, line)
                    self._segments[key] = line
            self._panel.cardWordsChanged.emit()

    def _drop(self) -> None:
        for key, line in self._segments.items():
            self._groups[key].body.removeWidget(line)
            line.hide()
            line.setParent(None)
            line.deleteLater()
        self._segments, self._said = {}, None

    def _picked(self, own: str, wanted: str) -> None:
        self._segments[own].set_current(own)  # its line names its own group: the other one comes with its own
        if wanted == own:
            return
        button = self._segments[own].button(wanted)
        focused = button is not None and button.hasFocus()
        self._choose(wanted)
        if focused and wanted in self._segments:  # the keyboard stays on the words
            from qgis.PyQt.QtCore import Qt
            self._segments[wanted].button(wanted).setFocus(Qt.FocusReason.OtherFocusReason)


__all__ = ["PanelCards", "card_tr"]
