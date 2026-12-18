# -*- coding: utf-8 -*-
"""What a custom panel says of its twin (ui/controllers/panel_twins.py): a sentence, then Keep both and Merge, at the
top of the panel, where its widgets are looked at. In the colours of the dock (mockup.qss), wherever the panel shows: the
dock, a panel of QGIS, the columns of the panels window. Not in its zones, which lend the widgets of the panels and hide
the panels: the menu of a panel offers the merge there. The Undo of a merge is the line of every gesture taken back
(ui/widgets/undo_line.py), at the foot of the panel, or of the zones.
"""
from __future__ import annotations

from typing import Sequence

from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

NOTE_NAME = "frame_panel_twins"
# Its buttons, in their order: the main one, coloured, last.
BUTTONS = ("keep", "merge")


def _tr(text: str) -> str:
    return QCoreApplication.translate("PanelTwins", text)


class TwinNote(QFrame):
    """A sentence and some of ``BUTTONS``; ``asked`` with the name of the one clicked."""

    asked = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName(NOTE_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 8, 10, 8)
        column.setSpacing(6)
        self.text = QLabel(self)
        self.text.setObjectName("label_panel_twins")
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setWordWrap(True)
        column.addWidget(self.text)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addStretch(1)
        self.buttons = {}
        for name, label in zip(BUTTONS, (_tr("Keep both"), _tr("Merge"))):
            button = QPushButton(label, self)
            button.setObjectName("pushButton_panel_twins_" + name)
            button.setProperty("fm_main", name == "merge")
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, asked=name: self.asked.emit(asked))
            button.hide()
            row.addWidget(button)
            self.buttons[name] = button
        column.addLayout(row)

    def say(self, text: str, buttons: Sequence[str] = (), error: bool = False) -> None:
        """``text``, with the ``buttons`` named; ``error``: it says why something was not done."""
        self.text.setText(text)
        self.setAccessibleName(text)
        if bool(error) != bool(self.text.property("error")):
            self.text.setProperty("error", bool(error))
            self.text.style().unpolish(self.text)
            self.text.style().polish(self.text)
        for name, button in self.buttons.items():
            button.setVisible(name in buttons)

    def shown(self) -> Sequence[str]:
        """The buttons it shows, in their order."""
        return [name for name, button in self.buttons.items() if not button.isHidden()]
