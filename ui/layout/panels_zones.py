# -*- coding: utf-8 -*-
"""The panels window in zones: every widget of its panels by what it does, not panel by panel.

* The figures (a count) in a row at the top; what chooses (a list, a range, a spatial filter) in a rail at the left,
  grouped by panel; what shows (a chart, statistics) in tiles, in as many columns as the width holds. Where each goes
  is core/modules/panels_window.arrange, from the role of its kind (core/modules/kinds.py).
* The rows stay in their panels (ui/widgets/module_tab.py): their margin button, their group, their place in the
  layout of the project and in the layout session. Only the control of a row, and the line that says its error, are
  lent to a zone; they go back into their group when the window shows its columns, when a layout session begins on
  its panels, when the panel leaves the window or the plugin unloads. A row built again (another kind, its settings
  changed) has a new control: the one lent goes, the new one is lent. The same widgets as in the dock, never a copy.
* What the margin button of a row did is in the "⋯" of its tile and of its group, and in their right click: use the
  row or not, fold what only shows; the commands of the panel, and the menu of its chip.
* The banner of the window names what waits for Filter, and its Filter applies exactly those panels, one after the
  other, each by its own way (ModulesController.run): never the panel that happened to have the focus.
* Over the automatic arrangement, what the user sets (``PanelsWindow.adjustments``, kept with the window): a widget
  dragged by its name to another place in its zone (a filter within the group of its panel), a tile made wider by
  whole columns or higher by steps from its edges, the rail wider or narrower from its handle; the same with the
  keys (Alt+arrows move, Alt+Shift+arrows size). A higher tile offers its control the room (RowControl.offer_height):
  a taller chart, more values before the list scrolls. Nothing is built again for it, nothing read again.
* The map of the window (ui/layout/window_map.py), when the user shows it, between the rail and the tiles: it takes
  what the window gains, the tiles keep a column; over the tiles when the window is too narrow for the three. Its
  handle sets its width, kept with the window as that of the rail.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QFont, QKeySequence, QPainter
from qgis.PyQt.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                                 QLineEdit, QMenu, QPlainTextEdit, QPushButton, QRubberBand, QScrollArea, QSizePolicy,
                                 QSplitter, QTextEdit, QToolButton, QVBoxLayout, QWidget)

try:
    from qgis.PyQt.QtGui import QAction, QShortcut
except ImportError:  # Qt 5: QAction and QShortcut are in QtWidgets
    from qgis.PyQt.QtWidgets import QAction, QShortcut

from ..controllers.action_tips import unfilter_tip
from ..widgets.scroll_cues import ScrollCues
from .mockup_layout import _ScrollBarMargin, scroll_bar_margin
from ...core.modules.panels_window import (FIGURE_MOST_WIDTH, FIGURES, GAP, HEIGHT_STEP, MAP_LEAST, MAP_TILES,
                                           MOST_TILES, RAIL, RAIL_LIMITS, TILE_WIDTH, TILES, ZONES, ZONES_FROM,
                                           arrange, clean_adjustments, clean_map, figure_columns, flow, map_beside,
                                           map_split, moved, reordered, span_of, stepped, tile_columns, use_zones)

logger = logging.getLogger("FilterMate")
RAIL_MIN, RAIL_MAX = 260, 300  # the width of the rail, unless what it holds needs more
RAIL_SHARE = 0.2  # of the width of the zones: the rail of a wide window is wider, within those bounds
FIGURE_SCALE = 1.5  # a figure in its tile, larger than in the dock
WAIT_MS = 50  # banner Filter: how often it looks whether the pass of the panel before is over
AGAIN_MS = 250  # the banner, its buttons off while something is under way: how often it looks whether that is over
EDGE = 6  # the band along the right and the bottom edge of a tile that sizes it: inside its margin, off its control
RIGHT, BOTTOM = 1, 2  # the edges a gesture sizes
# The keys of a widget of the zones (with the focus in it): move it in its zone, size a tile.
KEYS = {"Alt+Left": ("move", -1), "Alt+Up": ("move", -1), "Alt+Right": ("move", 1), "Alt+Down": ("move", 1),
        "Alt+Shift+Left": ("span", -1), "Alt+Shift+Right": ("span", 1),
        "Alt+Shift+Up": ("height", -1), "Alt+Shift+Down": ("height", 1)}
ARROWS = (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_Right, Qt.Key.Key_Down)
# A field that has these keys of its own (Alt+Down opens a list, Alt+arrows step a date): they stay its own.
TYPED_IN = (QComboBox, QAbstractSpinBox, QLineEdit, QTextEdit, QPlainTextEdit)


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


def _alive(widget: Any) -> bool:
    """The C++ widget is still there (its Python wrapper outlives it)."""
    if widget is None:
        return False
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


def _zone_area(name: str, parent: QWidget) -> QScrollArea:
    """A scroll area of the zones: down only, its content as wide as it is, no frame."""
    area = QScrollArea(parent)
    area.setObjectName(name)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return area


def _module_id(key: str) -> str:
    return key[len("module_"):] if key.startswith("module_") else key


class _Note(QLabel):
    """A note of the banner: cut with « … » when the banner lacks room (its tooltip says it whole), never sharply. What
    waits for the user, or went wrong, keeps a width to be read in, the line of a panel a smaller one: the others
    give way first, down to nothing."""

    LEAST = {"pending": 150, "error": 150, "status": 90}

    def __init__(self, text: str, kind: str, parent: QWidget) -> None:
        super().__init__(text, parent)
        self.setObjectName("label_panels_window_note")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setProperty("fm_note", kind)
        self.setToolTip(text)
        self._least = self.LEAST.get(kind, 0)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), self._least), hint.height())

    def shown_text(self) -> str:
        """What the width leaves of its text."""
        # One pixel of slack: a width rounded down by the layout does not cut a text that fits.
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width() + 1)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        painter = QPainter(self)
        try:
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(self.contentsRect(), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading),
                             self.shown_text())
        finally:
            painter.end()


def _waits() -> str:
    return QCoreApplication.translate("Modules", "Changes to apply · click Filter")


def _said_apart(text: str) -> str:
    """What a panel says under its rows, without what the banner says already of all of them: that it applies by
    itself, that it has changes to apply."""
    if text.startswith(_waits()):
        text = text[len(_waits()):]
    by_itself = QCoreApplication.translate("Modules", "Applies automatically")
    return " · ".join(part for part in (part.strip() for part in text.split(" · ")) if part and part != by_itself)


def _title(row: Dict[str, Any]) -> str:
    return str(row.get("title") or row.get("field") or row.get("layer_name") or "")


class _Lent:
    """A control lent by its row to a zone: where it comes from, and where it goes back."""

    def __init__(self, owner: Any, row_id: str, member: str, zone: str, frame: "_Box") -> None:
        _button, self.control, self.error, self.holder = owner._views[row_id]
        self.owner, self.row_id, self.member, self.zone, self.frame = owner, row_id, member, zone, frame
        self.index = self.holder.layout().indexOf(self.control)  # its place in its group, after the heading
        self.font: Optional[Tuple[QFont, bool]] = None  # a figure: its font before it was made larger
        self.natural = 0  # a tile: its height as its control needs it, nothing offered (Zones._fit_tile)

    def current(self) -> bool:
        """The row still has this control, in a group that is still there: else it was built again, or went."""
        if not (_alive(self.owner) and _alive(self.holder)):
            return False
        view = self.owner._views.get(self.row_id)
        return view is not None and view[1] is self.control and view[3] is self.holder


class _Box(QFrame):
    """A tile, a figure or a filter of the rail: a frame that holds the control lent by its row, under its name. Its
    name is where it is dragged from (past the drag distance: a click in it stays a click); a tile is sized from its
    edges (``_Edge``)."""

    def __init__(self, name: str, zones: "Zones", row_id: str, zone: str, parent: QWidget, menu_button: bool) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # its keys (KEYS), with the focus in it or in its control
        self.zones, self.row_id, self.zone = zones, row_id, zone
        self._press: Optional[QPoint] = None  # where its name was pressed
        self.body = QVBoxLayout(self)
        self.head = QHBoxLayout()
        self.head.setSpacing(4)
        self.title = QLabel(self)
        self.title.setObjectName("label_panels_window_name")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.head.addWidget(self.title, 1)
        self.menu_button = None
        if menu_button:
            self.menu_button = _menu_button(self)
            self.menu_button.clicked.connect(
                lambda: zones.row_menu(row_id, self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height()))))
            self.head.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(self.head)
        self.body.addStretch(1)  # a tile set higher than it needs: the room left is under what it shows
        self.title.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: zones.row_menu(row_id, self.mapToGlobal(pos)))
        for keys, (what, _step) in KEYS.items():
            if what == "move" or zone == TILES:
                shortcut = QShortcut(QKeySequence(keys), self)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(lambda name=keys: zones.key(self, name))
        self.edges = [_Edge(self, edges) for edges in (RIGHT, BOTTOM, RIGHT | BOTTOM)] if zone == TILES else []

    def typed_in(self) -> bool:
        """The focus is in a field of the control lent to it: the arrows are the field's own."""
        field = QApplication.focusWidget()
        while field is not None and field is not self and not isinstance(field, TYPED_IN):
            field = field.parentWidget()
        return field is not None and field is not self

    def event(self, event: Any) -> bool:
        # Asked before any shortcut, from the widget of the focus up: accepted, the key is no shortcut and Qt hands it
        # to the field itself (Alt+Down opens a list). Sent again by hand, it would meet the same shortcut.
        if (event.type() == QEvent.Type.ShortcutOverride and event.key() in ARROWS
                and event.modifiers() & Qt.KeyboardModifier.AltModifier
                and not event.modifiers() & Qt.KeyboardModifier.ControlModifier and self.typed_in()):
            event.accept()
            return True
        return super().event(event)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        width, height = self.width(), self.height()
        for edge in self.edges:
            edge.setGeometry({RIGHT: QRect(width - EDGE, 0, EDGE, height - EDGE),
                              BOTTOM: QRect(0, height - EDGE, width - EDGE, EDGE)}.get(
                                  edge.edges, QRect(width - EDGE, height - EDGE, EDGE, EDGE)))
            edge.raise_()

    def in_head(self, pos: QPoint) -> bool:
        """``pos`` is on its name: above the control lent to it."""
        lent = self.zones._lent.get(self.row_id)
        return lent is not None and self.title.isVisible() and pos.y() < lent.control.geometry().top()

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() == Qt.MouseButton.LeftButton and self.in_head(event.pos()):
            self._press = event.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        zones = self.zones
        gesture = zones.gesture
        if gesture is not None and gesture.frame is self:
            zones.follow(self.mapTo(gesture.space, event.pos()))
            return
        if (self._press is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.pos() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            if zones.begin_move(self):
                zones.follow(self.mapTo(zones.gesture.space, event.pos()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._press = None
        gesture = self.zones.gesture
        if gesture is not None and gesture.frame is self:
            self.zones.end_gesture(True)
            return
        super().mouseReleaseEvent(event)

    def set_title(self, text: str, shown: bool = True) -> None:
        if self.title.text() != text:
            self.title.setText(text)
            self.title.setToolTip(text)
        self.title.setVisible(bool(text) and shown)


class _Edge(QWidget):
    """The band along the right edge, the bottom edge or the corner of a tile: dragged, the tile spans more columns
    or fewer, is higher or lower (a frame shows where it lands); double-clicked, that size is automatic again."""

    def __init__(self, box: _Box, edges: int) -> None:
        super().__init__(box)
        self.box, self.edges = box, edges
        self.setObjectName("widget_panels_window_edge")
        self.setCursor({RIGHT: Qt.CursorShape.SizeHorCursor, BOTTOM: Qt.CursorShape.SizeVerCursor}.get(
            edges, Qt.CursorShape.SizeFDiagCursor))

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        zones = self.box.zones
        zones.begin_size(self.box, self.edges, self.mapTo(zones.tiles, event.pos()))
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        zones = self.box.zones
        if zones.gesture is not None and zones.gesture.frame is self.box:
            zones.follow(self.mapTo(zones.tiles, event.pos()))

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        zones = self.box.zones
        if zones.gesture is not None and zones.gesture.frame is self.box:
            zones.end_gesture(True)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self.box.zones.automatic(self.box.row_id, self.edges)


class _Gesture:
    """A widget of the zones being dragged to another place (``move``) or a tile being sized (``size``)."""

    def __init__(self, kind: str, frame: _Box, lent: _Lent, space: QWidget) -> None:
        self.kind, self.frame, self.lent, self.space = kind, frame, lent, space
        self.origin = frame.geometry()  # in ``space``, where the pointer is followed
        self.start: Optional[QPoint] = None
        self.edges = 0
        self.span: Optional[int] = None  # size: the columns and the height it lands at
        self.height: Optional[int] = None
        self.rows: List[str] = []  # move: the order of its zone (its group) as shown, and as it was
        self.before: List[str] = []


def _menu_button(parent: QWidget) -> QToolButton:
    button = QToolButton(parent)
    button.setObjectName("toolButton_panels_window_menu")
    button.setText("⋯")
    button.setAutoRaise(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(_tr("More"))
    button.setAccessibleName(_tr("More"))
    return button


class _Group(QFrame):
    """The filters of a panel in the rail, under the title of the panel and its "⋯"."""

    def __init__(self, zones: "Zones", key: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("frame_panels_window_group")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 6, 10, 10)
        column.setSpacing(8)
        head = QHBoxLayout()
        self.title = QLabel(self)
        self.title.setObjectName("label_panels_window_group_title")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.title, 1)
        self.menu_button = _menu_button(self)
        self.menu_button.clicked.connect(
            lambda: zones.panel_menu(key, self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height()))))
        head.addWidget(self.menu_button)
        column.addLayout(head)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(10)
        column.addLayout(self.rows)
        # A panel with no widget yet: it is shown all the same, and offers one, as in the dock.
        self.add = QPushButton(QCoreApplication.translate("Modules", "Add widget"), self)
        self.add.setObjectName("pushButton_panels_window_add_widget")
        self.add.clicked.connect(lambda: zones.add_widget(key))
        self.add.hide()
        column.addWidget(self.add)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: zones.panel_menu(key, self.mapToGlobal(pos)))


