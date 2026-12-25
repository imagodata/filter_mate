# -*- coding: utf-8 -*-
"""Two or three short values side by side: « All | Yes · 14 | No · 6 » (the mockup of 16/12/2026). A click chooses one
of them or all; with Ctrl, one more or one less."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QApplication, QWidget

from .row_controls import RowControl, _tr, number_text, value_text
from .segments import Segments

EVERY = "all"


class SegmentsControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self._names = [_tr("Yes") if value is True else _tr("No") if value is False else value_text(value)
                       for value in self.widget["values"]]
        # « Yes » before « No », where the values are sorted the other way
        order = sorted(range(len(self._names)), key=lambda index: self.widget["values"][index] is False)
        self.choices = Segments([(EVERY, _tr("All"), "")] + [(str(index), self._names[index], "") for index in order],
                                self)
        self._column().addWidget(self.choices)
        self.choices.chosen.connect(self._clicked)
        self._show()

    def name_fields(self, name: str) -> None:
        self.choices.name_fields(name)

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another choice, made elsewhere."""
        self.widget, self.applied = dict(row), dict(row)
        self._show()

    def set_counts(self, counts: Optional[Sequence[int]]) -> None:
        """How many features each value gives with the other choices."""
        if counts is not None and len(counts) == len(self._names):
            self.choices.set_words({str(index): f"{name} · {number_text(count)}"
                                    for index, (name, count) in enumerate(zip(self._names, counts))})

    def _show(self) -> None:
        values, chosen = self.widget["values"], self.widget["chosen"]
        every = len(chosen) == len(values)
        self.choices.set_pressed([EVERY] if every else [
            str(index) for index, value in enumerate(values) if value in chosen])

    def _clicked(self, key: str) -> None:
        values, chosen = self.widget["values"], list(self.widget["chosen"])
        more = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        wanted: List[Any] = list(values)
        if key != EVERY:
            value = values[int(key)]
            if more and len(chosen) < len(values):
                wanted = [other for other in values if (other in chosen) != (other == value)] or list(values)
            else:
                wanted = [value]
        if wanted != chosen:
            self.widget["chosen"] = wanted
            self._timer.start()
        self._show()
