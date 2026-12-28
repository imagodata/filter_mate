# -*- coding: utf-8 -*-
"""The page of the panels window: every widget of its panels a tile on one page of twelve columns.

* One page for the window, that scrolls down: the tiles of all its panels on it, where the rules of the grid put
  them (core/modules/window_grid.py). With nothing set: the map at the top right when the user shows it, then panel
  after panel, in the order of the blocks, its head and its widgets in the order the zones gave them (the figures,
  what chooses, what shows), each as wide as its kind and as high as what it holds needs. A project that kept
  zones opens with the order and the sizes set there. A narrow window shows six columns, a very narrow one a single
  column, in the same order.
* A panel has a head on the page: its name, the pencil that edits its layout, its "⋯" and its way back to the dock;
  under them the band of its block (the criteria of its duo, as over the splitter of the dock), in the head of the
  lower panel of a duo, the one that filters. A panel with no widget yet offers one there.
* The rows stay in their panels (ui/widgets/module_tab.py): their margin button, their group, their place in the
  layout of the project and in the layout session. Only the control of a row, and the line that says its error, are
  lent to a tile; they go back into their group when the window shows its columns, when a layout session begins on
  its panels, when the panel leaves the window or the plugin unloads. A row built again (another kind, its settings
  changed) has a new control: the one lent goes, the new one is lent. The same widgets as in the dock, never a copy.
  The band of a block and the map of the window are lent the same way, and go back the same way.
* A tile has the size of its cells. With nothing set it takes the rows what it holds needs (``Board.sizes``): a
  figure whole, a drop-down list one line, a list its lines; a pie, a histogram, the results take the rows of their
  kind and draw in them (RowControl.offer_height). When what it holds asks for another height, the page is laid out
  again. What is higher than its tile scrolls in it (a long record, a height the user set in zones). A tile with
  nothing to show stays, and says why. Folded by the user, it is as high as its name.
* What the margin button of a row did is in the "⋯" of its tile, and in its right click: use the row or not, fold
  what only shows; the commands of the panel, and the menu of its chip.
* The page is laid out by itself, or as the project kept it (``PanelsWindow.grid_items``). It moves only in « Edit »
  (« Edit the page » in the "⋯" of the banner; « Done » ends it, Escape too): a tile, the head of a panel or the map dragged moves, its
  right edge, its bottom edge or its corner sized, with the rules of the grid (core/modules/window_grid.py: the one
  held keeps its place, what it covers goes under it); the same with the keys, Alt+arrows and Alt+Shift+arrows. A
  tile may be set lower than what it holds, which scrolls in it; never a figure lower than its number. « Edit » is
  one layout session of every panel of the window (LayoutEditor.begin_window, decided on 22/12/2026): the page
  stays, the controls under the tiles are not used, the "⋯" of a tile changes its type, moves it to another panel of
  the window, removes it, or opens its settings in a drawer at the right of the page (``Drawer``: « Edit widget », a
  click on the tile or Enter on it; the "+" of the head of a panel for a new widget), its tile showing the widget
  drawn again as they are saved; the banner offers Undo, Redo (Ctrl+Z, Ctrl+Y), the automatic layout again and
  Discard, every change of the page a step of the session with those of the widgets. The page set is kept with the window
  (``grid``), and written with the project; a widget gone to another panel keeps its tile
  (ModulesController._forget_in_window). Only at twelve columns: a narrower window shows the page, and says it is too
  narrow to move it.
* The banner of the window is its own too (ui/layout/panels_banner.py).
"""
from __future__ import annotations

import copy
import logging
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QKeySequence, QPainter, QPalette, QPen
from qgis.PyQt.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QRubberBand,
                                 QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

try:
    from qgis.PyQt.QtGui import QAction, QShortcut
except ImportError:  # Qt 5: QAction and QShortcut are in QtWidgets
    from qgis.PyQt.QtWidgets import QAction, QShortcut

from ...core.modules import row_shape
from ...core.modules import window_grid as grid
from ...core.modules.model import shared_cards
from ...core.modules.panels_window import FIGURES, GAP, MAP, RAIL, use_grid, zone_of
from ...core.modules.widget_types import COMPARE
from ..widgets.scroll_cues import ScrollCues
from ..widgets.tab_chain import chain, names_joined, opener
from ..widgets.undo_line import LINE_NAME as UNDO_LINE
from ..widgets.wheel_guard import guard_input_wheel
from .panels_banner import Banner, ByChip, _alive, _module_id, _tr

logger = logging.getLogger("FilterMate")
FIGURE_SCALE = 1.5  # a figure in its tile, larger than in the dock
PAGE_MARGIN = 8  # around the tiles of the page
FOLDED_ROWS = 2  # a tile folded by the user: as high as its name
# What keeps the rows of its kind with nothing set, whatever it shows: the lines of the results come and go with each
# filter, and the tiles under them would go up and down with them. More lines than its tile holds scroll in it.
STEADY = ("results",)
FIRST, MIDDLE, LAST = "first", "middle", "last"  # a figure drawn as one tile with those of its group
SPARE = "fm_spare"  # the pixels at the right of a tile, a head, that what it holds is not given (``_spare``)
# « Edit »
EDGE = 7  # px: the band along the right edge, the bottom edge of a tile that sizes it
RIGHT, BOTTOM = 1, 2  # the edges a gesture sizes
MOVE, SIZE = "move", "size"
DRAG_SCROLL = 40  # px: a tile dragged this near the top or the bottom of the view scrolls the page
DRAWER_WIDTH = 360  # px: the drawer of the settings of a widget, at the right of the page
DRAWER_MAX_WIDTH = 520  # px: wider for settings that need it (a spatial filter, a summary), never more
NAME_ROOM = 120  # px: the name of a panel keeps this much beside the buttons of its margin, else they go under it
BELOW_GAP = 2  # px: between the line of the name of a panel and the buttons of its margin under it
KEYS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}


def _title(row: Dict[str, Any]) -> str:
    return str(row.get("title") or row.get("field") or row.get("layer_name") or "")


def _figures_together(rows: Sequence[Dict[str, Any]]) -> List[List[str]]:
    """The figures of ``rows``, a panel in its order, that stand in one card of it, two at least: the page shows them
    as one tile. Not those compared with the whole layer, each on a line of its own."""
    figures = {row["id"] for row in rows if zone_of(row.get("kind")) == FIGURES and row.get("look") != COMPARE}
    groups = [[row_id for row_id in ids if row_id in figures] for _name, ids in shared_cards(rows)]
    return [group for group in groups if len(group) > 1]


def _menu_button(parent: QWidget) -> QToolButton:
    button = QToolButton(parent)
    button.setObjectName("toolButton_panels_window_menu")
    button.setText("⋯")
    button.setAutoRaise(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(_tr("More"))
    button.setAccessibleName(_tr("More"))
    return button


class _Name(QLabel):
    """The name of a tile, of a panel: on one line, cut with « … » when it lacks the room (its tooltip says it
    whole)."""

    def __init__(self, name: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._full = ""

    def set_name(self, text: str) -> None:
        if text != self._full:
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


def _spare(frame: QFrame, pixels: int) -> None:
    """The pixel a tile, a head has in its column alone (``grid.spare_of``) stays at its right, inside its frame: what
    it holds is as wide in every column. ``pixels`` 0 takes it back."""
    column = frame.layout()
    margins, had = column.contentsMargins(), frame.property(SPARE) or 0
    if had != pixels:
        frame.setProperty(SPARE, pixels)
        column.setContentsMargins(margins.left(), margins.top(), margins.right() - had + pixels, margins.bottom())


class _Stood:
    """The columns the tiles of a page laid out by itself stood in, in a step of its session: put back with it, but no
    change of their own when two steps are compared."""

    def __init__(self, cells: grid.Items, narrow: Dict[int, grid.Items]) -> None:
        self.cells, self.narrow = dict(cells), dict(narrow)

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _Stood)

    __hash__ = None  # type: ignore[assignment]


class _Lent:
    """A control lent by its row to a tile: where it comes from, and where it goes back."""

    def __init__(self, owner: Any, row_id: str, member: str, kind: Optional[str], frame: "_Tile") -> None:
        _button, self.control, self.error, self.holder = owner._views[row_id]
        self.owner, self.row_id, self.member, self.kind, self.frame = owner, row_id, member, kind, frame
        self.index = self.holder.layout().indexOf(self.control)  # its place in its group, after the heading
        self.font: Optional[Tuple[QFont, bool]] = None  # a figure: its font before it was made larger
        self.natural = 0  # the height what the tile holds needs, nothing offered
        self.grows = False  # it draws larger in a higher tile, and takes the height its tile offers
        self.steady = False  # it keeps the rows of its kind (``STEADY``)
        self.folded = False  # folded by the user in its row: as high as its name

    def taken(self) -> int:
        """What the control took of the height its tile offered, as it draws now (none when it has nothing to draw);
        less than 0 when it draws smaller in a tile lower than it needs."""
        taken = getattr(self.control, "taken_height", None)
        return int(taken()) if callable(taken) and not self.control.isHidden() else 0

    def unseen(self) -> int:
        """The height of what the control hides and would show in a higher tile (RowControl.unseen_height)."""
        unseen = getattr(self.control, "unseen_height", None)
        return max(0, int(unseen())) if callable(unseen) and not self.control.isHidden() else 0

    def current(self) -> bool:
        """The row still has this control, in a group that is still there: else it was built again, or went."""
        if not (_alive(self.owner) and _alive(self.holder)):
            return False
        view = self.owner._views.get(self.row_id)
        return view is not None and view[1] is self.control and view[3] is self.holder


class _Tile(QFrame):
    """A tile of the page: a frame that holds the control lent by its row, under its name and beside its "⋯". What
    it holds scrolls in it when the tile is lower than it needs: a figure too, never cut without a bar."""

    def __init__(self, board: "Board", row_id: str, kind: Optional[str], parent: QWidget) -> None:
        super().__init__(parent)
        self.figure = zone_of(kind) == FIGURES
        self.setObjectName("frame_panels_window_figure" if self.figure else "frame_panels_window_tile")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # the keys of its panel act from the tile clicked last
        self.board, self.row_id, self.kind = board, row_id, kind
        column = QVBoxLayout(self)
        column.setContentsMargins(*((12, 8, 8, 10) if self.figure else (10, 6, 6, 10)))
        column.setSpacing(4)
        self.head = QHBoxLayout()
        self.head.setContentsMargins(0, 0, 0, 0)
        self.head.setSpacing(4)
        self.title = _Name("label_panels_window_name", self)
        self.head.addWidget(self.title, 1)
        self.menu_button = _menu_button(self)
        self.menu_button.clicked.connect(
            lambda: board.row_menu(row_id, self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height()))))
        self.head.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignTop)
        self.over_grip = (self.menu_button,)  # its "⋯" is clicked while the page is edited too
        column.addLayout(self.head)
        self.area = QScrollArea(self)
        self.area.setObjectName("scrollArea_panels_window_tile")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Tab goes to what it holds, not to a frame nothing shows
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # A figure is shown whole in a tile laid out by itself; in one set lower than its number, it scrolls to it:
        # never cut without a bar
        self.inside = QWidget(self.area)
        self.inside.setObjectName("widget_panels_window_tile_body")
        self.body = QVBoxLayout(self.inside)
        self.body.setContentsMargins(0, 0, 4, 0)  # its "⋯" ends above this edge: what it holds too
        self.body.setSpacing(4)
        self.body.addStretch(1)  # a tile higher than it needs: the room left is under what it shows
        self.area.setWidget(self.inside)
        column.addWidget(self.area, 1)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: board.row_menu(row_id, self.mapToGlobal(pos)))

    def set_title(self, text: str, shown: bool = True) -> None:
        self.title.set_name(text)
        self.title.setVisible(bool(text) and shown)
        self.menu_button.setAccessibleName(names_joined(_tr("More"), text))  # there are as many as tiles

    def join(self, how: str) -> None:
        """Drawn as one tile with the figures of its group beside it: ``FIRST``, ``MIDDLE``, ``LAST`` of them, or ""
        when it stands alone (mockup.qss: ``fm_joined``)."""
        if (self.property("fm_joined") or "") == how:
            return
        self.setProperty("fm_joined", how)
        self.style().unpolish(self)
        self.style().polish(self)

    def edges(self) -> int:
        """The height of the tile around what it holds: its name, its margins."""
        margins = self.layout().contentsMargins()
        return (margins.top() + margins.bottom() + self.head.sizeHint().height() + self.layout().spacing()
                + 2 * self.frameWidth())

    def room(self, high: int) -> int:
        """The height a tile ``high`` leaves what it holds: under its name, inside its margins."""
        return max(0, high - self.edges())

    def need(self) -> int:
        """The height what it holds needs at the width it has (a text on several lines), nothing offered to it."""
        wide = self.inside.width()
        high = self.body.heightForWidth(wide) if self.body.hasHeightForWidth() and self.isVisible() and wide > 0 else -1
        return max(0, high if high >= 0 else self.body.sizeHint().height())


