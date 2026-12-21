# -*- coding: utf-8 -*-
"""The line above each half of the dock: the name of its panel, its menu, and the arrow that folds it.

AGENT has the whole dock and no button on its line (asked on 21/12/2026): its name, and the label that says where its
requests go beside it. Its button of the row, or a tab, puts the panels back; the menu of its button is the one of a
right click on the line.
"""
from __future__ import annotations

from typing import Any, Optional

from qgis.PyQt.QtCore import QCoreApplication, QPoint, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

HEIGHT = 26
BUTTON = 24


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class HalfHeader(QWidget):
    fold_asked = pyqtSignal()
    menu_asked = pyqtSignal(QPoint)  # a place of the screen

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_half_header")
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._key, self._open, self._dark = "", True, False
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(2, 0, 0, 0)
        self.row.setSpacing(2)
        self.title = QLabel(self)
        self.title.setObjectName("label_half_title")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.row.addWidget(self.title, 1)
        self.menu_button = self._button("menu", self._ask_menu)
        self.fold_button = self._button("fold", self.fold_asked.emit)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda place: self.menu_asked.emit(self.mapToGlobal(place)))

    def _button(self, name: str, run: Any) -> QPushButton:
        button = QPushButton(self)
        button.setObjectName("pushButton_half_" + name)
        button.setProperty("fm_half", "true")
        button.setFixedSize(BUTTON, BUTTON)
        button.setIconSize(QSize(14, 14))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: run())
        self.row.addWidget(button)
        return button

    def _ask_menu(self) -> None:
        self.menu_asked.emit(self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height())))

    def key(self) -> str:
        return self._key

    def is_open(self) -> bool:
        return self._open

    def set_section(self, key: str, title: str, is_open: bool, foldable: bool, dark: bool) -> None:
        """``foldable``: the other half is open, this one may fold; a folded half always opens again."""
        agent = key == "agent"
        self._key, self._open, self._dark = key, is_open, dark
        self.title.setText(title)
        self.title.setToolTip(title)
        self.menu_button.setVisible(not agent)  # the right click on the line, as on its button of the row
        self.fold_button.setVisible(not agent and (foldable or not is_open))
        text = (_tr("Fold {title}") if is_open else _tr("Open {title}")).format(title=title)
        self._say(self.fold_button, text)
        self._say(self.menu_button, _tr("Options of {title}").format(title=title))
        self.refresh_icons(dark)

    @staticmethod
    def _say(button: QPushButton, text: str) -> None:
        button.setToolTip(text)
        button.setAccessibleName(text)

    def refresh_icons(self, dark: Optional[bool] = None) -> None:
        from ..styles.mockup_design import render_icon
        self._dark = self._dark if dark is None else bool(dark)
        for button, icon_key in ((self.menu_button, "more"), (self.fold_button, "fold" if self._open else "unfold")):
            icon = render_icon(icon_key, self._dark)
            if icon is not None:
                button.setIcon(icon)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self.fold_button.isVisible():
            self.fold_asked.emit()
        super().mouseDoubleClickEvent(event)
