# -*- coding: utf-8 -*-
"""The card of one feature: its name, the one before and the one after, its fields, the last features linked to it
(the mockup of 16/12/2026). The host gives it (``set_record``), as the other choices leave the layer."""
from __future__ import annotations

import html
from typing import Any, Dict, List, Mapping, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...core.modules.choosers import RECORD, RESULTS, FieldWords, choose, switched
from ...core.modules.profile import looks_like_link
from .pick_control import said_field, step_button
from .row_controls import RowControl, _tr, number_text
from .segments import Segments
from .tab_chain import chain, names_joined


Words = Mapping[str, FieldWords]


def label_of(words: Words, field: str) -> str:
    return words[field].label if field in words else field


def told(words: Words, field: str, value: Any, name: bool = False) -> str:
    """Args: name: the value names a feature (``pick_control.said``)."""
    return said_field(value, field in words and words[field].date, name)


def web_address(text: str) -> bool:
    """Whether a value as the card tells it is an address to open: « http(s)://… » whole. « www.boutique.fr » alone
    stays a text, as QGIS shows it."""
    return looks_like_link(text) and text.strip().casefold().startswith(("http://", "https://"))


def linked_words(row: Mapping[str, Any], count: Optional[int], among: Optional[int]) -> str:
    """« 5 visits, 3 to do or to do again »."""
    related = row.get("related")
    if not related or count is None:
        return ""
    text = f"{number_text(count)} {related['layer_name']}"
    if among is not None and related.get("among"):
        names = [str(value) for value in related["among"]]
        text += f", {number_text(among)} " + (" / ".join(names) if len(names) <= 2 else f"{names[0]}…")
    return text


class ViewSegments(Segments):
    """« List · Card » on the results and on the card of a feature: one widget of the catalogue, and a click makes one
    view of the other with the feature chosen (``choosers.switched``, asked on 21/12/2026). Hidden until the panel
    says the widget is the only view of its choice (``set_turns``): beside the other one it would make two alike."""

    def __init__(self, control: RowControl) -> None:
        # In the words of the form of a widget (« List · Card », ui/dialogs/module_editor.py), which has them
        super().__init__(((RESULTS, QCoreApplication.translate("Modules", "List"), ""),
                          (RECORD, QCoreApplication.translate("ReadyDuos", "Card"), "")), control)
        self.setObjectName("frame_row_views")
        self._control = control
        self.set_current(control.widget["kind"])
        self.chosen.connect(self._turn)
        self.hide()

    def _turn(self, kind: str) -> None:
        control = self._control
        if kind == control.widget["kind"]:
            return
        self.set_current(control.widget["kind"])  # this control shows its own view until another takes its place
        control.turned.emit(switched(control.widget))