class Zones(QWidget):
    """The zones of the panels window (its other page beside the columns), and what its banner says and does."""

    def __init__(self, window: Any) -> None:
        super().__init__(window.stack)
        self.window = window
        self.setObjectName("widget_panels_window_zones")
        # Narrower than they need, the window shows its columns (``ZONES_FROM``): the zones never keep it wide.
        self.setMinimumSize(1, 1)
        self.active = False  # its controls are lent here, and it is the page shown
        self._lent: Dict[str, _Lent] = {}
        self._groups: Dict[str, _Group] = {}
        self._told: List[Any] = []  # the panels told of the zones (ModuleTab.placer): those of the window, lenders
        self._arranged: Dict[str, list] = {FIGURES: [], RAIL: [], TILES: []}
        self._grid_columns: Tuple[int, int] = (0, 0)  # of the figures, of the tiles, as laid out last
        # What the map and the tiles were last shared for (``fit_map``): None while the map is not beside them.
        self._map_fitted: Optional[Tuple[Any, ...]] = None
        self._syncing = self._deciding = False
        self._editor = None  # the layout editor whose sessions it follows
        self._queue: List[str] = []  # banner Filter: the panels still to apply, in their order
        self._said_last: Any = None
        self._titles: Dict[str, str] = {}  # the title of each panel of the window, as the banner last said them
        self._escape = None  # the Escape of the window while a gesture lasts
        self.gesture: Optional[_Gesture] = None  # a widget dragged or a tile sized, now
        self._band: Optional[QRubberBand] = None  # where the tile sized lands
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(GAP)
        self.figures = QWidget(self)
        self.figures.setObjectName("widget_panels_window_figures")
        self._figures = QGridLayout(self.figures)
        self._figures.setContentsMargins(0, 0, 0, 0)
        self._figures.setSpacing(GAP)
        self._figures.setAlignment(Qt.AlignmentFlag.AlignLeft)  # all at their widest: from the left
        # The rail and the tiles side by side, each scrolling by itself: going down to the last filter leaves the
        # charts where they are. The handle between them sets the width of the rail (``RAIL_LIMITS``). The map of the
        # window goes between them when the user shows it (``fit_map``), in a splitter of its own with the tiles.
        self.body = QSplitter(Qt.Orientation.Horizontal, self)
        self.body.setObjectName("splitter_panels_window_zones")
        self.body.setChildrenCollapsible(False)
        self.body.setHandleWidth(GAP)
        self.right = QSplitter(Qt.Orientation.Horizontal, self.body)
        self.right.setObjectName("splitter_panels_window_zones_map")
        self.right.setChildrenCollapsible(False)
        self.right.setHandleWidth(GAP)
        self.rail_area = _zone_area("scrollArea_panels_window_rail", self.body)
        self.rail_area.setMinimumWidth(RAIL_LIMITS[0])
        self.rail_area.setMaximumWidth(RAIL_LIMITS[1])
        self.rail = QWidget()
        self.rail.setObjectName("widget_panels_window_rail")
        self._rail = QVBoxLayout(self.rail)
        self._rail.setContentsMargins(0, 0, 0, 0)
        self._rail.setSpacing(GAP)
        self.rail_area.setWidget(self.rail)
        self.tiles_area = _zone_area("scrollArea_panels_window_tiles", self.right)
        self.tiles = QWidget()
        self.tiles.setObjectName("widget_panels_window_tiles")
        self._tiles = QGridLayout(self.tiles)
        self._tiles.setContentsMargins(0, 0, 0, 0)
        self._tiles.setSpacing(GAP)
        self.tiles_area.setWidget(self.tiles)
        # Each clear of its own scroll bar while that bar shows, flush with the figures otherwise.
        self._margins = [_ScrollBarMargin(content, grid, (0, 0, 0))
                         for content, grid in ((self.rail, self._rail), (self.tiles, self._tiles))]
        self.cues = [ScrollCues.attach(area) for area in (self.rail_area, self.tiles_area)]
        # The bar of the rail comes and goes with the height of the window: the rail makes room for it then.
        self.rail_area.verticalScrollBar().installEventFilter(self)
        self.right.addWidget(self.tiles_area)
        self.body.addWidget(self.rail_area)
        self.body.addWidget(self.right)
        self.body.setStretchFactor(0, 0)
        self.body.setStretchFactor(1, 1)
        self.body.splitterMoved.connect(self._rail_moved)
        self.right.splitterMoved.connect(self._map_moved)
        column.addWidget(self.figures)
        column.addWidget(self.body, 1)
        for grid in (self.figures, self.tiles, self.body, self.right):
            grid.installEventFilter(self)  # their width says their columns; that of the body, the rail; the map
        self._said = QTimer(self)
        self._said.setSingleShot(True)
        self._said.setInterval(0)
        self._said.timeout.connect(self.refresh_banner)
        self._again = QTimer(self)  # said while something is under way: said again until it is over (refresh_banner)
        self._again.setSingleShot(True)
        self._again.setInterval(AGAIN_MS)
        self._again.timeout.connect(self.refresh_banner)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(WAIT_MS)
        self._wait.timeout.connect(self._next_filter)
        for command, button in window.action_buttons.items():
            button.clicked.connect(lambda _checked=False, name=command: self.act(name))
        self._followed = None  # the controller of the Unfilter button whose reading the banner follows
        chooser = window.action_buttons["unfilter"]
        chooser.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        chooser.customContextMenuRequested.connect(self.choose_unfilter)
        window.more_button.clicked.connect(self._banner_menu)

    # --- what it reaches ---------------------------------------------------------------

    def _modules(self) -> Any:
        return getattr(self.window.dock, "_fm_modules", None)

    def _tabs(self) -> List[Any]:
        """The panels of the project: those of the window, and any other one that could lend it a row."""
        tabs = [self.window.page(key) for key in self.window.members]
        modules = self._modules()
        others = list(getattr(modules, "_tabs", {}).values()) if modules is not None else []
        return [tab for tab in dict.fromkeys(tabs + others) if hasattr(tab, "_views") and _alive(tab)]

    def owner_of(self, widget: Any) -> Optional[Any]:
        """The panel whose control lent here holds ``widget`` (the keyboard in it): None out of them."""
        if not self.active or widget is None:
            return None
        for lent in self._lent.values():
            try:
                if widget is lent.frame or lent.frame.isAncestorOf(widget):
                    return lent.owner if _alive(lent.owner) else None
            except RuntimeError:
                continue
        return None

    def lenders(self) -> List[Any]:
        """The panels whose controls are lent here now."""
        return list(dict.fromkeys(lent.owner for lent in self._lent.values()))

    def _plan(self) -> Optional[List[Tuple[str, List[Tuple[Any, str]]]]]:
        """``[(panel, [(owner, row id)])]``: what each panel of the window shows, in its order (its rows as they are in
        its column, lent rows included). None when one of them shows a row of a section of the plugin (a layout
        session can put one there): zones show the rows of panels of the project only, the window keeps its columns."""
        owners = {}
        for tab in self._tabs():
            for row_id, view in tab._views.items():
                owners[view[3]] = [(tab, row_id)]
            for card in tab.cards.cards():
                owners[card] = [(tab, row_id) for row_id in tab.cards.rows_of(card)]
        plan = []
        for key in self.window.members:
            values = getattr(self.window.page(key), "_values", None)
            if values is None:
                return None
            rows = []
            for index in range(values.count()):
                widget = values.itemAt(index).widget()
                if widget is None:
                    continue
                found = owners.get(widget)
                if found is None:
                    return None
                rows.extend(found)
            plan.append((key, rows))
        return plan

    def _edited(self) -> bool:
        """A layout session is open on a panel of the window, or on a panel that lends it a row, or on them all."""
        editor = getattr(self.window.dock, "_fm_layout_editor", None)
        if editor is None or not getattr(editor, "editing", False) or getattr(editor, "closed", False):
            return False
        host = getattr(editor, "editing_host", None)
        lenders = {tab.host_id() for tab in self.lenders() if _alive(tab) and hasattr(tab, "host_id")}
        # The other half of the duo of the session too, when it is the one in the window (``is_editing``)
        return host is None or any(editor.is_editing(key) for key in set(self.window.members) | lenders)

    def _watch_editor(self) -> None:
        editor = getattr(self.window.dock, "_fm_layout_editor", None)
        if editor is self._editor or editor is None or not hasattr(editor, "session_changed"):
            return
        if self._editor is not None:
            try:
                self._editor.session_changed.disconnect(self.decide)
            except (TypeError, RuntimeError):
                pass
        editor.session_changed.connect(self.decide)
        self._editor = editor

    # --- columns or zones ----------------------------------------------------------------

    def decide(self) -> None:
        """Zones or columns, as chosen, as wide as it is, edited or not; the zones as the panels are now."""
        if self._deciding:
            return
        self._deciding = True
        try:
            self._watch_editor()
            window = self.window
            wanted = (bool(window.members) and use_zones(window.chosen_layout, self._edited(), window.width())
                      and self._plan() is not None)
            if wanted and not self.active:
                self._enter()
            elif wanted:
                self.sync()
            elif self.active:
                self._leave()
        except RuntimeError:  # the window, or a panel, went away meanwhile
            logger.debug("The zones of the panels window were not laid out", exc_info=True)
        finally:
            self._deciding = False
        self._said.start()

    def _enter(self) -> None:
        self.active = True
        self.sync()
        self.window.stack.setCurrentWidget(self)
        self.window.more_button.setVisible(self.window.legend.isHidden())  # not over the map of the relations
        self.window.place_map()
        self._hosts_shown()

    def _leave(self) -> None:
        self.release_all()
        self.window.stack.setCurrentWidget(self.window.columns_area)
        self.window.place_map()

    def release_all(self) -> None:
        """Every control back in its row; the zones empty, not shown."""
        self.end_gesture(False)
        self.active = False
        self.window.more_button.hide()
        self._give_back(list(self._lent.values()))
        for group in self._groups.values():
            self._drop(group)
        self._groups = {}
        self._arranged = {FIGURES: [], RAIL: [], TILES: []}
        self._tell()

    def forget(self, key: str) -> None:
        """The panel ``key`` leaves the window: what it shows goes back to its rows first."""
        if self.gesture is not None and self.gesture.lent.member == key:
            self.end_gesture(False)
        self._queue = [waiting for waiting in self._queue if waiting != key]  # the next project may have its id again
        self._give_back([lent for lent in self._lent.values() if lent.member == key])
        group = self._groups.pop(key, None)
        if group is not None:
            self._drop(group)

    # --- what the panels tell -------------------------------------------------------------

    def placed(self, _tab: Any) -> None:
        """The rows of a panel were built again (ModuleTab.set_widgets)."""
        self.decide()

    def said(self, tab: Any) -> None:
        """What a panel says changed, or it is busy, or free again: free, its controls are at once, the focus they
        lost with the operation is given back right after (ModulesController._release)."""
        if tab.values.isEnabled():
            for lent in self._lent.values():
                if lent.owner is tab:
                    lent.frame.setEnabled(True)
        self._said.start()

    def in_view(self, _tab: Any) -> Optional[bool]:
        """Whether the zones show the panel (its figures and charts are read then); None in columns: as in the dock."""
        if not self.active:
            return None
        window = self.window
        # Not under the map of the relations: nothing of a panel shows there
        return window.isVisible() and not window.isMinimized() and window.tab() != "relations"

    def _hosts_shown(self) -> None:
        """Its figures and charts are in view now: those that waited are read (WidgetsDriver.host_shown)."""
        driver = getattr(self._modules(), "_driver", None)
        if driver is None or not self.active:
            return
        for key in list(self.window.members) + [tab.host_id() for tab in self.lenders() if _alive(tab)]:
            try:
                driver.host_shown(key)
            except Exception:  # noqa: BLE001 - a figure read later is no reason to fail the zones
                logger.debug("Panel %s was not read again", key, exc_info=True)

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self._restyle()
        self._hosts_shown()

    def _restyle(self) -> None:
        """The scroll areas of the rail and of the tiles drawn by the style sheet of the window. Under Qt 5, the sheet
        set on the window while the zones were the page not shown left them as the platform draws them: scroll bars
        of 14 px, a light handle on a dark groove read the wrong way round, the tiles on a darker grey."""
        for area in (self.rail_area, self.tiles_area):
            for widget in (area, area.viewport(), area.widget(), area.verticalScrollBar(),
                           area.horizontalScrollBar()):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.updateGeometry()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        gesture = self.gesture
        if gesture is not None and (watched is self.window or watched is gesture.frame):
            kind = event.type()
            if kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide, QEvent.Type.FocusOut) or (
                    kind == QEvent.Type.EnabledChange and not watched.isEnabled()):
                self.end_gesture(False)  # its button let go where it cannot be told: nothing kept
            return False
        if self.active and event.type() in (QEvent.Type.Show, QEvent.Type.Hide) \
                and watched is self.rail_area.verticalScrollBar():
            self._fit_rail()
            return False
        if event.type() == QEvent.Type.Resize and self.active:
            if watched is self.body:
                self._fit_rail()
            elif watched is self.right:
                self.fit_map()
            elif watched in (self.figures, self.tiles) and self._columns_now() != self._grid_columns:
                self._lay_out_grids()
        return False

    # --- lent and given back -------------------------------------------------------------

    def sync(self) -> None:
        """The zones as the panels of the window are now: what is no longer lent as it should be goes back, what is
        not lent yet is lent, every frame where its zone puts it."""
        if not self.active or self._syncing:
            return
        self.end_gesture(False)  # the panels changed under it: it is not kept
        plan = self._plan()
        if plan is None:
            return
        self._syncing = True
        try:
            dock = self.window.dock
            from ..styles.mockup_design import content_font
            font = content_font(dock) if dock is not None and hasattr(dock, "font") else None
            if font is not None and self.font() != font:
                self.setFont(font)  # as the panels of the dock (ModuleTab.refresh_look)
            arranged = arrange([(key, [(row_id, owner._rows.get(row_id, {}).get("kind")) for owner, row_id in rows])
                                for key, rows in plan], self.window.adjustments.get("order", ()))
            owners = {row_id: (owner, key) for key, rows in plan for owner, row_id in rows}
            zones = {row: zone for zone in (FIGURES, TILES) for _panel, row in arranged[zone]}
            zones.update({row: RAIL for _panel, names in arranged[RAIL] for row in names})
            self._give_back([lent for row_id, lent in self._lent.items()
                             if zones.get(row_id) != lent.zone or owners.get(row_id) != (lent.owner, lent.member)
                             or not lent.current()])
            wanted_groups = [panel for panel, _rows in arranged[RAIL]]
            for key in [key for key in self._groups if key not in wanted_groups]:
                self._drop(self._groups.pop(key))
            for key in wanted_groups:
                if key not in self._groups:
                    self._groups[key] = _Group(self, key, self.rail)
            for row_id, zone in zones.items():
                if row_id not in self._lent:
                    owner, member = owners[row_id]
                    self._borrow(owner, row_id, member, zone)
            self._arranged = arranged
            self._lay_out(plan)
            self._tell()
        finally:
            self._syncing = False

    def _borrow(self, owner: Any, row_id: str, member: str, zone: str) -> None:
        owner.cards.part_of([row_id])  # its own control, out of a card of several
        view = owner._views.get(row_id)
        if view is None or view[3].layout().indexOf(view[1]) < 0:
            return  # its settings are open in its group (a form): it stays there
        if zone == RAIL:
            frame = _Box("widget_panels_window_filter", self, row_id, zone, self._groups[member], menu_button=False)
            frame.body.setContentsMargins(0, 0, 0, 0)
        elif zone == FIGURES:
            frame = _Box("frame_panels_window_figure", self, row_id, zone, self.figures, menu_button=False)
            frame.body.setContentsMargins(12, 8, 12, 10)
            frame.setMaximumWidth(FIGURE_MOST_WIDTH)
        else:
            frame = _Box("frame_panels_window_tile", self, row_id, zone, self.tiles, menu_button=True)
            frame.body.setContentsMargins(10, 6, 10, 10)
        frame.body.setSpacing(4)
        lent = _Lent(owner, row_id, member, zone, frame)
        hidden = (lent.control.isHidden(), lent.error.isHidden())
        layout = lent.holder.layout()
        layout.removeWidget(lent.control)
        layout.removeWidget(lent.error)
        frame.body.insertWidget(1, lent.control)  # under its name, above the room of a higher tile
        frame.body.insertWidget(2, lent.error)
        lent.control.setVisible(not hidden[0])
        lent.error.setVisible(not hidden[1])
        if zone == FIGURES:
            self._enlarge(lent)
        self._lent[row_id] = lent

    def _give_back(self, lents: List[_Lent]) -> None:
        """Each control back in its group, where it was; one whose row was built again (or went) goes with its frame."""
        owners = []
        for lent in lents:
            self._lent.pop(lent.row_id, None)
            try:
                if lent.current():
                    hidden = (lent.control.isHidden(), lent.error.isHidden())
                    self._shrink(lent)
                    offer = getattr(lent.control, "offer_height", None)
                    if callable(offer):
                        offer(0)  # as high as in the dock again
                    layout = lent.holder.layout()
                    lent.frame.body.removeWidget(lent.control)
                    lent.frame.body.removeWidget(lent.error)
                    layout.insertWidget(max(0, min(lent.index, layout.count())), lent.control)
                    layout.insertWidget(layout.indexOf(lent.control) + 1, lent.error)
                    lent.control.setVisible(not hidden[0])
                    lent.error.setVisible(not hidden[1])
                    owners.append(lent.owner)
                else:
                    for widget in (lent.control, lent.error):
                        if _alive(widget):
                            widget.hide()
                            widget.deleteLater()
            except RuntimeError:
                logger.debug("A control of the zones went before it was given back", exc_info=True)
            self._drop(lent.frame)
        for owner in dict.fromkeys(owners):
            try:
                owner._configure()  # what its group shows, the control in it again
            except RuntimeError:
                pass

    @staticmethod
    def _drop(widget: QWidget) -> None:
        if _alive(widget):
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()

    def _enlarge(self, lent: _Lent) -> None:
        """The figure of a count, larger in its tile than in the dock (``FIGURE_SCALE``); as it was when given back."""
        value = getattr(lent.control, "value", None)
        if value is None or not hasattr(value, "SCALE"):
            return
        lent.font = (QFont(value.font()), value.testAttribute(Qt.WidgetAttribute.WA_SetFont))
        font = QFont(lent.frame.font())
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * FIGURE_SCALE)
        else:
            font.setPixelSize(round(font.pixelSize() * FIGURE_SCALE))
        value.setFont(font)

    @staticmethod
    def _shrink(lent: _Lent) -> None:
        value = getattr(lent.control, "value", None)
        if lent.font is None or value is None:
            return
        font, explicit = lent.font
        value.setFont(font if explicit else QFont())  # an empty font: it takes that of its parent again
        lent.font = None

    def _tell(self) -> None:
        """Each panel whose rows the zones show is told (ModuleTab.placer); the others are not any more."""
        told = [self.window.page(key) for key in self.window.members] + self.lenders()
        told = [tab for tab in dict.fromkeys(told) if hasattr(tab, "placer") and _alive(tab)]
        for tab in self._told:
            if tab not in told and _alive(tab) and tab.placer is self:
                tab.placer = None
        for tab in told:
            tab.placer = self
        self._told = told

    # --- where each frame goes ---------------------------------------------------------------

    def _lay_out(self, plan: List[Tuple[str, List[Tuple[Any, str]]]]) -> None:
        titles = {key: self.window.title_of(key) for key, _rows in plan}
        for key, group in self._groups.items():
            group.title.setText(titles.get(key, key))
            group.title.setToolTip(titles.get(key, key))
        for lent in self._lent.values():
            row = lent.owner._rows.get(lent.row_id, {})
            lent.frame.set_title(_title(row), lent.zone != RAIL or bool(row.get("show_title", True)))
            lent.frame.setEnabled(lent.owner.values.isEnabled())  # busy: as its group in the column
            folded = bool(getattr(lent.holder, "isCollapsed", lambda: False)())
            lent.frame.setProperty("collapsed", folded)  # its error line stays folded with it (ModuleTab.set_error)
            if lent.zone == TILES:
                self._fit_tile(lent)
        while self._rail.count():
            self._rail.takeAt(0)
        empty = {key for key, rows in plan if not rows}
        for key, names in self._arranged[RAIL]:
            group = self._groups[key]
            self._place_group(key, names)
            group.add.setVisible(key in empty)
            self._rail.addWidget(group)
            group.show()
        self._rail.addStretch(1)
        self.rail_area.setVisible(bool(self._groups))
        self._fit_rail()
        self._lay_out_grids()

    def _place_group(self, key: str, names: List[str]) -> None:
        group = self._groups[key]
        while group.rows.count():
            group.rows.takeAt(0)
        for name in names:
            if name in self._lent:
                group.rows.addWidget(self._lent[name].frame)

    def _rail_wanted(self) -> Tuple[int, int]:
        """(what its filters need, the width of the rail): as the user set it from its handle; else a fifth of the
        width, between ``RAIL_MIN`` and ``RAIL_MAX``. Wider only when a filter needs it (and its scroll bar, when it
        shows)."""
        need = max([group.minimumSizeHint().width() for group in self._groups.values()] or [0])
        bar = self.rail_area.verticalScrollBar()
        if need and bar.isVisibleTo(self.rail_area):
            # Its bar and the gap to it, from the bar itself: the viewport is not laid out yet on a first show.
            need += bar.sizeHint().width() + scroll_bar_margin(True)
        width = self.window.adjustments.get("rail") or min(RAIL_MAX, max(RAIL_MIN, round(self.width() * RAIL_SHARE)))
        return need, max(need, width)

    def _fit_rail(self) -> None:
        """The rail as wide as it is wanted (``_rail_wanted``)."""
        need, width = self._rail_wanted()
        self.rail_area.setMaximumWidth(max(RAIL_LIMITS[1], need))
        room = self.body.contentsRect().width() - self.body.handleWidth()
        sizes = self.body.sizes()
        if room > width and self.rail_area.isVisibleTo(self.body) and sizes and sizes[0] != width:
            self.body.setSizes([width, room - width])  # each its pixels: setSizes shares them by these weights

    def _rail_moved(self, _pos: int, _index: int) -> None:
        """The user moved the handle of the rail: its width is kept (not a step of the layout, as the widths of the
        columns)."""
        window = self.window
        window.adjustments = clean_adjustments(dict(window.adjustments, rail=self.rail_area.width()))
        window.adjusted.emit()

    def fit_map(self) -> None:
        """The map of the window between the rail and the tiles, while the user shows it: beside the tiles when both
        fit at their narrowest, over them otherwise (core/modules/panels_window.map_beside), what the window gains
        going to the map; beside them, as wide as the user left it, else in the room the tiles leave at their width
        beside a map (``map_split``). Without it, the tiles alone, as before it."""
        window, right, tiles = self.window, self.right, not self.tiles_area.isHidden()
        window_map = getattr(window, "window_map", None)
        here = window_map is not None and window_map.parentWidget() is right
        shown = here and self.active and window.map_shown
        if here:
            window_map.setVisible(shown)
            if window.map_squeezed:  # it always has room in zones: over the tiles when not beside them
                window.map_squeezed = False
                self.refresh_banner()
        right.setVisible(tiles or shown)
        if not shown:
            self.tiles_area.setMinimumWidth(0)
            self._map_fitted = None
            return
        # Said from the width of the zones, which the narrowest of the map and of the tiles never widen
        rail = self._rail_wanted()[1] + self.body.handleWidth() if not self.rail_area.isHidden() else 0
        handle = right.handleWidth() if tiles else 0
        beside = map_beside(self.width() - rail - handle, tiles)
        orientation = Qt.Orientation.Horizontal if beside else Qt.Orientation.Vertical
        turned = right.orientation() != orientation
        if turned:
            right.setOrientation(orientation)
        window_map.setMinimumWidth(MAP_LEAST if beside else 0)
        self.tiles_area.setMinimumWidth(TILE_WIDTH if beside and tiles else 0)
        policy = window_map.sizePolicy()
        if (policy.horizontalStretch() if beside else policy.verticalStretch()) != 1:
            right.setStretchFactor(right.indexOf(window_map), 1)
            right.setStretchFactor(right.indexOf(self.tiles_area), 0)
        if not tiles:
            self._map_fitted = None
            return
        # Shared again only when the room or the width wanted changes, or the map comes: never while the user drags
        # its handle (the tiles it resizes lay their grid out again, and that comes here).
        room = right.contentsRect().width() - handle if beside else right.contentsRect().height() - handle
        fitted = (room, window.map_width) if beside else ("over",)
        if room <= 0 or fitted == self._map_fitted:
            return
        self._map_fitted = fitted
        if beside:
            width, rest = map_split(room, window.map_width, room - MAP_TILES, TILE_WIDTH)
            if right.sizes() != [width, rest]:
                right.setSizes([width, rest])
        else:  # over the tiles: half the height each, then as the user leaves them
            right.setSizes([room - room // 2, room // 2])

    def _map_moved(self, _pos: int, _index: int) -> None:
        """The user moved the handle between the map and the tiles: the width of the map is kept, in columns too, as
        that of the rail is (not a step of the layout). Over the tiles, what they share of the height is not kept."""
        window = self.window
        window_map = window.window_map
        if (self.right.orientation() == Qt.Orientation.Horizontal and window_map.parentWidget() is self.right
                and window_map.isVisible()):
            window.map_width = clean_map({"width": window_map.width()}).get("width")
            # Shared so already: the tiles laid out again as the drag crosses a column of theirs keep it (``fit_map``)
            handle = self.right.handleWidth() if not self.tiles_area.isHidden() else 0
            self._map_fitted = (self.right.contentsRect().width() - handle, window.map_width)
            window.map_chosen.emit()

    def _columns_now(self) -> Tuple[int, int]:
        return figure_columns(self.figures.width()), tile_columns(self.tiles.width())

    def _lay_out_grids(self) -> None:
        """The figures in a row that wraps, the tiles in their columns (each over the columns the user gave it, as
        many as there are at most): each at the top of its row, as high as it needs or as the user set it (a tile is
        never stretched to the height of its neighbour)."""
        self._grid_columns = self._columns_now()
        for grid, zone, columns in ((self._figures, FIGURES, self._grid_columns[0]),
                                    (self._tiles, TILES, self._grid_columns[1])):
            while grid.count():
                grid.takeAt(0)
            names = [row for _panel, row in self._arranged[zone] if row in self._lent]
            if zone == FIGURES:  # fewer figures than fit: they share the row (each FIGURE_MOST_WIDTH at most)
                columns = max(1, min(columns, len(names)))
            places = flow([self._sizes(row).get("span", 1) if zone == TILES else 1 for row in names], columns)
            for name, (row, column, span) in zip(names, places):
                frame = self._lent[name].frame
                grid.addWidget(frame, row, column, 1, span, Qt.AlignmentFlag.AlignTop)
                frame.show()
            for column in range(max(grid.columnCount(), columns)):
                grid.setColumnStretch(column, 1 if column < columns else 0)
            rows = places[-1][0] + 1 if places else 0
            for row in range(max(grid.rowCount(), rows + 1)):
                grid.setRowStretch(row, 1 if row == rows else 0)
        self.figures.setVisible(bool(self._arranged[FIGURES]))
        self.tiles_area.setVisible(bool(self._arranged[TILES]))
        self.fit_map()  # with tiles or without, beside them or over them

    def retitle(self) -> None:
        if self.active:
            self.sync()

    # --- what the user sets over the automatic arrangement --------------------------------------

    def adjusted(self) -> None:
        """``PanelsWindow.adjustments`` changed (the user, a project read, Reset): the zones as they say now."""
        if self.active:
            self.sync()

    def _sizes(self, row_id: str) -> Dict[str, int]:
        return dict(self.window.adjustments.get("tiles", {}).get(row_id, {}))

    def _set_sizes(self, row_id: str, **sizes: Optional[int]) -> None:
        """The span or the height of a tile as the user set it (None: automatic again)."""
        adjustments = dict(self.window.adjustments)
        tiles = {name: dict(entry) for name, entry in adjustments.get("tiles", {}).items()}
        entry = tiles.setdefault(row_id, {})
        for name, value in sizes.items():
            if value is None:
                entry.pop(name, None)
            else:
                entry[name] = value
        adjustments["tiles"] = tiles
        self.window.set_adjustments(adjustments, by_user=True)

    def _set_order(self, rows: List[str]) -> None:
        """The widgets of a zone (of a group of the rail) in the order ``rows``, as the user put them."""
        adjustments = dict(self.window.adjustments)
        adjustments["order"] = reordered(adjustments.get("order", []), rows)
        self.window.set_adjustments(adjustments, by_user=True)

    def automatic(self, row_id: str, edges: int = RIGHT | BOTTOM) -> None:
        """The span (``RIGHT``), the height (``BOTTOM``) of a tile automatic again."""
        sizes = {}
        if edges & RIGHT:
            sizes["span"] = None
        if edges & BOTTOM:
            sizes["height"] = None
        self._set_sizes(row_id, **sizes)

    def _fit_tile(self, lent: _Lent) -> None:
        """A tile as high as the user set it, never less than its control needs: the room above that is offered to
        the control (a taller chart, more values), what it does not take stays under it. No height set: as it needs,
        and the control as in the dock."""
        height = self._sizes(lent.row_id).get("height")
        if lent.frame.property("collapsed"):
            height = None  # folded: as high as its name; the height set comes back when it is unfolded
        offer = getattr(lent.control, "offer_height", None)
        if callable(offer):
            offer(0)
        # What it needs without the room offered, now: the sizes the layouts keep are those of before (they are
        # made again when the events are handled).
        lent.control.updateGeometry()
        lent.frame.body.invalidate()
        lent.natural = lent.frame.sizeHint().height()
        if height is None:
            lent.frame.setMinimumHeight(0)
            return
        shown = max(lent.natural, height)
        if callable(offer):
            offer(shown - lent.natural)
        lent.frame.setMinimumHeight(shown)

    def _zone_rows(self, lent: _Lent) -> List[str]:
        """The widgets among which ``lent`` moves, in their order: those of its zone; of its group in the rail."""
        if lent.zone == RAIL:
            return next((list(names) for key, names in self._arranged[RAIL] if key == lent.member), [lent.row_id])
        return [row for _panel, row in self._arranged[lent.zone]]

    def _show_order(self, lent: _Lent, rows: List[str]) -> None:
        """The zone of ``lent`` shown in the order ``rows`` (while it is dragged): placed again, nothing built."""
        if lent.zone == RAIL:
            self._arranged[RAIL] = [(key, list(rows) if key == lent.member else names)
                                    for key, names in self._arranged[RAIL]]
            self._place_group(lent.member, rows)
            return
        panel_of = {row: panel for panel, row in self._arranged[lent.zone]}
        self._arranged[lent.zone] = [(panel_of[row], row) for row in rows if row in panel_of]
        self._lay_out_grids()

    def begin_move(self, frame: _Box) -> bool:
        """``frame`` dragged by its name: it moves among the widgets of its zone, never to another."""
        lent = self._lent.get(frame.row_id)
        if lent is None or self.gesture is not None or not self.active:
            return False
        gesture = _Gesture("move", frame, lent, frame.parentWidget())
        gesture.rows = self._zone_rows(lent)
        gesture.before = list(gesture.rows)
        self.gesture = gesture
        self._mark(frame, True)
        self._watch_gesture(frame)
        return True

    def begin_size(self, frame: _Box, edges: int, point: QPoint) -> None:
        """The edge of a tile dragged from ``point`` (in the tiles): a frame shows the size it lands at."""
        lent = self._lent.get(frame.row_id)
        if lent is None or self.gesture is not None or not self.active:
            return
        gesture = _Gesture("size", frame, lent, self.tiles)
        gesture.start, gesture.edges = point, edges
        self.gesture = gesture
        self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.tiles)
        self._band.setGeometry(gesture.origin)
        self._band.show()
        self._watch_gesture(frame)

    def follow(self, point: QPoint) -> None:
        """The pointer at ``point`` (in the widget the gesture is followed in)."""
        gesture = self.gesture
        if gesture is None:
            return
        if gesture.kind == "size":
            rect = QRect(gesture.origin)
            if gesture.edges & RIGHT:
                columns = max(1, self._grid_columns[1])
                column = (self.tiles.width() - (columns - 1) * GAP) / columns
                gesture.span = span_of(gesture.origin.width() + point.x() - gesture.start.x(), column, columns)
                rect.setWidth(round(gesture.span * column + (gesture.span - 1) * GAP))
            if gesture.edges & BOTTOM:
                gesture.height = stepped(gesture.origin.height() + point.y() - gesture.start.y(),
                                         gesture.lent.natural)
                rect.setHeight(gesture.height)
            if self._band is not None:
                self._band.setGeometry(rect)
            return
        me = gesture.lent.row_id
        target = next((name for name in gesture.rows if name != me and name in self._lent
                       and self._lent[name].frame.geometry().contains(point)), None)
        if target is None:
            return
        rest = [name for name in gesture.rows if name != me]
        after = gesture.rows.index(target) > gesture.rows.index(me)
        rows = moved(gesture.rows, me, rest.index(target) + (1 if after else 0))
        if rows != gesture.rows:
            gesture.rows = rows
            self._show_order(gesture.lent, rows)  # the others make room: where it is is where it lands

    def end_gesture(self, keep: bool) -> None:
        """The gesture over: kept (the button let go), or not (Escape, the panels changed under it)."""
        gesture, self.gesture = self.gesture, None
        if gesture is None:
            return
        self._unwatch_gesture(gesture.frame)
        if self._band is not None:
            self._drop(self._band)
            self._band = None
        if gesture.kind == "size":
            sizes = {name: value for name, value in (("span", gesture.span), ("height", gesture.height))
                     if value is not None}
            if keep and sizes:
                self._set_sizes(gesture.lent.row_id, **sizes)
            return
        if _alive(gesture.frame):
            self._mark(gesture.frame, False)
        if keep and gesture.rows != gesture.before:
            self._set_order(gesture.rows)
        elif gesture.rows != gesture.before and gesture.lent.row_id in self._lent:
            self._show_order(gesture.lent, gesture.before)

    def _watch_gesture(self, frame: _Box) -> None:
        """While a gesture lasts: Escape of the window cancels it (a shortcut: the keyboard is never taken from the
        rest of QGIS), and so does whatever leaves its button released elsewhere or never: the window deactivated or
        hidden, the frame hidden, disabled (a pass begins) or without the focus."""
        self._escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.window)
        self._escape.setContext(Qt.ShortcutContext.WindowShortcut)
        self._escape.activated.connect(lambda: self.end_gesture(False))
        for widget in (self.window, frame):
            widget.installEventFilter(self)

    def _unwatch_gesture(self, frame: QWidget) -> None:
        escape, self._escape = getattr(self, "_escape", None), None
        if escape is not None:
            escape.setEnabled(False)
            escape.deleteLater()
        for widget in (self.window, frame):
            if _alive(widget):
                widget.removeEventFilter(self)

    @staticmethod
    def _mark(frame: QWidget, moving: bool) -> None:
        frame.setProperty("fm_moving", moving)  # mockup.qss: the place it lands at, outlined
        frame.style().unpolish(frame)
        frame.style().polish(frame)

    def key(self, frame: _Box, keys: str) -> None:
        """``keys`` (``KEYS``) with the focus in ``frame``: move it before or after its neighbour, a tile a column
        wider or narrower, a step higher or lower."""
        lent = self._lent.get(frame.row_id)
        if lent is None or self.gesture is not None or keys not in KEYS or frame.typed_in():
            return
        what, step = KEYS[keys]
        if what == "move":
            rows = self._zone_rows(lent)
            new = moved(rows, lent.row_id, rows.index(lent.row_id) + step)
            if new != rows:
                self._set_order(new)
            return
        sizes = self._sizes(lent.row_id)
        if what == "span":
            columns = max(1, self._grid_columns[1])
            span = min(sizes.get("span", 1), columns) + step
            self._set_sizes(lent.row_id, span=max(1, min(columns, MOST_TILES, span)))
        else:
            height = sizes.get("height") or frame.height()
            self._set_sizes(lent.row_id, height=stepped(height + step * HEIGHT_STEP, lent.natural))
        frame.setFocus()

    def _banner_menu(self) -> None:
        """The "⋯" of the banner: the layout of the zones back to the automatic one."""
        button = self.window.more_button
        menu = QMenu(button)
        menu.setObjectName("menu_panels_window_more")
        reset = menu.addAction(_tr("Reset the layout of the window"))
        reset.setObjectName("action_panels_window_reset_layout")
        reset.setEnabled(bool(self.window.adjustments) or self.window.map_width is not None)
        reset.triggered.connect(self._reset_layout)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(button.mapToGlobal(QPoint(0, button.height())))

    def _reset_layout(self) -> None:
        """The arrangement of the zones automatic again, and the width of the map with it."""
        self.window.set_adjustments({}, by_user=True)
        self.window.set_map_width(None, by_user=True)

    # --- menus ---------------------------------------------------------------------------------

    def row_menu(self, row_id: str, place: Any) -> None:
        lent = self._lent.get(row_id)
        if lent is not None:
            self._popup(lent.member, place, lent)

    def panel_menu(self, key: str, place: Any) -> None:
        self._popup(key, place, None)

    def _popup(self, key: str, place: Any, lent: Optional[_Lent]) -> None:
        try:
            menu = self.menu(key, lent)
            menu.aboutToHide.connect(menu.deleteLater)
            from ..widgets.bubble_menu import CURSOR, bubble
            bubble(menu, CURSOR)
            menu.popup(place)
        except RuntimeError:
            pass

    def menu(self, key: str, lent: Optional[_Lent] = None) -> QMenu:
        """The "⋯" of a tile (``lent``) or of the group of a panel: what the margin button of its rows did, the
        commands of the panel, named, then the menu of its chip (SectionPanels.build_menu)."""
        builder = self.window.menu_builder
        menu = None
        try:
            menu = builder(key, self) if callable(builder) else None
        except Exception:  # noqa: BLE001 - the menu of the chip is not needed for the rest
            logger.debug("The menu of panel %s was not built", key, exc_info=True)
        menu = menu if menu is not None else QMenu(self)
        first = menu.actions()[0] if menu.actions() else None
        actions: List[Optional[QAction]] = []
        rows = [lent] if lent is not None else [item for item in self._lent.values()
                                                 if item.member == key and item.zone == RAIL]
        for item in rows:
            actions += self._row_actions(menu, item)
        if actions:
            actions.append(None)
        actions += self._panel_actions(menu, key)
        for action in actions:  # before the entries of the chip, in this order
            if action is None and first is not None:
                menu.insertSeparator(first)
            elif action is None:
                menu.addSeparator()
            elif first is not None:
                menu.insertAction(first, action)
            else:
                menu.addAction(action)
        if first is not None:
            menu.insertSeparator(first)
        return menu

    def _row_actions(self, menu: QMenu, lent: _Lent) -> List[QAction]:
        """Use the row or not (when it has a button in the margin); fold or unfold its card."""
        out = []
        try:
            button, _control, _error, holder = lent.owner._views[lent.row_id]
            row = lent.owner._rows.get(lent.row_id, {})
        except (KeyError, RuntimeError):
            return out
        title = _title(row)
        if not button.property("fm_keyless") and button.isEnabled():
            use = QAction(_tr("Use “{}”").format(title), menu)
            use.setObjectName("action_panels_window_use")
            use.setCheckable(True)
            use.setChecked(button.isChecked())
            # The row may be built again while the menu is open: its button of then is read when it is chosen.
            use.toggled.connect(lambda on, item=lent: self._use(item, on))
            out.append(use)
        if lent.owner.folds(lent.row_id) and hasattr(holder, "setCollapsed"):
            folded = holder.isCollapsed()
            fold = QAction(_tr("Unfold “{}”").format(title) if folded else _tr("Fold “{}”").format(title), menu)
            fold.setObjectName("action_panels_window_fold")
            fold.triggered.connect(lambda _checked=False, item=lent, now=folded: self._fold(item, not now))
            out.append(fold)
        if lent.zone == TILES:
            automatic = QAction(_tr("Automatic size"), menu)
            automatic.setObjectName("action_panels_window_automatic_size")
            automatic.setEnabled(bool(self._sizes(lent.row_id)))
            automatic.triggered.connect(lambda _checked=False, name=lent.row_id: self.automatic(name))
            out.append(automatic)
        return out

    @staticmethod
    def _use(lent: _Lent, on: bool) -> None:
        try:
            lent.owner._views[lent.row_id][0].setChecked(on)
        except (KeyError, RuntimeError):  # the row went, or its panel: nothing to use
            pass

    def _fold(self, lent: _Lent, folded: bool) -> None:
        try:
            lent.owner._views[lent.row_id][3].setCollapsed(folded)
        except (AttributeError, KeyError, RuntimeError):
            return
        QTimer.singleShot(0, self.decide)  # folded, a tile is as high as its name; unfolded, as set again

    def _panel_actions(self, menu: QMenu, key: str) -> List[QAction]:
        """Filter, Unfilter, Undo, Redo and Reset all of this panel, and of no other."""
        modules = self._modules()
        state = modules.panel_state(_module_id(key)) if modules is not None else None
        tab = self.window.page(key)
        able = {
            "filter": bool(state and state["valid"] and not state["busy"]),
            "unfilter": bool(state and state["applied"] and not state["busy"]),
            "undo": bool(state and state["undo"] and not state["busy"]),
            "redo": bool(state and state["redo"] and not state["busy"]),
            "reset": bool(state and not state["busy"] and getattr(tab, "resettable", lambda: False)()),
        }
        out = []
        for command, text in (("filter", _tr("Filter")), ("unfilter", _tr("Unfilter")), ("undo", _tr("Undo")),
                              ("redo", _tr("Redo")), ("reset", _tr("Reset all"))):
            action = QAction(text, menu)
            action.setObjectName(f"action_panels_window_{command}")
            action.setEnabled(able[command])
            action.triggered.connect(lambda _checked=False, name=command: self.run(key, name))
            out.append(action)
        return out

    def add_widget(self, key: str) -> None:
        tab = self.window.page(key)
        if hasattr(tab, "widget_command"):
            tab.widget_command.emit("add", "")

    # --- the banner: what waits, and the actions on the panels it names ------------------------

    def run(self, key: str, command: str) -> None:
        """``command`` on the panel ``key``, by its own way (ModulesController.run)."""
        modules = self._modules()
        if modules is not None and key in self.window.members:
            modules.run(_module_id(key), command)
        self._said.start()

    def _states(self) -> List[Tuple[str, Dict[str, Any]]]:
        modules = self._modules()
        if modules is None or not hasattr(modules, "panel_state"):
            return []
        states = []
        for key in self.window.members:
            try:
                state = modules.panel_state(_module_id(key))
            except Exception:  # noqa: BLE001 - a panel that cannot say its state is left out of the banner
                logger.debug("Panel %s did not say its state", key, exc_info=True)
                state = None
            if state is not None:
                states.append((key, state))
        return states

    def _running(self) -> bool:
        """An operation of a panel is under way, or the plugin is busy, or a panel asks whether to filter large
        targets: the next one waits (ModulesController.run would refuse it, or open a second question)."""
        modules = self._modules()
        dock = self.window.dock
        return (getattr(modules, "_feedback", None) is not None
                or getattr(modules, "_confirming", None) is not None
                or getattr(dock, "_filtering_in_progress", False) is True
                or getattr(dock, "_plugin_busy", False) is True)

    def act(self, command: str) -> None:
        """A button of the banner. Filter: every panel of the window whose choices wait for it, one after the other in
        their order. Unfilter: the active layer, as the button of the dock (UnfilterMenuController), and a right click
        the choice of the layers; without it, every panel that filters. Undo, Redo: in the one panel that can; with
        several, the user chooses the panel (each keeps its own history)."""
        states = self._states()
        if command == "filter":
            self._queue = [key for key, state in states if state["pending"] and state["valid"]]
            self._next_filter()
            return
        if command == "unfilter":
            menu = self._unfilter_menu()
            if menu is not None and menu.handle_click(self.window.action_buttons[command],
                                                      [_module_id(key) for key, _state in states]):
                self._said.start()
                return
            modules = self._modules()
            for key, _state in states:
                state = modules.panel_state(_module_id(key)) if modules is not None else None
                # One being edited, or busy, is left as it is (run would only say it is being edited).
                if state is not None and state["applied"] and not state["busy"] and not self._running():
                    self.run(key, "unfilter")
            return
        able = [(key, state["title"]) for key, state in states if state[command] and not state["busy"]]
        if len(able) == 1:
            self.run(able[0][0], command)
        elif able:
            button = self.window.action_buttons[command]
            menu = QMenu(button)
            menu.setObjectName(f"menu_panels_window_{command}")
            for key, title in able:
                action = menu.addAction(title)
                action.setObjectName("action_panels_window_" + key)
                action.triggered.connect(lambda _checked=False, name=key: self.run(name, command))
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(button.mapToGlobal(QPoint(0, button.height())))

    def _unfilter_menu(self) -> Any:
        """The controller of the Unfilter button of the dock, whose reading of the layers the banner follows."""
        menu = getattr(self.window.dock, "_unfilter_menu", None)
        if menu is not None and menu is not self._followed:
            self._followed = menu
            menu.read.connect(self._said.start)
        return menu

    def choose_unfilter(self, _pos: Any = None) -> None:
        """A right click on Unfilter: the layers to unfilter, chosen in the bubble."""
        menu = self._unfilter_menu()
        if menu is not None:
            menu.show_menu(None, self.window.action_buttons["unfilter"],
                           [_module_id(key) for key in self.window.members])
            self._said.start()

    def _next_filter(self) -> None:
        """The next panel of the queue of Filter, once the one before is over (its pass, or its question on large
        targets, answered either way). A panel whose pass fails does not stop the others: each says its own error.
        One that is being edited, or no longer waits, is passed."""
        modules = self._modules()
        while self._queue and modules is not None:
            if self._running():
                self._wait.start()  # the pass of the panel before is not over
                return
            key = self._queue.pop(0)
            state = modules.panel_state(_module_id(key)) if key in self.window.members else None
            if state is not None and state["pending"] and state["valid"] and not state["busy"]:
                modules.run(_module_id(key), "filter")
        self._queue = []
        self._said.start()

    def refresh_banner(self) -> None:
        """What the banner says (``notes``) and offers, as the panels of the window are now."""
        try:
            window = self.window
            states = self._states() if window.members else []
            busy = self._running() or bool(self._queue)
            if busy and window.members:  # not all that ends tells the panels: a question refused, the plugin free again
                self._again.start()
            notes: List[Tuple[str, str, str]] = []
            told: List[Tuple[str, str, str]] = []
            if window.members and window.chosen_layout == ZONES and not self.active:
                if self._edited():
                    notes.append(("info", "", _tr("Columns while the layout of its panels is edited")))
                elif window.width() < ZONES_FROM:
                    notes.append(("info", "", _tr("Columns: the window is too narrow for zones")))
                elif self._plan() is None:
                    notes.append(("info", "", _tr("Columns: a panel shows a widget of FilterMate itself")))
            if window.members and window.map_shown and window.map_squeezed:
                notes.append(("info", "", _tr("Map hidden: the window is too narrow")))
            for key, state in states:
                text, error = getattr(window.page(key), "status", lambda: ("", False))()
                said = "" if error else _said_apart(text)
                if state["pending"]:
                    waits = _tr("{}: changes to apply").format(state["title"])
                    if said and state.get("slow"):
                        waits = "{}: {}".format(state["title"], said)  # why it waits: its slow targets
                    elif said and text.startswith(_waits()):
                        waits = "{} · {}".format(waits, said)
                    notes.append(("pending", key, waits))  # its line may still be that of before the change
                elif said and self.active:  # the line of the panel is not in view in zones: the banner says it
                    told.append(("status", key, "{}: {}".format(state["title"], said)))
                if error and text:
                    notes.append(("error", key, "{}: {}".format(state["title"], text)))
            notes += told  # after what waits for the user
            automatic = [state["title"] for _key, state in states if state["auto"]]
            if automatic and len(automatic) == len(states):
                notes.append(("auto", "", _tr("Applies automatically")))
            elif automatic:
                notes.append(("auto", "", _tr("Applies automatically: {}").format(", ".join(automatic))))
            self._titles = {key: state["title"] for key, state in states}
            self._say(notes, busy)
            pending = [state["title"] for _key, state in states if state["pending"] and state["valid"]]
            applied = [state["title"] for _key, state in states if state["applied"]]
            menu = self._unfilter_menu()
            choice = menu.choice([_module_id(key) for key, _state in states]) if menu is not None and states else ()
            tips = {
                "filter": (_tr("Filter the panels with changes to apply: {}").format(", ".join(pending)) if pending
                           else _tr("No panel has changes to apply")),
                "unfilter": (unfilter_tip(*choice) if choice else "") or (
                    _tr("Unfilter: {}").format(", ".join(applied)) if applied else _tr("No panel is filtered")),
            }
            enabled = {"filter": bool(pending), "unfilter": bool(applied or menu is not None and menu.filtered)}
            for command, nothing, some in (("undo", _tr("Nothing to undo"), _tr("Undo in {}")),
                                           ("redo", _tr("Nothing to redo"), _tr("Redo in {}"))):
                able = [state["title"] for _key, state in states if state[command]]
                enabled[command] = bool(able)
                tips[command] = some.format(", ".join(able)) if able else nothing
            for command, button in window.action_buttons.items():
                button.setEnabled(enabled[command] and not busy)
                button.setToolTip(tips[command])
                button.setAccessibleName(tips[command])
            for lent in self._lent.values():
                usable = lent.owner.values.isEnabled()
                if not usable and self.gesture is not None and self.gesture.frame is lent.frame:
                    self.end_gesture(False)  # a pass begins under it: cancelled before its frame is disabled
                lent.frame.setEnabled(usable)
        except RuntimeError:  # the window or a panel went away
            pass

    def _say(self, notes: List[Tuple[str, str, str]], busy: bool) -> None:
        """The notes of the banner, made again only when they change: a waiting panel has its Apply beside it."""
        said = (tuple(notes), busy)
        if said == self._said_last:
            return
        self._said_last = said
        layout = self.window.notes.layout()
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                self._drop(item.widget())
        for kind, key, text in notes:
            layout.addWidget(_Note(text, kind, self.window.notes))
            if kind == "pending":
                apply = QPushButton(_tr("Apply"), self.window.notes)
                apply.setObjectName("pushButton_panels_window_apply_" + key)
                apply.setToolTip(_tr("Filter {}").format(self._titles.get(key, key)))
                apply.setEnabled(not busy)
                apply.clicked.connect(lambda _checked=False, name=key: self.run(name, "filter"))
                layout.addWidget(apply)
        layout.addStretch(1)
