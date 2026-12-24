# -*- coding: utf-8 -*-
"""A line that offers to take back what was just done, for a few seconds, over the foot of a panel.

Simon, 18/12/2026, on the chain of the splitter: a gesture that undoes something without asking says so where it was
made, « Duo undone: Undo », and goes. ``offer_undo`` serves every such gesture (a duo the chain undid, two panels
merged into one): one line for each place, the last offer taking the place of the one before.

    line = offer_undo(host, text, undo, seconds=SECONDS)

* ``host``: the widget the line stands over, at its bottom edge (a panel, a page), across its width.
* ``text``: what was done, one short sentence, already translated.
* ``undo``: called by « Undo ». It returns "" (or None) when it took the gesture back: the line goes. Any other
  text is why it did not, said in the line for a few seconds, « Undo » gone. An exception is logged and said as
  « It could not be undone. » (``not_undone()``). A ``Later`` (a text too) is why not now, a filtering under way or a
  layout edited: said in the line, « Undo » stays, and its time starts again.

The line stands at the bottom of what shows of the host: a page that scrolls in an area keeps it at the foot of the
area, over the foot of a panel (``PanelFooter``) when that one shows, and right of its margin of actions
(``ActionMargin``), whose buttons float over the panel and stay in sight. A host laid out in a column keeps a room of
its height under its last widget while the line shows, as the foot of a panel does: « 3 panels added · Undo » covered
the last widget of the first panel until it was closed (audit of 23/12/2026, B4). The line then stands in a margin of
its own; over a page scrolled elsewhere it still floats at the foot of what shows, and the end of the page is clear. It goes after ``seconds`` (the time stops
while the mouse is over it), by its cross, once used, and when its host closes, or stays hidden (a dock laid out again
hides and shows its pages: that keeps the line). ``dismiss_undo(host)`` takes it away earlier. ``line.gone`` says it
went: what would change what ``undo`` puts back waits for it (the pass of two panels merged that filter directly).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAbstractScrollArea, QBoxLayout, QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget,
)

from .panel_footer import FOOTER_NAME

logger = logging.getLogger("FilterMate")

LINE_NAME = "frame_undo_line"
ROOM_NAME = "widget_undo_line_room"  # its place under the last widget of its host, while it shows
SECONDS = 8.0  # to read a line and reach its button
SAID_SECONDS = 5.0  # a refusal, in its place
BACK_SECONDS = 3.0  # left once the mouse leaves it
MARGIN = 6
HIDDEN_MS = 250  # a host hidden longer than this takes the line with it
ACTIONS_NAME = "widget_module_actions"  # ui/widgets/action_margin.py: the margin of actions of a panel


def _tr(text: str) -> str:
    return QCoreApplication.translate("UndoLine", text)


def not_undone() -> str:
    """What the line says when ``undo`` could not take the gesture back and has no reason of its own."""
    return _tr("It could not be undone.")


class Later(str):
    """What ``undo`` returns when it cannot take the gesture back now, but may in a moment: the line says why and keeps
    « Undo ». A plain text is a refusal for good."""


def _viewport_of(host: Any) -> Any:
    """The viewport ``host`` scrolls in, None out of a scroll area (as ``PanelFooter._follow``)."""
    viewport = host.parentWidget()
    area = viewport.parentWidget() if viewport is not None else None
    return viewport if isinstance(area, QAbstractScrollArea) and area.viewport() is viewport else None


class UndoLine(QFrame):
    """What was done, « Undo » and a cross, over the bottom of ``host``."""

    gone = pyqtSignal()  # it offers nothing any more: used, closed, its time over, its host hidden for good

    def __init__(self, host: Any, text: str, undo: Callable[[], Optional[str]], seconds: float = SECONDS) -> None:
        super().__init__(host)
        self.setObjectName(LINE_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"QFrame#{LINE_NAME} {{ background: palette(window); border: 1px solid palette(mid); border-radius: 4px; }}")
        self._host, self._undo, self._used = host, undo, False
        # The area the host scrolls in, the foot of its panel and its margin of actions, followed (``_watch``)
        self._viewport: Any = None
        self._footer: Any = None
        self._actions: Any = None
        self._room: Any = None  # its place in the column of its host (``_reserve``)
        self.label = QLabel(text, self)
        self.label.setObjectName("label_undo_line")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.button = QToolButton(self)
        self.button.setObjectName("button_undo_line")
        self.button.setText(_tr("Undo"))
        self.close_button = QToolButton(self)
        self.close_button.setObjectName("button_undo_line_close")
        self.close_button.setAutoRaise(True)
        self.close_button.setText("\u2715")
        self.close_button.setToolTip(_tr("Close"))
        self.close_button.setAccessibleName(_tr("Close"))
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 4, 4, 4)
        row.setSpacing(6)
        row.addWidget(self.label, 1)
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._hidden = QTimer(self)  # a timer of its own: gone with the line, it never calls a line deleted
        self._hidden.setSingleShot(True)
        self._hidden.timeout.connect(self._gone_if_hidden)
        self._time = int(max(0.0, seconds) * 1000)
        self.button.clicked.connect(lambda _checked=False: self._on_undo())
        self.close_button.clicked.connect(lambda _checked=False: self.dismiss())
        host.installEventFilter(self)
        self.place()
        self.show()
        self.raise_()
        self._timer.start(self._time)

    def text(self) -> str:
        return self.label.text()

    def offers(self) -> bool:
        """« Undo » can still be clicked."""
        return not self._used and self._host is not None

    def _on_undo(self) -> None:
        if not self.offers():
            return
        self._used = True
        try:
            refusal = self._undo()
        except Exception:  # what took it back failed: said, never raised into the event loop
            logger.warning("Undo from the line of a panel failed", exc_info=True)
            refusal = not_undone()
        if not refusal:
            self.dismiss()
            return
        later = isinstance(refusal, Later)
        self._used = not later  # not now: « Undo » can be clicked again, its time starts again
        self.label.setText(str(refusal))
        if not later:
            self.button.hide()
            self._time = int(SAID_SECONDS * 1000)
        self.place()
        if not self.underMouse():  # the mouse that clicked is still over it: its time starts when it leaves
            self._timer.start(self._time)

    def dismiss(self) -> None:
        host, self._host = self._host, None
        try:
            self._timer.stop()
            self._hidden.stop()
        except RuntimeError:  # deleted with its host
            return
        for watched in (host, self._viewport, self._footer, self._actions):
            if watched is not None:
                try:
                    watched.removeEventFilter(self)
                except RuntimeError:  # it went first
                    pass
        self._viewport = self._footer = self._actions = None
        self._free(host)
        try:
            self.hide()
            self.deleteLater()
            if host is not None:  # once: what waited for it goes on
                self.gone.emit()
        except RuntimeError:  # deleted with its host
            pass

    def place(self) -> None:
        """Across the bottom of what shows of the host, over the foot of its panel and right of its margin of
        actions, as tall as its words need."""
        host = self._host
        if host is None:
            return
        try:
            viewport, footer, actions = self._watch()
            left = MARGIN
            if actions is not None and actions.isVisible():  # its buttons stay over the panel: never under the line
                left = max(left, actions.geometry().right() + 1 + MARGIN)
            width = max(1, host.width() - left - MARGIN)
            layout = self.layout()
            height = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else layout.totalSizeHint().height()
            height = max(height, self.button.sizeHint().height() + 8)
            self._reserve(footer, height + MARGIN)
            bottom = host.height()
            if viewport is not None:  # a page taller than its area: the foot of the area, where it scrolled to
                bottom = min(bottom, viewport.height() - host.y())
            if footer is not None and footer.isVisible():
                bottom = min(bottom, footer.y())
            self.setGeometry(left, max(0, bottom - height - MARGIN), width, height)
            self.raise_()
        except RuntimeError:  # the host or its area goes away
            pass

    def _reserve(self, footer: Any, height: int) -> None:
        """A room ``height`` high under the last widget of a host laid out in a column, above the room of the foot of
        its panel: the line stands there, over none of what the host shows. Another host is left as it is."""
        layout = self._host.layout()
        if not isinstance(layout, QBoxLayout) or layout.direction() != QBoxLayout.Direction.TopToBottom:
            return
        if self._room is None:
            self._room = QWidget(self._host)
            self._room.setObjectName(ROOM_NAME)
            below = getattr(footer, "room", None)
            at = layout.indexOf(below) if below is not None else -1
            layout.insertWidget(at, self._room)  # -1: at the end
        if self._room.minimumHeight() != height or self._room.maximumHeight() != height:
            self._room.setFixedHeight(height)

    def _free(self, host: Any) -> None:
        """Its room given back to the host: what it shows takes its place again."""
        room, self._room = self._room, None
        if room is None:
            return
        try:
            layout = host.layout() if host is not None else None
            if layout is not None:
                layout.removeWidget(room)
            room.hide()
            room.setParent(None)  # out of its host at once: nothing finds it while it waits to be deleted
            room.deleteLater()
        except RuntimeError:  # deleted with its host
            pass

    def _watch(self) -> Any:
        """The viewport the host scrolls in, the foot of its panel and its margin of actions, each followed by this
        line while they last."""
        host = self._host
        viewport = _viewport_of(host)
        footer, actions = (host.findChild(QWidget, name, Qt.FindChildOption.FindDirectChildrenOnly)
                           for name in (FOOTER_NAME, ACTIONS_NAME))
        for name, now in (("_viewport", viewport), ("_footer", footer), ("_actions", actions)):
            was = getattr(self, name)
            if now is not was:
                if was is not None:
                    try:
                        was.removeEventFilter(self)
                    except RuntimeError:  # gone already
                        pass
                if now is not None:
                    now.installEventFilter(self)
                setattr(self, name, now)
        return viewport, footer, actions

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        kind = event.type()
        if watched is self._host:
            if kind in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.ParentChange, QEvent.Type.Show):
                self.place()  # Move: the page scrolled in its area
            elif kind == QEvent.Type.Close:
                self.dismiss()
            elif kind == QEvent.Type.Hide:
                # A host hidden for good takes the line with it; one the dock lays out again shows it again at once
                self._hidden.start(HIDDEN_MS)
        elif watched is self._viewport:
            if kind == QEvent.Type.Resize:
                self.place()
        elif watched is self._footer or watched is self._actions:
            if kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
                self.place()  # the foot or the margin comes, goes or grows: the line stays clear of it
        return False

    def _gone_if_hidden(self) -> None:
        host = self._host
        try:
            if host is not None and not host.isVisible():
                self.dismiss()
        except RuntimeError:  # the host went
            self.dismiss()

    def enterEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._timer.stop()  # read, or about to be clicked: it waits
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self._host is not None:
            self._timer.start(int(BACK_SECONDS * 1000))
        super().leaveEvent(event)


def shown_line(host: Any) -> Optional[UndoLine]:
    """The line over ``host``, None when it has none."""
    for child in host.findChildren(UndoLine, LINE_NAME, Qt.FindChildOption.FindDirectChildrenOnly):
        if child.offers() or child.isVisible():
            return child
    return None


def dismiss_undo(host: Any) -> None:
    for child in host.findChildren(UndoLine, LINE_NAME, Qt.FindChildOption.FindDirectChildrenOnly):
        child.dismiss()


def offer_undo(host: Any, text: str, undo: Callable[[], Optional[str]], seconds: float = SECONDS) -> UndoLine:
    """Say ``text`` over the foot of ``host`` with « Undo », which calls ``undo`` (see the head of this file)."""
    dismiss_undo(host)
    return UndoLine(host, text, undo, seconds)
