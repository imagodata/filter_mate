# -*- coding: utf-8 -*-
"""The panels window: custom panels side by side in a window of their own, for another screen.

* A window of FilterMate, child of the main window of QGIS (it closes with it), and a window of its own all the
  same: moved to another screen, maximized, full screen on the screen it is on (F11 or its button; Escape leaves).
* Its panels are columns of a splitter, each under its title and a button that brings it back to the dock (its
  menu on the title: that of its chip). The pages are those of the dock, moved by ui/layout/section_panels.py the
  way it moves them to a panel of QGIS: the same widgets, the same passes, the buttons of the section with it.
* Closed, its panels go back to the dock; with none left, it closes. What it holds, in what order, the widths of
  its columns and where it stands are kept with the layout of the project (core/modules/panels_window.py).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, QRect, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence, QPainter, QPen
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QSplitter, QVBoxLayout, QWidget

try:
    from qgis.PyQt.QtGui import QShortcut
except ImportError:  # QGIS < 3.34.2 (Qt5): QShortcut is in QtWidgets
    from qgis.PyQt.QtWidgets import QShortcut

from .dock_chrome import TITLE_BUTTON, TITLE_GLYPH, DockTitleButton, _title_colors
from .section_registry import REGISTRY

WINDOW_NAME = "FilterMatePanelsWindow"
CONTENTS_NAME = "dockWidgetContents"  # the rules of the style sheets of the dock all start from this name
MARGIN = 2  # as the contents of the dock and of its panels
GAP = 6  # between two columns: the handle of the splitter


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


class _Button(DockTitleButton):
    """A square badge with the look of those of the title of the dock: back to the dock (the glyph of its float
    button), or full screen (four corners, turned in while the window is full screen)."""

    BACK = "back"
    FULL = "full_screen"

    def __init__(self, kind: str, dock: Any, tooltip: str, parent: QWidget) -> None:
        super().__init__(DockTitleButton.FLOAT, dock, tooltip, parent)
        self._mine = kind
        self.inward = False
        self.setObjectName(f"toolButton_panels_window_{kind}")

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self._mine != self.FULL:
            super().paintEvent(event)
            return
        background, hover, pressed, glyph = _title_colors(self._dock)
        fill = pressed if self.isDown() else (hover if self.underMouse() else background)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(QRectF(self.rect()), 4, 4)
            pen = QPen(QColor(glyph), 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            center = QRectF(self.rect()).center()
            half, arm = TITLE_GLYPH / 2 + 1, 3.0
            # Out: a bracket in each corner. In (full screen): the brackets turned, their points toward the middle.
            reach, way = (half - arm, 1) if self.inward else (half, -1)
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                corner = QPointF(center.x() + sx * reach, center.y() + sy * reach)
                painter.drawLine(corner, QPointF(corner.x() + way * sx * arm, corner.y()))
                painter.drawLine(corner, QPointF(corner.x(), corner.y() + way * sy * arm))
        finally:
            painter.end()


class _Title(QLabel):
    """The title of a column, cut with an ellipsis rather than widen the column."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._full = ""
        self.setObjectName("label_panels_window_title")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def set_title(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def full(self) -> str:
        return self._full

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, self.width()))
        if shown != self.text():
            self.setText(shown)


