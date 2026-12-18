# -*- coding: utf-8 -*-
"""A list to choose one thing from, with the one before and the one after beside it: « ‹ [Port] › ». Several of them in
a card follow one another, the places of the district chosen under the districts (the mockup of 16/12/2026).

The host gives what there is to choose (``set_options``), as the other choices leave it."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QSize, Qt, QStringListModel
from qgis.PyQt.QtWidgets import QComboBox, QCompleter, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from ...core.modules.choosers import choose
from .row_controls import RowControl, _tr, number_text

HEIGHT, STEP = 30, 28  # px
TYPED_FROM = 50  # options: a longer list is searched by typing
MOST_OPTIONS = 20_000
MOST_NAME_WIDTH = 110  # px of the names at the left of the lists of a card


def said(value: Any, name: bool = False) -> str:
    """A value as a list or a card shows it. A whole number that names a feature (a code, a year) is written as it is;
    elsewhere its thousands stand apart from five figures on, « 2026 » and « 12 000 »."""
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return _tr("Yes") if value else _tr("No")
    if isinstance(value, int) and (name or abs(value) < 10_000):
        return str(value)
    return number_text(value) if isinstance(value, (int, float)) else str(value)


def said_field(value: Any, date: bool = False, name: bool = False) -> str:
    """``said``, a day in the order of the language of QGIS."""
    if date and isinstance(value, str):
        from .period_control import said_day
        return said_day(value)
    return said(value, name)


def step_button(parent: QWidget, forward: bool) -> QPushButton:
    button = QPushButton("›" if forward else "‹", parent)
    button.setObjectName("pushButton_step_next" if forward else "pushButton_step_previous")
    button.setProperty("fm_step", "true")
    button.setFixedSize(STEP, HEIGHT)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    tip = _tr("Next") if forward else _tr("Previous")
    button.setToolTip(tip)
    button.setAccessibleName(tip)
    button.setEnabled(False)
    return button


class PickControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self.options: List[Tuple[Any, str]] = []
        self._read = False  # whether its options were given once
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.name = QLabel(self)
        self.name.setObjectName("label_widget_pick_name")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setProperty("fm_muted", True)
        self.name.hide()
        self.previous, self.next = (step_button(self, forward) for forward in (False, True))
        self.list = QComboBox(self)
        self.list.setObjectName("comboBox_widget_pick")
        self.list.setFixedHeight(HEIGHT)
        self.list.setMinimumWidth(0)
        self.list.setMinimumContentsLength(6)
        self.list.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.list.setMaxVisibleItems(14)
        self._texts = QStringListModel(self)
        self.list.setModel(self._texts)
        for part, stretch in ((self.name, 0), (self.previous, 0), (self.list, 1), (self.next, 0)):
            row.addWidget(part, stretch)
        self.list.activated.connect(lambda index: self._choose(index))
        self.previous.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        self._fill()

    # --- what there is to choose -------------------------------------------------------

    def set_options(self, options: Sequence[Tuple[Any, Any]]) -> None:
        """``[(key, name)]``, in their order."""
        options = [(key, said(name if name is not None else key, True)) for key, name in options[:MOST_OPTIONS]]
        if self._read and options == self.options:
            return
        self.options, self._read = options, True
        self._fill()

    def set_unread(self, _note: str = "") -> None:
        """Its layer is not read (too many features, a web service): what was chosen can be given up, not changed."""
        self._read = False
        self.options = []
        self._fill()

    def _chosen(self) -> Any:
        return self.widget["chosen"][0] if self.widget.get("chosen") else None

    def _index(self) -> int:
        """The place of the choice in the list, 0 for none (« All »)."""
        chosen = self._chosen()
        return 0 if chosen is None else next(
            (index for index, (key, _name) in enumerate(self.options, 1) if key == chosen), -1)

    def _fill(self) -> None:
        self.list.blockSignals(True)
        every = _tr("All ({})").format(number_text(len(self.options))) if self._read else _tr("All")
        names = [name for _key, name in self.options]
        index = self._index()
        if index < 0:  # chosen, and left out by another choice since: it is still said
            self.options = [(self._chosen(), said(self.widget.get("name") or self._chosen(), True))] + self.options
            names, index = [self.options[0][1]] + names, 1
        self._texts.setStringList([every] + names)
        self._typed(len(self.options) > TYPED_FROM)
        self.list.setCurrentIndex(index)
        self.list.setToolTip(self.list.itemText(index))
        self.list.blockSignals(False)
        self._update_steps(index)

    def _typed(self, typed: bool) -> None:
        if typed == self.list.isEditable():
            return
        self.list.setEditable(typed)
        if not typed:
            return
        self.list.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        completer = QCompleter(self._texts, self.list)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.list.setCompleter(completer)
        edit = self.list.lineEdit()
        edit.setPlaceholderText(_tr("Type a name"))
        edit.editingFinished.connect(self._leave_typed)
        completer.activated[str].connect(lambda text: self._choose(self.list.findText(text)))

    def _leave_typed(self) -> None:
        """What was typed is a name of the list, or it was nothing."""
        edit = self.list.lineEdit()
        if edit is None:
            return
        index = self.list.findText(edit.text(), Qt.MatchFlag.MatchFixedString)
        if edit.text().strip() and index >= 0:
            self._choose(index)
        else:
            self._fill()

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another choice, made elsewhere."""
        self.widget, self.applied = dict(row), dict(row)
        self._fill()

    # --- chosen ------------------------------------------------------------------------

    def _choose(self, index: int) -> None:
        key, name = self.options[index - 1] if 0 < index <= len(self.options) else (None, "")
        if index < 0:
            return
        if key == self._chosen():
            self._fill()
            return
        self.widget = choose(self.widget, key, name)
        self._fill()
        self._emit()

    def _step(self, by: int) -> None:
        self._choose(max(0, min(len(self.options), self._index() + by)))

    def _update_steps(self, index: int) -> None:
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(0 <= index < len(self.options))

    # --- in a card of several ----------------------------------------------------------

    def set_name(self, text: str) -> bool:
        self.name.setText(text)
        self.name.setToolTip(text)
        self.name.setVisible(bool(text))
        self.list.setAccessibleName(text or str(self.widget.get("title") or self.widget.get("field") or ""))
        return True

    def name_width(self) -> int:
        self.name.ensurePolished()
        return min(MOST_NAME_WIDTH, self.name.sizeHint().width() + 2) if self.name.text() else 0

    def set_name_width(self, width: int) -> None:
        self.name.setFixedWidth(width) if width else self.name.setMinimumWidth(0)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(120, HEIGHT)
