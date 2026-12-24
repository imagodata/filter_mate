# -*- coding: utf-8 -*-
"""EXPORTING in cards, as FILTERING (audit of 23/12/2026, A13): the layers to export, their format, where they go.

With the row of tabs only. The fields are those of the form, lent and given back (``native_filtering.Loan``); the key of
a setting, an icon in the column at the left, is a box to check with its words. EXPORTING keeps its rows while they are
edited, and in a project that shows one of them in another order or in another panel: the user placed them.
"""
from __future__ import annotations

from typing import Any, List

from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt
from qgis.PyQt.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...core.modules import panel_layout
from .native_filtering import FilterCard, Loan
from .widget_rows import NATIVE_KEYS, NATIVE_TITLES, tr as _row_tr

LAYERS = "exporting.layers"
BESIDE_WIDTH = 110  # px: a list of a few words, at the right of its name (as the options of FILTERING)
# The cards under the one of the layers: {name: its rows, and whether the field stands beside its name}
CARDS = (
    ("Format", "groupBox_exporting_format",
     (("exporting.format", True), ("exporting.projection", False), ("exporting.styles", True))),
    ("Destination", "groupBox_exporting_destination", (("exporting.folder", False), ("exporting.zip", False))),
)
LENT = tuple(name for _title, _object, lines in CARDS for name, _beside in lines)


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _catalog() -> None:  # pragma: no cover - never called
    """The titles of ``CARDS``, for pylupdate."""
    _tr("Layers to export")
    _tr("Format")
    _tr("Destination")


def _name(key: str) -> str:
    """The name of the row ``exporting.<key>``, in the language of now."""
    return _row_tr(NATIVE_TITLES["exporting"][NATIVE_KEYS["exporting"].index(key.split(".")[1])])


class KeyLine(QWidget):
    """A setting (the row ``key``): a box to check for its key (``original``, which stays the one that is read), its name,
    that wraps, and its field, beside the name or under it."""

    def __init__(self, original: Any, key: str, beside: bool, parent: Any) -> None:
        super().__init__(parent)
        self.setObjectName("widget_exporting_line")
        self._original, self._key = original, key
        text = _name(key)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        self._head = QHBoxLayout()
        self._head.setSpacing(6)
        self.box = QCheckBox(self)
        self.box.setObjectName("checkBox_option_" + original.objectName())
        self.box.setAccessibleName(text)
        self.box.setCursor(Qt.CursorShape.PointingHandCursor)
        self.box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.label = QLabel(text, self)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.label.installEventFilter(self)
        self._head.addWidget(self.box)
        self._head.addWidget(self.label, 1)
        column.addLayout(self._head)
        self.field = self._head if beside else column  # where its field goes
        self.beside = beside
        self.box.clicked.connect(self._press)
        original.installEventFilter(self)
        original.toggled.connect(self.sync)  # not a lambda: Qt lets go of it with the line
        self.sync()

    def _press(self, checked: bool = False) -> None:
        if self._original.isChecked() != checked:  # a key set without its signals already is as the user wants it
            self._original.click()  # the folder and the archive are asked then; given up, the key goes off again
        self.sync()

    def sync(self, *_args: Any) -> None:
        blocked = self.box.blockSignals(True)
        self.box.setChecked(self._original.isChecked())
        self.box.blockSignals(blocked)
        ready = not self._original.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled)
        for part in (self.box, self.label):
            part.setEnabled(ready)
            part.setToolTip(self._original.toolTip())

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange and hasattr(self, "label"):
            self.label.setText(_name(self._key))
            self.box.setAccessibleName(self.label.text())

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        kind = event.type()
        if watched is self._original:
            if kind in (QEvent.Type.EnabledChange, QEvent.Type.ToolTipChange):
                self.sync()
        elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton \
                and self.box.isEnabled() and watched.rect().contains(event.pos()):
            self.box.click()  # its name is as good to click as its box
        return False


class ExportingCards:
    """The cards of EXPORTING, over the rows of ``editor``. ``field``: the layers to export, in the field of FILTERING
    (``NativeDuo._place_export``)."""

    def __init__(self, dock: Any, editor: Any, field: Any) -> None:
        self._dock, self._editor, self.field = dock, editor, field
        self.on = False
        self._made = False
        self._loan = Loan()
        self.cards: List[Any] = []
        self.lines: dict = {}

    def _ready(self) -> bool:
        rows = self._editor.rows
        return "exporting" in self._editor.hosts and all(
            rows.get(name) is not None and rows[name].control is not None for name in (LAYERS,) + LENT)

    def as_placed(self) -> bool:
        """The rows of EXPORTING stand as they came: in their order, alone, not being edited."""
        editor = self._editor
        if editor.is_editing("exporting") is True or not self._ready():
            return False
        owners = {key: [row.key for row in editor.rows.values() if row.owner == key] for key in editor.hosts}
        return panel_layout.placements(editor._state, owners).get("exporting") == [
            "exporting." + key for key in NATIVE_KEYS["exporting"]]

    def _make(self) -> None:
        self._made = True
        rows, page = self._editor.rows, self._editor.hosts["exporting"].page
        self.layers = FilterCard("Layers to export", "groupBox_exporting_layers", rows[LAYERS].holder)
        rows[LAYERS].holder.layout().addWidget(self.layers)
        for title, name, lines in CARDS:
            card = FilterCard(title, name, page)
            for key, beside in lines:
                line = self.lines[key] = KeyLine(rows[key].button, key, beside, card)
                card.body.addWidget(line)
            self.cards.append(card)

    def set_on(self, on: bool) -> bool:
        """The cards instead of the rows. True when they came or went: the editor places the rows again."""
        on = bool(on) and self.as_placed()
        if on == self.on:
            return False
        if not self._made:
            self._make()
        self.on = on
        rows, host = self._editor.rows, self._editor.hosts["exporting"]
        row = rows[LAYERS]
        if on:
            self.layers.body.addWidget(self.field)
        else:
            row.control.layout().addWidget(self.field)
        row.control.setVisible(not on)
        self.layers.setVisible(on)
        self.layers.hold(row.heading, on)
        row.card, row.anchor = (self.layers, self.layers.anchor) if on else (None, None)
        host.extras = [widget for widget in host.extras if widget not in self.cards] + (self.cards if on else [])
        if on:
            for key, line in self.lines.items():
                field = rows[key].control
                self._loan.take(field, line.field)
                if line.beside:
                    field.setFixedWidth(BESIDE_WIDTH)
        else:
            for card in self.cards:
                host.values.removeWidget(card)
            self._loan.give_back()
        for card in self.cards:
            card.setVisible(on)
        self.sync()
        return True

    def lent(self) -> tuple:
        """The rows whose field is in a card: their holder and their key are out of sight."""
        return LENT if self.on else ()

    def sync(self) -> None:
        if self.on:
            for line in self.lines.values():
                line.sync()