class _Column(QWidget):
    """A panel of the window: its title and its button above, its page below (it scrolls when the window is lower
    than it), then the bar of its buttons when it carries them (ui/layout/section_bars.py)."""

    def __init__(self, key: str, page: QWidget, window: "PanelsWindow") -> None:
        super().__init__(window.splitter)
        self.key = key
        self.page = page
        self.setObjectName("widget_panels_window_column")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.header = QWidget(self)
        self.header.setObjectName("widget_panels_window_header")
        self.header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self.header)
        row.setContentsMargins(8, 3, 4, 3)
        row.setSpacing(4)
        self.title = _Title(self.header)
        row.addWidget(self.title, 1)
        self.back = _Button(_Button.BACK, window.dock, _tr("Bring back to the dock"), self.header)
        self.back.clicked.connect(lambda: window.back_asked.emit(self.key))
        row.addWidget(self.back, 0, Qt.AlignmentFlag.AlignVCenter)
        self.header.setFixedHeight(TITLE_BUTTON + 6)
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(
            lambda pos: window.menu_asked.emit(self.key, self.header.mapToGlobal(pos)))
        self.area = QScrollArea(self)
        self.area.setObjectName("scrollArea_panels_window")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidget(page)
        column.addWidget(self.header)
        column.addWidget(self.area, 1)
        page.show()
        page.installEventFilter(self)  # its rows change (a widget added, a panel edited): the width it needs too
        self._fit_width()
        self.retitle()

    def _fit_width(self) -> None:
        """Never narrower than its page: the splitter stops there, rather than cut the rows with a scroll bar."""
        need = self.page.minimumSizeHint().width()
        if need > 0:
            self.area.setMinimumWidth(need + self.area.verticalScrollBar().sizeHint().width())

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is self.page and event.type() == QEvent.Type.LayoutRequest:
            self._fit_width()
        return False

    def retitle(self) -> None:
        section = REGISTRY.get(self.key)
        self.title.set_title(section.title if section is not None else self.key)

    def release(self, home: Optional[QWidget]) -> Optional[QWidget]:
        """The page, out of the column; anything else the column was given (the bar of the buttons of the section,
        when the way back did not take it first) waits hidden in ``home``: it would be deleted with the column."""
        page = self.page
        page.removeEventFilter(self)
        if self.area.widget() is page:
            self.area.takeWidget()
        layout = self.layout()
        for index in reversed(range(layout.count())):
            widget = layout.itemAt(index).widget()
            if widget is None or widget is self.header or widget is self.area:
                continue
            layout.removeWidget(widget)
            if home is not None:
                widget.setParent(home)
                widget.hide()
        return page


