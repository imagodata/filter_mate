"""The height a panel leaves free goes to the widgets that show more with it.

A list stops at eight values and scrolls, a histogram is drawn 64 px high: in a panel with room to spare, the list
scrolled over an empty band. What is left is shared between the lists that hide values and the charts that draw larger
(``RowControl.offer_height``), and taken back as soon as the panel needs it: a panel never scrolls because of it.
"""
from qgis.PyQt.QtCore import QEvent, QObject, QTimer
from qgis.PyQt.QtWidgets import QAbstractScrollArea

from ...core.modules.room import shares

MOST_ROUNDS = 6  # passes that follow one another without a resize: each one is followed by a layout request


def _tell(widget, page):
    """``widget`` took another height: the sizes kept by the layouts around it, up to ``page``, are read again at once.
    Qt tells them one level for each turn of its loop: the next pass counted heights of before."""
    while widget is not None and widget is not page:
        widget.updateGeometry()
        widget = widget.parentWidget()


def _height(control, name):
    method = getattr(control, name, None)
    return max(0, int(method())) if callable(method) else 0


class PanelRoom(QObject):
    """Shares the free height of ``page``, the content of a scroll area."""

    def __init__(self, page, controls, paused):
        """
        Args:
            page: The panel.
            controls: () -> the row controls it shows, in their order.
            paused: () -> True while its rows are edited or shown elsewhere: they keep the height they have.
        """
        super().__init__(page)
        self._page, self._controls, self._paused = page, controls, paused
        self._viewport, self._rounds = None, 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.fill)
        page.installEventFilter(self)

    def natural(self):
        """The height the panel needs, nothing offered to its widgets."""
        page, layout = self._page, self._page.layout()
        if layout.hasHeightForWidth() and page.width() > 0:
            height = layout.totalHeightForWidth(page.width())
        else:
            height = layout.totalSizeHint().height()
        return max(0, height - sum(_height(control, "taken_height") for control in self._controls()))

    def more(self):
        """The height its widgets can still use beyond that."""
        return sum(_height(control, "more_height") for control in self._controls())

    def fill(self):
        try:
            viewport = self._follow()
            if viewport is None or self._paused() or self._rounds >= MOST_ROUNDS or not self._page.isVisible():
                return
            controls = self._controls()
            given = shares(viewport.height() - self.natural(), [_height(control, "more_height") for control in controls])
            changed = False
            for control, height in zip(controls, given):
                before = _height(control, "taken_height")
                if callable(getattr(control, "offer_height", None)) and height != before:
                    if control.offer_height(height) != before:
                        changed = True
                        for inside in (control.values, control.chart, control.histogram):
                            _tell(inside, self._page)
            self._rounds = self._rounds + 1 if changed else 0
        except RuntimeError:  # the panel or its area goes away
            pass

    def _follow(self):
        """The viewport the panel scrolls in, followed for its height; None out of a scroll area."""
        viewport = self._page.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        if not isinstance(area, QAbstractScrollArea) or area.viewport() is not viewport:
            viewport = None
        if viewport is not self._viewport:
            if self._viewport is not None:
                try:
                    self._viewport.removeEventFilter(self)
                except RuntimeError:  # gone with its area
                    pass
            if viewport is not None:
                viewport.installEventFilter(self)
            self._viewport = viewport
        return viewport

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if kind in (QEvent.Type.Resize, QEvent.Type.Show) or (kind == QEvent.Type.LayoutRequest
                                                              and watched is self._page):
            if watched is not self._page and (kind == QEvent.Type.Show or (
                    kind == QEvent.Type.Resize and event.size().height() != event.oldSize().height())):
                self._rounds = 0  # another height to share; the page is resized by each pass, and a scroll bar that
                # comes or goes changes the width only
            self._timer.start()
        return False