class _PanelHead(QFrame):
    """The head of a panel on the page: its name, the buttons of its margin when it holds them (what is done on the
    map with its choice), the pencil that edits its layout, its "⋯", its way back to the dock; under them the band of
    its block when it is the one that holds it, and « Add widget » while it has none. The buttons of the margin go on a
    line of their own under its name when they would leave it less than ``NAME_ROOM``."""

    def __init__(self, board: "Board", key: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("frame_panels_window_head")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.board, self.key = board, key
        self.band: Optional[QWidget] = None  # the band lent by a block of the window
        self.lender: Any = None  # that block
        self.margin: Optional[QWidget] = None  # the margin of buttons lent by its panel (``hold_margin``)
        self._fitting = False  # its margin sized by ``_fit_margin``: not a change to place it again for
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 3, 4, 4)
        column.setSpacing(4)
        row = self._row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.title = _Name("label_panels_window_panel", self)
        row.addWidget(self.title, 1)
        # « filtered by … », while the band of its block is not shown (``Board.say_heads``)
        self.by = ByChip(self)
        row.addWidget(self.by, 0, Qt.AlignmentFlag.AlignVCenter)
        self.inline = QHBoxLayout()  # the buttons of its margin, beside its name
        self.inline.setContentsMargins(0, 0, 4, 0)
        row.addLayout(self.inline)
        self.tools = QHBoxLayout()  # the pencil of its panel (``_Column.seat_pencil``)
        self.tools.setContentsMargins(0, 0, 0, 0)
        self.tools.setSpacing(2)
        row.addLayout(self.tools)
        # While the page is edited: a new widget, its settings in the drawer
        self.plus = QToolButton(self)
        self.plus.setObjectName("toolButton_panels_window_add")
        self.plus.setText("+")
        self.plus.setAutoRaise(True)
        self.plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plus.setToolTip(QCoreApplication.translate("Modules", "Add widget"))
        self.plus.setAccessibleName(self.plus.toolTip())
        self.plus.clicked.connect(lambda: board.add_widget(key))
        self.plus.hide()
        row.addWidget(self.plus, 0, Qt.AlignmentFlag.AlignVCenter)
        self.menu_button = _menu_button(self)
        self.menu_button.clicked.connect(
            lambda: board.panel_menu(key, self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height()))))
        row.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.over_grip = (self.plus, self.menu_button)  # clicked while the page is edited too
        self.back = board.window.back_button(self)
        self.back.clicked.connect(lambda: board.window.bring_back_panel(key))
        row.addWidget(self.back, 0, Qt.AlignmentFlag.AlignVCenter)
        # Under its name when it lacks the room beside it, the buttons of its margin: a row of the page lower
        # (``BELOW_GAP`` and their height make ``grid.ROW``), never two
        top = QVBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(BELOW_GAP)
        top.addLayout(row)
        self.below = QHBoxLayout()
        self.below.setContentsMargins(0, 0, 0, 0)
        top.addLayout(self.below)
        column.addLayout(top)
        self.band_slot = QVBoxLayout()
        self.band_slot.setContentsMargins(0, 0, 6, 0)
        self.band_slot.setSpacing(0)
        column.addLayout(self.band_slot)
        # A panel with no widget yet: it is shown all the same, and offers one, as in the dock.
        self.add = QPushButton(QCoreApplication.translate("Modules", "Add widget"), self)
        self.add.setObjectName("pushButton_panels_window_add_widget")
        self.add.clicked.connect(lambda: board.add_widget(key))
        self.add.hide()
        column.addWidget(self.add, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch(1)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: board.panel_menu(key, self.mapToGlobal(pos)))

    def set_title(self, text: str) -> None:
        self.title.set_name(text)
        for button in (self.menu_button, self.plus, self.add, self.back):  # there are as many as panels
            button.setAccessibleName(names_joined(button.toolTip() or button.text(), text))

    def need(self) -> int:
        """The height it needs at its width: its line, and what is under it (the buttons of its margin when they
        lack the room beside its name, the chips of a band fit its width)."""
        wide = self.width()
        if not self.testAttribute(Qt.WidgetAttribute.WA_Resized) and self.parentWidget() is not None:
            wide = self.parentWidget().width()  # never placed yet: the page, where it takes the row that is free
        self._fit_margin(wide)
        high = self.heightForWidth(wide) if self.hasHeightForWidth() and wide > 0 else -1
        return high if high >= 0 else self.sizeHint().height()

    def hold_margin(self, margin: Optional[QWidget]) -> bool:
        """The margin of buttons of its panel in a row here (ActionMargin.seat); the one held before back in its
        panel. Whether it changed."""
        if margin is self.margin:
            return False
        held, self.margin = self.margin, None
        if held is not None and _alive(held):
            held.removeEventFilter(self)
            self.inline.removeWidget(held)
            self.below.removeWidget(held)
            try:
                held.seat(None)
            except RuntimeError:  # its panel went: it goes with it
                held.hide()
                held.deleteLater()
        if margin is not None:
            self.margin = margin
            margin.seat(self)
            margin.installEventFilter(self)  # it takes another width with other buttons
            self._fit_margin()
        return True

    def _fit_margin(self, wide: Optional[int] = None) -> None:
        """The buttons of its margin beside its name when they leave it ``NAME_ROOM`` at the width it has (or
        ``wide``), else on the line under it."""
        margin = self.margin
        wide = self.width() if wide is None else wide
        if margin is None or not _alive(margin) or wide <= 0:  # no width yet: placed once it has one
            return
        line = self.inline if self._fits(wide) else self.below
        if line.indexOf(margin) < 0:
            (self.below if line is self.inline else self.inline).removeWidget(margin)
            line.addWidget(margin, 0, Qt.AlignmentFlag.AlignVCenter if line is self.inline
                           else Qt.AlignmentFlag.AlignLeft)
        margins = self.layout().contentsMargins()
        # Under the name, never wider than the head: as many lines as its buttons need there, none cut on the right.
        # At the width asked (``need``), not at the one its resize would read again.
        self._fitting = True
        try:
            margin.wrap(wide - margins.left() - margins.right() if line is self.below else None)
        finally:
            self._fitting = False

    def _fits(self, wide: int) -> bool:
        """Whether the buttons of its margin leave its name ``NAME_ROOM`` on its line, ``wide`` wide. Its "+" counts,
        shown or not: its line stays as it is while the page is edited."""
        row, margins = self._row, self.layout().contentsMargins()
        used = self.plus.sizeHint().width() + row.spacing() if self.plus.isHidden() else 0
        for index in range(row.count()):
            item = row.itemAt(index)
            # « filtered by … » asks for no room: it takes what its name leaves, the buttons stay on its line
            if item.widget() in (self.title, self.by) or item.layout() is self.inline or item.isEmpty():
                continue
            used += item.sizeHint().width() + row.spacing()
        inline = self.inline.contentsMargins()
        room = wide - margins.left() - margins.right() - used - inline.left() - inline.right() - row.spacing()
        return room - self.margin.line_width() >= NAME_ROOM

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self.by.setMaximumWidth(max(ByChip.LEAST, self.width() // 2))  # its name keeps half of its line
        self._fit_margin()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is self.margin and event.type() == QEvent.Type.Resize and not self._fitting:
            self._fit_margin()
        return False


class _Grip(QWidget):
    """Over a tile, the head of a panel or the map while the page is edited: dragged, it moves what it covers (the
    controls under it are not used meanwhile, but the "⋯" and the "+" it leaves above it: ``over_grip``); its edges
    size it (``_Edge``); with the focus, Alt+arrows move it and Alt+Shift+arrows size it; a right click opens the menu
    of the tile; clicked without being dragged, or Enter with the focus, the settings of its widget open in the
    drawer."""

    def __init__(self, board: "Board", name: str, host: QWidget, edges: Tuple[int, ...], said: str) -> None:
        super().__init__(host)
        self.board, self.name, self.host = board, name, host
        self.setObjectName("widget_panels_window_grip")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAccessibleName(said)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        # not in a gesture: the menu would take the button let go after, and the tile would stay held
        self.customContextMenuRequested.connect(
            lambda pos: board.gesture is None and board.grip_menu(name, self.mapToGlobal(pos)))
        self._press: Optional[QPoint] = None  # where it was pressed, before the pointer went the drag distance
        self.edges: List["_Edge"] = []
        self.set_edges(edges)
        host.installEventFilter(self)  # its size, what comes into it: covered whole, always above
        self.fit()
        self.show()

    def set_edges(self, edges: Tuple[int, ...]) -> None:
        if tuple(edge.edges for edge in self.edges) == tuple(edges):
            return
        for edge in self.edges:
            edge.hide()
            edge.setParent(None)
            edge.deleteLater()
        self.edges = [_Edge(self, kind) for kind in edges]
        self.fit()

    def fit(self) -> None:
        """As large as what it covers, above everything in it; its edges along its right and its bottom."""
        width, height = self.host.width(), self.host.height()
        self.setGeometry(0, 0, width, height)
        for edge in self.edges:
            edge.setGeometry({RIGHT: QRect(width - EDGE, 0, EDGE, height - EDGE),
                              BOTTOM: QRect(0, height - EDGE, width - EDGE, EDGE)}.get(
                                  edge.edges, QRect(width - EDGE, height - EDGE, EDGE, EDGE)))
            edge.show()
            edge.raise_()
        self.raise_()
        self._under()

    def _under(self) -> None:
        """What it covers but leaves above it: the "⋯" of a tile, the "+" and the "⋯" of the head of a panel."""
        for widget in getattr(self.host, "over_grip", ()):
            if _alive(widget):
                widget.raise_()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is self.host:
            if event.type() == QEvent.Type.Resize:
                self.fit()
            elif event.type() == QEvent.Type.ChildAdded and event.child() is not self:
                self.raise_()  # a band seated in a head, made after it, would be above it
                self._under()
        return False

    def held(self) -> bool:
        gesture = self.board.gesture
        return gesture is not None and gesture.name == self.name

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.pos()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        board = self.board
        if self.held() and board.gesture.kind == MOVE:
            board.follow(self.mapTo(board.surface, event.pos()))
            return
        if (self._press is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.pos() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            press, self._press = self._press, None
            if board.begin_move(self.name, press):
                board.follow(self.mapTo(board.surface, event.pos()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        clicked = self._press is not None and event.button() == Qt.MouseButton.LeftButton
        self._press = None
        if self.held():
            self.board.end_gesture(True)
            return
        if clicked:  # let go where it was pressed, never dragged: a click
            self.board.grip_clicked(self.name)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def event(self, event: Any) -> bool:
        # Asked before any shortcut: Alt+arrows are its own, not those of another widget of QGIS
        if (event.type() == QEvent.Type.ShortcutOverride and event.key() in KEYS
                and event.modifiers() & Qt.KeyboardModifier.AltModifier
                and not event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        modifiers = event.modifiers()
        if (event.key() in KEYS and modifiers & Qt.KeyboardModifier.AltModifier
                and not modifiers & Qt.KeyboardModifier.ControlModifier):
            across, down = KEYS[event.key()]
            self.board.key(self.name, SIZE if modifiers & Qt.KeyboardModifier.ShiftModifier else MOVE, across, down)
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.board.grip_clicked(self.name):
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().leaveEvent(event)
        self.update()

    def focusInEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusOutEvent(event)
        self.update()

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        """A dashed outline in the colour of the selection, and six dots at the top that say it is taken from there;
        tinted under the pointer, with the focus, and more while it is held."""
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            accent = self.palette().color(QPalette.ColorRole.Highlight)
            held, focused = self.held(), self.hasFocus()
            if held or focused or self.underMouse():
                fill = QColor(accent)
                fill.setAlpha(56 if held else 24)
                painter.setBrush(fill)
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent, 2 if focused else 1,
                                Qt.PenStyle.SolidLine if held or focused else Qt.PenStyle.DashLine))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            middle = self.width() / 2
            for across in (-5, 0, 5):
                for down in (5, 10):
                    painter.drawEllipse(QPointF(middle + across, down), 1.4, 1.4)
        finally:
            painter.end()


class _Edge(QWidget):
    """The band along the right edge, the bottom edge or the corner of a tile while the page is edited: dragged, the
    tile is wider or narrower by whole columns, higher or lower by whole rows; double-clicked, that size is the
    automatic one again."""

    def __init__(self, grip: _Grip, edges: int) -> None:
        super().__init__(grip)
        self.grip, self.edges = grip, edges
        self.setObjectName("widget_panels_window_edge")
        self.setCursor({RIGHT: Qt.CursorShape.SizeHorCursor, BOTTOM: Qt.CursorShape.SizeVerCursor}.get(
            edges, Qt.CursorShape.SizeFDiagCursor))

    def _ours(self) -> bool:
        gesture = self.grip.board.gesture
        return gesture is not None and gesture.name == self.grip.name and gesture.kind == SIZE

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        board = self.grip.board
        self.grip.setFocus(Qt.FocusReason.MouseFocusReason)
        board.begin_size(self.grip.name, self.edges, self.mapTo(board.surface, event.pos()))
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self._ours():
            self.grip.board.follow(self.mapTo(self.grip.board.surface, event.pos()))

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self._ours():
            self.grip.board.end_gesture(True)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self.grip.board.automatic_size(self.grip.name, self.edges)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        if self.edges != RIGHT | BOTTOM:
            return
        painter = QPainter(self)  # the corner: three short strokes, as the grip of a window
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 1))
            size = self.width()
            for step in (2, 4, 6):
                painter.drawLine(QPointF(size - step, size - 1), QPointF(size - 1, size - step))
        finally:
            painter.end()


class _Gesture:
    """A tile being dragged to another place (``MOVE``), or sized from its edges (``SIZE``)."""

    def __init__(self, kind: str, name: str, widget: QWidget, cells: grid.Items, point: QPoint) -> None:
        self.kind, self.name, self.widget = kind, name, widget
        self.start: grid.Items = dict(cells)  # the page of twelve columns before it
        self.preview: grid.Items = dict(cells)  # as it lands, now
        self.point = QPoint(point)  # where it began, on the page
        self.origin = QRect(widget.geometry())
        self.grab = QPoint()  # MOVE: where the tile was taken, in it
        self.edges = 0  # SIZE: the edges that follow the pointer


class _Surface(QWidget):
    """The page itself: its tiles are its children, each where the board puts it. As wide as the window."""

    def __init__(self, board: "Board") -> None:
        super().__init__(None)  # into its scroll area at once
        self.board = board
        self.setObjectName("widget_panels_window_page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.board.place()  # another width: other columns, the same cells

    def jump_rows(self) -> List[Tuple[str, QWidget]]:
        """What the menu of the scroll bar of the page goes to (ui/widgets/scroll_cues.py): its tiles, as it is
        read."""
        return self.board.jump_rows()


class Drawer(QFrame):
    """At the right of the page while it is edited (« Edit the page »): the settings of one widget, under its name
    (ui/controllers/module_editors.py), scrolling when they are higher than the window. The page keeps its columns
    beside it (``Board.place``), the tile of the widget showing it drawn again as they are saved. Its button, and
    Escape out of a field one types in, close it (``hold``: what was typed and is valid is kept first), as Done and the
    end of the edit do; never the edit of the page: Escape in it does not reach the window. As wide as its settings
    need (``fit``), from DRAWER_WIDTH to DRAWER_MAX_WIDTH: a spatial filter, a summary, were cut at 360 px."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("frame_panels_window_drawer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(DRAWER_WIDTH)
        self.form: Optional[QWidget] = None  # the settings shown
        self._closing: Any = None  # what its button and Escape ask
        column = QVBoxLayout(self)
        column.setContentsMargins(10, 6, 4, 8)
        column.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(4)
        self.title = _Name("label_panels_window_drawer", self)
        head.addWidget(self.title, 1)
        self.close_button = QToolButton(self)
        self.close_button.setObjectName("toolButton_panels_window_drawer_close")
        self.close_button.setText("\u2715")
        self.close_button.setAutoRaise(True)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setToolTip(QCoreApplication.translate("DockChrome", "Close"))
        self.close_button.setAccessibleName(self.close_button.toolTip())
        self.close_button.clicked.connect(self.ask_close)
        head.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(head)
        self.area = QScrollArea(self)
        self.area.setObjectName("scrollArea_panels_window_drawer")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget(self.area)
        self.body.setObjectName("widget_panels_window_drawer_body")
        self._column = QVBoxLayout(self.body)
        self._column.setContentsMargins(0, 0, 4, 0)
        self._column.addStretch(1)  # settings lower than the window: the room left under them
        self.area.setWidget(self.body)
        column.addWidget(self.area, 1)
        self.body.installEventFilter(self)  # the settings ask another width (a kind changed, a fold opened): ``fit``
        self.hide()

    def fit(self) -> None:
        """As wide as the settings shown need, their scroll bar and margins with them, from DRAWER_WIDTH to
        DRAWER_MAX_WIDTH; DRAWER_WIDTH without any. The page keeps its columns beside it (``drawer_room``)."""
        wide = DRAWER_WIDTH
        form = self.form
        if form is not None and _alive(form):
            outer, inner = self.layout().contentsMargins(), self._column.contentsMargins()
            needed = max(form.minimumSizeHint().width(), form.minimumWidth())
            wide = max(wide, needed + outer.left() + outer.right() + inner.left() + inner.right()
                       + self.area.verticalScrollBar().sizeHint().width() + 2 * self.area.frameWidth())
        wide = min(wide, DRAWER_MAX_WIDTH)
        if wide != self.maximumWidth():
            self.setFixedWidth(wide)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is self.body and event.type() == QEvent.Type.LayoutRequest and self.form is not None:
            QTimer.singleShot(0, self.fit)  # once the settings are laid out again
        return False

    def hold(self, form: QWidget, title: str, closing: Any) -> None:
        """``form`` shown under ``title``; ``closing``: what its button and Escape call (the form kept, then let go)."""
        if self.form is not None and self.form is not form and _alive(self.form):
            self._column.removeWidget(self.form)
            self.form.hide()
        self.form, self._closing = form, closing
        self.title.set_name(title)
        self.setAccessibleName(title)
        if form.parentWidget() is not self.body:
            self._column.insertWidget(0, form)
            guard_input_wheel(form, lists=True)  # the wheel over a list scrolls the drawer, it does not change it
        form.show()
        self.fit()
        self.show()

    def release(self, form: QWidget, home: Optional[QWidget] = None) -> None:
        """``form`` out of the drawer, hidden, in ``home`` (its panel), and the drawer closed; nothing for another."""
        if form is not self.form:
            return
        self.form = self._closing = None
        row_id = getattr(form, "_row_id", "") if _alive(form) else ""
        had_focus = _alive(form) and form.isAncestorOf(QApplication.focusWidget()) or self.isAncestorOf(
            QApplication.focusWidget())
        if _alive(form):
            self._column.removeWidget(form)
            form.hide()
            form.setParent(home)
        self.fit()
        self.hide()
        if had_focus:  # the keyboard back on the tile it came from, not on a tab of the banner Escape would leave by
            grip = getattr(getattr(self.window(), "board", None), "_grips", {}).get(row_id)
            if grip is not None and _alive(grip) and grip.isVisible():
                grip.setFocus(Qt.FocusReason.OtherFocusReason)

    def ask_close(self) -> None:
        if callable(self._closing):
            self._closing()
        elif self.form is None:
            self.hide()

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        # Escape no field took: the drawer closes, unless it was typed in a field (as Escape in the form of a widget of
        # the dock, ui/controllers/layout_editor.py); in neither case does it end the edit of the page.
        if event.key() == Qt.Key.Key_Escape:
            if not _types_in(self.focusWidget()):
                self.ask_close()
            event.accept()
            return
        super().keyPressEvent(event)


def _types_in(widget: Any) -> bool:
    """Whether ``widget`` is a field the user types in, Escape there being for it: a line, a number, a text, an editable
    list (a field or an expression: the list has the focus, not its line), an editor of code of QGIS."""
    from ..controllers.layout_editor import _typing
    if widget is None or _typing(widget):
        return True
    if isinstance(widget, QComboBox) and widget.isEditable():
        return True
    return any(kind.__name__ == "QsciScintilla" for kind in type(widget).__mro__)


class Board(Banner):
    """What the window shows of its panels on its page, and what its banner says and does. Never shown itself: its
    page is in the stack of the window (``area``)."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.setObjectName("widget_panels_window_board")
        self._lent: Dict[str, _Lent] = {}
        self._heads: Dict[str, _PanelHead] = {}
        self._told: List[Any] = []  # the panels told of the page (ModuleTab.placer): those of the window, lenders
        # ``[(panel, [(row, kind)])]``: the widgets of each panel as they are in its column, in the order of the blocks
        self._panels: List[Tuple[str, List[Tuple[str, Optional[str]]]]] = []
        self._cells: grid.Items = {}  # the page of twelve columns, as laid out last
        self.shown_cells: grid.Items = {}  # as the window shows it: in fewer columns when it is narrow
        self.shown_columns = grid.COLUMNS
        self._head_rows: Dict[str, int] = {}  # the rows each head was given last
        self._groups: List[List[str]] = []  # the figures that stand in one card of their panel, two at least
        self._figure_columns = grid.FIGURE_BESIDE  # the columns of each, by the width of the page
        self._asked: Dict[str, int] = {}  # the rows each tile asks for, before one is made to end with its panel
        self._syncing = self._deciding = self._placing = False
        self._editor = None  # the layout editor whose sessions it follows
        self.area = QScrollArea(window.stack)
        self.area.setObjectName("scrollArea_panels_window_page")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # as those of its tiles
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.surface = _Surface(self)
        self.area.setWidget(self.surface)
        self.cues = ScrollCues.attach(self.area)  # a shade says the page goes on below, above
        # A head needs another height (its band shows a line more), a tile too (its list has other lines), or they
        # have another width
        self._refit = QTimer(self)
        self._refit.setSingleShot(True)
        self._refit.setInterval(0)
        self._refit.timeout.connect(self._fit_page)
        # The page as it is laid out by itself, now (the automatic size of a tile), and in fewer columns, by their
        # number: its tiles stay in the columns they stand in there (``grid.steady``), while the same ones are folded
        # and none asks for many rows more, or less (``_lay_anew``)
        self._auto_cells: grid.Items = {}
        self._auto_narrow: Dict[int, grid.Items] = {}
        self._auto_folded: Set[str] = set()
        # « Edit »: the grips over the tiles, the gesture under way, the steps of the page
        self._grips: Dict[str, _Grip] = {}
        self.gesture: Optional[_Gesture] = None
        self._marker: Optional[QRubberBand] = None  # where the tile dragged lands
        self._escape = None  # the Escape of the window while a tile is dragged or sized
        window.edit_button.clicked.connect(lambda _checked=False: self.set_editing(False))
        window.edit_actions["undo"].clicked.connect(self.page_undo)
        window.edit_actions["redo"].clicked.connect(self.page_redo)
        window.edit_actions["reset"].clicked.connect(self.reset_layout)
        window.edit_actions["discard"].clicked.connect(self.discard)

    # --- what it reaches ---------------------------------------------------------------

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
        widget = opener(widget)
        for lent in self._lent.values():
            try:
                if widget is lent.frame or lent.frame.isAncestorOf(widget):
                    return lent.owner if _alive(lent.owner) else None
            except RuntimeError:
                continue
        for key, head in self._heads.items():  # its pencil, the chips of its band: the head of one panel
            try:
                if widget is head or head.isAncestorOf(widget):
                    tab = self.window.page(key)
                    return tab if tab is not None and _alive(tab) else None
            except RuntimeError:
                continue
        return None

    def lenders(self) -> List[Any]:
        """The panels whose controls are lent here now."""
        return list(dict.fromkeys(lent.owner for lent in self._lent.values()))

    def tile(self, row_id: str) -> Optional[_Tile]:
        """The tile of the widget ``row_id``; None when it has none (its settings are open in its row)."""
        lent = self._lent.get(row_id)
        return lent.frame if lent is not None else None

    def head(self, key: str) -> Optional[_PanelHead]:
        return self._heads.get(key)

    def _plan(self) -> Optional[List[Tuple[str, List[Tuple[Any, str]]]]]:
        """``[(panel, [(owner, row id)])]``: what each panel of the window shows, in its order (its rows as they are in
        its column, lent rows included). None when one of them shows a row of a section of the plugin (a layout
        session can put one there): the page shows the rows of panels of the project only, the window keeps its
        columns."""
        owners = {}
        for tab in self._tabs():
            for row_id, view in tab._views.items():
                owners[view[3]] = [(tab, row_id)]
            for card in tab.cards.cards():
                owners[card] = [(tab, row_id) for row_id in tab.cards.rows_of(card)]
        plan = []
        for key in self.window.panel_order():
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
        """A layout session is open on a panel of the window, or on a panel that lends it a row, or on them all; not the
        session of its page (« Edit the page »), which keeps it."""
        editor = getattr(self.window.dock, "_fm_layout_editor", None)
        if editor is None or not getattr(editor, "editing", False) or getattr(editor, "closed", False):
            return False
        if self._session() is not None:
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
            for signal, slot in ((getattr(self._editor, "session_changed", None), self.decide),
                                 (getattr(self._editor, "steps_changed", None), self._say_edit)):
                try:
                    if signal is not None:
                        signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        editor.session_changed.connect(self.decide)
        if hasattr(editor, "steps_changed"):  # the steps of the session of the page: its Undo, Redo, Discard
            editor.steps_changed.connect(self._say_edit)
        self._editor = editor

    def _session(self) -> Any:
        """The layout editor while the session of the page is open (« Edit the page »): None otherwise."""
        editor = getattr(self.window.dock, "_fm_layout_editor", None)
        edits_window = getattr(editor, "edits_window", None)
        try:
            edits = callable(edits_window) and edits_window() and not getattr(editor, "closed", False)
            return editor if edits else None
        except RuntimeError:  # the editor went with the dock
            return None

    # --- columns or the page -------------------------------------------------------------

    def page_chosen(self) -> bool:
        """Whether the window opens on its page: chosen, and no layout session on its panels (their rows are edited
        in columns). For the width it opens at the first time (``SectionPanels._show_window``)."""
        return use_grid(self.window.chosen_layout, self._edited())

    def decide(self) -> None:
        """The page or columns, as chosen, edited or not; the page as the panels are now."""
        if self._deciding:
            return
        self._deciding = True
        try:
            self._watch_editor()
            if self.editing and self._session() is None:
                self.set_editing(False)  # its session ended elsewhere: another panel edited, the project closed
            window = self.window
            wanted = (bool(window.members) and use_grid(window.chosen_layout, self._edited())
                      and self._plan() is not None)
            if wanted and not self.active:
                self._enter()
            elif wanted:
                self.sync()
            elif self.active:
                self._leave()
        except RuntimeError:  # the window, or a panel, went away meanwhile
            logger.debug("The page of the panels window was not laid out", exc_info=True)
        finally:
            self._deciding = False
        self._said.start()

    def _enter(self) -> None:
        self.active = True
        self.window.show_board(True)
        self.sync()
        self.window.place_map()
        self.shown()

    def _leave(self) -> None:
        self.window.show_board(False)  # first: the blocks are fitted to the width their area has when it shows
        self.release_all()
        self.window.place_map()
        self.window.fit_soon()

    def release_all(self) -> None:
        """Every control back in its row, every band in its block, the map among the blocks: the window shows its
        columns again."""
        self.active = False
        self.end_gesture(False)
        if self.editing:  # the page leaves: its edit is over, as by « Done »
            self.editing = False
            self._close_session()
        self._grip_all()
        try:
            self.window.say_editing(False)
        except RuntimeError:  # the window goes with the plugin
            pass
        try:
            self._refit.stop()
        except RuntimeError:  # the board went with the main window: what it lent goes back all the same
            pass
        self._give_back(list(self._lent.values()))
        for key in list(self._heads):
            self._drop_head(key)
        self._panels, self._cells, self.shown_cells, self._head_rows = [], {}, {}, {}
        self._lay_anew()
        try:
            self.window.seat_map(None)
            self.window.seat_pencils()
        except RuntimeError:  # the window goes with the plugin
            logger.debug("The map and the pencils of the panels window were not put back", exc_info=True)
        self._tell()

    def forget(self, key: str) -> None:
        """The panel ``key`` leaves the window: what it shows goes back to its rows first."""
        self.end_gesture(False)
        self._queue = [waiting for waiting in self._queue if waiting != key]  # the next project may have its id again
        self._give_back([lent for lent in self._lent.values() if lent.member == key])
        self._drop_head(key)
        self._panels = [(panel, rows) for panel, rows in self._panels if panel != key]
        self._groups = [group for group in self._groups if all(row_id in self._lent for row_id in group)]

    def _drop_head(self, key: str) -> None:
        """The head of ``key`` off the page: its band back in its block, its pencil back on its line, the margin of its
        panel back beside its rows first."""
        head = self._heads.pop(key, None)
        if head is None:
            return
        self._head_rows.pop(key, None)
        self._band_home(head)
        column = self.window.column(key)
        if column is not None and _alive(column):
            column.seat_pencil(None)
        try:
            self._lend_margin(head, None)
        except RuntimeError:  # its panel or its margin went with the plugin: the other heads give theirs back
            logger.debug("The margin of a head was not given back", exc_info=True)
        if _alive(head):
            head.removeEventFilter(self)
        self._drop(head)

    # --- what the panels tell -------------------------------------------------------------

    def placed(self, _tab: Any) -> None:
        """The rows of a panel were built again (ModuleTab.set_widgets): the page as they are now."""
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

    def in_view(self, tab: Any) -> Optional[bool]:
        """Whether the page shows the panel (its figures and charts are read then); None in columns: as in the dock. So
        is a panel of the dock that lends it a row, while the page is out of view."""
        if not self.active:
            return None
        window = self.window
        # Not under the map of the relations: nothing of a panel shows there
        shown = window.isVisible() and not window.isMinimized() and window.tab() != "relations"
        return shown if shown or tab.host_id() in window.members else None

    def _hosts_shown(self) -> None:
        """Its figures and charts are in view now: those that waited are read (WidgetsDriver.host_shown)."""
        driver = getattr(self._modules(), "_driver", None)
        if driver is None or not self.active:
            return
        for key in list(self.window.members) + [tab.host_id() for tab in self.lenders() if _alive(tab)]:
            try:
                driver.host_shown(key)
            except Exception:  # noqa: BLE001 - a figure read later is no reason to fail the page
                logger.debug("Panel %s was not read again", key, exc_info=True)

    def shown(self) -> None:
        """Its page is in view (it comes, the window or the dashboard shows again): drawn by the style sheet of the
        window, and the figures and charts that waited are read."""
        if self.active:
            self._restyle()
            self._hosts_shown()
            self._refit.start()  # what the tiles need, drawn by the sheet and at the width they have

    def _restyle(self) -> None:
        """The scroll areas of the page and of its tiles drawn by the style sheet of the window. Under Qt 5, the sheet
        set on the window while they were not shown left them as the platform draws them: scroll bars of 14 px, a
        light handle on a dark groove read the wrong way round, the tiles on a darker grey."""
        areas = [self.area] + [lent.frame.area for lent in self._lent.values() if _alive(lent.frame)]
        for area in areas:
            for widget in (area, area.viewport(), area.widget(), area.verticalScrollBar(),
                           area.horizontalScrollBar()):
                if widget is not None:
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
                    widget.updateGeometry()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        gesture = self.gesture
        if gesture is not None and (watched is self.window or watched is gesture.widget):
            kind = event.type()
            if kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide) or (
                    kind == QEvent.Type.EnabledChange and not watched.isEnabled()):
                self.end_gesture(False)  # its button let go where it cannot be told (a pass begins): nothing kept
            return False
        if event.type() == QEvent.Type.LayoutRequest and self.active:  # of a head, of what a tile holds
            self._refit.start()  # it needs another height (a band shows its line, a list has other lines)
        return False

    # --- lent and given back -------------------------------------------------------------

    def sync(self) -> None:
        """The page as the panels of the window are now: what is no longer lent as it should be goes back, what is
        not lent yet is lent, a head for each panel, every tile where the grid puts it."""
        if not self.active or self._syncing:
            return
        self.end_gesture(False)  # the tiles change under it
        plan = self._plan()
        if plan is None:
            return
        self._syncing = True
        try:
            dock = self.window.dock
            from ..styles.mockup_design import content_font
            font = content_font(dock) if dock is not None and hasattr(dock, "font") else None
            if font is not None and self.surface.font() != font:
                self.surface.setFont(font)  # as the panels of the dock (ModuleTab.refresh_look)
            kinds = {row_id: owner._rows.get(row_id, {}).get("kind") for _key, rows in plan for owner, row_id in rows}
            owners = {row_id: (owner, key) for key, rows in plan for owner, row_id in rows}
            self._give_back([lent for row_id, lent in self._lent.items()
                             if owners.get(row_id) != (lent.owner, lent.member) or kinds[row_id] != lent.kind
                             or not lent.current()])
            keys = [key for key, _rows in plan]
            for key in [key for key in self._heads if key not in keys]:
                self._drop_head(key)
            made = False
            for key in keys:
                if key not in self._heads:
                    head = self._heads[key] = _PanelHead(self, key, self.surface)
                    head.installEventFilter(self)  # what it holds changes: the rows it needs
                    made = True
            for row_id, (owner, member) in owners.items():
                if row_id not in self._lent:
                    made = self._borrow(owner, row_id, member, kinds[row_id]) or made
            self._panels = [(key, [(row_id, kinds[row_id]) for _owner, row_id in rows]) for key, rows in plan]
            self._groups = [group for _key, rows in plan for group in _figures_together(
                [{**owner._rows.get(row_id, {}), "id": row_id} for owner, row_id in rows if row_id in self._lent])]
            self._seat()
            self._say_tiles()
            self.lay_out()
            self._tell()
            if made and self.window.isVisible():
                self._restyle()  # a tile made while the window shows: drawn by its sheet as those of before
        finally:
            self._syncing = False

    def _borrow(self, owner: Any, row_id: str, member: str, kind: Optional[str]) -> bool:
        owner.cards.part_of([row_id])  # its own control, out of a card of several
        view = owner._views.get(row_id)
        if view is None or view[3].layout().indexOf(view[1]) < 0:
            return False  # its settings are open in its group (a form): it stays there
        frame = _Tile(self, row_id, kind, self.surface)
        lent = _Lent(owner, row_id, member, kind, frame)
        hidden = (lent.control.isHidden(), lent.error.isHidden())
        layout = lent.holder.layout()
        layout.removeWidget(lent.control)
        layout.removeWidget(lent.error)
        frame.body.insertWidget(0, lent.control)  # under its name, above the room of a higher tile
        frame.body.insertWidget(1, lent.error)
        lent.control.setVisible(not hidden[0])
        lent.error.setVisible(not hidden[1])
        if frame.figure:
            self._enlarge(lent)
        frame.inside.installEventFilter(self)  # what it holds asks for another height: the rows of its tile
        self._lent[row_id] = lent
        return True

    def _give_back(self, lents: List[_Lent]) -> None:
        """Each control back in its group, where it was; one whose row was built again (or went) goes with its tile."""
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
                logger.debug("A control of the page went before it was given back", exc_info=True)
            self._drop(lent.frame)
        for owner in dict.fromkeys(owners):
            try:
                owner._configure()  # what its group shows, the control in it again
            except RuntimeError:
                pass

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
        """Each panel whose rows the page shows is told (ModuleTab.placer); the others are not any more."""
        told = [self.window.page(key) for key in self.window.members] + self.lenders()
        told = [tab for tab in dict.fromkeys(told) if hasattr(tab, "placer") and _alive(tab)]
        for tab in self._told:
            if tab not in told and _alive(tab) and tab.placer is self:
                tab.placer = None
        for tab in told:
            tab.placer = self
        self._told = told

    # --- what the window lends its heads, and its page -------------------------------------------

    def _seat(self) -> None:
        """The band of each block in the head of the panel that holds it, the pencil of each panel in its head, the map
        on the page."""
        hosts = self.window.band_hosts()
        for key, head in self._heads.items():
            if head.lender is not hosts.get(key):
                self._band_home(head)  # first: a duo made, its band goes from the head of one panel to another
        for key, head in self._heads.items():
            block = hosts.get(key)
            if head.lender is not block and block is not None and _alive(block.band):
                head.band, head.lender = block.band, block
                head.band_slot.addWidget(block.band)
                block.band.setVisible(block.band_shown)  # only while it has something to say (``follow_band``)
            column = self.window.column(key)
            if column is not None:
                column.seat_pencil(head.tools)
                self._lend_margin(head, column.page)
        self.say_heads()
        self.window.seat_map(self.surface)

    def say_heads(self) -> None:
        """« filtered by … » beside the name of each panel whose block shows no band because other blocks alone
        filtered its layers (``PanelsWindow.bands_told``); none beside the others."""
        if not self.active:
            return
        hosts = self.window.band_hosts()
        for key, head in self._heads.items():
            block = hosts.get(key)
            if not _alive(head):
                continue
            if block is None or not _alive(block):
                head.by.act(None)
                head.by.say("", "")
                continue
            # Its « × » as that of the chip of the block: its « Unfilter », asked first
            head.by.act(lambda block=block: self.window.unfilter_block(block))
            head.by.say(block.by_words, block.by_tip)

    @staticmethod
    def _lend_margin(head: _PanelHead, tab: Any) -> None:
        """The margin of buttons of ``tab`` in a row in ``head``; None: the one it holds back beside the rows of its
        panel. What shows is decided again: in the head when its panel holds it, as in the dock
        (ModuleTab._show_as_is)."""
        if not _alive(head):
            return
        margin = getattr(tab, "actions", None)
        if not hasattr(margin, "seat") or not _alive(margin):
            margin = None
        held = head.margin
        alive = held is not None and _alive(held)
        if not head.hold_margin(margin):
            return
        for panel in (getattr(held, "_page", None) if alive else None, tab if margin is not None else None):
            configure = getattr(panel, "_configure", None)
            if not callable(configure) or not _alive(panel):
                continue
            try:
                configure()
            except RuntimeError:  # a row of the panel went meanwhile: it is shown as it is at its next change
                logger.debug("A panel whose margin moved was not shown again", exc_info=True)

    def _band_home(self, head: _PanelHead) -> None:
        """The band ``head`` holds back in its block; one whose block went (a duo undone) goes with it."""
        band, block = head.band, head.lender
        head.band = head.lender = None
        if band is None or not _alive(band):
            return
        head.band_slot.removeWidget(band)
        if block is not None and _alive(block) and self.window.holds_block(block):
            block.band_slot.layout().addWidget(band)
            # Taken from a head that was hidden, Qt keeps it hidden under its new parent: shown while it has
            # something to say (``_Block.follow_band``)
            band.setVisible(block.band_shown)
        else:
            self._drop(band)

    # --- where each tile goes ---------------------------------------------------------------

    def _say_tiles(self) -> None:
        """The name of each tile and of each head, as their rows and their panels say them now; a tile usable or not
        as its panel is, folded as its row is; what its control needs, nothing offered."""
        for lent in self._lent.values():
            row = lent.owner._rows.get(lent.row_id, {})
            lent.frame.set_title(_title(row), zone_of(lent.kind) != RAIL or bool(row.get("show_title", True)))
            lent.frame.setEnabled(lent.owner.values.isEnabled())  # busy: as its group in the column
            lent.folded = bool(getattr(lent.holder, "isCollapsed", lambda: False)())
            # Its error line stays folded with it: ModuleTab.set_error reads the parent of the line, the tile's body
            lent.frame.inside.setProperty("collapsed", lent.folded)
            lent.grows, lent.steady = row_shape.grows(row), lent.kind in STEADY
            offer = getattr(lent.control, "offer_height", None)
            if callable(offer):
                offer(0)
                lent.control.updateGeometry()
            lent.natural = lent.frame.need()
        for key, head in self._heads.items():
            head.set_title(self.window.title_of(key))
        self._say_adds()

    def _say_adds(self) -> None:
        """« Add widget » in the head of a panel with no widget yet; while the page is edited, the "+" of every head
        instead, above its grip: the settings of the new widget in the drawer. Not on a panel full already
        (``model.MAX_ROWS``), whose new widget could not be kept."""
        shown = {key: bool(rows) for key, rows in self._panels}
        full = self._full() if self.editing else set()
        for key, head in self._heads.items():
            head.add.setVisible(not shown.get(key, False) and not self.editing)
            head.plus.setVisible(self.editing and key not in full)

    def _full(self) -> Set[str]:
        """The heads of the panels with no room for one more widget."""
        controller = getattr(self.window.dock, "_fm_modules", None)
        try:
            modules = controller.modules() if controller is not None else []
        except (AttributeError, RuntimeError, ValueError):  # no project read, a project going
            return set()
        from ...core.modules import model
        return {model.section_key(module["id"]) for module in modules
                if len(model.widget_rows(module.get("rows") or ())) >= model.MAX_ROWS}

    def _measured(self) -> Dict[str, int]:
        """The rows each head needs, at the width it has."""
        least = grid.least_of(grid.HEAD)[1]
        return {key: max(least, math.ceil((head.need() + GAP) / grid.ROW)) for key, head in self._heads.items()}

    def _fit_page(self) -> None:
        """The page laid out again when a head or a tile needs another height than the one it was laid out for: a
        list has other lines, a pie has more parts, a line says an error under a chart. What takes the height its tile
        offers asks for that height too: what it took of it is left out (``taken_height``). Hidden, the page waits:
        it is measured again when it shows (``shown``), Qt measures what is hidden as it was last laid out."""
        if not self.active or self._syncing or not self.area.isVisible():
            return
        changed = self._measured() != self._head_rows
        for lent in self._lent.values():
            if lent.folded or lent.steady:
                continue
            try:
                if not lent.current() or not _alive(lent.frame):
                    continue
                need = max(0, lent.frame.need() - lent.taken())
            except RuntimeError:  # its control went before the page followed its panel
                continue
            if need != lent.natural:
                if not lent.natural:
                    self._lay_anew()  # measured for the first time
                lent.natural, changed = need, True
        if changed:
            self.lay_out()

    def sizes(self) -> Dict[str, grid.Size]:
        """The columns and the rows of each tile and of each head on a page with nothing set: a tile as wide as its
        kind and as high as what it holds needs (``grid.fitted_rows``), the results as high as their kind, of the
        size the user gave it in zones when they did, as high as its name when it is folded; a head as high as what
        it holds. The figures of a group are as high as each other, narrower where the page has the width
        (``grid.figure_columns``): together, one low tile."""
        adjustments = self.window.adjustments
        kinds = {row: kind for _key, rows in self._panels for row, kind in rows if row in self._lent}
        sizes = grid.zone_sizes(adjustments, kinds)
        tiles = adjustments.get("tiles")
        set_high = {name for name, kept in (tiles.items() if isinstance(tiles, dict) else ())
                    if isinstance(kept, dict) and grid.whole_height(kept.get("height"))}
        for row, kind in kinds.items():
            lent = self._lent[row]
            wide, high = sizes.get(row) or grid.size_of(kind)
            if lent.folded:
                high = FOLDED_ROWS
            elif row not in set_high and not lent.steady:
                high = grid.fitted_rows(kind, lent.frame.edges() + lent.natural + lent.unseen(), lent.grows,
                                        not lent.frame.figure)
            sizes[row] = (wide, high)
        for group in self._groups:
            group = [row for row in group if row in sizes]  # but one whose control went before the page followed
            if group and not any(isinstance(tiles, dict) and row in tiles for row in group):  # none sized in zones
                rows = max(sizes[row][1] for row in group)
                sizes.update((row, (self._figure_columns, FOLDED_ROWS if self._lent[row].folded else rows))
                             for row in group)
        for key, rows in self._head_rows.items():
            sizes[grid.head_of(key)] = (grid.least_of(grid.HEAD)[0], rows)
        return sizes

    def _lay_anew(self) -> None:
        """The page laid out by itself next is not the one of before with other heights: no tile keeps its column."""
        self._auto_cells, self._auto_narrow = {}, {}

    def lay_out(self) -> None:
        """The cells of every tile: as the project kept them, or laid out by themselves; then each where they say."""
        if not self.active or self.gesture is not None:
            return  # a tile held: laid out once it is let go (``end_gesture``)
        window = self.window
        panels = [(key, [(row, kind) for row, kind in rows if row in self._lent]) for key, rows in self._panels]
        self._head_rows = self._measured()
        self._figure_columns = grid.figure_columns(self._full_width())
        sizes = self.sizes()
        before, self._asked = self._asked, {MAP: grid.size_of(MAP)[1], **{name: size[1] for name, size in sizes.items()}}
        folded = {row for row, lent in self._lent.items() if lent.folded}
        if folded != self._auto_folded or any(abs(rows - before.get(name, rows)) > grid.LOW
                                              for name, rows in self._asked.items()):
            self._auto_folded = folded  # by the user, or a chart just read: not a line more in a list
            self._lay_anew()
        with_map, order = window.map_on_page(), window.adjustments.get("order", ())
        page = grid.steady(lambda stood: grid.arranged(panels, with_map, order, sizes, stood=stood), self._auto_cells)
        self._auto_cells = page
        if window.grid_items:
            page = self._kept(window.grid_items, page, panels, self._head_rows, folded, self._asked)
        self._cells = page
        self.place()

    @staticmethod
    def _kept(kept: grid.Items, automatic: grid.Items, panels: List[Tuple[str, List[Tuple[str, Optional[str]]]]],
              head_rows: Dict[str, int], folded: Set[str], asked: Dict[str, int]) -> grid.Items:
        """The page the project kept, with the tiles of now: those it no longer has are left out, a new one goes
        after those of its panel, of the rows it asks for (``asked``: not those it is given on the automatic page, to end
        with its panel there); the map shown since at the top right, what it covers under it, or over the whole page
        when a head beside it would be cut; a head takes the rows it needs, a folded tile those of its name."""
        page = grid.pruned(kept, automatic)
        for key, rows in panels:
            mates = [grid.head_of(key)] + [row for row, _kind in rows]
            for name in mates:
                if name not in page:
                    beside = [mate for mate in mates if mate in page]
                    # A new panel goes under the page: its head on the whole row, whatever it has beside it by itself
                    wide = automatic[name][2] if beside or not grid.panel_of(name) else grid.COLUMNS
                    page = grid.added(page, name, (wide, asked.get(name, automatic[name][3])), beside)
        if MAP in automatic and MAP not in page:  # shown since: at the top right, as on a page with nothing set
            wide, high = grid.size_of(MAP)
            left = grid.COLUMNS - wide
            across_it = {name: cell for name, cell in page.items()
                         if grid.panel_of(name) and cell[0] < left < cell[0] + cell[2] and cell[1] < high}
            if all(left - cell[0] >= grid.least_of(grid.HEAD)[0] for cell in across_it.values()):
                for name, (x, y, _across, rows) in across_it.items():
                    page[name] = (x, y, left - x, rows)  # a head beside it: as wide as its row is free
            else:
                left, wide = 0, grid.COLUMNS  # over the page: every tile where the user set it, lower
            page = grid.settled({**page, MAP: (left, 0, wide, high)}, MAP, grid.COLUMNS, grid.KEPT)
        for name in list(page):
            _x, _y, wide, high = page[name]
            rows = head_rows.get(grid.panel_of(name), high) if grid.panel_of(name) else (
                FOLDED_ROWS if name in folded else high)
            if rows != high:
                page = grid.sized(page, name, wide, rows)
        return page

    def place(self) -> None:
        """Every tile where its cells put it on a page as wide as the window gives it: in twelve columns, in six or in
        one. The page as high as its lowest tile."""
        if not self.active or self._placing or self.gesture is not None:
            return
        full, kept = self._full_width(), bool(self.window.grid_items)
        if self._groups and not kept and grid.figure_columns(full) != self._figure_columns:
            self.lay_out()  # the figures of a group are narrower, or wider, on a page of this width: it places them
            return
        self._placing = True
        try:
            width, columns = self.page_width(), grid.columns_for(full)
            # Read in the order it was laid out, of the rows each tile asks for; one the user set, as it stands
            cells = (grid.shown(self._cells, columns, grid.by_panel(self._cells, self._owners())) if kept
                     else grid.shown(self._cells, columns, list(self._cells), self._asked,
                                     self._auto_narrow.get(columns)))
            if not kept and columns < grid.COLUMNS:
                self._auto_narrow[columns] = cells
            self._put(cells, columns, width)
            window_map = getattr(self.window, "window_map", None)
            if MAP not in cells and window_map is not None and window_map.parentWidget() is self.surface:
                window_map.hide()
            narrower = columns != self.shown_columns
            self.shown_cells, self.shown_columns = cells, columns
            for line in self.surface.findChildren(QFrame, UNDO_LINE, Qt.FindChildOption.FindDirectChildrenOnly):
                line.raise_()  # the line that offers to undo a merge, over tiles made after it
        finally:
            self._placing = False
        self._grip_all()
        # Tab: the page as it is read, tile by tile
        shown = [self._widget_of(name) for name in self.shown_cells]
        chain(self.surface, [widget for widget in shown if widget is not None and _alive(widget)])
        if narrower and self.editing:  # moved only at twelve columns: the banner says it
            self._said_last = None
            self._said.start()
        self._refit.start()  # the heads at the width they have now

    def _full_width(self) -> int:
        """The width that says how many columns the page has: that of its area, its scroll bar in it or not (a page
        higher in twelve columns than in six would show its bar, lose its twelve columns with the width the bar takes,
        then its bar, and so on), and the drawer of the settings beside it counted as its own: it keeps the columns it
        has without it (its tiles narrower), never fewer under the hands of the one who edits it."""
        return max(self.page_width(), self.area.width() - 2 * PAGE_MARGIN) + self.window.drawer_room()

    def _owners(self) -> Dict[str, str]:
        """The panel of each widget of the page."""
        return {row: key for key, rows in self._panels for row, _kind in rows}

    def _put(self, cells: grid.Items, columns: int, width: int, skip: Optional[str] = None,
             offer: bool = True) -> None:
        """Every tile of ``cells`` where they put it on a page ``width`` wide, but ``skip`` (the one the pointer
        holds); what a tile offers its control (``offer``: not while a gesture lasts). The page as high as its
        lowest tile."""
        window_map = getattr(self.window, "window_map", None)
        joined = self._joined(cells)
        for name, cell in cells.items():
            if name == skip:
                continue
            left, top, wide, high = grid.rect_of(cell, width, columns)
            key = grid.panel_of(name)
            lent = self._lent.get(name)
            widget = window_map if name == MAP else self._heads.get(key) if key else lent.frame if lent else None
            if widget is None or not _alive(widget):
                continue
            how, spare = joined.get(name, ""), grid.spare_of(cell, width, columns)
            if how in (FIRST, MIDDLE):  # up to the next figure of its group: no gap between them
                wide, spare = grid.rect_of((cell[0] + cell[2], *cell[1:]), width, columns)[0] - left, 0
            if isinstance(widget, (_Tile, _PanelHead)):
                _spare(widget, spare)
            if lent is not None:
                lent.frame.join(how)
            widget.setGeometry(PAGE_MARGIN + left, PAGE_MARGIN + top, wide, high)
            if lent is not None and offer:
                self._offer(lent, high)
            if widget.isHidden():
                widget.show()
        self.surface.setMinimumHeight(grid.page_height(cells) + 2 * PAGE_MARGIN)

    def _joined(self, cells: grid.Items) -> Dict[str, str]:
        """How each figure is drawn that stands beside another of its group, on the same rows: ``FIRST``, ``MIDDLE`` or
        ``LAST`` of one tile. Each its own tile while the page is edited: it is moved and sized by itself."""
        out: Dict[str, str] = {}
        if self.editing:
            return out
        for group in self._groups:
            shown = sorted((name for name in group if name in cells), key=lambda name: cells[name][1::-1])
            for one, other in zip(shown, shown[1:]):
                x, y, wide, high = cells[one]
                if cells[other][:2] == (x + wide, y) and cells[other][3] == high:
                    out[one] = MIDDLE if out.get(one) == LAST else FIRST
                    out[other] = LAST
        return out

    def page_width(self) -> int:
        """The width the tiles are laid on: that of the page as if its scroll bar showed, whether it does or not. A
        bar that comes makes no tile narrower, nor its text a line longer, nor the page higher: it could not go
        again with what it changed, and come back (a page laid out again is not always lower)."""
        bar = self.area.verticalScrollBar()
        room = self.area.width() - max(bar.width() if bar.isVisible() else 0, bar.sizeHint().width())
        return max(1, min(self.surface.width(), room) - 2 * PAGE_MARGIN)

    def jump_rows(self) -> List[Tuple[str, QWidget]]:
        """``[(name, tile)]``: the tiles of the page as it is read, panel by panel, as the window shows it now."""
        out = []
        for name in self.shown_cells:  # in that order (``grid.shown``)
            lent = self._lent.get(name)
            if lent is not None and _alive(lent.frame):
                out.append((lent.frame.title.full(), lent.frame))
        return out

    @staticmethod
    def _offer(lent: _Lent, high: int) -> None:
        """The room a tile ``high`` leaves under what its control needs, offered to it (RowControl.offer_height): a
        pie, a histogram draw larger in it, the classes of a cloud show more rows. A tile lower than what draws needs
        makes it draw smaller (less than 0 offered); anything else keeps its height, and scrolls in its tile. What a
        control took is left out of what it needs (``_fit_page``): it never asks for a row more for it."""
        offer = getattr(lent.control, "offer_height", None)
        if callable(offer):
            extra = 0 if lent.folded else lent.frame.room(high) - lent.natural
            offer(extra if lent.grows else max(0, extra))

    def retitle(self) -> None:
        if self.active:
            self.sync()

    def adjusted(self, _rows: Optional[Any] = None) -> None:
        """What the window keeps of its layout changed (a project read, Reset, the map shown or hidden): the page as it
        says now."""
        if self.active:
            self._lay_anew()
            self.lay_out()

    # --- « Edit »: the tiles moved and sized -------------------------------------------------------

    def set_editing(self, on: bool) -> None:
        """« Edit » (``on``): the layout session of the panels of the window opens (``LayoutEditor.begin_window``), a
        grip over each tile, the head of each panel and the map, its steps in the banner; or « Done »: the session
        ends, what was set stays, the controls are used again. On the page of the dashboard, and under the map of the
        relations, for a widget edited from there (ui/layout/relations_view.py: its settings in the drawer, the page
        not in view, in columns too); and with its session: none can open (an operation under way, a project that
        cannot be written), the page is not edited."""
        try:
            on = bool(on) and (self.active or self.window.tab() == "relations")
        except RuntimeError:  # the window goes with the plugin
            on = False
        if on and not self.editing and not self._open_session():
            on = False
        if on != self.editing:
            self.end_gesture(False)
            self.editing = on
            self.place()  # the figures of a group: each its own tile while the page is edited
            self._grip_all()
            self._say_adds()
            if not on:
                self._close_session()
        try:
            self.window.say_editing(self.editing)
        except RuntimeError:
            pass
        self._say_edit()
        self._said_last = None  # the banner says how, or what waits for Filter again
        self._said.start()

    def _open_session(self) -> bool:
        """The layout session of the panels of the window and of its page: False when it cannot open."""
        self._watch_editor()
        editor = getattr(self.window.dock, "_fm_layout_editor", None)
        begin = getattr(editor, "begin_window", None)
        return bool(callable(begin) and not getattr(editor, "closed", False) and begin(self.window))

    def _close_session(self) -> None:
        """« Done » of the session of the page, still open: what it did is kept."""
        editor = self._session()
        if editor is not None:
            editor.finish()

    def _edit_notes(self) -> List[str]:
        if self.shown_columns < grid.COLUMNS:
            return [_tr("Widen the window to move the tiles: it shows fewer than twelve columns")]
        return [_tr("Drag a tile to move it, its edges to size it; Alt+arrows move it, Alt+Shift+arrows size it")]

    def page_state(self) -> Dict[str, Any]:
        """What a step of the page changes: its tiles, the sizes and the order the zones kept, the width of the map. In
        each step of its session (``LayoutEditor.step_page``), with the widgets and their panels."""
        window = self.window
        return {"grid": grid.written(window.grid_items), "zones": copy.deepcopy(window.adjustments),
                "map": window.map_width, "stood": _Stood(self._auto_cells, self._auto_narrow)}

    def restore_page(self, state: Dict[str, Any]) -> None:
        """The page as a step of its session left it (Undo, Redo, Discard)."""
        window = self.window
        window.set_adjustments(state.get("zones") or None, by_user=True)
        window.set_grid(state.get("grid") or None, by_user=True)
        window.set_map_width(state.get("map"), by_user=True)
        # Laid out by itself, its tiles were in the columns they had kept: they are back in them, not where they would
        # land today (``_lay_anew``, by the lines above)
        stood = state.get("stood")
        if stood is not None:
            self._auto_cells, self._auto_narrow = dict(stood.cells), dict(stood.narrow)
        self.lay_out()

    def _step(self, change: Any) -> None:
        """``change`` made to the page, one step of its session while it is edited: Undo puts the page back as it
        was, Discard as it was when the session began."""
        editor = self._session() if self.editing else None
        if editor is not None:
            editor.step_page(change)
        else:
            change()
        self._say_edit()

    def page_changed(self) -> None:
        """The page changed by something else than its edit (a widget gone to another panel, a panel deleted). Its steps
        are those of its session, which puts the widgets back with the page: they stay."""
        self._say_edit()

    def page_undo(self) -> None:
        editor = self._session()
        if self.editing and self.gesture is None and editor is not None:
            editor.undo()
            self._say_edit()

    def page_redo(self) -> None:
        editor = self._session()
        if self.editing and self.gesture is None and editor is not None:
            editor.redo()
            self._say_edit()

    def discard(self) -> None:
        """« Discard »: the panels of the window and the page as the session found them, asked first (it ends then)."""
        editor = self._session()
        if self.editing and editor is not None:
            self.end_gesture(False)
            editor.abandon(confirm=True)

    def reset_layout(self) -> None:
        """The automatic layout again; a step of the page while it is edited."""
        self._step(super().reset_layout)

    def _say_edit(self) -> None:
        try:
            actions = self.window.edit_actions
            editor = self._session()
            history = getattr(editor, "history", None)
            actions["undo"].setEnabled(bool(history is not None and history.undo_stack))
            actions["redo"].setEnabled(bool(history is not None and history.redo_stack))
            actions["reset"].setEnabled(self.window.is_set())
            # Greyed during an operation, and says why, as Discard of the bar of a session of the dock
            refusal = editor.discard_refusal() if editor is not None else ""
            discard = actions["discard"]
            discard.setEnabled(editor is not None and not refusal)
            tip = refusal or QCoreApplication.translate("LayoutEditor", "Discard layout edits")
            discard.setToolTip(tip)
            discard.setAccessibleName(tip)
        except RuntimeError:
            pass

    def _widget_of(self, name: str) -> Optional[QWidget]:
        """What the tile ``name`` is on the page: the frame of a widget, the head of a panel, the map."""
        if name == MAP:
            window_map = getattr(self.window, "window_map", None)
            return window_map if window_map is not None and window_map.parentWidget() is self.surface else None
        key = grid.panel_of(name)
        if key:
            return self._heads.get(key)
        lent = self._lent.get(name)
        return lent.frame if lent is not None else None

    def _edges_of(self, name: str) -> Tuple[int, ...]:
        """The edges that size a tile: the right one alone for a head, as high as what it holds, and for a tile folded
        by the user, as high as its name."""
        lent = self._lent.get(name)
        if grid.panel_of(name) or (lent is not None and lent.folded):
            return (RIGHT,)
        return RIGHT, BOTTOM, RIGHT | BOTTOM

    def _said_of(self, name: str) -> str:
        if name == MAP:
            return _tr("Map")
        key = grid.panel_of(name)
        if key:
            head = self._heads.get(key)
            return head.title.full() if head is not None else key
        lent = self._lent.get(name)
        return lent.frame.title.full() if lent is not None else name

    def least(self, name: str) -> grid.Size:
        """The least columns and rows the user gives a tile: those of its kind; a figure as high as its number."""
        if name == MAP:
            return grid.least_of(MAP)
        key = grid.panel_of(name)
        if key:
            wide, high = grid.least_of(grid.HEAD)
            return wide, self._head_rows.get(key, high)
        lent = self._lent.get(name)
        if lent is None:
            return 1, 1
        wide, high = grid.least_of(lent.kind)
        if lent.folded:
            return wide, FOLDED_ROWS
        if lent.frame.figure:  # never lower than its number: a figure does not scroll to it
            high = max(high, grid.rows_for(lent.frame.edges() + lent.natural))
        return wide, high

    def _grip_all(self) -> None:
        """A grip over every tile the page shows while it is edited at twelve columns; none otherwise, nor under the map
        of the relations, a widget edited from there: the page is not in view, and leaving the map ends the session."""
        want: Dict[str, QWidget] = {}
        try:
            under_map = self.window.tab() == "relations"
        except RuntimeError:  # the window goes with the plugin
            under_map = True
        if self.editing and self.active and not under_map and self.shown_columns >= grid.COLUMNS:
            for name in self.shown_cells:
                widget = self._widget_of(name)
                if widget is not None and _alive(widget):
                    want[name] = widget
        for name, grip in list(self._grips.items()):
            if not _alive(grip) or want.get(name) is not grip.host:
                del self._grips[name]
                if _alive(grip.host):
                    grip.host.removeEventFilter(grip)
                self._drop(grip)
        for name, widget in want.items():
            grip = self._grips.get(name)
            if grip is None:
                self._grips[name] = _Grip(self, name, widget, self._edges_of(name), self._said_of(name))
            else:
                grip.set_edges(self._edges_of(name))
                grip.fit()

    def grip_clicked(self, name: str) -> bool:
        """A grip clicked, not dragged, or Enter on it: the settings of the widget of its tile, in the drawer. False for
        the head of a panel, the map."""
        if name not in self._lent or not self.editing:
            return False
        editor = self._session()
        if editor is None or editor._edited_row(name) is None:
            return False  # a row a panel of the dock lends: not edited by the session of the page, as its menu says
        self.edit_row(name)
        return True

    def edit_row(self, row_id: str) -> None:
        """The settings of the widget of a tile, in the drawer (ModulesController.edit_widget)."""
        lent = self._lent.get(row_id)
        if lent is not None and _alive(lent.owner) and hasattr(lent.owner, "widget_command"):
            lent.owner.widget_command.emit("edit", row_id)

    def grip_menu(self, name: str, place: Any) -> None:
        key = grid.panel_of(name)
        if key:
            self.panel_menu(key, place)
        elif name in self._lent:
            self.row_menu(name, place)

    def cells(self) -> grid.Items:
        """The page of twelve columns as it stands, whatever the width of the window (``shown_cells``)."""
        return dict(self._cells) if self.active else {}

    def put_tiles(self, asked: Mapping[str, Mapping[str, int]]) -> None:
        """The tiles of ``asked`` that the page shows, at the place and of the size it gives them (``grid.put``), as the
        agent sets them: one change of the page, without its edit. In the order they are read once there, each on
        those above it. Measured first: the page is then kept as a whole, and a tile never measured has the rows of
        an empty one. Kept too when they stand there already: a page that arranges itself would move them later. A
        head and a folded tile keep the rows of what they hold (``_edges_of``)."""
        for _once in range(2):  # the heads at the width they have once the tiles are as high as they need
            self._fit_page()
        cells = self._cells

        def corner(name: str) -> Tuple[int, int]:
            x, y, _wide, _high = cells[name]
            return asked[name].get("row", y), asked[name].get("column", x)

        for name in sorted((name for name in asked if name in cells), key=corner):
            sizes = asked[name] if BOTTOM in self._edges_of(name) else {
                part: number for part, number in asked[name].items() if part != "high"}
            cells = grid.put(cells, name, sizes, self.least(name))
        if cells != self._cells or any(name in cells and name not in self.window.grid_items for name in asked):
            self._commit(cells)

    def _can_hold(self, name: str) -> bool:
        return (self.editing and self.active and self.gesture is None and self.shown_columns >= grid.COLUMNS
                and name in self._cells and self._widget_of(name) is not None)

    def begin_move(self, name: str, grab: QPoint) -> bool:
        """The tile ``name`` taken at ``grab`` (in it) and dragged: it follows the pointer, the others make room as the
        rules of the grid say, a frame shows where it lands."""
        if not self._can_hold(name):
            return False
        widget = self._widget_of(name)
        gesture = _Gesture(MOVE, name, widget, self._cells, widget.mapTo(self.surface, grab))
        gesture.grab = QPoint(grab)
        self.gesture = gesture
        self._marker = QRubberBand(QRubberBand.Shape.Rectangle, self.surface)
        self._marker.setObjectName("rubberBand_panels_window_drop")
        self._marker.setGeometry(widget.geometry())
        self._marker.show()
        widget.raise_()  # above the frame, and above the tiles it passes over
        self._held(name, True)
        self._watch_gesture(widget)
        return True

    def begin_size(self, name: str, edges: int, point: QPoint) -> None:
        """An edge of the tile ``name`` dragged from ``point`` (on the page): the tile takes the size it lands at."""
        if not self._can_hold(name) or edges not in self._edges_of(name):
            return
        widget = self._widget_of(name)
        gesture = _Gesture(SIZE, name, widget, self._cells, point)
        gesture.edges = edges
        self.gesture = gesture
        widget.raise_()
        self._held(name, True)
        self._watch_gesture(widget)

    def follow(self, point: QPoint) -> None:
        """The pointer at ``point`` of the page, the tile held."""
        gesture = self.gesture
        if gesture is None:
            return
        width = self.page_width()
        name = gesture.name
        if gesture.kind == MOVE:
            corner = point - gesture.grab
            if _alive(gesture.widget):
                gesture.widget.move(corner)
            column, row = grid.cell_at(corner.x() - PAGE_MARGIN, corner.y() - PAGE_MARGIN, width)
            preview = grid.moved(gesture.start, name, column, row)
        else:
            _x, _y, wide, high = gesture.start[name]
            moved = point - gesture.point
            across, down = grid.span_at(gesture.origin.width() + moved.x(), gesture.origin.height() + moved.y(), width)
            preview = grid.sized(gesture.start, name, across if gesture.edges & RIGHT else wide,
                                 down if gesture.edges & BOTTOM else high, self.least(name))
        if preview != gesture.preview:
            gesture.preview = preview
            self._put(preview, grid.COLUMNS, width, name if gesture.kind == MOVE else None, offer=False)
        if gesture.kind == MOVE and self._marker is not None:
            left, top, wide, high = grid.rect_of(preview[name], width)
            self._marker.setGeometry(PAGE_MARGIN + left, PAGE_MARGIN + top, wide, high)
        self.area.ensureVisible(point.x(), point.y(), 0, DRAG_SCROLL)  # near the edge of the view: the page scrolls

    def end_gesture(self, keep: bool) -> None:
        """The gesture over: kept (the button let go), or not (Escape, the window left, the panels changed)."""
        gesture, self.gesture = self.gesture, None
        if gesture is None:
            return
        self._unwatch_gesture(gesture.widget)
        if self._marker is not None:
            self._drop(self._marker)
            self._marker = None
        self._held(gesture.name, False)
        if keep and gesture.preview != gesture.start and self.active:
            self._commit(gesture.preview)
        self.lay_out()  # where the page puts it, and what was asked meanwhile

    def _held(self, name: str, held: bool) -> None:
        grip = self._grips.get(name)
        if grip is not None and _alive(grip):
            grip.setCursor(Qt.CursorShape.ClosedHandCursor if held else Qt.CursorShape.OpenHandCursor)
            grip.update()

    def _watch_gesture(self, widget: QWidget) -> None:
        """While a gesture lasts: Escape of the window cancels it (a shortcut: the keyboard is never taken from the
        rest of QGIS), and so does whatever leaves its button released elsewhere or never: the window deactivated or
        hidden, the tile hidden or disabled (a pass begins)."""
        self._escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.window)
        self._escape.setContext(Qt.ShortcutContext.WindowShortcut)
        self._escape.activated.connect(lambda: self.end_gesture(False))
        for watched in (self.window, widget):
            watched.installEventFilter(self)

    def _unwatch_gesture(self, widget: QWidget) -> None:
        escape, self._escape = self._escape, None
        if escape is not None:
            escape.setEnabled(False)
            escape.deleteLater()
        for watched in (self.window, widget):
            if _alive(watched) and watched not in self._heads.values():  # a head is watched for its height
                watched.removeEventFilter(self)

    def key(self, name: str, what: str, across: int, down: int) -> None:
        """Alt+arrows on a tile (``MOVE``): a column to the side at its row, before the tile above it or after the one
        under it; Alt+Shift+arrows (``SIZE``): a column wider or narrower, a row higher or lower."""
        if not self._can_hold(name):
            return
        if what == MOVE:
            cells = grid.stepped(self._cells, name, across, down)
        else:
            if down and BOTTOM not in self._edges_of(name):
                return
            _x, _y, wide, high = self._cells[name]
            cells = grid.sized(self._cells, name, wide + across, high + down, self.least(name))
        if cells != self._cells:
            self._commit(cells)
        widget, grip = self._widget_of(name), self._grips.get(name)
        if widget is not None:
            self.area.ensureWidgetVisible(widget, 0, DRAG_SCROLL)
        if grip is not None and _alive(grip):
            grip.setFocus(Qt.FocusReason.OtherFocusReason)

    def automatic_size(self, name: str, edges: int) -> None:
        """A double click on an edge: the width (``RIGHT``), the height (``BOTTOM``) of the tile as it has them on the
        page laid out by itself."""
        if self._figure_columns != grid.figure_columns(self._full_width()):
            self.lay_out()  # a page the user set stays as it is at any width: the automatic one is of the last layout
        automatic = self._auto_cells.get(name)
        if not self._can_hold(name) or automatic is None:
            return
        _x, _y, wide, high = self._cells[name]
        cells = grid.sized(self._cells, name, automatic[2] if edges & RIGHT else wide,
                           self._asked.get(name, automatic[3]) if edges & BOTTOM else high, self.least(name))
        if cells != self._cells:
            self._commit(cells)

    def _commit(self, cells: grid.Items) -> None:
        """The page as the user set it, kept with the window (``set_grid``): a step of it. A tile folded by the user
        keeps the height it has unfolded. The tiles the page keeps and does not show (a panel back in the dock, a
        widget being set) stay in it, of their sizes: where they were, or under the page if a tile was put there;
        the map hidden is left out: shown again, it is at the top right, as on a page with nothing set."""
        kept = dict(cells)
        folded = False
        for name, lent in self._lent.items():
            if lent.folded and name in kept:
                x, y, wide, _high = kept[name]
                before = self.window.grid_items.get(name)
                kept[name] = (x, y, wide, before[3] if before else grid.size_of(lent.kind)[1])
                folded = True
        if folded:
            kept = grid.settled(kept)
        bottom = max((y + high for _x, y, _wide, high in kept.values()), default=0)
        hidden: grid.Items = {}
        for name, cell in self.window.grid_items.items():
            if name in kept or name == MAP:
                continue
            x, y, wide, high = cell
            free = not any(grid.overlap(cell, other) for other in (*kept.values(), *hidden.values()))
            hidden[name] = cell if free else (x, bottom + y, wide, high)  # where it was, or under the page
        if hidden:
            kept = grid.settled({**kept, **hidden})  # none of those shown moves: no tile kept is on one of them
        self._step(lambda: self.window.set_grid(grid.written(kept), by_user=True))
        self.lay_out()

    # --- what the banner asks of it -----------------------------------------------------------

    def _layout_notes(self) -> List[str]:
        window = self.window
        if not window.members or self.active or not use_grid(window.chosen_layout, False):
            return []
        if self._edited():
            return [_tr("Columns while the layout of its panels is edited")]
        if self._plan() is None:
            return [_tr("Columns: a panel shows a widget of FilterMate itself")]
        return []

    def _follow_busy(self) -> None:
        for lent in self._lent.values():
            lent.frame.setEnabled(lent.owner.values.isEnabled())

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
        """The "⋯" of a tile (``lent``) or of the head of a panel: what the margin button of the row did, the
        commands of the panel, named, its way back to the dock, then the menu of its chip
        (SectionPanels.build_menu)."""
        builder = self.window.menu_builder
        menu = None
        try:
            menu = builder(key, self) if callable(builder) else None
        except Exception:  # noqa: BLE001 - the menu of the chip is not needed for the rest
            logger.debug("The menu of panel %s was not built", key, exc_info=True)
        menu = menu if menu is not None else QMenu(self)
        first = menu.actions()[0] if menu.actions() else None
        actions: List[Optional[QAction]] = []
        if lent is not None:
            actions += self._row_actions(menu, lent)
        if actions:
            actions.append(None)
        actions += self._panel_actions(menu, key)
        if lent is None:
            actions += [None, self._back_action(menu, key)]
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

    def _row_actions(self, menu: QMenu, lent: _Lent) -> List[Optional[QAction]]:
        """Use the row or not (when it has a button in the margin); fold or unfold its card; while the page is edited,
        « Change to ▸ », « Move to ▸ » and « Remove widget », steps of its session (``LayoutEditor.page_row_actions``).
        ``None``: a separator."""
        out: List[Optional[QAction]] = []
        try:
            button, _control, _error, holder = lent.owner._views[lent.row_id]
            row = lent.owner._rows.get(lent.row_id, {})
        except (KeyError, RuntimeError):
            return out
        title = _title(row)
        editor = self._session() if self.editing else None
        if editor is not None:  # the page edited: what the menu offers changes the layout, not what it shows
            return editor.page_row_actions(menu, lent.row_id)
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
        # 26/12/2026: the widget of the tile, named in a request to the agent that the user ends
        modules = self._modules()
        label = getattr(modules, "ask_label", None)
        text = label(lent.row_id) if callable(label) else ""  # by its own id: a tile may stand in another panel
        if isinstance(text, str) and text:
            ask = QAction(text, menu)
            ask.setObjectName("action_panels_window_ask_agent")
            ask.triggered.connect(lambda _checked=False, item=lent: modules.ask_agent(item.row_id))
            out.append(ask)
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
        QTimer.singleShot(0, self.decide)  # folded, a tile is as high as its name; unfolded, as it was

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

    def _back_action(self, menu: QMenu, key: str) -> QAction:
        """« Bring back to the dock » of a panel: its duo with it, as the button of its head."""
        back = QAction(_tr("Bring back to the dock"), menu)
        back.setObjectName("action_panels_window_back")
        back.triggered.connect(lambda _checked=False: self.window.bring_back_panel(key))
        return back

    def add_widget(self, key: str) -> None:
        tab = self.window.page(key)
        if hasattr(tab, "widget_command"):
            tab.widget_command.emit("add", "")
