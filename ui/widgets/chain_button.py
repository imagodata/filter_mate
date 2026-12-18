# -*- coding: utf-8 -*-
"""The chain at the middle of the splitter, on its line: closed, the two halves of the dock open together; open, each
one is chosen by its own row of tabs.

It stands over the handle, beside it in the tree of widgets: QSplitter would take a child of its own for a third pane,
and a child of the handle would be disabled with it while one half alone is open.
"""
from __future__ import annotations

from typing import Any, Optional

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSize, Qt
from qgis.PyQt.QtWidgets import QPushButton

WIDTH, HEIGHT = 26, 22
ROOM = 26  # px: the height of the handle that holds it, 2 px above and under the button


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class ChainButton(QPushButton):
    def __init__(self, splitter: Any, dark: Any) -> None:
        super().__init__(splitter.parentWidget())
        self._splitter, self._dark, self._handle = splitter, dark, None
        self.wanted = False  # shown as soon as the handle is
        self.setObjectName("pushButton_dock_chain")
        self.setProperty("fm_chain", "true")
        self.setCheckable(True)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setIconSize(QSize(14, 14))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide()

    def say(self, linked: bool, text: str = "") -> None:
        """``linked``: drawn closed. ``text``: what a click does, when it is not one of the two it always says (a duo
        made of the two panels that show, a panel that opens alone)."""
        self.setChecked(linked)
        text = text or (
            _tr("The upper and the lower panels open together. Click to choose each one separately.") if linked
            else _tr("The upper and the lower panels are chosen separately. Click to open them together."))
        if text != self.toolTip():
            self.setToolTip(text)
            self.setAccessibleName(text)
        self.refresh_icons()

    def refresh_icons(self, dark: Optional[bool] = None) -> None:
        from ..styles.mockup_design import render_icon
        icon = render_icon("chain" if self.isChecked() else "unchain",
                           bool(self._dark()) if dark is None else dark)
        if icon is not None:
            self.setIcon(icon)

    def set_wanted(self, wanted: bool) -> None:
        self.wanted = wanted
        self.place()

    def place(self) -> None:
        """Over the handle as it is now; hidden with it."""
        handle = self._splitter.handle(1) if self._splitter.count() > 1 else None
        if handle is None or not self.wanted:
            self.hide()
            return
        if handle is not self._handle:
            if self._handle is None:
                self._splitter.installEventFilter(self)  # moved in the dock, its handle says nothing
            self._handle = handle
            handle.installEventFilter(self)
        corner = handle.mapTo(self.parentWidget(), handle.rect().topLeft())
        self.move(corner.x() + (handle.width() - WIDTH) // 2, corner.y() + (handle.height() - HEIGHT) // 2)
        self.setVisible(not handle.isHidden())
        self.raise_()

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self.place()
        return False
