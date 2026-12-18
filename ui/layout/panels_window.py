# -*- coding: utf-8 -*-
"""The panels window: custom panels side by side in a window of their own, for another screen.

* A window of FilterMate, child of the main window of QGIS (it closes with it), and a window of its own all the
  same: moved to another screen, maximized, full screen on the screen it is on (F11 or its button; Escape leaves).
* Its panels are columns of a splitter, each under its title and a button that brings it back to the dock (its
  menu on the title: that of its chip). The pages are those of the dock, moved by ui/layout/section_panels.py the
  way it moves them to a panel of QGIS: the same widgets, the same passes, the buttons of the section with it.
  Narrower than its columns, it scrolls across them rather than leave the screen.
* Or in zones (the default, ui/layout/panels_zones.py): every widget of its panels by what it does, the figures in
  a row, what chooses in a rail, what shows in tiles. The banner above says what waits for Filter, and acts on the
  panels it names.
* Two tabs in its banner: « Dashboard », its panels in columns or in zones, and « Relations », the map of what the
  panels of the project read (ui/layout/relations_view.py), which changes nothing: the actions of the banner give
  way to its legend.
* « Map » in the banner of the dashboard shows the map of the project in the middle (ui/layout/window_map.py):
  between the rail and the tiles in zones, at the right of the columns. Hidden until the user shows it: with one
  screen, the map of QGIS is beside the dock already.
* Closed by the user, its panels go back to the dock; with none left, it closes. What it holds, in what order, the
  widths of its columns, columns or zones, its map and where it stands are kept with the layout of the project
  (core/modules/panels_window.py).
* It never takes the focus by itself (a project opened, Undo): only when the user asks for it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence, QPainter, QPen
from qgis.PyQt.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                                 QSplitter, QStackedWidget, QStyle, QStyleOptionButton, QStylePainter, QToolButton,
                                 QVBoxLayout, QWidget)

try:
    from qgis.PyQt.QtGui import QShortcut
except ImportError:  # QGIS < 3.34.2 (Qt5): QShortcut is in QtWidgets
    from qgis.PyQt.QtWidgets import QShortcut

from ...core.modules.panels_window import (COLUMN_WIDTH, COLUMNS, MAP_LEAST, MAP_SHARE, ZONES, clean_adjustments,
                                           clean_map, layout_of, map_beside_columns, map_split)
from .dock_chrome import TITLE_BUTTON, TITLE_GLYPH, DockTitleButton, _title_colors
from .section_registry import REGISTRY
from .window_map import WindowMap

WINDOW_NAME = "FilterMatePanelsWindow"
CONTENTS_NAME = "dockWidgetContents"  # the rules of the style sheets of the dock all start from this name
MARGIN = 2  # as the contents of the dock and of its panels
GAP = 6  # between two columns: the handle of the splitter
ACTIONS = ("filter", "undo", "redo", "unfilter")  # of the banner, as the buttons of the dock it takes its icons from
DASHBOARD, RELATIONS = "dashboard", "relations"  # its two tabs
# Narrower than this, the banner keeps its room for its tabs and for what waits for Filter: its name is in the title
# of the window. (The tabs took the room of the notes: at 900 px, what waits was cut to a word.)
HEADING_FROM = 1200


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


class _Tab(QPushButton):
    """A button of words of the banner (its tabs, Columns | Zones, Map): its word, cut with « … » when the banner
    lacks room (its tooltip says what it does), so that the window is no wider for its words: narrow, it still shows
    its columns."""

    LEAST = 36

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(text, parent)
        # No wider than its word, and narrower when the banner lacks room (a button does not shrink by itself)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        hint = super().sizeHint()
        return QSize(min(hint.width(), self.LEAST), hint.height())

    def _option(self) -> QStyleOptionButton:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        room = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self).width()
        # One pixel of slack: a width rounded down by the layout does not cut a word that fits.
        option.text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room + 1)
        return option

    def shown_text(self) -> str:
        """What the width leaves of its word."""
        return self._option().text

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        painter = QStylePainter(self)
        try:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, self._option())
        finally:
            painter.end()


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
        # Its layout edited in place, its duo with it (ui/controllers/layout_editor.py)
        from ..controllers.layout_editor import window_pencil
        self.pencil = window_pencil(window.dock, key, self.header)
        if self.pencil is not None:
            row.addWidget(self.pencil, 0, Qt.AlignmentFlag.AlignVCenter)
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
    """The window: its panels in columns, in the order of ``members``, or in zones."""

    closed_by_user = pyqtSignal()
    # Closed by the application, not by the user (QApplication.closeAllWindows as QGIS closes, a close the user may
    # cancel): its panels stay in it.
    closed_by_application = pyqtSignal()
    back_asked = pyqtSignal(str)  # the button of a column: its panel back to the dock
    menu_asked = pyqtSignal(str, object)  # a right click on the title of a column, at this place of the screen
    layout_chosen = pyqtSignal()  # the user chose columns or zones
    adjusted = pyqtSignal()  # the user moved or sized a widget in zones, or the rail (``adjustments``)
    map_chosen = pyqtSignal()  # the user showed or hid the map, or gave it a width (``map_state``)

    def __init__(self, parent: Optional[QWidget], dock: Any) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.dock = dock
        self.members: List[str] = []
        self._columns: Dict[str, _Column] = {}
        self._current: Optional[str] = None
        self._normal: Optional[QRect] = None  # the last geometry seen neither maximized nor full screen
        self._was_maximized = False  # before full screen: what leaving it goes back to
        self.placed = False  # shown once at least: where it stands is its own, not that of the layout read
        self.chosen_layout = ZONES  # what the user chose; columns all the same while its panels are edited, or narrow
        # What the user set in zones over their automatic arrangement: core/modules/panels_window.clean_adjustments.
        self.adjustments: Dict[str, Any] = {}
        # The map of the project in the middle: shown by the user, as wide as the user left it (None: automatic);
        # squeezed: shown, but the columns leave it no room.
        self.map_shown = False
        self.map_width: Optional[int] = None
        self.map_squeezed = False
        self.menu_builder = None  # (panel, parent) -> the menu of the chip of the panel (SectionPanels.build_menu)
        self.setObjectName(WINDOW_NAME)
        self.setWindowTitle(_tr("FilterMate panels"))
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowMinMaxButtonsHint
                            | Qt.WindowType.WindowCloseButtonHint)
        # Shown by itself (a project opened, Undo, the dock shown again), it does not take the focus from QGIS.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.contents = QWidget(self)
        self.contents.setObjectName(CONTENTS_NAME)
        body = QVBoxLayout(self.contents)
        body.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        body.setSpacing(MARGIN)
        self._make_bar(dock)
        self.stack = QStackedWidget(self.contents)
        self.stack.setObjectName("stackedWidget_panels_window")
        # The page of the columns: the columns, and the map at their right when the user shows it.
        self.columns_area = QSplitter(Qt.Orientation.Horizontal, self.stack)
        self.columns_area.setObjectName("splitter_panels_window_columns")
        self.columns_area.setChildrenCollapsible(False)
        self.columns_area.setHandleWidth(GAP)
        # The columns scroll across when the window is narrower than they need: it never leaves the screen for them.
        self.columns_scroll = QScrollArea(self.columns_area)
        self.columns_scroll.setObjectName("scrollArea_panels_window_columns")
        self.columns_scroll.setWidgetResizable(True)
        self.columns_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.columns_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # each column scrolls
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("splitter_panels_window")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(GAP)
        self.columns_scroll.setWidget(self.splitter)
        self.columns_area.addWidget(self.columns_scroll)
        self.stack.addWidget(self.columns_area)
        from .panels_zones import Zones
        self.zones = Zones(self)
        self.stack.addWidget(self.zones)
        self.window_map = WindowMap(self.columns_area)
        self.window_map.hide()  # until the user shows it (``place_map`` puts it where the dashboard has room)
        # Its canvas could not be made: hidden, « Map » greyed (once the show that tried it is over).
        self.window_map.unavailable.connect(self._map_unavailable, Qt.ConnectionType.QueuedConnection)
        self.columns_area.addWidget(self.window_map)
        self._watch_map_handle()
        self.columns_area.setStretchFactor(0, 1)
        self.columns_area.setStretchFactor(1, 0)
        self.columns_area.splitterMoved.connect(self._map_moved)
        self.columns_area.installEventFilter(self)  # its width says whether the map has room beside the columns
        # The two tabs: the dashboard (the columns or the zones above), and the map of the relations
        from .relations_view import RelationsPage, read_project
        self.pages = QStackedWidget(self.contents)
        self.pages.setObjectName("stackedWidget_panels_window_tabs")
        self.pages.addWidget(self.stack)
        self.relations = RelationsPage(self.pages)
        self.relations.source = lambda: read_project(self.dock)
        self.pages.addWidget(self.relations)
        body.addWidget(self.bar)
        body.addWidget(self.pages, 1)
        outer.addWidget(self.contents)
        self._full_key = QShortcut(QKeySequence("F11"), self)
        self._full_key.setContext(Qt.ShortcutContext.WindowShortcut)
        self._full_key.activated.connect(self.toggle_full_screen)
        self._say_full_screen()

    def _make_bar(self, dock: Any) -> None:
        """The banner: the title, what waits for Filter (``notes``), the actions on the panels it names, columns or
        zones, full screen. ui/layout/panels_zones.py says what is in it."""
        self.bar = QWidget(self.contents)
        self.bar.setObjectName("widget_panels_window_bar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(8, 3, 4, 3)
        row.setSpacing(6)
        self.heading = QLabel(_tr("FilterMate panels"), self.bar)
        self.heading.setObjectName("label_panels_window_heading")
        self.heading.setMinimumWidth(1)  # its words when there is room; the banner is never wider for them
        row.addWidget(self.heading)
        self._tabs = QButtonGroup(self.bar)
        self._tabs.setExclusive(True)
        self.tab_buttons: Dict[str, QPushButton] = {}
        for name, text, tip in ((DASHBOARD, _tr("Dashboard"), _tr("The panels of the window, to work with")),
                                (RELATIONS, _tr("Relations"), _tr("The layers the panels of the project read, their "
                                                                  "links, and what each widget chooses or shows"))):
            button = _Tab(text, self.bar)
            button.setObjectName(f"pushButton_panels_window_tab_{name}")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, chosen=name: self.show_tab(chosen))
            self._tabs.addButton(button)
            row.addWidget(button)
            self.tab_buttons[name] = button
        self.tab_buttons[DASHBOARD].setChecked(True)
        self.notes = QWidget(self.bar)
        self.notes.setObjectName("widget_panels_window_notes")
        self.notes.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        notes = QHBoxLayout(self.notes)
        notes.setContentsMargins(0, 0, 0, 0)
        notes.setSpacing(6)
        notes.addStretch(1)
        row.addWidget(self.notes, 1)
        self.tab_gap = QWidget(self.bar)  # in the place of the notes over the map: its legend stays at the right
        self.tab_gap.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.tab_gap.hide()
        row.addWidget(self.tab_gap, 1)
        self.action_buttons: Dict[str, QPushButton] = {}
        for command in ACTIONS:
            button = QPushButton(self.bar)
            button.setObjectName(f"pushButton_panels_window_{command}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            source = getattr(dock, {"filter": "pushButton_action_filter", "undo": "pushButton_action_undo_filter",
                                    "redo": "pushButton_action_redo_filter",
                                    "unfilter": "pushButton_action_unfilter"}[command], None)
            if source is not None and not source.icon().isNull():
                button.setIcon(source.icon())
                button.setIconSize(source.iconSize())
            else:
                button.setText({"filter": _tr("Filter"), "undo": _tr("Undo"), "redo": _tr("Redo"),
                                "unfilter": _tr("Unfilter")}[command])
            button.setEnabled(False)
            row.addWidget(button)
            self.action_buttons[command] = button
        self._layouts = QButtonGroup(self.bar)
        self._layouts.setExclusive(True)
        self.layout_buttons: Dict[str, QPushButton] = {}
        for name, text, tip in ((COLUMNS, _tr("Columns"), _tr("The panels side by side, as in the dock")),
                                (ZONES, _tr("Zones"), _tr("Every widget by what it does: the figures at the top, "
                                                          "what chooses at the left, what shows in tiles"))):
            button = _Tab(text, self.bar)
            button.setObjectName(f"pushButton_panels_window_{name}")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # a click leaves no focus frame on it
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, chosen=name: self.set_layout(chosen, by_user=True))
            self._layouts.addButton(button)
            row.addWidget(button)
            self.layout_buttons[name] = button
        self.layout_buttons[ZONES].setChecked(True)
        # The menu of the zones (ui/layout/panels_zones.py fills it): their layout back to the automatic one.
        self.more_button = QToolButton(self.bar)
        self.more_button.setObjectName("toolButton_panels_window_more")
        self.more_button.setText("⋯")
        self.more_button.setAutoRaise(True)
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.setToolTip(_tr("More"))
        self.more_button.setAccessibleName(_tr("More"))
        self.more_button.hide()  # shown with the zones
        row.addWidget(self.more_button)
        # The map of the project in the middle of the dashboard, or not: a light button as columns and zones.
        self.map_button = _Tab(_tr("Map"), self.bar)
        self.map_button.setObjectName("pushButton_panels_window_map")
        self.map_button.setCheckable(True)
        self.map_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.map_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.map_button.clicked.connect(lambda checked=False: self.set_map_shown(bool(checked), by_user=True))
        row.addWidget(self.map_button)
        self._say_map()
        from .relations_view import Legend
        self.legend = Legend(self.bar)  # of the map of the relations: in the place of columns or zones
        self.legend.hide()
        row.addWidget(self.legend)
        self.full_button = _Button(_Button.FULL, dock, "", self.bar)
        self.full_button.clicked.connect(self.toggle_full_screen)
        row.addWidget(self.full_button)

    # --- its two tabs --------------------------------------------------------------------

    def tab(self) -> str:
        return RELATIONS if self.pages.currentWidget() is self.relations else DASHBOARD

    def show_tab(self, name: str) -> None:
        """The dashboard, or the map of the relations. The banner says what goes with the one shown: what waits for
        Filter, the actions on the panels, their layout and the map of the project for the dashboard; the legend for
        the map of the relations, which changes nothing. The panels stay where they are under it."""
        on = name == RELATIONS
        if on == (self.tab() == RELATIONS):
            return
        self.tab_buttons[RELATIONS if on else DASHBOARD].setChecked(True)
        for widget in (self.notes, *self.action_buttons.values(), *self.layout_buttons.values(), self.map_button):
            widget.setVisible(not on)
        self.more_button.setVisible(not on and self.shows_zones())
        self.tab_gap.setVisible(on)
        self.legend.setVisible(on)
        if on or self.zones.active:  # the zones read their figures as they show again (``Zones.showEvent``)
            self.pages.setCurrentWidget(self.relations if on else self.stack)
            return
        # Its columns in view again. A panel that shows becomes the one the dock acts on
        # (ModulesController.section_opened): not for having been under the map, so they show in silence, and what
        # they waited to read is asked for here.
        pages = [page for page in (self.page(key) for key in self.members) if page is not None]
        silent = [(page, page.blockSignals(True)) for page in pages]
        try:
            self.pages.setCurrentWidget(self.stack)
        finally:
            for page, was in silent:
                page.blockSignals(was)
        driver = getattr(getattr(self.dock, "_fm_modules", None), "_driver", None)
        for key in list(self.members) if driver is not None else ():
            try:
                driver.host_shown(key)
            except Exception:  # noqa: BLE001 - a figure read later is no reason to fail the tab
                pass

    # --- columns or zones ---------------------------------------------------------------

    def set_layout(self, layout: Any, by_user: bool = False) -> None:
        """Columns or zones, as the user chose (``by_user``: said, the layout of the project keeps it) or as the
        layout read says (zones when it says nothing)."""
        layout = layout_of(layout)
        changed = layout != self.chosen_layout
        self.chosen_layout = layout
        self.layout_buttons[layout].setChecked(True)
        self.zones.decide()
        if changed and by_user:
            self.layout_chosen.emit()

    def set_adjustments(self, value: Any, by_user: bool = False) -> None:
        """What the user set in zones (``by_user``: said, the layout of the project keeps it with the project), or as
        the layout read says (nothing: the automatic arrangement)."""
        adjustments = clean_adjustments(value)
        changed = adjustments != self.adjustments
        self.adjustments = adjustments
        if changed:
            self.zones.adjusted()
            if by_user:
                self.adjusted.emit()

    def shows_zones(self) -> bool:
        return self.stack.currentWidget() is self.zones

    # --- its map ------------------------------------------------------------------------

    def map_state(self) -> Dict[str, Any]:
        """The map as the layout of the project keeps it (core/modules/panels_window.clean_map)."""
        return clean_map({"shown": self.map_shown, "width": self.map_width})

    def set_map_state(self, value: Any) -> None:
        """The map as a layout keeps it: hidden when it says nothing (a project of before the map)."""
        state = clean_map(value)
        self.map_width = state.get("width")
        self.set_map_shown(bool(state.get("shown")))

    def set_map_shown(self, shown: bool, by_user: bool = False) -> None:
        """The map of the project in the middle of the dashboard, or not (``by_user``: said, the layout of the project
        keeps it)."""
        shown = shown and self.window_map.failed is None  # a canvas that could not be made: nothing to show
        changed = shown != self.map_shown
        self.map_shown = shown
        self.map_button.setChecked(shown)
        self.place_map()
        self.zones.refresh_banner()  # it may say the window is too narrow for it
        if changed and by_user:
            self.map_chosen.emit()

    def set_map_width(self, width: Optional[int], by_user: bool = False) -> None:
        """The map that wide, or as wide as the room gives it again (None); laid out at once."""
        width = clean_map({"width": width}).get("width")
        changed = width != self.map_width
        self.map_width = width
        self.place_map()
        if changed and by_user:
            self.map_chosen.emit()

    def place_map(self) -> None:
        """The map where the dashboard shows it: between the rail and the tiles in zones (ui/layout/panels_zones.py),
        at the right of the columns; hidden when the user hides it, or when the columns leave it no room."""
        window_map = getattr(self, "window_map", None)
        if window_map is None:
            return  # the window is being made
        home = self.zones.right if self.shows_zones() else self.columns_area
        if window_map.parentWidget() is not home:
            window_map.hide()  # frozen while it moves
            if home is self.columns_area:
                home.addWidget(window_map)
                home.setStretchFactor(home.indexOf(window_map), 0)  # the columns take what the window gains
                self._watch_map_handle()  # a handle of its own each time it comes back
            else:
                home.insertWidget(0, window_map)
        self.zones.fit_map()
        self._fit_columns_map()
        self._say_map()

    def _fit_columns_map(self) -> None:
        """At the right of the columns, the map as wide as the user left it, else half the room
        (core/modules/panels_window.map_split); hidden when that would leave less than a column (``map_squeezed``)."""
        page, window_map = self.columns_area, self.window_map
        if window_map.parentWidget() is not page:
            return
        room = page.contentsRect().width() - page.handleWidth()
        shown = self.map_shown and map_beside_columns(room)
        if self.map_squeezed != (self.map_shown and not shown):
            self.map_squeezed = self.map_shown and not shown
            self.zones.refresh_banner()  # its note comes and goes with the width of the window
        window_map.setMinimumWidth(MAP_LEAST if shown else 0)
        window_map.setVisible(shown)
        if not shown:
            return
        width, rest = map_split(room, self.map_width, round(room * MAP_SHARE), COLUMN_WIDTH)
        if page.sizes() != [rest, width]:
            page.setSizes([rest, width])

    def _map_moved(self, _pos: int, _index: int) -> None:
        """The user moved the handle between the columns and the map: its width is kept, in zones too, as the width
        of the rail is (not a step of the layout). Never wider than the window lays it out (``map_split``: a column
        beside it): held there as the handle is dragged, the width kept is the one shown."""
        page, window_map = self.columns_area, self.window_map
        if window_map.parentWidget() is page and window_map.isVisible():
            room = page.contentsRect().width() - page.handleWidth()
            width, _rest = map_split(room, window_map.width(), window_map.width(), COLUMN_WIDTH)
            self.map_width = clean_map({"width": width}).get("width")
            self._fit_columns_map()
            self.map_chosen.emit()

    def _watch_map_handle(self) -> None:
        """The handle between the columns and the map: its double click gives the map its automatic width again
        (``eventFilter``), as « Reset the layout of the window » does in zones."""
        handle = self.columns_area.handle(self.columns_area.indexOf(self.window_map))
        handle.setToolTip(_tr("Drag to size the map. Double-click: its automatic width again"))
        handle.installEventFilter(self)

    def _map_unavailable(self) -> None:
        self.set_map_shown(False)  # hidden, « Map » greyed saying why (``_say_map``)

    def _say_map(self) -> None:
        window_map = getattr(self, "window_map", None)
        failed = window_map.failed if window_map is not None else None
        if failed is not None:
            tip = _tr("No map here: QGIS could not make it")
            self.map_button.setToolTip(f"{tip}\n{failed}")
        else:
            tip = _tr("Hide the map") if self.map_shown else _tr("Show the map in this window")
            self.map_button.setToolTip(tip)
        self.map_button.setAccessibleName(tip)
        self.map_button.setEnabled(failed is None)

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
        if hasattr(page, "placer"):  # a panel of the project: its rows tell the zones when they are built again
            page.placer = self.zones
        self.zones.decide()

    def take(self, key: str) -> Optional[QWidget]:
        """The page of ``key``, out of the window (the bar of its buttons left before); None when it is not here."""
        column = self._columns.get(key)
        if column is None:
            return None
        self.zones.forget(key)  # its controls back in its rows before it leaves
        self._columns.pop(key, None)
        page = column.release(getattr(self.dock, CONTENTS_NAME, None))
        column.hide()
        column.setParent(None)
        column.deleteLater()
        self.members = [name for name in self.members if name != key]
        if self._current == key:
            self._current = self.members[0] if self.members else None
        if getattr(page, "placer", None) is self.zones and page not in self.zones.lenders():
            page.placer = None
        self.zones.decide()
        return page

    def open(self, key: Optional[str]) -> None:
        """Every panel of the window is in view: ``key`` is only the one asked for last."""
        if key in self._columns:
            self._current = key

    def current(self) -> Optional[str]:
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

    @staticmethod
    def title_of(key: str) -> str:
        section = REGISTRY.get(key)
        return section.title if section is not None else key

    def retitle(self, key: Optional[str] = None) -> None:
        for name, column in self._columns.items():
            if key is None or name == key:
                column.retitle()
        self.zones.retitle()

    def set_order(self, order: Sequence[str]) -> None:
        wanted = [key for key in order if key in self._columns] + [key for key in self.members if key not in order]
        for index, key in enumerate(wanted):
            if self.splitter.indexOf(self._columns[key]) != index:
                self.splitter.insertWidget(index, self._columns[key])
        changed = wanted != self.members
        self.members = wanted
        if changed:
            self.zones.decide()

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
        screen on that screen as it was; without taking the focus (``bring_forward`` does, when asked)."""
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

    def bring_forward(self) -> None:
        """In front, with the focus: the user asked for it (a menu entry)."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()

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
        self.heading.setVisible(self.width() >= HEADING_FROM)
        zones = getattr(self, "zones", None)
        if zones is not None:
            zones.decide()  # narrower than zones need: columns, and back

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._say_full_screen()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is getattr(self, "columns_area", None) and event.type() == QEvent.Type.Resize:
            self._fit_columns_map()
        elif event.type() == QEvent.Type.MouseButtonDblClick and watched is self.columns_area.handle(
                self.columns_area.indexOf(self.window_map)):
            self.set_map_width(None, by_user=True)
            return True
        return False

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        # Only the keys no widget of a panel took: Escape in a field, or ending a layout session, stays theirs. The
        # map lets its Escape go on to here (ui/layout/window_map.py).
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.leave_full_screen()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().closeEvent(event)
        self.window_map.release()  # its canvas is made again when the window shows with the map
        # Its close button, Alt+F4: the window system asks, the event is spontaneous. Not so when the application
        # closes every window (QApplication.closeAllWindows, as QGIS quits): the user may still cancel its quitting.
        if event.spontaneous():
            self.closed_by_user.emit()
        else:
            self.closed_by_application.emit()
