# -*- coding: utf-8 -*-
"""
Combo boxes and spin boxes of the dock answer the wheel only while they are in use.

The groups of the dock scroll. A wheel turned over them while a list or a number passed under the
pointer changed it, without a click: the feature picked in the single selection, which is the source
geometry of the next filter, moved from 2 to 5 that way. The event now goes on to the parent, which
scrolls.

In use: it has the focus, from a click or the keyboard, and was not scrolled away since. Two ways a guard that only
asks for the focus let the wheel through:

- these widgets have the policy ``WheelFocus``, and Qt gives them the focus just before it delivers a notch of the
  wheel: every real one passed (a wheel sent by a test takes no focus, and hid it);
- a field keeps the focus after its click: scrolled away, then back under the pointer, it stopped the panel there and
  changed.
"""
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt
from qgis.PyQt.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QScrollArea

_GUARDED = 'fm_wheel_guarded'
_USES = (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress)


def has_focus_within(widget, focus_widget) -> bool:
    """``focus_widget`` is ``widget`` or inside it (the line edit of an editable combo box)."""
    return focus_widget is not None and (focus_widget is widget or widget.isAncestorOf(focus_widget))


def _areas(widget):
    """The scroll areas around ``widget``, in its window."""
    parent = None if widget.isWindow() else widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea):
            yield parent
        parent = None if parent.isWindow() else parent.parentWidget()


class _WheelNeedsUse(QObject):
    """On the inputs, and on the line edit of those that have one."""

    def __init__(self, root):
        super().__init__(root)
        self._used = None  # the input in use
        self._place = QPoint()  # where it was on the screen
        self._bars = []  # the scroll bars followed

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind, line = event.type(), isinstance(watched, QLineEdit)
        if kind in _USES:
            self._use(watched.parentWidget() if line else watched)
        elif kind == QEvent.Type.Wheel and not line:  # a line edit ignores the wheel: its box is asked next
            if self._used is not watched or not has_focus_within(watched, QApplication.focusWidget()):
                event.ignore()  # the parent gets it: Qt hands an ignored wheel event on
                return True
        return False

    def _use(self, widget):
        self._used, self._place = widget, widget.mapToGlobal(QPoint(0, 0))
        for area in _areas(widget):
            bar = area.verticalScrollBar()
            if not any(known is bar for known in self._bars):
                self._bars.append(bar)
                bar.valueChanged.connect(self._scrolled)

    def _scrolled(self, _value):
        try:
            if self._used is not None and self._used.mapToGlobal(QPoint(0, 0)) != self._place:
                self._used = None  # scrolled away: it takes the wheel again once clicked
        except RuntimeError:  # deleted
            self._used = None


def guard_input_wheel(root) -> None:
    """Install the guard on the inputs under ``root``, once each (new ones need another call).

    Args:
        root: Goes with its inputs: the guard is its child.
    """
    found = [widget for input_class in (QComboBox, QAbstractSpinBox) for widget in root.findChildren(input_class)
             if not widget.property(_GUARDED)]
    if not found:
        return
    # Direct children only: the guard of a form inside ``root`` goes with that form.
    guard = root.findChild(_WheelNeedsUse, "", Qt.FindChildOption.FindDirectChildrenOnly) or _WheelNeedsUse(root)
    for widget in found:
        if widget.focusPolicy() == Qt.FocusPolicy.WheelFocus:
            widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # a click and Tab, as before
        widget.installEventFilter(guard)
        widget.setProperty(_GUARDED, True)
        for line in widget.findChildren(QLineEdit, "", Qt.FindChildOption.FindDirectChildrenOnly):
            line.installEventFilter(guard)