class PanelsWindow(QWidget):
    """The window: its panels in columns, in the order of ``members``."""

    closed_by_user = pyqtSignal()
    back_asked = pyqtSignal(str)  # the button of a column: its panel back to the dock
    menu_asked = pyqtSignal(str, object)  # a right click on the title of a column, at this place of the screen

    def __init__(self, parent: Optional[QWidget], dock: Any) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.dock = dock
        self.members: List[str] = []
        self._columns: Dict[str, _Column] = {}
        self._current: Optional[str] = None
        self._normal: Optional[QRect] = None  # the last geometry seen neither maximized nor full screen
        self._was_maximized = False  # before full screen: what leaving it goes back to
        self.placed = False  # shown once at least: where it stands is its own, not that of the layout read
        self.setObjectName(WINDOW_NAME)
        self.setWindowTitle(_tr("FilterMate panels"))
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowMinMaxButtonsHint
                            | Qt.WindowType.WindowCloseButtonHint)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.contents = QWidget(self)
        self.contents.setObjectName(CONTENTS_NAME)
        body = QVBoxLayout(self.contents)
        body.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        body.setSpacing(MARGIN)
        self.bar = QWidget(self.contents)
        self.bar.setObjectName("widget_panels_window_bar")
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        self.full_button = _Button(_Button.FULL, dock, "", self.bar)
        self.full_button.clicked.connect(self.toggle_full_screen)
        row.addWidget(self.full_button)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self.contents)
        self.splitter.setObjectName("splitter_panels_window")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(GAP)
        body.addWidget(self.bar)
        body.addWidget(self.splitter, 1)
        outer.addWidget(self.contents)
        self._full_key = QShortcut(QKeySequence("F11"), self)
        self._full_key.setContext(Qt.ShortcutContext.WindowShortcut)
        self._full_key.activated.connect(self.toggle_full_screen)
        self._say_full_screen()

    # --- its panels -------------------------------------------------------------------

    def add(self, key: str, page: QWidget, index: Optional[int] = None) -> None:
        """``page`` as the panel ``key``, at ``index`` of the columns (last without one)."""
        members = [name for name in self.members if name != key]
        at = len(members) if index is None else max(0, min(index, len(members)))
        column = _Column(key, page, self)
        self.splitter.insertWidget(at, column)
        self._columns[key] = column
        self.members = members[:at] + [key] + members[at:]
        self._current = key

    def take(self, key: str) -> Optional[QWidget]:
        """The page of ``key``, out of the window (the bar of its buttons left before); None when it is not here."""
        column = self._columns.pop(key, None)
        if column is None:
            return None
        page = column.release(getattr(self.dock, CONTENTS_NAME, None))
        column.hide()
        column.setParent(None)
        column.deleteLater()
        self.members = [name for name in self.members if name != key]
        if self._current == key:
            self._current = self.members[0] if self.members else None
        return page

    def open(self, key: Optional[str]) -> None:
        """Every panel of the window is in view: ``key`` is only the one asked for last."""
        if key in self._columns:
            self._current = key

    def current(self) -> Optional[str]:
        return self._current

    def focused(self) -> Optional[str]:
        """The panel the focus is in, else the one asked for last."""
        widget = self.focusWidget()
        if widget is not None:
            for key, column in self._columns.items():
                if column.isAncestorOf(widget):
                    return key
        return self._current

    def page(self, key: str) -> Optional[QWidget]:
        column = self._columns.get(key)
        return column.page if column is not None else None

    def box_layout(self, key: str) -> Any:
        """The column of ``key``: its title, its page, then the bar of its buttons."""
        column = self._columns.get(key)
        return column.layout() if column is not None else None

    def column(self, key: str) -> Optional[_Column]:
        return self._columns.get(key)

    def retitle(self, key: Optional[str] = None) -> None:
        for name, column in self._columns.items():
            if key is None or name == key:
                column.retitle()

    def set_order(self, order: Sequence[str]) -> None:
        wanted = [key for key in order if key in self._columns] + [key for key in self.members if key not in order]
        for index, key in enumerate(wanted):
            if self.splitter.indexOf(self._columns[key]) != index:
                self.splitter.insertWidget(index, self._columns[key])
        self.members = wanted

    # --- the widths of the columns ------------------------------------------------------

    def sizes(self) -> List[int]:
        return list(self.splitter.sizes()) if self.members else []

    def set_sizes(self, sizes: Sequence[int]) -> bool:
        """The columns at these widths (in proportion: the splitter fits them to its width); False when they do
        not fit the columns."""
        if len(sizes) != len(self.members) or not self.members or sum(sizes) <= 0:
            return False
        self.splitter.setSizes([max(1, int(size)) for size in sizes])
        return True

    def share(self) -> None:
        """Every column as wide as the others."""
        if self.members:
            room = max(self.splitter.width(), len(self.members))
            self.splitter.setSizes([room // len(self.members)] * len(self.members))

    # --- where it stands ----------------------------------------------------------------

    def normal_geometry(self) -> QRect:
        """Where it stands out of maximized and full screen (what is kept, and put back)."""
        if self._normal is None or not (self.isMaximized() or self.isFullScreen()):
            return QRect(self.geometry())
        return QRect(self._normal)

    def full_screen(self) -> bool:
        return self.isFullScreen()

    def maximized(self) -> bool:
        """Maximized, or full screen from maximized: what it comes back to."""
        return self.isMaximized() or (self.isFullScreen() and self._was_maximized)

    def show_as(self, geometry: QRect, maximized: bool, full_screen: bool) -> None:
        """Shown at ``geometry`` (whole on one screen: core/modules/panels_window.placed), then maximized or full
        screen on that screen as it was."""
        self._normal = QRect(geometry)
        self.setGeometry(geometry)
        self._was_maximized = bool(maximized)
        self.placed = True
        if full_screen:
            self.showFullScreen()
        elif maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self._say_full_screen()

    def toggle_full_screen(self) -> None:
        """Full screen on the screen the window is on, or back to how it was before."""
        if self.isFullScreen():
            self.leave_full_screen()
            return
        self._was_maximized = self.isMaximized()
        self.showFullScreen()
        self._say_full_screen()

    def leave_full_screen(self) -> None:
        if not self.isFullScreen():
            return
        if self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
            if self._normal is not None:
                self.setGeometry(self._normal)
        self._say_full_screen()

    def _say_full_screen(self) -> None:
        full = self.isFullScreen()
        self.full_button.inward = full
        self.full_button.setToolTip(_tr("Leave full screen (Esc)") if full else _tr("Full screen (F11)"))
        self.full_button.update()

    # --- events -------------------------------------------------------------------------

    def _note_normal(self) -> None:
        if self.isVisible() and not (self.isMaximized() or self.isFullScreen() or self.isMinimized()):
            self._normal = QRect(self.geometry())

    def moveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().moveEvent(event)
        self._note_normal()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._note_normal()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._say_full_screen()

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        # Only the keys no widget of a panel took: Escape in a field, or ending a layout session, stays theirs.
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.leave_full_screen()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().closeEvent(event)
        self.closed_by_user.emit()
