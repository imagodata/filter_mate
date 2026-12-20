"""The handle at the foot of a widget being edited: dragged, or with the arrows, it makes the widget taller or shorter
(core/modules/row_shape.py). Drawn as the separator of a duo in the mockup of 16/12/2026: a short bar, muted, in the
middle of a thin band."""
from qgis.PyQt.QtCore import QCoreApplication, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPalette
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

MARK_WIDTH, MARK_HEIGHT, HEIGHT = 44, 4, 12  # px


def _y(event):
    """Where the pointer is, on the screen: the grip moves with the widget it makes taller."""
    place = event.globalPosition() if hasattr(event, "globalPosition") else event.globalPos()
    return int(place.y())


class HeightGrip(QWidget):
    """``dragged(pixels)`` while it is pulled, from where it was pressed; ``dropped(pixels)`` when it is let go;
    ``stepped(steps)`` for an arrow (1: taller, by Down, the foot going down); ``peeked`` when it is taken or left
    (``active``): the widget, hidden by its settings during a session, shows while its height is set. Not as it is
    pressed: the widget would come in above it, and take it away from under the pointer."""

    dragged = pyqtSignal(int)
    dropped = pyqtSignal(int)
    stepped = pyqtSignal(int)
    peeked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("widget_module_row_height_grip")
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        # Clicked, it takes the arrows; not in the order of Tab, where it showed the widget and hid it again: the
        # keyboard has « Taller » and « Shorter » of its menu
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        words = QCoreApplication.translate("LayoutEditor", "Height of the widget: drag, or arrows")
        self.setToolTip(words)
        self.setAccessibleName(words)
        self._from = None  # where the pointer was pressed, while it pulls
        self._shown = False  # its widget shows: it has the keyboard, or it was let go

    def pulling(self):
        return self._from is not None

    def active(self):
        """What it sets is to be seen: it has the keyboard, or was let go."""
        return self._shown

    def _show(self, shown):
        if shown != self._shown:
            self._shown = shown
            self.peeked.emit()

    def mousePressEvent(self, event):  # noqa: N802 - Qt
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = _y(event)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt
        if self._from is not None:
            self.dragged.emit(_y(event) - self._from)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt
        if self._from is not None and event.button() == Qt.MouseButton.LeftButton:
            moved, self._from = _y(event) - self._from, None
            self.update()
            self.dropped.emit(moved)
            self._show(True)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt
        key = event.key()
        if key == Qt.Key.Key_Escape and self._from is not None:
            self._from = None  # let go where it was: the widget shows its height again
            self.update()
            self.dragged.emit(0)
            event.accept()
            return
        held = Qt.KeyboardModifier
        # The arrows carry the keypad flag on macOS and on a numeric pad: no other key held is what counts.
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not bool(event.modifiers() & (
                held.ShiftModifier | held.ControlModifier | held.AltModifier | held.MetaModifier)):
            self.stepped.emit(1 if key == Qt.Key.Key_Down else -1)
            event.accept()
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()  # not the card it is at the foot of: it would fold
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):  # noqa: N802 - Qt
        if self._from is not None:  # hidden while it was pulled (the session ended): nothing is let go, and the
            self._from = None  # widget shows its own height again, as by Escape
            self.dragged.emit(0)
        self._shown = False
        super().hideEvent(event)

    def enterEvent(self, event):  # noqa: N802 - Qt
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event):  # noqa: N802 - Qt
        self.update()
        super().focusInEvent(event)
        if event.reason() != Qt.FocusReason.MouseFocusReason:  # pressed: once let go
            self._show(True)

    def focusOutEvent(self, event):  # noqa: N802 - Qt
        self.update()
        super().focusOutEvent(event)
        if self._from is None:
            self._show(False)

    def paintEvent(self, _event):  # noqa: N802 - Qt
        active = self._from is not None or self.hasFocus() or self.underMouse()
        colour = QColor(self.palette().color(QPalette.ColorRole.Highlight if active else QPalette.ColorRole.WindowText))
        if not active:
            colour.setAlpha(110)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            painter.drawRoundedRect(QRectF((self.width() - MARK_WIDTH) / 2, (self.height() - MARK_HEIGHT) / 2,
                                           MARK_WIDTH, MARK_HEIGHT), 2, 2)
        finally:
            painter.end()
