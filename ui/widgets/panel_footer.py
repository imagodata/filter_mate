"""What a custom panel says, and « Reset all », always in view at the bottom of what the panel shows.

Laid out under the last widget, they were seen only by who had scrolled to the very end: in a panel of eleven widgets,
an error, « Changes to apply » and « Reset all » were three screens below the choice that made them.

The footer is a child of the page that scrolls, put over its bottom edge, or at its own place when that place is in
view; a room of its height in the layout of the page lets the last widget be seen whole. It goes where the page goes.
"""
from qgis.PyQt.QtCore import QEvent, QPointF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QPainter, QTextLayout, QTextOption
from qgis.PyQt.QtWidgets import QAbstractScrollArea, QHBoxLayout, QLabel, QSizePolicy, QWidget

from .scroll_cues import refresh_cues

FOOTER_NAME = "widget_module_footer"
STATUS_NAME = "label_module_status"
MOST_LINES = 3  # of what it says: it covers the panel


class StatusLabel(QLabel):
    """Words on three lines at most, the last one cut with an ellipsis; whole in the tooltip when they are cut."""

    asked = pyqtSignal()  # a click on it, or Enter or Space, while it leads to a row (``set_leads``)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName(STATUS_NAME)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._leads = False

    def set_leads(self, leads):
        self._leads = bool(leads)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus if leads else Qt.FocusPolicy.NoFocus)
        if leads:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def leads(self):
        return self._leads

    def _lines(self, width):
        layout = QTextLayout(self.text().replace("\n", " "), self.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        lines = []
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1, width))
            lines.append((line.textStart(), line.textLength()))
        layout.endLayout()
        return lines

    def hasHeightForWidth(self):  # noqa: N802 - Qt
        return True

    def heightForWidth(self, width):  # noqa: N802 - Qt
        return max(1, min(MOST_LINES, len(self._lines(width)))) * self.fontMetrics().lineSpacing()

    def sizeHint(self):  # noqa: N802 - Qt
        return QSize(0, self.heightForWidth(self.width()))

    minimumSizeHint = sizeHint  # noqa: N815 - Qt

    def paintEvent(self, _event):  # noqa: N802 - Qt
        text, lines, metrics = self.text().replace("\n", " "), self._lines(self.width()), self.fontMetrics()
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        if self._leads:
            font = self.font()
            font.setUnderline(True)
            painter.setFont(font)
        for number, (start, length) in enumerate(lines[:MOST_LINES]):
            shown = text[start:start + length].rstrip()
            if number == MOST_LINES - 1 and len(lines) > MOST_LINES:
                shown = metrics.elidedText(text[start:], Qt.TextElideMode.ElideRight, self.width())
            x = self.width() - metrics.horizontalAdvance(shown) if self.isRightToLeft() else 0
            painter.drawText(QPointF(x, number * metrics.lineSpacing() + metrics.ascent()), shown)
        painter.end()

    def _tip(self):
        self.setToolTip(self.text() if len(self._lines(self.width())) > MOST_LINES else "")

    def setText(self, text):  # noqa: N802 - Qt
        super().setText(text)
        self._tip()

    def resizeEvent(self, event):  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._tip()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt
        super().mouseReleaseEvent(event)
        if self._leads and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.asked.emit()

    def keyPressEvent(self, event):  # noqa: N802 - Qt
        if self._leads and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.asked.emit()
            return
        super().keyPressEvent(event)


class PanelFooter(QWidget):
    """The words of a panel and its button, over the bottom of ``page``; ``room`` keeps its place in the layout."""

    def __init__(self, page, gap):
        super().__init__(page)
        self.setObjectName(FOOTER_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._page, self._viewport = page, None
        self.room = QWidget(page)
        self.room.hide()
        self.status = StatusLabel(self)
        self.status.hide()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 0, 3)
        row.setSpacing(gap)
        row.addWidget(self.status, 1)
        self._button = None
        self._quiet, self._floats, self._elsewhere = False, True, False
        self.hide()
        page.installEventFilter(self)
        self.room.installEventFilter(self)

    def add_button(self, button):
        self._button = button
        self.layout().addWidget(button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def set_quiet(self, quiet):
        """What it says is true of the panel at rest (« Applies automatically »): under the last row, over none."""
        self._quiet = bool(quiet)

    def set_elsewhere(self, elsewhere):
        """The band over the splitter says what the panel chooses and takes it back: not twice (ui/layout/duo_view.py)."""
        if bool(elsewhere) != self._elsewhere:
            self._elsewhere = bool(elsewhere)
            self.refresh()

    def refresh(self):
        """Shown while it has something to show, as tall as that needs."""
        offers = self._button is not None and not self._button.isHidden()
        shown = (offers or not self.status.isHidden()) and not self._elsewhere
        self._floats = offers or not self._quiet
        self.setVisible(shown)
        self.room.setVisible(shown)
        self.place()

    def place(self):
        if self.isHidden():
            return
        page, viewport = self._page, self._follow()
        width = page.contentsRect().width() - page.layout().contentsMargins().right()
        left = page.layout().contentsMargins().left()
        width = max(1, width - left)
        height = max(self.layout().heightForWidth(width), self.layout().minimumSize().height())
        if self.room.minimumHeight() != height or self.room.maximumHeight() != height:
            self.room.setFixedHeight(height)
        top = self.room.y()
        if viewport is not None and self._floats:
            top = min(top, viewport.height() - page.y() - height)
        self.setGeometry(left, max(0, top), width, height)
        self.raise_()
        over = self.y() < self.room.y()
        if over != bool(self.property("fm_over")):  # a line parts it from the rows it covers (mockup.qss)
            self.setProperty("fm_over", over)
            self.style().unpolish(self)
            self.style().polish(self)
        if viewport is not None:
            try:
                refresh_cues(viewport)  # the shade of the bottom edge stays over it
            except RuntimeError:  # its area is going away
                pass

    def _follow(self):
        """The viewport the page scrolls in, followed for its height; None out of a scroll area."""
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
        try:
            if watched is self._page:
                if kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.ParentChange,
                            QEvent.Type.LayoutRequest):
                    self.place()
            elif watched is self.room:
                if kind in (QEvent.Type.Move, QEvent.Type.Show):
                    self.place()
            elif watched is self._viewport and kind == QEvent.Type.Resize:
                self.place()
        except RuntimeError:  # the page or its area goes away
            pass
        return False

    def changeEvent(self, event):  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "room"):
            self.place()
