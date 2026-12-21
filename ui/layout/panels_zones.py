# -*- coding: utf-8 -*-
"""The panels window in zones: in each half of a block, the widgets of its panel by what they do.

* The figures (a count) in a row at the top of the half; what chooses (a list, a range, a spatial filter) in a group
  under them; what shows (a chart, statistics, a card, a list of results) in tiles, in as many columns as the width
  of the block holds. Where each goes is core/modules/panels_window.half_rows, from the role of its kind
  (core/modules/kinds.py). The blocks themselves, a duo in one, are those of the columns (ui/layout/panels_window.py).
* The rows stay in their panels (ui/widgets/module_tab.py): their margin button, their group, their place in the
  layout of the project and in the layout session. Only the control of a row, and the line that says its error, are
  lent to a zone; they go back into their group when the window shows its columns, when a layout session begins on
  its panels, when the panel leaves the window or the plugin unloads. A row built again (another kind, its settings
  changed) has a new control: the one lent goes, the new one is lent. The same widgets as in the dock, never a copy.
* What the margin button of a row did is in the "⋯" of its tile and of its group, and in their right click: use the
  row or not, fold what only shows; the commands of the panel, and the menu of its chip.
* A tile with nothing to show (no feature is left: a list of results, a card) is one line, its name and why, that
  the user unfolds; it shows whole again as soon as it has something to show.
* The banner of the window names what waits for Filter, and its Filter applies exactly those panels, one after the
  other, each by its own way (ModulesController.run): never the panel that happened to have the focus.
* Over the automatic arrangement, what the user sets (``PanelsWindow.adjustments``, kept with the window): a widget
  dragged by its name to another place among those of its zone in its half, a tile made wider by whole columns or
  higher by steps from its edges; the same with the keys (Alt+arrows move, Alt+Shift+arrows size). A higher tile
  offers its control the room (RowControl.offer_height): a taller chart, more values before the list scrolls.
  Nothing is built again for it, nothing read again.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QFont, QKeySequence, QPainter
from qgis.PyQt.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                                 QLineEdit, QMenu, QPlainTextEdit, QPushButton, QRubberBand, QSizePolicy, QTextEdit,
                                 QToolButton, QVBoxLayout, QWidget)

try:
    from qgis.PyQt.QtGui import QAction, QShortcut
except ImportError:  # Qt 5: QAction and QShortcut are in QtWidgets
    from qgis.PyQt.QtWidgets import QAction, QShortcut

from ..controllers.action_tips import unfilter_tip
from ...core.modules.panels_window import (FIGURE_MOST_WIDTH, FIGURES, GAP, HEIGHT_STEP, MOST_TILES, RAIL, TILES, ZONES,
                                           ZONES_FROM, figure_columns, flow, half_rows, moved, ordered, reordered,
                                           span_of, stepped, tile_columns, use_zones)

logger = logging.getLogger("FilterMate")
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


def _empty_note(control: Any) -> str:
    """What a tile says when it has nothing to show: the note of its control (« No feature is left. » of a list of
    results, of a card) shown in the place of what it shows. "" while it shows something."""
    note = getattr(control, "note", None)
    shown = getattr(control, "table", None)  # of a list of results; the title of the feature of a card
    if not isinstance(shown, QWidget) and callable(getattr(control, "set_record", None)):
        shown = getattr(control, "title", None)
    try:
        if (isinstance(note, QLabel) and isinstance(shown, QWidget) and note.text() and not note.isHidden()
                and shown.isHidden()):
            return note.text()
    except RuntimeError:
        pass
    return ""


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
        # A tile: the note its control shows when it has nothing to show, and what it shows otherwise (watched)
        self.watched: Tuple[QWidget, ...] = ()
        self.folded = False  # a tile with nothing to show: one line, its control hidden here

    def current(self) -> bool:
        """The row still has this control, in a group that is still there: else it was built again, or went."""
        if not (_alive(self.owner) and _alive(self.holder)):
            return False
        view = self.owner._views.get(self.row_id)
        return view is not None and view[1] is self.control and view[3] is self.holder


class _Box(QFrame):
    """A tile, a figure or a filter: a frame that holds the control lent by its row, under its name. Its name is where
    it is dragged from (past the drag distance: a click in it stays a click); a tile is sized from its edges
    (``_Edge``); a tile with nothing to show folds to its name, and its arrow unfolds it."""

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
        self.fold_button = None
        if zone == TILES:  # shown while it has nothing to show
            self.fold_button = QToolButton(self)
            self.fold_button.setObjectName("toolButton_panels_window_fold")
            self.fold_button.setAutoRaise(True)
            self.fold_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.fold_button.clicked.connect(lambda: zones.unfold(row_id))
            self.fold_button.hide()
            self.head.addWidget(self.fold_button, 0, Qt.AlignmentFlag.AlignTop)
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
        """``pos`` is on its name: above the control lent to it (all of it, folded)."""
        lent = self.zones._lent.get(self.row_id)
        if lent is None or not self.title.isVisible():
            return False
        return lent.folded or pos.y() < lent.control.geometry().top()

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

    def say_fold(self, title: str, note: str, folded: bool) -> None:
        """Its arrow, while it has nothing to show (``note``): unfold it, or fold it again."""
        button = self.fold_button
        if button is None:
            return
        button.setVisible(bool(note))
        button.setArrowType(Qt.ArrowType.RightArrow if folded else Qt.ArrowType.DownArrow)
        tip = (_tr("Unfold “{}”") if folded else _tr("Fold “{}”")).format(title)
        button.setToolTip(tip)
        button.setAccessibleName(tip)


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
        zones.begin_size(self.box, self.edges, self.mapTo(self.box.parentWidget(), event.pos()))
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        zones = self.box.zones
        if zones.gesture is not None and zones.gesture.frame is self.box:
            zones.follow(self.mapTo(zones.gesture.space, event.pos()))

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
        self.rows: List[str] = []  # move: the order of its zone in its half as shown, and as it was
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
    """What chooses in a half, in one group with its "⋯" (the line of the half, or the title of the block, names the
    panel)."""

    def __init__(self, zones: "Zones", key: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("frame_panels_window_group")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 4, 6, 10)
        column.setSpacing(8)
        head = QHBoxLayout()
        head.addStretch(1)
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


class _Half(QWidget):
    """The widgets of a panel in its half of a block, by what they do: its figures in a row that wraps, what chooses
    in a group, what shows in tiles, in as many columns as the width of the block holds."""

    def __init__(self, zones: "Zones", key: str) -> None:
        super().__init__(None)  # in the half of its block at once (``_Column.show_zone``)
        self.key = key
        self.setObjectName("widget_panels_window_zones")
        self.columns: Tuple[int, int] = (0, 0)  # of its figures, of its tiles, as laid out last
        column = QVBoxLayout(self)
        column.setContentsMargins(8, 6, 8, 8)
        column.setSpacing(GAP)
        self.figures = QWidget(self)
        self.figures.setObjectName("widget_panels_window_figures")
        self.figures_grid = QGridLayout(self.figures)
        self.figures_grid.setContentsMargins(0, 0, 0, 0)
        self.figures_grid.setSpacing(GAP)
        self.figures_grid.setAlignment(Qt.AlignmentFlag.AlignLeft)  # all at their widest: from the left
        self.group = _Group(zones, key, self)
        self.tiles = QWidget(self)
        self.tiles.setObjectName("widget_panels_window_tiles")
        self.tiles_grid = QGridLayout(self.tiles)
        self.tiles_grid.setContentsMargins(0, 0, 0, 0)
        self.tiles_grid.setSpacing(GAP)
        column.addWidget(self.figures)
        column.addWidget(self.group)
        column.addWidget(self.tiles)
        column.addStretch(1)
        for grid in (self.figures, self.tiles):
            grid.installEventFilter(zones)  # their width says their columns

    def columns_now(self) -> Tuple[int, int]:
        return figure_columns(self.figures.width()), tile_columns(self.tiles.width())

    def least_width(self) -> int:
        """The narrowest it shows each of its widgets whole: the widest one, in a column of its own (its figures and
        its tiles take as many columns as its width holds, ``Zones._lay_out_half``)."""
        widths = [] if self.group.isHidden() else [self.group.minimumSizeHint().width()]
        for grid in (self.figures_grid, self.tiles_grid):
            widths += [grid.itemAt(index).minimumSize().width() for index in range(grid.count())]
        margins = self.layout().contentsMargins()
        return max(widths, default=0) + margins.left() + margins.right()


class Zones(QWidget):
    """The zones of the panels window: what each half of its blocks shows in zones, and what its banner says and does.
    Never shown itself: its halves are in the blocks of the window (``_Column.show_zone``)."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        self.setObjectName("widget_panels_window_zones_keeper")
        self.hide()
        self.active = False  # its controls are lent here, and the halves show them
        self._lent: Dict[str, _Lent] = {}
        self._halves: Dict[str, _Half] = {}
        self._told: List[Any] = []  # the panels told of the zones (ModuleTab.placer): those of the window, lenders
        # ``{panel: [(row, zone)]}``: the widgets of each half in their order (core/modules/panels_window.half_rows)
        self._arranged: Dict[str, List[Tuple[str, str]]] = {}
        self._unfolded: Set[str] = set()  # the tiles with nothing to show the user unfolded, while the window is open
        self._syncing = self._deciding = False
        self._editor = None  # the layout editor whose sessions it follows
        self._queue: List[str] = []  # banner Filter: the panels still to apply, in their order
        self._said_last: Any = None
        self._titles: Dict[str, str] = {}  # the title of each panel of the window, as the banner last said them
        self._escape = None  # the Escape of the window while a gesture lasts
        self.gesture: Optional[_Gesture] = None  # a widget dragged or a tile sized, now
        self._band: Optional[QRubberBand] = None  # where the tile sized lands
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
        self._refold = QTimer(self)  # a tile has something to show again, or nothing any more: folded or not, once
        self._refold.setSingleShot(True)
        self._refold.setInterval(0)
        self._refold.timeout.connect(self._fold_tiles)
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
        self.window.place_map()
        self.window.more_button.setVisible(self.window.legend.isHidden())  # not over the map of the relations
        self.shown()

    def _leave(self) -> None:
        self.window.more_button.hide()
        self.release_all()
        self.window.place_map()
        self.window.fit_soon()

    def release_all(self) -> None:
        """Every control back in its row; each half shows its page again."""
        self.end_gesture(False)
        self.active = False
        self._give_back(list(self._lent.values()))
        for key in list(self._halves):
            self._drop_half(key)
        self._arranged = {}
        self._tell()

    def forget(self, key: str) -> None:
        """The panel ``key`` leaves the window: what it shows goes back to its rows first."""
        if self.gesture is not None and self.gesture.lent.member == key:
            self.end_gesture(False)
        self._queue = [waiting for waiting in self._queue if waiting != key]  # the next project may have its id again
        self._give_back([lent for lent in self._lent.values() if lent.member == key])
        self._drop_half(key)
        self._arranged.pop(key, None)

    def _drop_half(self, key: str) -> None:
        """The half of ``key`` out of its block (its page shows there again), once its controls are given back."""
        half = self._halves.pop(key, None)
        if half is None:
            return
        column = self.window.column(key)
        if column is not None:
            column.show_zone(None)
        self._drop(half)

    # --- what the panels tell -------------------------------------------------------------

    def placed(self, _tab: Any) -> None:
        """The rows of a panel were built again (ModuleTab.set_widgets): its block may ask another width."""
        self.decide()
        self.window.fit_soon()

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

    def shown(self) -> None:
        """Its halves are in view (the zones come, the window or the dashboard shows again): drawn by the style sheet
        of the window, and the figures and charts that waited are read."""
        if self.active:
            self._restyle()
            self._hosts_shown()

    def _restyle(self) -> None:
        """The scroll areas of the halves drawn by the style sheet of the window. Under Qt 5, the sheet set on the
        window while they were not shown left them as the platform draws them: scroll bars of 14 px, a light handle
        on a dark groove read the wrong way round, the tiles on a darker grey."""
        for key in self._halves:
            column = self.window.column(key)
            if column is None:
                continue
            area = column.zone_area
            for widget in (area, area.viewport(), area.widget(), area.verticalScrollBar(),
                           area.horizontalScrollBar()):
                if widget is not None:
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
        kind = event.type()
        if kind in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            if self.active and any(watched in lent.watched for lent in self._lent.values()):
                self._refold.start()  # a tile has something to show again, or nothing any more
            return False
        if kind == QEvent.Type.Resize and self.active:
            half = watched.parentWidget() if isinstance(watched, QWidget) else None
            if isinstance(half, _Half) and self._halves.get(half.key) is half and half.columns_now() != half.columns:
                self._lay_out_half(half)
                self.window.fit_soon()  # another height for the half: the half above of its duo fits it again
        return False

    # --- lent and given back -------------------------------------------------------------

    def sync(self) -> None:
        """The zones as the panels of the window are now: what is no longer lent as it should be goes back, what is
        not lent yet is lent, every frame where its zone puts it in its half."""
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
            order = self.window.adjustments.get("order", ())
            arranged = {key: half_rows([(row_id, owner._rows.get(row_id, {}).get("kind")) for owner, row_id in rows],
                                       order) for key, rows in plan}
            owners = {row_id: (owner, key) for key, rows in plan for owner, row_id in rows}
            zones = {row: zone for rows in arranged.values() for row, zone in rows}
            self._give_back([lent for row_id, lent in self._lent.items()
                             if zones.get(row_id) != lent.zone or owners.get(row_id) != (lent.owner, lent.member)
                             or not lent.current()])
            for key in [key for key in self._halves if key not in arranged]:
                self._drop_half(key)
            made = False
            for key in arranged:
                half = self._halves.get(key)
                if half is None:
                    half = self._halves[key] = _Half(self, key)
                    made = True
                if font is not None and half.font() != font:
                    half.setFont(font)  # as the panels of the dock (ModuleTab.refresh_look)
                column = self.window.column(key)
                if column is not None:
                    column.show_zone(half)
            for row_id, zone in zones.items():
                if row_id not in self._lent:
                    owner, member = owners[row_id]
                    self._borrow(owner, row_id, member, zone)
            self._arranged = arranged
            self._lay_out(plan)
            self._tell()
            if made and self.window.isVisible():
                self._restyle()  # a half made while the window shows: drawn by its sheet as those of before
        finally:
            self._syncing = False
        self.window.fit_soon()  # what the blocks show changed: their widths, the height of the half above

    def _borrow(self, owner: Any, row_id: str, member: str, zone: str) -> None:
        owner.cards.part_of([row_id])  # its own control, out of a card of several
        view = owner._views.get(row_id)
        if view is None or view[3].layout().indexOf(view[1]) < 0:
            return  # its settings are open in its group (a form): it stays there
        half = self._halves[member]
        if zone == RAIL:
            frame = _Box("widget_panels_window_filter", self, row_id, zone, half.group, menu_button=False)
            frame.body.setContentsMargins(0, 0, 0, 0)
        elif zone == FIGURES:
            frame = _Box("frame_panels_window_figure", self, row_id, zone, half.figures, menu_button=False)
            frame.body.setContentsMargins(12, 8, 12, 10)
            frame.setMaximumWidth(FIGURE_MOST_WIDTH)
        else:
            frame = _Box("frame_panels_window_tile", self, row_id, zone, half.tiles, menu_button=True)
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
        if zone == TILES:  # shown or hidden: the tile has nothing to show, or something again; its control shown
            # again by its row while it is folded
            lent.watched = (lent.control,) + tuple(widget for widget in (getattr(lent.control, name, None)
                                                                         for name in ("note", "table", "title"))
                                                   if isinstance(widget, QWidget))
            for widget in lent.watched:
                widget.installEventFilter(self)
        self._lent[row_id] = lent

    def _give_back(self, lents: List[_Lent]) -> None:
        """Each control back in its group, where it was; one whose row was built again (or went) goes with its frame."""
        owners = []
        for lent in lents:
            self._lent.pop(lent.row_id, None)
            try:
                for widget in lent.watched:
                    if _alive(widget):
                        widget.removeEventFilter(self)
                if lent.folded and _alive(lent.control):
                    lent.control.show()  # hidden here only, folded: as it was in its row
                    lent.folded = False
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
        for lent in self._lent.values():
            row = lent.owner._rows.get(lent.row_id, {})
            lent.frame.set_title(_title(row), lent.zone != RAIL or bool(row.get("show_title", True)))
            lent.frame.setEnabled(lent.owner.values.isEnabled())  # busy: as its group in the column
            folded = bool(getattr(lent.holder, "isCollapsed", lambda: False)())
            lent.frame.setProperty("collapsed", folded)  # its error line stays folded with it (ModuleTab.set_error)
            if lent.zone == TILES:
                self._fold_empty(lent)
                self._fit_tile(lent)
        empty = {key for key, rows in plan if not rows}
        for key, half in self._halves.items():
            self._place_group(key)
            half.group.add.setVisible(key in empty)
            half.group.setVisible(key in empty or any(zone == RAIL for _row, zone in self._arranged.get(key, ())))
            self._lay_out_half(half)

    def _place_group(self, key: str) -> None:
        """What chooses in the half of ``key``, in its order."""
        group = self._halves[key].group
        while group.rows.count():
            group.rows.takeAt(0)
        for name, zone in self._arranged.get(key, ()):
            if zone == RAIL and name in self._lent:
                group.rows.addWidget(self._lent[name].frame)

    def _lay_out_half(self, half: _Half) -> None:
        """Its figures in a row that wraps, its tiles in their columns (each over the columns the user gave it, as
        many as there are at most): each at the top of its row, as high as it needs or as the user set it (a tile is
        never stretched to the height of its neighbour)."""
        half.columns = half.columns_now()
        rows = self._arranged.get(half.key, ())
        for grid, zone, columns in ((half.figures_grid, FIGURES, half.columns[0]),
                                    (half.tiles_grid, TILES, half.columns[1])):
            while grid.count():
                grid.takeAt(0)
            names = [row for row, found in rows if found == zone and row in self._lent]
            if zone == FIGURES:  # fewer figures than fit: they share the row (each FIGURE_MOST_WIDTH at most)
                columns = max(1, min(columns, len(names)))
            places = flow([self._sizes(row).get("span", 1) if zone == TILES else 1 for row in names], columns)
            for name, (row, column, span) in zip(names, places):
                frame = self._lent[name].frame
                grid.addWidget(frame, row, column, 1, span, Qt.AlignmentFlag.AlignTop)
                frame.show()
            for column in range(max(grid.columnCount(), columns)):
                grid.setColumnStretch(column, 1 if column < columns else 0)
            last = places[-1][0] + 1 if places else 0
            for row in range(max(grid.rowCount(), last + 1)):
                grid.setRowStretch(row, 1 if row == last else 0)
        half.figures.setVisible(any(zone == FIGURES for _row, zone in rows))
        half.tiles.setVisible(any(zone == TILES for _row, zone in rows))

    def retitle(self) -> None:
        if self.active:
            self.sync()

    # --- a tile with nothing to show ---------------------------------------------------------

    def _fold_empty(self, lent: _Lent) -> bool:
        """A tile with nothing to show (``_empty_note``) folded to one line, its name and why; whole again when it
        has something to show, or when the user unfolded it. True when it was folded or unfolded."""
        note = _empty_note(lent.control)
        fold = bool(note) and lent.row_id not in self._unfolded
        changed = False
        if fold and not lent.control.isHidden():  # folded now, or shown again by its row meanwhile (ModuleTab)
            lent.control.hide()
            lent.folded = changed = True
        elif not fold and lent.folded:
            holder = getattr(lent.holder, "isCollapsed", None)  # the user folded its row meanwhile: it stays so
            lent.control.setVisible(not (callable(holder) and holder()))
            lent.folded, changed = False, True
        if not note:
            self._unfolded.discard(lent.row_id)  # the next time it is empty, it folds again
        title = _title(lent.owner._rows.get(lent.row_id, {}))
        lent.frame.set_title("{} · {}".format(title, note) if lent.folded and title else note if lent.folded
                             else title)
        lent.frame.say_fold(title or note, note, lent.folded)
        return changed

    def _fold_tiles(self) -> None:
        """The tiles folded or not as they have something to show now; their halves laid out again."""
        if not self.active:
            return
        changed = set()
        for lent in list(self._lent.values()):
            if lent.zone == TILES and _alive(lent.control) and self._fold_empty(lent):
                self._fit_tile(lent)
                changed.add(lent.member)
        for key in changed:
            if key in self._halves:
                self._lay_out_half(self._halves[key])
        if changed:
            self.window.fit_soon()

    def unfold(self, row_id: str) -> None:
        """The arrow of a tile with nothing to show: unfolded (its control says why), or folded again."""
        lent = self._lent.get(row_id)
        if lent is None:
            return
        if lent.folded:
            self._unfolded.add(row_id)
        else:
            self._unfolded.discard(row_id)
        if self._fold_empty(lent):
            self._fit_tile(lent)
            if lent.member in self._halves:
                self._lay_out_half(self._halves[lent.member])
            self.window.fit_soon()

    # --- what the user sets over the automatic arrangement --------------------------------------

    def adjusted(self, rows: Optional[Sequence[str]] = None) -> None:
        """``PanelsWindow.adjustments`` changed (the user, a project read, Reset): the zones as they say now. ``rows``:
        the widgets whose tile or place alone changed: their halves alone are laid out again."""
        if not self.active:
            return
        if rows is None:
            self.sync()
            return
        order = self.window.adjustments.get("order", ())
        for key in {self._lent[row].member for row in rows if row in self._lent}:
            arranged = self._arranged.get(key, [])
            self._arranged[key] = [(row, zone) for zone in (FIGURES, RAIL, TILES)
                                   for row in ordered([name for name, found in arranged if found == zone], order)]
            for row, zone in self._arranged[key]:
                if zone == TILES and row in self._lent:
                    self._fit_tile(self._lent[row])
            self._place_group(key)
            self._lay_out_half(self._halves[key])
        self.window.fit_soon()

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
        self.window.set_adjustments(adjustments, by_user=True, rows=[row_id])

    def _set_order(self, rows: List[str]) -> None:
        """The widgets of a zone (of a group of the rail) in the order ``rows``, as the user put them."""
        adjustments = dict(self.window.adjustments)
        adjustments["order"] = reordered(adjustments.get("order", []), rows)
        self.window.set_adjustments(adjustments, by_user=True, rows=rows)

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
        if lent.frame.property("collapsed") or lent.folded:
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

    def _half_of(self, lent: _Lent) -> Optional[_Half]:
        return self._halves.get(lent.member)

    def _zone_rows(self, lent: _Lent) -> List[str]:
        """The widgets among which ``lent`` moves, in their order: those of its zone, in its half."""
        return [row for row, zone in self._arranged.get(lent.member, ()) if zone == lent.zone]

    def _show_order(self, lent: _Lent, rows: List[str]) -> None:
        """The zone of ``lent`` in its half shown in the order ``rows`` (while it is dragged): placed again, nothing
        built."""
        found = self._arranged.get(lent.member, [])
        others = iter(rows)
        self._arranged[lent.member] = [(next(others), zone) if zone == lent.zone else (row, zone)
                                       for row, zone in found]
        if lent.zone == RAIL:
            self._place_group(lent.member)
        elif self._half_of(lent) is not None:
            self._lay_out_half(self._half_of(lent))

    def begin_move(self, frame: _Box) -> bool:
        """``frame`` dragged by its name: it moves among the widgets of its zone in its half, never to another."""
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
        """The edge of a tile dragged from ``point`` (in the tiles of its half): a frame shows the size it lands at."""
        lent = self._lent.get(frame.row_id)
        if lent is None or self.gesture is not None or not self.active:
            return
        gesture = _Gesture("size", frame, lent, frame.parentWidget())
        gesture.start, gesture.edges = point, edges
        self.gesture = gesture
        self._band = QRubberBand(QRubberBand.Shape.Rectangle, gesture.space)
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
                half = self._half_of(gesture.lent)
                columns = max(1, half.columns[1] if half is not None else 1)
                column = (gesture.space.width() - (columns - 1) * GAP) / columns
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
            half = self._half_of(lent)
            columns = max(1, half.columns[1] if half is not None else 1)
            span = min(sizes.get("span", 1), columns) + step
            self._set_sizes(lent.row_id, span=max(1, min(columns, MOST_TILES, span)))
        else:
            height = sizes.get("height") or frame.height()
            self._set_sizes(lent.row_id, height=stepped(height + step * HEIGHT_STEP, lent.natural))
        frame.setFocus()

    def _banner_menu(self) -> None:
        """The "⋯" of the banner: the layout of the window back to the automatic one."""
        button = self.window.more_button
        menu = QMenu(button)
        menu.setObjectName("menu_panels_window_more")
        reset = menu.addAction(_tr("Reset the layout of the window"))
        reset.setObjectName("action_panels_window_reset_layout")
        reset.setEnabled(bool(self.window.adjustments) or self.window.map_width is not None)
        reset.triggered.connect(self.reset_layout)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(button.mapToGlobal(QPoint(0, button.height())))

    def reset_layout(self) -> None:
        """The blocks in the order of the tabs of the dock and at their automatic widths again, the map in their middle,
        the widgets of the zones at their automatic places and sizes, the width of the map with them."""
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
            self._flush_bands()
            modules.run(_module_id(key), command)
        self._said.start()

    def _flush_bands(self) -> None:
        """The distance just set in the band of a block written now, in this pass (ModulesController.act does the
        same for the band of the dock)."""
        self.window.flush_bands()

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
        working = getattr(modules, "working", None)  # the passes of a duo, one after the other, too
        return ((callable(working) and working() is True)
                or getattr(modules, "_feedback", None) is not None
                or getattr(modules, "_confirming", None) is not None
                or getattr(dock, "_filtering_in_progress", False) is True
                or getattr(dock, "_plugin_busy", False) is True)

    def act(self, command: str) -> None:
        """A button of the banner. Filter: every panel of the window whose choices wait for it, one after the other in
        their order. Unfilter: the active layer, as the button of the dock (UnfilterMenuController), and a right click
        the choice of the layers; without it, every panel that filters. Undo, Redo: in the one panel that can; with
        several, the user chooses the panel (each keeps its own history)."""
        if command == "filter":
            self._flush_bands()  # first: a distance just set there makes its panel wait for this Filter too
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
        One that is being edited, or no longer waits, is passed.

        A duo is one entry, asked as the bar of the dock asks it (ModulesController.act): run alone, each half by its
        own way, the spatial filter of the other half kept the layers around on the choice of before, while the band
        said they followed (audit of 21/12/2026). Its other half leaves the queue with it: refused or failed, the
        duo would be asked a second time, its question on large targets with it."""
        modules = self._modules()
        while self._queue and modules is not None:
            if self._running():
                self._wait.start()  # the pass of the panel before is not over
                return
            key = self._queue.pop(0)
            state = modules.panel_state(_module_id(key)) if key in self.window.members else None
            if state is not None and state["pending"] and state["valid"] and not state["busy"]:
                together = self._together(modules, key)
                self._queue = [name for name in self._queue if name not in together]
                modules.act(_module_id(key), "filter")  # it writes what the bands of the blocks hold first
                self._said.start()
        self._queue = []
        self._said.start()

    @staticmethod
    def _together(modules: Any, key: str) -> set:
        """The panels Filter of ``key`` acts on, itself and the one it opens with (``DuoActions.acting``)."""
        try:
            return {"module_" + name for name in modules.acting(_module_id(key))} | {key}
        except (AttributeError, RuntimeError, TypeError):  # panels that tell no duo: one panel, one entry
            return {key}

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
