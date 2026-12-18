"""A long panel keeps in place what its user looks at.

A scroll area keeps a number of pixels, not what is shown there. In a panel of eleven widgets read in its middle, a
message or a selection said by a widget above moved the rows under the eye by 16 to 64 pixels, the layout session
(whose rows fold) took them out of the view, and a panel detached or brought back to the dock opened at its top.

The rule: at the top it stays at the top, at the bottom it stays at the bottom, and in between the row looked at
(the one with the keyboard, else the one under the pointer, else the first one in view) stays where it is.
"""
from contextlib import contextmanager

from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QCursor
from qgis.PyQt.QtWidgets import QApplication, QScrollArea

TOP, BOTTOM, ROW = "top", "bottom", "row"
SETTLED_MS = 250  # without a change of the layout: the panel is as it will stay


def edge_of(value, maximum):
    """``TOP``, ``BOTTOM`` or ``ROW`` (in between) for a scroll bar at ``value``."""
    if value <= 0:
        return TOP
    return BOTTOM if value >= maximum else ROW


def rows_to_hold(tops, height, focused=None, pointer=None, covered=0):
    """The rows a panel may be held by, the best first; the next ones serve when the first one goes.

    Args:
        tops: ``[(row, top, height)]`` in the order of the panel, the tops from that of the view.
        height: That of the view.
        focused: The row with the keyboard.
        pointer: The height of the pointer in the view; None out of it.
        covered: The height hidden at the top of the view by a bar pinned over it.

    Returns:
        ``[(row, top)]``; the rows in view only, unless none is.
    """
    seen = [(key, top, size) for key, top, size in tops if size > 0 and top < height and top + size > covered]
    pointed = next((key for key, top, size in seen
                    if pointer is not None and pointer >= covered and top <= pointer < top + size), None)

    def rank(row):
        key, top, _size = row
        # A row whose top is above the view comes after those that start in it
        return (key != focused, key != pointed, top < covered, abs(top))
    held = sorted(seen, key=rank) or sorted((row for row in tops if row[2] > 0), key=lambda row: abs(row[1]))
    return [(key, top) for key, top, _size in held]


