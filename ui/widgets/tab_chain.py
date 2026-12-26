# -*- coding: utf-8 -*-
"""What the keyboard and a screen reader are given of a panel. Tab goes through it in the order its layouts show it.

Qt chains the widgets in the order they were made, and puts those of another window at the end when they come in: a row
built again (its choice changed, « Reset all »), moved, or given back by the page of the panels window was the last
Tab stop of the whole window, after fields of other panels.
"""
from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPen
from qgis.PyQt.QtWidgets import QPushButton, QScrollArea, QWidget

FOCUS_RING = 2  # px, the frame of what the keyboard is on


def _held(layout):
    """The widgets of ``layout`` and of the layouts in it, in their order."""
    found = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            found.append(item.widget())
        elif item.layout() is not None:
            found += _held(item.layout())
    return found


def stops(widget) -> list:
    """What takes the keyboard in ``widget``, itself included, in the order it is shown: what no layout places (the
    arrow of a group, in its title) first, then its layout. A field goes with its own parts (a number box, its line)."""
    proxy = widget.focusProxy()
    composite = proxy is not None and widget.isAncestorOf(proxy)
    takes = widget.focusPolicy() != Qt.FocusPolicy.NoFocus
    layout = QWidget.layout(widget)  # some of our own widgets keep theirs in an attribute named ``layout``
    found = [widget] if takes and not (composite and layout is not None) else []
    if isinstance(widget, QScrollArea):
        inner = [widget.widget()] if widget.widget() is not None else []
    elif layout is None:
        inner = [] if found else _children(widget)
    else:
        placed = _held(layout)
        inner = [child for child in _children(widget) if child not in placed] + placed
    for child in inner:
        found += stops(child)
    return found


def _children(widget) -> list:
    """Not the windows: the list a field opens (check_field.py) has its own order."""
    return [child for child in widget.children() if isinstance(child, QWidget) and not child.isWindow()]


def names_joined(name: str, title: str) -> str:
    """The accessible name of a part of a row: what it shows first, then the row it belongs to."""
    return " · ".join(part for part in (name, title) if part)


def opener(widget):
    """The field whose open list holds ``widget``, else ``widget``: a list is a window of its own, which
    ``isAncestorOf`` does not go through."""
    window = widget.window()
    while window.windowType() == Qt.WindowType.Popup and window.parentWidget() is not None:
        widget = window.parentWidget()
        window = widget.window()
    return widget


def draw_focus(painter: QPainter, rect: QRectF, color: QColor, radius: int = 0) -> None:
    """The frame of what the keyboard is on, inside ``rect``."""
    inset = FOCUS_RING / 2
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(color, FOCUS_RING))
    painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), radius, radius)


class KeyedButton(QPushButton):
    """A button framed while the keyboard is on it, not when a click gave it the focus. The frame is drawn: given by
    the theme, a border there changed the size of a button that has another one, or none."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self._framed = True

    def focusInEvent(self, event):  # noqa: N802 - Qt
        super().focusInEvent(event)
        if event.reason() == Qt.FocusReason.MouseFocusReason:
            self._framed = False
        elif event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self._framed = True
        # Else it is given back, by a menu, another window or the end of a pass: framed as it was when it was left

    def mousePressEvent(self, event):  # noqa: N802 - Qt
        self._framed = False  # also when the keyboard was here already
        super().mousePressEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt
        super().paintEvent(event)
        if self._framed and self.hasFocus():
            from ..styles.mockup_design import plugin_is_dark, tokens
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_focus(painter, QRectF(self.rect()), QColor(tokens(plugin_is_dark(self))["fm_text"]), 3)
            painter.end()


def chain(anchor, roots) -> None:
    """Put what takes the keyboard in ``roots``, in their order, right after ``anchor`` in the order of Tab."""
    found = [stop for root in roots for stop in stops(root)]
    policy = anchor.focusPolicy()
    if policy == Qt.FocusPolicy.NoFocus:
        anchor.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Qt chains nothing to a widget that takes no focus
    try:
        for before, after in zip([anchor] + found, found):
            QWidget.setTabOrder(before, after)
    finally:
        if policy == Qt.FocusPolicy.NoFocus:
            anchor.setFocusPolicy(policy)