class RecordControl(RowControl):
    turned = pyqtSignal(dict)  # the row as its other view, the results (``ViewSegments``)

    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self.record: Any = None
        column = self._column()
        column.setSpacing(6)
        self.views = ViewSegments(self)
        column.addWidget(self.views)
        heading = QHBoxLayout()
        heading.setSpacing(4)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.title, self.subtitle = self._label("label_record_title"), self._label("label_record_subtitle", muted=True)
        self.title.setProperty("fm_row_name", True)  # drawn as the title of a group (mockup.qss)
        names.addWidget(self.title)
        names.addWidget(self.subtitle)
        heading.addLayout(names, 1)
        self.place = self._label("label_record_place", muted=True)
        self.place.setWordWrap(False)
        self.place.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        heading.addWidget(self.place, 0, Qt.AlignmentFlag.AlignTop)
        self.previous, self.next = (step_button(self, forward) for forward in (False, True))
        for button in (self.previous, self.next):
            heading.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(heading)
        self._fields = QGridLayout()
        self._fields.setHorizontalSpacing(12)
        self._fields.setVerticalSpacing(2)
        self._fields.setColumnStretch(1, 1)
        column.addLayout(self._fields)
        self.linked = self._label("label_record_linked")
        self.linked.setProperty("fm_row_name", True)
        column.addWidget(self.linked)
        self._linked = QGridLayout()
        self._linked.setHorizontalSpacing(12)
        self._linked.setVerticalSpacing(3)
        column.addLayout(self._linked)
        self._selection_note(column)
        self._cells: List[QLabel] = []
        self._shown: Any = None
        self.previous.clicked.connect(lambda: self._go(self.record.before if self.record is not None else None))
        self.next.clicked.connect(lambda: self._go(self.record.after if self.record is not None else None))
        self.set_record(None, {}, {})

    def _label(self, name: str, muted: bool = False) -> QLabel:
        label = QLabel(self)
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        if muted:
            label.setProperty("fm_muted", True)
        return label

    def name_fields(self, name: str) -> None:
        self.views.name_fields(name)
        for button in (self.previous, self.next):
            button.setAccessibleName(names_joined(button.toolTip(), name))

    def set_turns(self, turns: bool) -> None:
        self.views.setVisible(turns)

    def set_unread(self, note: str = "") -> None:
        self.set_record(None, {}, {}, note)

    def set_record(self, record: Any, words: Words, linked_words_of: Words, note: str = "") -> None:
        """Args:
            record: ``adapters/modules/facets.py:Record``; None: no feature is left.
            words, linked_words_of: How the fields of its layer, and those of the linked one, are told.
            note: Why nothing is shown.
        """
        shown = (record, dict(words), dict(linked_words_of), note)
        if shown == self._shown:
            return
        self._shown, self.record = shown, record
        for cell in self._cells:
            cell.hide()
            cell.deleteLater()
        self._cells = []
        self.note.setText(note or (_tr("No feature is left.") if record is None else ""))
        self.note.setVisible(record is None)
        for widget in (self.title, self.subtitle, self.place, self.linked, self.previous, self.next):
            widget.setVisible(record is not None)
        if record is None:
            return
        self.title.setText(told(words, self.widget["field"], record.title, True))
        self.subtitle.setText("" if record.subtitle is None else str(record.subtitle))
        self.subtitle.setVisible(bool(self.subtitle.text()))
        self.place.setText(f"{number_text(record.place + 1)} / {number_text(record.count)}"
                           if record.place is not None else "")
        self.place.setVisible(bool(self.place.text()))
        self.previous.setEnabled(record.before is not None)
        self.next.setEnabled(record.after is not None)
        for line, (field, value) in enumerate(record.values):
            self._cell(self._fields, label_of(words, field), line, 0, muted=True)
            text = told(words, field, value)  # as the layer represents it: a value map tells no address
            if web_address(text):
                self._link(self._fields, text, line, 1)
            else:
                self._cell(self._fields, text, line, 1)
        self.linked.setText(linked_words(self.widget, record.linked_count, record.among))
        self.linked.setVisible(bool(self.linked.text()))
        fields = (self.widget.get("related") or {}).get("fields", ())
        for line, values in enumerate(record.linked):
            for place, (field, value) in enumerate(zip(fields, values)):
                cell = self._cell(self._linked, told(linked_words_of, field, value), line, place)
                last = place == len(fields) - 1 and place > 0
                cell.setAlignment((Qt.AlignmentFlag.AlignRight if last else Qt.AlignmentFlag.AlignLeft)
                                  | Qt.AlignmentFlag.AlignVCenter)
                self._linked.setColumnStretch(place, 1)
        chain(self.next, self._cells)  # its links: the last Tab stops of the window until then

    def _cell(self, grid: QGridLayout, text: str, line: int, place: int, muted: bool = False) -> QLabel:
        cell = self._label("label_record_field" if muted else "label_record_value", muted)
        cell.setText(text)
        if not muted:
            cell.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(cell, line, place, Qt.AlignmentFlag.AlignTop)
        cell.show()
        self._cells.append(cell)
        return cell

    def _link(self, grid: QGridLayout, value: str, line: int, place: int) -> QLabel:
        """A web address (``web_address``): a few words to click, the address under the mouse. Written whole, the
        « Google Maps link » of each amenity of La Valette took three lines of the card (2026-12-18)."""
        address = value.strip()
        cell = self._cell(grid, "", line, place)
        cell.setTextFormat(Qt.TextFormat.RichText)
        cell.setText(f'<a href="{html.escape(address, quote=True)}">{html.escape(_tr("Open the link"))}</a>')
        cell.setToolTip(address)
        cell.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                     | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        cell.setOpenExternalLinks(True)
        return cell

    def _go(self, feature: Optional[Tuple[Any, Any]]) -> None:
        if feature is not None:
            self.ask(feature[0], said_field(feature[1], name=True))

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another choice, made elsewhere; the host gives its feature right after."""
        self.widget, self.applied = dict(row), dict(row)

    def ask(self, key: Any, name: str) -> None:
        """Choose another feature, as a line of the results clicked does."""
        row = choose(self.widget, key, name)
        if row != self.widget:
            self.widget = row
            self._emit()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(120, super().minimumSizeHint().height())