class ScrollAnchor(QObject):
    """Holds ``page``, the widget of a scroll area, whatever area it is put in."""

    _stirred = pyqtSignal()  # queued: after the layouts, before the panel is painted

    def __init__(self, page, rows, covered=None, paused=None):
        """
        Args:
            page: The content that scrolls.
            rows: () -> ``[(row, widget)]`` in the order of the page.
            covered: () -> the height hidden at the top of the view by a bar pinned over it.
            paused: () -> True while the rows of the page are shown elsewhere: nothing to hold, what was is kept.
        """
        super().__init__(page)
        self._page, self._rows = page, rows
        self._covered, self._paused = covered or (lambda: 0), paused or (lambda: False)
        self._area = self._bar = None
        self._value = 0  # of the bar, as last told
        self._stood = (TOP, [], 0, 0)  # how the panel stood at rest: its edge, its rows, the view, what covered it
        self._whole = True  # it showed whole then: nothing to scroll
        self._came = None  # how it stood when it came into this area
        self._aim = None  # (edge, [(row, top)]) while the layout changes
        self._queued = self._setting = self._shrunk = False
        self._steady = 0  # more than 0: no scroll is the user's now (``steady``)
        self._rest = QTimer(self)
        self._rest.setSingleShot(True)
        self._rest.setInterval(SETTLED_MS)
        self._rest.timeout.connect(self._at_rest)
        self._stirred.connect(self._restore, Qt.ConnectionType.QueuedConnection)
        page.installEventFilter(self)
        self._follow()

    def watch(self, widget):
        """``widget`` is between the page and its rows: they move when it changes."""
        widget.installEventFilter(self)

    def hold(self, row):
        """The layout is about to change because of ``row`` (its settings unfold): it is the one to hold, even at an
        end of the panel."""
        if self._bar is None or self._paused():
            return
        held = [(key, top) for key, top, _size in self._measure() if key == row]
        if held:
            others = rows_to_hold(self._stood[1], self._stood[2], covered=self._stood[3])
            self._aim = (ROW, held + [item for item in others if item[0] != row])
            self._stir()

    @contextmanager
    def steady(self):
        """While widgets of the panel are hidden or built again: hiding the one with the keyboard hands it to the next
        one, and the scroll area goes to that one, wherever it is (the first row, when a session ended)."""
        if self._bar is not None and not self._paused() and self._aim is None:
            self._stir()  # held by how the panel stands now
        self._steady += 1
        try:
            yield
        finally:
            self._steady -= 1

    # --- the area it is in -----------------------------------------------------------

    def _follow(self):
        viewport = self._page.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        if not isinstance(area, QScrollArea) or area.viewport() is not viewport:
            area = None
        if area is self._area:
            return
        self._let_go()
        self._area = area
        self._bar = area.verticalScrollBar() if area is not None else None
        if self._bar is None:
            return  # how it stood is kept for the area it goes to
        if self._whole and self._came is not None:
            # It showed whole where it was (a tall panel of QGIS), which says nothing of the row looked at before.
            self._stood = self._came
        self._came = self._stood
        self._value = self._bar.value()
        self._bar.valueChanged.connect(self._scrolled)
        self._bar.rangeChanged.connect(self._ranged)
        self._stir()

    def _let_go(self):
        """No area any more: it changed, or it (or a row) was deleted under it."""
        bar, self._area, self._bar, self._aim = self._bar, None, None, None
        self._rest.stop()
        if bar is not None:
            for signal, slot in (("valueChanged", self._scrolled), ("rangeChanged", self._ranged)):
                try:
                    getattr(bar, signal).disconnect(slot)
                except (RuntimeError, TypeError):  # gone with its area
                    pass

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        page = getattr(self, "_page", None)
        if page is None:  # Python ending: Qt still calls it once its attributes are gone (PyQt5)
            return False
        kind = event.type()
        try:
            if watched is page:
                if kind == QEvent.Type.ParentChange:
                    self._follow()
                elif kind in (QEvent.Type.Resize, QEvent.Type.LayoutRequest, QEvent.Type.Show):
                    self._stir()
            elif kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.LayoutRequest):
                self._stir()
        except RuntimeError:  # the area, or a row, went away
            self._let_go()
        return False

    # --- what happens to it ----------------------------------------------------------

    def _scrolled(self, value):
        try:
            self._scrolled_to(value)
        except RuntimeError:
            self._let_go()

    def _scrolled_to(self, value):
        if self._bar is None:
            return
        brought_back, self._shrunk = self._shrunk and value == self._bar.maximum(), False
        self._value = value
        if self._setting or brought_back or self._paused():
            return
        if self._steady:
            self._stir()
            return
        self._aim = None  # the user, or a widget brought into view: that is the place to keep
        self._read()

    def _ranged(self, _minimum, maximum):
        # Shorter than where it is: Qt brings it back right after this, nobody scrolled.
        self._shrunk = self._value > maximum
        try:
            self._stir()
        except RuntimeError:
            self._let_go()

    def _stir(self):
        if self._bar is None or self._paused():
            return
        if self._aim is None:
            self._aim = self._choose()
        self._rest.start()
        if not self._queued:
            self._queued = True
            self._stirred.emit()

    def _choose(self):
        edge, tops, height, covered = self._stood
        if edge != ROW:
            return edge, []
        focused, widget = None, QApplication.focusWidget()
        if widget is not None and self._page.isAncestorOf(widget):
            focused = next((key for key, holder in self._rows() if holder is widget or holder.isAncestorOf(widget)),
                           None)
        viewport, pointer = self._area.viewport(), None
        if self._page.isVisible():
            at = viewport.mapFromGlobal(QCursor.pos())
            pointer = at.y() if viewport.rect().contains(at) else None
        return ROW, rows_to_hold(tops, height, focused, pointer, covered)

    def _measure(self):
        """``[(row, top, height)]`` of the rows shown, from the top of the view."""
        offset = self._page.y()
        return [(key, widget.mapTo(self._page, QPoint(0, 0)).y() + offset, widget.height())
                for key, widget in self._rows() if not widget.isHidden()]

    def _read(self):
        """How the panel stands now."""
        if self._bar is None or self._paused():
            return
        maximum = self._bar.maximum()
        self._whole = maximum <= 0
        self._stood = (edge_of(self._bar.value(), maximum), self._measure(), self._area.viewport().height(),
                       self._covered())

    def _restore(self):
        self._queued = False
        try:
            if self._aim is None or self._bar is None or self._paused():
                return
            edge, held = self._aim
            if edge == TOP:
                self._set(0)
            elif edge == BOTTOM:
                self._set(self._bar.maximum())
            else:
                now, covered = {key: top for key, top, _size in self._measure()}, self._covered()
                for key, top in held:
                    if key in now:
                        if covered > self._stood[3] and top >= 0:  # the bar of the session came over it
                            top = max(top, covered)
                        self._set(self._bar.value() + now[key] - top)
                        break
        except RuntimeError:  # the area, or a row, went away
            self._let_go()

    def _set(self, value):
        if value == self._bar.value():
            return
        self._setting = True
        try:
            self._bar.setValue(value)
        finally:
            self._setting = False

    def _at_rest(self):
        try:
            if self._bar is None:
                return
            if not self._page.isVisible():
                return  # laid out when it is shown: the aim waits for it
            self._restore()
            self._aim = None
            self._read()
        except RuntimeError:
            self._let_go()
