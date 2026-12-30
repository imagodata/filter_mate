# -*- coding: utf-8 -*-
"""The panels window: custom panels side by side in a window of their own, for another screen.

* A window of FilterMate, child of the main window of QGIS (it closes with it), and a window of its own all the
  same: moved to another screen, maximized, full screen on the screen it is on (F11 or its button; Escape leaves).
* A duo is one block, under one title, in the order of the tabs of the dock (asked on 18/12/2026): the panel above,
  what is chosen, the band of the duo as in the dock, then the panel below, what filters; a line names each half. A
  panel whose mate is not in the window is a block alone. The blocks stand side by side in a splitter, each as wide
  as what it shows asks (a chart, a card, a list of results wider than a list to choose in), the window filled;
  narrower than they need, it scrolls across them rather than leave the screen.
* The user moves a block by its title (a line shows where it lands), from its menu, or with Alt+arrows on its title;
  he makes it wider from the handle beside it, from its menu or with Alt+Shift+arrows. « Reset the layout of the
  window », in the "⋯" of the banner, puts the automatic layout back. What he set is kept with the window
  (``adjustments``, core/modules/panels_window.clean_adjustments).
* The pages are those of the dock, moved by ui/layout/section_panels.py the way it moves them to a panel of QGIS:
  the same widgets, the same passes, the buttons of the section with it.
* In columns, each half shows its page as in the dock. On its page (the default, ui/layout/panels_board.py), every
  widget of its panels is a tile of a grid of twelve columns, under the head of its panel; the blocks are not shown
  then. The banner above says what waits for Filter, and acts on the panels it names
  (ui/layout/panels_banner.py).
* Two tabs in its banner: « Dashboard », its blocks, and « Relations », the map of what the panels of the project
  read (ui/layout/relations_view.py), which changes nothing: the actions of the banner give way to its legend.
* « Map » in the banner of the dashboard shows the map of the project (ui/layout/window_map.py). In columns, in the
  middle of the blocks, as the mockup has it (chosen by Simon on 20/12/2026): in their row, between the first half of
  them and the others; a block moved beside it crosses it, and stands on its other side from then on. On the page, a
  tile as the others, at its top right. Hidden until the user shows it: with one screen, the map of QGIS is beside
  the dock already. Hidden, the blocks join.
* Closed by the user, its panels go back to the dock; with none left, it closes. What it holds, columns or the page,
  what the user set of its blocks, the tiles of its page, its map and where it stands are kept with the layout of
  the project (core/modules/panels_window.py, core/modules/window_grid.py).
* It never takes the focus by itself (a project opened, Undo): only when the user asks for it.
"""
from __future__ import annotations

import html
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import (QCoreApplication, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
                              pyqtSignal)
from qgis.PyQt.QtGui import QColor, QKeySequence, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox,
                                 QPushButton, QRubberBand, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QStyle,
                                 QStyleOptionButton, QStylePainter, QToolButton, QToolTip, QVBoxLayout, QWidget)

try:
    from qgis.PyQt.QtGui import QShortcut
except ImportError:  # QGIS < 3.34.2 (Qt5): QShortcut is in QtWidgets
    from qgis.PyQt.QtWidgets import QShortcut

from ...core.modules.panels_window import (BLOCK_STEP, BOTTOM, COLUMNS, GRID, MAP, MAP_LEAST, MAP_SHARE, TOP,
                                           block_key, block_want, block_width, block_widths, blocks,
                                           clean_adjustments, clean_map, kept_order, layout_of, map_beside_columns,
                                           map_cut, map_split, moved, with_map, zone_of)
from ...core.modules.window_grid import read as read_grid
from ...infrastructure.wording import REDO_KEYS, UNDO_KEYS, with_keys
from ..widgets.tab_chain import names_joined
from .dock_chrome import TITLE_BUTTON, TITLE_GLYPH, DockTitleButton, _title_colors
from .panels_banner import ByChip
from .section_registry import REGISTRY
from .window_map import WindowMap

logger = logging.getLogger("FilterMate")
WINDOW_NAME = "FilterMatePanelsWindow"
CONTENTS_NAME = "dockWidgetContents"  # the rules of the style sheets of the dock all start from this name
MARGIN = 2  # as the contents of the dock and of its panels
GAP = 6  # between two blocks, and between a block and the map: the handle of the splitter
# The actions of the banner, and the buttons of the dock it takes their icons from
ACTIONS = {"filter": "pushButton_action_filter", "undo": "pushButton_action_undo_filter",
           "redo": "pushButton_action_redo_filter", "unfilter": "pushButton_action_unfilter"}
DASHBOARD, RELATIONS = "dashboard", "relations"  # its two tabs
# Narrower than this, the banner keeps its room for its tabs and for what waits for Filter: its name is in the title
# of the window. (The tabs took the room of the notes: at 900 px, what waits was cut to a word.)
HEADING_FROM = 1200
UNBOUNDED = 16777215  # QWIDGETSIZE_MAX: no maximum height


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


def _filled(text: str, english: str, **fields: str) -> str:
    """``text``, the translation of ``english``, with its fields; in English when the translation lost or mangled one
    of them, as the band says it (core/modules/band_words._said): never an error over a word."""
    if all("{" + name + "}" in text for name in fields):
        try:
            return text.format(**fields)
        except (AttributeError, IndexError, KeyError, ValueError):
            pass
    return english.format(**fields)


def _plain(text: str) -> str:
    """``text`` as it is in the informative text of a question, which Qt takes for HTML when it looks like some: a
    name with « < » in it is said whole."""
    return "<p>{}</p>".format(html.escape(text, quote=False)) if "<" in text else text


def _take_icon(button: Any, dock: Any, name: str) -> bool:
    """On a button of the banner, the icon of the button ``name`` of the dock; False when it has none.

    Drawn from the file that button is configured with, in the ink of the theme, not copied as it is now: with the row
    of tabs, Filter is the main button of the dock (ui/layout/main_action.py), its icon small and white, for a ground
    in colour the banner does not have. At the size of the icon of Undo, which is never the main button. The name of the
    file stays on the button of the banner (``icon_name``): IconManager draws it again when the theme changes."""
    source = getattr(dock, name, None)
    if source is None or source.icon().isNull():
        return False
    button.setIcon(source.icon())
    icons, file_name = getattr(dock, "_icon_manager", None), source.property("icon_name")
    if icons is not None and file_name:
        icons.set_button_icon(button, file_name)
    beside = getattr(dock, ACTIONS["undo"], None)
    button.setIconSize((source if beside is None else beside).iconSize())
    return True


def _mnemonic_free(text: str) -> str:
    """A name on a button as it is: an « & » in it is no shortcut key (that of the translation stays one)."""
    return text.replace("&", "&&")


def _alive(widget: Any) -> bool:
    """The C++ widget is still there (its Python wrapper outlives it)."""
    if widget is None:
        return False
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


class _Tab(QPushButton):
    """A button of words of the banner (its tabs, Columns | Grid, Map, Done): its word while the banner has the room
    for it, so that the window is no wider for its words: narrow, it still shows its columns. Short of it, its drawing
    when it has one (``glyph``: Columns, Grid, Map, Done; a word cut to « … » said nothing of them, 23/12/2026), the
    word in its tooltip; else its word cut with « … »."""

    LEAST = 36
    GLYPH = 16  # px, the side of its drawing
    COLUMNS, GRID, MAP, DONE = "columns", "grid", "map", "done"

    def __init__(self, text: str, parent: QWidget, glyph: str = "") -> None:
        super().__init__(text, parent)
        self.glyph = glyph
        # The buttons that go to their drawing with it, itself among them (``together``): Columns, Grid and Map are
        # one row, and the longest word alone drawn beside the two others written read as two kinds of buttons
        self.mates: Sequence["_Tab"] = ()
        # No wider than its word, and narrower when the banner lacks room (a button does not shrink by itself)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        if glyph:
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)  # drawn again on enter and leave: its colour

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        hint = super().sizeHint()
        return QSize(min(hint.width(), self.LEAST), hint.height())

    @staticmethod
    def together(tabs: Sequence["_Tab"]) -> None:
        """``tabs`` go to their drawing together: as soon as the word of one of them lacks the room."""
        tabs = tuple(tabs)
        for tab in tabs:
            tab.mates = tabs

    def _cut(self) -> Tuple[QStyleOptionButton, bool]:
        """Its option with what its width leaves of its word, and whether that is less than its word."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        room = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self).width()
        # One pixel of slack: a width rounded down by the layout does not cut a word that fits.
        option.text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room + 1)
        return option, option.text != self.text()

    def _option(self) -> QStyleOptionButton:
        option, cut = self._cut()
        if self.glyph and not cut:
            # A mate in view that is cut: all of them drawn (a mate that never showed has no width of its own yet)
            cut = any(mate is not self and _alive(mate) and mate.glyph and mate.isVisible() and mate._cut()[1]
                      for mate in self.mates)
        if self.glyph and cut:
            option.text = ""  # its drawing says it (``paintEvent``)
        return option

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        for mate in self.mates:
            if mate is not self and _alive(mate):
                mate.update()  # drawn or written with it, its own width unchanged or not

    def shown_text(self) -> str:
        """What the width leaves of its word: none of it when its drawing takes its place."""
        return self._option().text

    def shows_glyph(self) -> bool:
        """Its drawing in the place of its word: the banner lacks the room for the word."""
        return bool(self.glyph) and bool(self.text()) and not self._option().text

    def tip(self) -> str:
        """Its tooltip; its word first while its drawing stands for it."""
        tip = self.toolTip()
        if not self.shows_glyph() or self.text() in tip:
            return tip
        return "{} — {}".format(self.text(), tip) if tip else self.text()

    def event(self, event: Any) -> bool:
        if event.type() == QEvent.Type.ToolTip and self.shows_glyph():
            QToolTip.showText(event.globalPos(), self.tip(), self)
            return True
        return super().event(event)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        painter = QStylePainter(self)
        try:
            option = self._option()
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
            if self.glyph and self.text() and not option.text:
                self._draw_glyph(painter)
        finally:
            painter.end()

    def _ink(self) -> QColor:
        """The colour of its word, as the sheet of the dock writes it: muted, plain when checked or under the mouse."""
        try:
            from ..styles.mockup_design import plugin_is_dark, tokens
            found = tokens(plugin_is_dark(self))
            lit = self.isChecked() or self.underMouse()
            ink = QColor(found["fm_accent_text" if self.glyph == self.DONE else "fm_text" if lit else "fm_text_muted"])
        except Exception:  # no theme read: the colour of the words of the window
            ink = self.palette().color(self.foregroundRole())
        if not self.isEnabled():
            ink.setAlpha(110)
        return ink

    def _draw_glyph(self, painter: QPainter) -> None:
        """Columns: three bars side by side. Grid: a wide tile over two. Map: a sheet folded in three. Done: a
        check mark."""
        side = float(self.GLYPH)
        box = QRectF((self.width() - side) / 2.0, (self.height() - side) / 2.0, side, side)
        pen = QPen(self._ink(), 1.3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            left, top = box.left() + 0.5, box.top() + 2.5
            wide, high = side - 1.0, side - 5.0
            if self.glyph == self.COLUMNS:
                bar = (wide - 2 * 2.0) / 3.0
                for index in range(3):
                    painter.drawRoundedRect(QRectF(left + index * (bar + 2.0), top, bar, high), 1.0, 1.0)
            elif self.glyph == self.GRID:
                upper = 4.0
                half = (wide - 2.0) / 2.0
                painter.drawRoundedRect(QRectF(left, top, wide, upper), 1.0, 1.0)
                painter.drawRoundedRect(QRectF(left, top + upper + 2.0, half, high - upper - 2.0), 1.0, 1.0)
                painter.drawRoundedRect(QRectF(left + half + 2.0, top + upper + 2.0, half, high - upper - 2.0), 1.0, 1.0)
            elif self.glyph == self.DONE:
                pen.setWidthF(1.8)
                painter.setPen(pen)
                painter.drawPolyline(QPolygonF([QPointF(left + 1.5, top + high * 0.55),
                                                QPointF(left + wide * 0.4, top + high - 0.5),
                                                QPointF(left + wide - 1.5, top + 0.5)]))
            else:  # the map
                third, lift = wide / 3.0, 1.6
                top, high = box.top() + 2.0, side - 4.0
                sheet = [QPointF(left, top + lift), QPointF(left + third, top), QPointF(left + 2 * third, top + lift),
                         QPointF(left + wide, top), QPointF(left + wide, top + high - lift),
                         QPointF(left + 2 * third, top + high), QPointF(left + third, top + high - lift),
                         QPointF(left, top + high)]
                painter.drawPolygon(QPolygonF(sheet))
                painter.drawLine(sheet[1], sheet[6])
                painter.drawLine(sheet[2], sheet[5])
        finally:
            painter.restore()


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
    """A panel of the window, one half of its block. In a duo, a line above it says which half it is (``header``):
    what is chosen above, what filters below. Then its page, that scrolls when the block is lower than it; then the
    bar of its buttons when it carries them (ui/layout/section_bars.py). The blocks are not shown while the window
    shows its page (ui/layout/panels_board.py): the controls of its rows are lent to tiles there."""

    def __init__(self, key: str, page: QWidget, window: "PanelsWindow") -> None:
        # Into its block at once (``_Block.hold``): never a child of the splitter of the blocks, which would take it.
        super().__init__(None)
        self.key = key
        self.page = page
        self.place = ""  # TOP or BOTTOM in a duo; "" alone, its block says its name
        self._window = window
        self.setObjectName("widget_panels_window_half")
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.header = QWidget(self)
        self.header.setObjectName("widget_panels_window_half_line")
        row = QHBoxLayout(self.header)
        row.setContentsMargins(10, 4, 8, 2)
        row.setSpacing(4)
        self.title = _Title(self.header)
        self.title.setObjectName("label_panels_window_half")
        row.addWidget(self.title, 1)
        # Its layout edited in place, its duo with it (ui/controllers/layout_editor.py): on this line in a duo, on the
        # title of its block when it is alone there, this line hidden (``seat_pencil``)
        from ..controllers.layout_editor import window_pencil
        self._line = row
        self.pencil = window_pencil(window.dock, key, self.header)
        if self.pencil is not None:
            row.addWidget(self.pencil, 0, Qt.AlignmentFlag.AlignVCenter)
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(
            lambda pos: window.menu_asked.emit(self.key, self.header.mapToGlobal(pos)))
        self.header.hide()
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
        if event.type() == QEvent.Type.LayoutRequest and watched is self.page:
            # Its rows change (a widget added, a panel edited): its block may ask another width, the half above of a
            # duo another height
            self._fit_width()
            self._window.fit_soon()
        return False

    def retitle(self) -> None:
        """The line of its half: what is chosen above; what filters below, and the name of the panel there (the block
        bears that of the panel above). Its tooltip: the name of the panel."""
        title = PanelsWindow.title_of(self.key)
        if self.place == TOP:
            text = _tr("Top · what you choose")
        elif self.place == BOTTOM:
            text = _tr("Bottom · what filters · {}").format(title)
        else:
            text = title
        self.title.set_title(text)
        self.title.setToolTip(title)
        if self.pencil is not None:  # there are as many as panels: said with its name
            self.pencil.setAccessibleName(names_joined(
                QCoreApplication.translate("LayoutEditor", "Edit panel layout"), title))
        self.header.setVisible(bool(self.place))

    def seat_pencil(self, tools: Optional[QHBoxLayout]) -> None:
        """Its pencil on the title of its block (``tools``: alone there, the line of its half is hidden), or on that
        line again (None)."""
        pencil = self.pencil
        line = tools if tools is not None else self._line
        if pencil is None or line.indexOf(pencil) >= 0:
            return
        line.addWidget(pencil, 0, Qt.AlignmentFlag.AlignVCenter)
        pencil.show()

    def kinds(self) -> List[Optional[str]]:
        """The kind of each widget of its panel (``ModuleTab._rows``); none for a page of another kind."""
        rows = getattr(self.page, "_rows", None)
        return [row.get("kind") for row in rows.values() if isinstance(row, dict)] if isinstance(rows, dict) else []

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        """The half above of a duo: as high as what it holds needs (``need``), the height its block gives it."""
        hint = super().sizeHint()
        return QSize(hint.width(), self.need()) if self.place == TOP else hint

    def need(self) -> int:
        """The height it needs to show what it holds without scrolling: its line and its page."""
        # A panel: not what its lists were offered when it had the whole height (alone in its block), what they need
        natural = getattr(self.page, "natural_height", None)  # ModuleTab
        height = natural() if callable(natural) else self.page.sizeHint().height()
        if self.place:
            height += self.header.sizeHint().height()
        return height + 2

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
            if widget is None or widget in (self.header, self.area):
                continue
            layout.removeWidget(widget)
            if home is not None:
                widget.setParent(home)
                widget.hide()
        return page


class _Head(QWidget):
    """The title line of a block. Dragged, the block goes to another place among the blocks (a line shows where it
    lands); with the focus (a click on it, Tab), Alt+Left and Alt+Right move it, Alt+Shift+Left and Alt+Shift+Right
    make it narrower or wider."""

    def __init__(self, block: "_Block") -> None:
        super().__init__(block)
        self.block = block
        self._press: Optional[QPoint] = None
        self.setObjectName("widget_panels_window_header")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # not a stop of Tab between the widgets of the panels
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.pos()
            event.accept()  # the moves of this button come here, wherever the pointer goes
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        window = self.block.owner
        if window.moving is self.block:
            window.follow_block(self.mapToGlobal(event.pos()))
            return
        if (self._press is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.pos() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            if window.begin_block_move(self.block):
                window.follow_block(self.mapToGlobal(event.pos()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._press = None
        if self.block.owner.moving is self.block:
            self.block.owner.end_block_move(True)
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        modifiers = event.modifiers()
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if (step is not None and modifiers & Qt.KeyboardModifier.AltModifier
                and not modifiers & Qt.KeyboardModifier.ControlModifier):
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                self.block.owner.widen_block(self.block, step * BLOCK_STEP)
            else:
                self.block.owner.move_block(self.block, step)
            event.accept()
            return
        if step is not None and modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
            event.accept()  # Left and Right alone on its title: nothing, the blocks do not scroll under it
            return
        super().keyPressEvent(event)


class _Block(QFrame):
    """A block of the window: a duo under one title, the panel above (what is chosen), the band of the duo, the panel
    below (what filters); or a panel alone under its title, with its band. Its "⋯", and a right click on its title:
    move it, its width, back to the dock, the layout of the window, then the menu of the chip of each of its panels."""

    def __init__(self, name: str, window: "PanelsWindow") -> None:
        super().__init__(None)  # into the splitter at once (``PanelsWindow._arrange``)
        self.name, self.owner = name, window  # its PanelsWindow (never ``window``: that of QWidget)
        self.upper: Optional[_Column] = None
        self.lower: Optional[_Column] = None
        self.setObjectName("widget_panels_window_column")  # the look of the columns of before: one card a block
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.header = _Head(self)
        row = QHBoxLayout(self.header)
        row.setContentsMargins(8, 3, 4, 3)
        row.setSpacing(4)
        self.title = _Title(self.header)
        row.addWidget(self.title, 1)
        self.by = ByChip(self.header)  # « filtered by … », while its band is not shown (``follow_band``)
        # Its « × »: the « Unfilter » of the band it stands for, that asks first (the filter is of other blocks)
        self.by.act(lambda: window.unfilter_block(self))
        row.addWidget(self.by, 0, Qt.AlignmentFlag.AlignVCenter)
        # The tools of the block, before its "⋯": the place of the pencil that edits its panels (claude/duo-edit puts
        # its button here, ``tools.addWidget``), as in the header of a half of the dock.
        self.tools = QHBoxLayout()
        self.tools.setContentsMargins(0, 0, 0, 0)
        self.tools.setSpacing(2)
        row.addLayout(self.tools)
        self.menu_button = QToolButton(self.header)
        self.menu_button.setObjectName("toolButton_panels_window_menu")
        self.menu_button.setText("⋯")
        self.menu_button.setAutoRaise(True)
        self.menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_button.setToolTip(_tr("More"))
        self.menu_button.setAccessibleName(_tr("More"))
        self.menu_button.clicked.connect(lambda: window.block_menu(
            self, self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height()))))
        row.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.back = _Button(_Button.BACK, window.dock, _tr("Bring back to the dock"), self.header)
        self.back.clicked.connect(lambda: window.bring_back(self))
        row.addWidget(self.back, 0, Qt.AlignmentFlag.AlignVCenter)
        self.header.setFixedHeight(TITLE_BUTTON + 6)
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(
            lambda pos: window.block_menu(self, self.header.mapToGlobal(pos)))
        # The band of the duo, as over the splitter of the dock: the colour of the selection while a choice waits for
        # Filter, blue once filtered. Said and set by the dock with its own (``bands``), never here; its « Unfilter »
        # asks first when another block filters one of its layers too (``unfilter_block``).
        # Shown while it has something of its own to say or to set, as that of the dock (``follow_band``,
        # 23/12/2026): it was always there, « No criterion · Nothing chosen: everything is shown » at the head of
        # every panel, and the page of the window began with as many grey bands as it has panels.
        self.band_shown = False
        # « filtered by … » beside its title, what its layers keep (the banner says it once), the tooltip of the chip
        self.by_words, self.kept, self.by_tip = "", "", ""
        from ..widgets.criteria_band import CriteriaBand
        self.band_slot = QWidget(self)
        self.band_slot.setObjectName("widget_panels_window_band")
        slot = QVBoxLayout(self.band_slot)
        slot.setContentsMargins(6, 4, 6, 4)
        slot.setSpacing(0)
        self.band = CriteriaBand(self.band_slot)
        self.band.setMinimumWidth(1)  # its chips fit the width it is given: it never holds its block wider
        slot.addWidget(self.band)
        self._form = self.band.form().parentWidget()  # its line of the relation and the distance of the duo
        self._form.installEventFilter(self)  # shown, hidden, another width: that of the block (``_fit_band``)
        self.band.dropped.connect(lambda key, widget: window.drop_criterion(key, widget))
        self.band.cleared.connect(lambda: window.clear_criteria(self.keys()))
        self.band.set_unfilter(lambda: window.unfilter_block(self),
                               lambda layer_id: window.unfilter_block(self, layer_id))
        self.band.hide()  # until it is said, with something to say
        self.band_slot.hide()
        self.halves = QVBoxLayout()
        self.halves.setContentsMargins(0, 0, 0, 0)
        self.halves.setSpacing(0)
        column.addWidget(self.header)
        column.addLayout(self.halves, 1)

    def keys(self) -> List[str]:
        return [column.key for column in (self.upper, self.lower) if column is not None]

    def follow_band(self) -> bool:
        """Its band as it was just said (``CriteriaBand.head``): shown while it has something of its own to say or to
        set (a choice, a filter of its own, a relation and a distance); else its title alone, with « filtered by … »
        beside it when other blocks alone filtered its layers (the banner of the window says what they keep, once:
        ``PanelsWindow.bands_told``). Wherever the band is: here, or in the head of a panel of the page. True when
        it came or went."""
        from ...core.modules.band_words import SHOWN
        state, by, kept = self.band.head()
        shown = state == SHOWN
        moved = shown != self.band_shown
        # The tooltip of the chip: what the layers keep, then what its « × » does
        tip = "{}\n\u00d7 {}".format(kept, self.band.unfilter_words()) if by and kept else kept
        self.band_shown, self.by_words, self.kept, self.by_tip = shown, by, kept, tip
        if self.band.isHidden() == shown:
            self.band.setVisible(shown)
        if self.band_slot.isHidden() == shown:
            self.band_slot.setVisible(shown)
        self.by.setMaximumWidth(max(ByChip.LEAST, self.header.width() // 2))
        self.by.say(by, self.by_tip)
        return moved

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self.by.setMaximumWidth(max(ByChip.LEAST, self.header.width() // 2))  # its title keeps half of its line

    def event(self, event: Any) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:
            # What it needs changed below it (a widget of its halves, the line of its band): told here once its
            # layouts are made again, the widths are given again then, never from the sizes of before
            self.owner.fit_soon()
        return super().event(event)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is self._form and event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent,
                                                      QEvent.Type.LayoutRequest):
            self._fit_band()
        return False

    def _fit_band(self) -> None:
        """Its band never narrower than its line of the relation and the distance, while it shows one: the block stops
        there, and the blocks scroll across, rather than crush it (its chips fit any width)."""
        form, band = self._form, self.band
        margins = band.layout().contentsMargins()
        need = 1 if form.isHidden() else (form.minimumSizeHint().width() + margins.left() + margins.right()
                                          + 2 * band.frameWidth())
        if band.minimumWidth() != need:
            band.setMinimumWidth(need)

    def pair(self) -> Tuple[str, str]:
        return (self.upper.key if self.upper is not None else "", self.lower.key if self.lower is not None else "")

    def empty(self) -> None:
        """Its halves out of its layout (they stay its children until another block holds them), their pencils back
        on their lines: never left on its title when it goes."""
        while self.halves.count():
            self.halves.takeAt(0)
        for column in (self.upper, self.lower):
            if column is not None and _alive(column):
                column.seat_pencil(None)
        self.upper = self.lower = None

    def hold(self, upper: Optional[_Column], lower: Optional[_Column]) -> None:
        """``upper`` above its band, ``lower`` under it; either may be None (a panel alone)."""
        self.empty()
        self.upper, self.lower = upper, lower
        duo = upper is not None and lower is not None
        for column, place in ((upper, TOP), (lower, BOTTOM)):
            if column is not None:
                column.place = place if duo else ""
                column.seat_pencil(None if duo else self.tools)
        if upper is not None:
            self.halves.addWidget(upper, 0 if duo else 1)
        self.halves.addWidget(self.band_slot)
        if lower is not None:
            self.halves.addWidget(lower, 1)
        for column in (upper, lower):
            if column is not None:
                column.show()
        self.retitle()

    def retitle(self) -> None:
        """The name of the panel above, once (the tab of the duo in the dock has it too); both in its tooltip."""
        titles = [PanelsWindow.title_of(key) for key in self.keys()]
        self.title.set_title(titles[0] if titles else self.name)
        self.menu_button.setAccessibleName(names_joined(_tr("More"), " + ".join(titles)))  # there are as many as blocks
        self.back.setAccessibleName(names_joined(self.back.toolTip(), " + ".join(titles)))
        self.title.setToolTip(" + ".join(titles))
        for column in (self.upper, self.lower):
            if column is not None:
                column.retitle()

    def want(self) -> int:
        """The width what it shows asks (core/modules/panels_window.block_want): that of its wider half, the tiles of
        one never added to those of the other (each half lays out its own)."""
        halves = [column for column in (self.upper, self.lower) if column is not None]
        return max((block_want([zone_of(kind) for kind in column.kinds()]) for column in halves),
                   default=block_want([]))

    def fit_heights(self) -> None:
        """In a duo, the half above as high as what it shows needs, the half below the rest: the list to choose in
        stays short, the results and the charts take the height."""
        upper = self.upper
        if self.lower is not None:
            self.lower.setMaximumHeight(UNBOUNDED)  # above in another block before: never held to that height
        if upper is None:
            return
        if self.lower is None:
            upper.setMaximumHeight(UNBOUNDED)
            return
        upper.setMaximumHeight(max(upper.minimumSizeHint().height(), upper.need()))


class PanelsWindow(QWidget):
    """The window: its panels in blocks, a duo in one (``_Block``), in columns; or their widgets on its page."""

    closed_by_user = pyqtSignal()
    # Closed by the application, not by the user (QApplication.closeAllWindows as QGIS closes, a close the user may
    # cancel): its panels stay in it.
    closed_by_application = pyqtSignal()
    back_asked = pyqtSignal(list)  # the button of a block: its panels back to the dock, one step of the layout
    menu_asked = pyqtSignal(str, object)  # a right click on the line of a half, at this place of the screen
    layout_chosen = pyqtSignal()  # the user chose columns or the page
    adjusted = pyqtSignal()  # the user moved or sized a block (``adjustments``), or set its page back (``grid_items``)
    map_chosen = pyqtSignal()  # the user showed or hid the map, or gave it a width (``map_state``)

    def __init__(self, parent: Optional[QWidget], dock: Any) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.dock = dock
        self.members: List[str] = []
        self._columns: Dict[str, _Column] = {}
        self._blocks: Dict[str, _Block] = {}
        self._current: Optional[str] = None
        self._normal: Optional[QRect] = None  # the last geometry seen neither maximized nor full screen
        self._was_maximized = False  # before full screen: what leaving it goes back to
        self.placed = False  # shown once at least: where it stands is its own, not that of the layout read
        self.chosen_layout = GRID  # what the user chose; columns all the same while its panels are edited
        # What the user set over the automatic layout of its blocks, and what a project of before kept of its zones
        # (the page starts from it): core/modules/panels_window.clean_adjustments.
        self.adjustments: Dict[str, Any] = {}
        # The tiles of its page as the project keeps them (core/modules/window_grid.read); none: laid out by itself.
        self.grid_items: Dict[str, Any] = {}
        # The map of the project in the middle of the blocks: shown by the user, as wide as the user left it (None:
        # automatic); squeezed: shown, but the window leaves it no room.
        self.map_shown = False
        self.map_width: Optional[int] = None
        self.map_squeezed = False
        self.menu_builder = None  # (panel, parent) -> the menu of the chip of the panel (SectionPanels.build_menu)
        self.moving: Optional[_Block] = None  # a block dragged by its title, now
        # What the filter of other blocks keeps of the layers of each block that shows no band for it: the sentence of
        # each, once, that the banner says (``bands_told``, ``Banner.refresh_banner``)
        self.kept_notes: List[str] = []
        self._moving_to = 0  # where it lands among the others
        self._drop_line: Optional[QRubberBand] = None
        self._escape = None  # the Escape of the window while a block is dragged
        self._arranging = False
        self.setObjectName(WINDOW_NAME)
        self.setWindowTitle(_tr("FilterMate panels"))
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowMinMaxButtonsHint
                            | Qt.WindowType.WindowCloseButtonHint)
        # Shown by itself (a project opened, Undo, the dock shown again), it does not take the focus from QGIS.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._fit_timer = QTimer(self)  # what the panels show changed: the widths and the heights, once
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit_blocks)
        self._fitted: List[int] = []  # the widths the blocks were given last: a handle clicked, not dragged, keeps them
        self._show_timer = QTimer(self)  # a block asked for, moved or sized: scrolled to, once laid out
        self._show_timer.setSingleShot(True)
        self._show_timer.setInterval(0)
        self._show_timer.timeout.connect(self._show_block_now)
        self._shown_block = ""
        self._follow_timer = QTimer(self)  # the panels changed: the blocks follow them once (``follow_panels``)
        self._follow_timer.setSingleShot(True)
        self._follow_timer.setInterval(0)
        self._follow_timer.timeout.connect(self._follow_now)
        self._say_timer = QTimer(self)  # a block made or undone, the window shown: its bands said once, after them all
        self._say_timer.setSingleShot(True)
        self._say_timer.setInterval(0)
        self._say_timer.timeout.connect(self._say_bands_now)
        self._view_timer = QTimer(self)  # the page came into view or left it: the margins placed again once (``_seen``)
        self._view_timer.setSingleShot(True)
        self._view_timer.setInterval(0)
        self._view_timer.timeout.connect(self._seen_now)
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
        # The page of the dashboard: the blocks, and the map among them when the user shows it.
        self.columns_area = QWidget(self.stack)
        self.columns_area.setObjectName("widget_panels_window_columns")
        area = QHBoxLayout(self.columns_area)
        area.setContentsMargins(0, 0, 0, 0)
        # The blocks scroll across when the window is narrower than they need: it never leaves the screen for them.
        self.columns_scroll = QScrollArea(self.columns_area)
        self.columns_scroll.setObjectName("scrollArea_panels_window_columns")
        self.columns_scroll.setWidgetResizable(True)
        self.columns_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.columns_scroll.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Tab goes to what it holds, not to its frame
        self.columns_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # each half scrolls
        area.addWidget(self.columns_scroll)
        # The row: the blocks, and the map at its place among them (``_arrange``)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("splitter_panels_window")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(GAP)
        self.splitter.splitterMoved.connect(self._blocks_moved)
        self.columns_scroll.setWidget(self.splitter)
        self.columns_scroll.viewport().installEventFilter(self)  # its width: that the blocks and the map share
        self.stack.addWidget(self.columns_area)
        # Its page: every widget of its panels a tile (in the place of the blocks, ``show_board``), and its banner
        from .panels_board import Board, Drawer
        self.board = Board(self)
        self.stack.addWidget(self.board.area)
        self.window_map = WindowMap(self.splitter)
        self.window_map.hide()  # until the user shows it (``place_map``)
        self.splitter.addWidget(self.window_map)
        # Its canvas could not be made: hidden, « Map » greyed (once the show that tried it is over).
        self.window_map.unavailable.connect(self._map_unavailable, Qt.ConnectionType.QueuedConnection)
        # The two tabs: the dashboard (the blocks above), and the map of the relations
        from .relations_view import RelationsPage, read_project
        self.pages = QStackedWidget(self.contents)
        self.pages.setObjectName("stackedWidget_panels_window_tabs")
        self.pages.addWidget(self.stack)
        self.relations = RelationsPage(self.pages)
        self.relations.source = lambda: read_project(self.dock)
        # Its layers, their names, fields and features, and its relations: the map read again when they change
        self.relations.watched = lambda: getattr(getattr(self.dock, "_fm_modules", None), "_project", None)
        self.relations.edit_with(self)  # its widgets: their "⋯" and a double click, the drawer at its right
        self.pages.addWidget(self.relations)
        # The drawer of the settings of a widget, at the right of the page while it is edited (ui/layout/panels_board.py)
        self.drawer = Drawer(self.contents)
        self._drawer_row = QHBoxLayout()
        self._drawer_row.setContentsMargins(0, 0, 0, 0)
        self._drawer_row.setSpacing(MARGIN)
        self._drawer_row.addWidget(self.pages, 1)
        self._drawer_row.addWidget(self.drawer)
        body.addWidget(self.bar)
        body.addLayout(self._drawer_row, 1)
        outer.addWidget(self.contents)
        self._full_key = QShortcut(QKeySequence("F11"), self)
        self._full_key.setContext(Qt.ShortcutContext.WindowShortcut)
        self._full_key.activated.connect(self.toggle_full_screen)
        self._say_full_screen()

    def _make_bar(self, dock: Any) -> None:
        """The banner: the title, what waits for Filter (``notes``), the actions on the panels it names, columns or
        the page, full screen. ui/layout/panels_banner.py says what is in it."""
        self.bar = QWidget(self.contents)
        self.bar.setObjectName("widget_panels_window_bar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Its line, then the notes on a line of their own when that one lacks the room they need (``_fit_notes``)
        lines = QVBoxLayout(self.bar)
        lines.setContentsMargins(8, 3, 4, 3)
        lines.setSpacing(3)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        lines.addLayout(row)
        self._bar_lines, self._bar_row, self.notes_below = lines, row, False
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
        self._notes_at = row.indexOf(self.notes)
        self.tab_gap = QWidget(self.bar)  # in the place of the notes over the map: its legend stays at the right
        self.tab_gap.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.tab_gap.hide()
        row.addWidget(self.tab_gap, 1)
        self.action_buttons: Dict[str, QPushButton] = {}
        for command, source_name in ACTIONS.items():
            button = QPushButton(self.bar)
            button.setObjectName(f"pushButton_panels_window_{command}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if not _take_icon(button, dock, source_name):
                button.setText({"filter": _tr("Filter"), "undo": _tr("Undo"), "redo": _tr("Redo"),
                                "unfilter": _tr("Unfilter")}[command])
            button.setEnabled(False)
            row.addWidget(button)
            self.action_buttons[command] = button
        # While the page is edited (« Edit »), in the place of the actions on the panels: the steps of its layout
        # session, its layout back to the automatic one, and the session discarded (ui/layout/panels_board.py).
        # Discard says it in the words of the bar of a session of the dock.
        self.edit_actions: Dict[str, QPushButton] = {}
        for command, source_name, text, tip in (
                ("undo", ACTIONS["undo"], _tr("Undo"), with_keys(_tr("Undo"), UNDO_KEYS)),
                ("redo", ACTIONS["redo"], _tr("Redo"), with_keys(_tr("Redo"), REDO_KEYS)),
                ("reset", "", _tr("Reset"), _tr("Reset the layout of the window")),
                ("discard", "", QCoreApplication.translate("LayoutEditor", "Discard"),
                 QCoreApplication.translate("LayoutEditor", "Discard layout edits"))):
            button = QPushButton(self.bar)
            button.setObjectName(f"pushButton_panels_window_page_{command}")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if not source_name or not _take_icon(button, dock, source_name):
                button.setText(text)
            button.setToolTip(tip)
            button.setAccessibleName(text if command in ("undo", "redo") else tip)
            button.hide()
            row.addWidget(button)
            self.edit_actions[command] = button
        self._layouts = QButtonGroup(self.bar)
        self._layouts.setExclusive(True)
        self.layout_buttons: Dict[str, QPushButton] = {}
        for name, text, tip in ((COLUMNS, _tr("Columns"), _tr("The panels side by side, as in the dock")),
                                (GRID, _tr("Grid"), _tr("Every widget of the panels a tile, on one page"))):
            button = _Tab(text, self.bar, glyph=name)  # drawn when the banner lacks the room for its word
            button.setObjectName(f"pushButton_panels_window_{name}")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # a click leaves no focus frame on it
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, chosen=name: self.set_layout(chosen, by_user=True))
            self._layouts.addButton(button)
            row.addWidget(button)
            self.layout_buttons[name] = button
        self.layout_buttons[GRID].setChecked(True)
        # « Done » while the page is edited (« Edit the page », in the "⋯" of the banner: ui/layout/panels_board.py)
        self.edit_button = _Tab(_tr("Done"), self.bar, glyph=_Tab.DONE)
        self.edit_button.setObjectName("pushButton_panels_window_done")
        self.edit_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_button.hide()
        row.addWidget(self.edit_button)
        # The menu of the dashboard (ui/layout/panels_banner.py fills it): its layout back to the automatic one.
        self.more_button = QToolButton(self.bar)
        self.more_button.setObjectName("toolButton_panels_window_more")
        self.more_button.setText("⋯")
        self.more_button.setAutoRaise(True)
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.setToolTip(_tr("More"))
        self.more_button.setAccessibleName(_tr("More"))
        self.more_button.hide()  # shown with the page: the banner of the columns stays narrow (a block has its menu)
        row.addWidget(self.more_button)
        # The map of the project among the blocks or on the page, or not: a light button as columns and grid.
        self.map_button = _Tab(_tr("Map"), self.bar, glyph=_Tab.MAP)
        _Tab.together([*self.layout_buttons.values(), self.map_button])
        self.map_button.setObjectName("pushButton_panels_window_map")
        self.map_button.setCheckable(True)
        self.map_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.map_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.map_button.clicked.connect(lambda checked=False: self.set_map_shown(bool(checked), by_user=True))
        row.addWidget(self.map_button)
        self._say_map()
        from .relations_view import Legend
        self.legend = Legend(self.bar)  # of the map of the relations: in the place of columns or grid
        self.legend.hide()
        row.addWidget(self.legend)
        self.full_button = _Button(_Button.FULL, dock, "", self.bar)
        self.full_button.clicked.connect(self.toggle_full_screen)
        row.addWidget(self.full_button)
        self.bar.installEventFilter(self)  # its width, what it shows: where the notes go (``_fit_notes``)

    def _fit_notes(self) -> None:
        """The notes beside the actions while the room the banner leaves them holds what they need (what waits for
        Filter or went wrong, 150 px and its Apply: ``panels_banner._Note``); short of it, on a line of their own
        under them, as wide as the banner: never cut away (with words on the buttons, a window of 900 px)."""
        row, notes = self._bar_row, self.notes
        others = [row.itemAt(index) for index in range(row.count())]
        shown = [item for item in others if item.widget() not in (notes, self.tab_gap) and not item.isEmpty()]
        taken = sum(item.sizeHint().width() for item in shown) + row.spacing() * len(shown)
        room = self.bar.contentsRect().width() - self._bar_lines.contentsMargins().left() \
            - self._bar_lines.contentsMargins().right() - taken
        need = notes.layout().minimumSize().width()  # nothing to say: none
        below = not notes.isHidden() and 0 < need and room < need
        if below == self.notes_below:
            return
        self.notes_below = below
        if below:
            row.removeWidget(notes)
            row.insertStretch(self._notes_at, 1)  # in their place: the buttons keep their width, at the right
            self._bar_lines.addWidget(notes)
        else:
            self._bar_lines.removeWidget(notes)
            item = row.itemAt(self._notes_at)
            if item is not None and item.spacerItem() is not None:
                row.takeAt(self._notes_at)
            row.insertWidget(self._notes_at, notes, 1)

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
        if on or self.board.editing:
            # The page, or the widget edited from the map of the relations, is no longer in view: its edit is over, as
            # by « Done » (what was typed in the drawer and is valid is kept)
            self.board.set_editing(False)
        if not on:
            self.say_bands()  # not read under the map of the relations (``bands``): said again once in view
        self.tab_buttons[RELATIONS if on else DASHBOARD].setChecked(True)
        for widget in (self.notes, *self.action_buttons.values(), *self.layout_buttons.values(), self.map_button):
            widget.setVisible(not on)
        self.more_button.setVisible(not on and self.shows_board())
        self.tab_gap.setVisible(on)
        self.legend.setVisible(on)
        if on or self.board.active:
            self.pages.setCurrentWidget(self.relations if on else self.stack)
            self._seen()  # first: the margins back in the heads before the page is fitted again
            if not on:
                self.board.shown()  # its figures and charts are in view again: those that waited are read
            return
        # Its columns in view again. A panel that shows says so (ModulesController.section_opened, which read it as
        # the one the dock acts on until 21/12/2026: the bar of the dock serves no panel of this window now): not for
        # having been under the map, so they show in silence, and what they waited to read is asked for here.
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
                logger.debug("Panel %s was not told it shows again", key, exc_info=True)
        self._seen()

    def show_session(self) -> None:
        """A session of one of its panels began: the dashboard, where its rows and the bar of the session are. Not when
        the map of the relations opened it (decided by Simon on 23/12/2026): the session of a duo of a panel of the dock
        with one of this window (``RelationsPage.keeps_map``), which the map says, or a split asked from the map
        (``RelationsPage.splitting``). A session of a panel of this window alone (a widget of the dock lent to it) shows
        its rows here: the dashboard."""
        if self.tab() == RELATIONS and (getattr(self.relations, "splitting", 0) or (
                getattr(self.relations, "keeps_map", 0) and self._duo_apart())):
            return
        self.show_tab(DASHBOARD)

    def _duo_apart(self) -> bool:
        """Whether the session open is that of a duo with one half in this window and the other one out of it."""
        editor = getattr(self.dock, "_fm_layout_editor", None)
        duo = editor.edited_duo() if editor is not None else ()
        return any(key in self.members for key in duo) and any(key not in self.members for key in duo)

    # --- columns or the page ------------------------------------------------------------

    def set_layout(self, layout: Any, by_user: bool = False) -> None:
        """Columns or the page, as the user chose (``by_user``: said, the layout of the project keeps it) or as the
        layout read says (the page when it says nothing, or zones)."""
        layout = layout_of(layout)
        changed = layout != self.chosen_layout
        self.chosen_layout = layout
        self.layout_buttons[layout].setChecked(True)
        self.board.decide()
        if changed and by_user:
            self.layout_chosen.emit()

    def set_adjustments(self, value: Any, by_user: bool = False, rows: Optional[Sequence[str]] = None) -> None:
        """What the user set of the blocks (``by_user``: said, the layout of the project keeps it with the project),
        or as the layout read says (nothing: the automatic layout), with what a project of before kept of its zones.
        ``rows``: the widgets whose tile or place alone changed."""
        adjustments = clean_adjustments(value)
        before, self.adjustments = self.adjustments, adjustments
        if adjustments == before:
            return
        if adjustments.get("blocks") != before.get("blocks"):
            self._arrange()
        elif adjustments.get("widths") != before.get("widths"):
            self._fit_blocks()
        if any(adjustments.get(name) != before.get(name)
               for name in set(adjustments) | set(before) if name not in ("blocks", "widths")):
            self.board.adjusted(rows)  # the sizes and the order the zones kept: the page starts from them
        if by_user:
            self.adjusted.emit()

    def set_grid(self, value: Any, by_user: bool = False) -> None:
        """The tiles of the page as a layout keeps them (core/modules/window_grid.read), or none: the page laid out by
        itself (``by_user``: said, the layout of the project keeps it)."""
        items = read_grid(value)
        if items == self.grid_items:
            return
        self.grid_items = items
        self.board.adjusted()
        if by_user:
            self.adjusted.emit()

    def is_set(self) -> bool:
        """Something of its layout is not the automatic one: « Reset the layout of the window » has something to do."""
        return bool(self.adjustments) or bool(self.grid_items) or self.map_width is not None

    def shows_board(self) -> bool:
        return self.board.active

    def show_board(self, shown: bool) -> None:
        """Its page in the place of its blocks (the board lent it their controls), or its blocks again."""
        page = self.board.area if shown else self.columns_area
        self.stack.setCurrentWidget(page)
        if self.stack.isVisible():  # at once: what is fitted next reads its width, not the one it had when it left
            page.setGeometry(self.stack.contentsRect())
        self.more_button.setVisible(shown and self.legend.isHidden() and not self.board.editing)  # not over the
        # map of the relations; while the page is edited, « Done » and its steps stand in the banner
        self.layout_buttons[self.chosen_layout].setChecked(True)

    def drawer_room(self) -> int:
        """The width the drawer takes from the page while it shows, 0 otherwise."""
        return 0 if self.drawer.isHidden() else self.drawer.maximumWidth() + self._drawer_row.spacing()

    def say_editing(self, on: bool) -> None:
        """The banner while the page is edited: the steps of the page and « Done » in the place of the actions on the
        panels and of its "⋯"; as before once it is over. Under the map of the relations (a widget edited from there),
        the steps, Discard and « Done », not « Reset »: the page is not in view."""
        for button in self.action_buttons.values():
            button.setVisible(not on and self.legend.isHidden())
        for command, button in self.edit_actions.items():
            button.setVisible(on and (command != "reset" or self.legend.isHidden()))
        self.edit_button.setVisible(on)
        self.more_button.setVisible(not on and self.shows_board() and self.legend.isHidden())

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
        """The map of the project among the blocks, or not (``by_user``: said, the layout of the project keeps it)."""
        shown = shown and self.window_map.failed is None  # a canvas that could not be made: nothing to show
        changed = shown != self.map_shown
        self.map_shown = shown
        self.map_button.setChecked(shown)
        self.place_map()
        self.board.refresh_banner()  # it may say the window is too narrow for it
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
        """The map among the blocks, as wide as the room gives it (``_fit_blocks``), hidden when the user hides it or
        when the window leaves it no room; on the page, a tile of it, shown or not."""
        if getattr(self, "window_map", None) is None:
            return  # the window is being made
        self._fit_blocks()
        self.board.adjusted()  # on the page: its tile comes or goes
        self._say_map()

    def map_in_row(self) -> bool:
        """The map shows among the blocks: shown by the user, and the window has the room (``_fit_map``)."""
        return (self.map_shown and not self.map_squeezed and not self.board.active
                and getattr(self, "window_map", None) is not None)

    def map_on_page(self) -> bool:
        """The map is a tile of the page: shown by the user, and QGIS could make it."""
        window_map = getattr(self, "window_map", None)
        return self.map_shown and self.board.active and window_map is not None and window_map.failed is None

    def seat_map(self, page: Optional[QWidget]) -> None:
        """The map a child of the page (``page``: the board gives it its place there), or among the blocks again
        (None: at its place in their row, ``_arrange``)."""
        window_map = getattr(self, "window_map", None)
        if window_map is None or not _alive(window_map):
            return
        if page is not None:
            if window_map.parentWidget() is not page:
                window_map.hide()
                window_map.setMinimumWidth(0)
                window_map.setParent(page)
        elif self.splitter.indexOf(window_map) < 0:
            window_map.hide()
            self.splitter.addWidget(window_map)
            self._arrange()

    def _fit_map(self) -> bool:
        """The map shown among the blocks when the user shows it and the window holds it beside a column
        (core/modules/panels_window.map_beside_columns); hidden otherwise, the banner saying why (``map_squeezed``).
        Whether it shows."""
        window_map = getattr(self, "window_map", None)
        if window_map is None:
            return False
        if self.splitter.indexOf(window_map) < 0:  # on the page: a tile, as wide as its cells (the board shows it)
            if self.map_squeezed:
                self.map_squeezed = False
                self.board.refresh_banner()
            return False
        frame = self.splitter.width() - self.splitter.contentsRect().width()
        room = self.columns_scroll.viewport().width() - frame - self.splitter.handleWidth()
        shown = self.map_shown and map_beside_columns(room)
        if self.map_squeezed != (self.map_shown and not shown):
            self.map_squeezed = self.map_shown and not shown
            self.board.refresh_banner()  # its note comes and goes with the width of the window
        window_map.setMinimumWidth(MAP_LEAST if shown else 0)
        if window_map.isHidden() == shown:
            window_map.setVisible(shown)
            self._say_map_handles()
        return shown

    def _map_handles(self) -> List[QWidget]:
        """The handles either side of the map while it shows among the blocks: dragged, they size it; double-clicked,
        they give it its automatic width again (``eventFilter``), as « Reset the layout of the window » does."""
        splitter, window_map = self.splitter, getattr(self, "window_map", None)
        if window_map is None or window_map.isHidden() or splitter.indexOf(window_map) < 0:
            return []
        at = splitter.indexOf(window_map)
        shown = [index for index in range(splitter.count()) if not splitter.widget(index).isHidden()]
        before = [index for index in shown if index < at]
        after = [index for index in shown if index > at]
        # The handle of a widget stands before it: that of the map when a block is at its left, that of the next one
        return ([splitter.handle(at)] if before else []) + ([splitter.handle(after[0])] if after else [])

    def _map_automatic(self) -> None:
        """A double click on a handle of the map: the map at its automatic width again, and the blocks either side of
        it at theirs: the widths they were given are dropped, whether a drag of a handle of the map set them with its
        own (``_blocks_moved``) or another gesture did."""
        splitter = self.splitter
        at = splitter.indexOf(self.window_map)
        shown = [index for index in range(splitter.count()) if not splitter.widget(index).isHidden()]
        beside = [index for index in shown if index < at][-1:] + [index for index in shown if index > at][:1]
        names = {splitter.widget(index).name for index in beside if isinstance(splitter.widget(index), _Block)}
        widths = self.adjustments.get("widths", {})
        if names & set(widths):
            self.set_adjustments(dict(self.adjustments, widths={name: width for name, width in widths.items()
                                                                if name not in names}), by_user=True)
        self.set_map_width(None, by_user=True)

    def _say_map_handles(self) -> None:
        """Each handle of the row says what it does: those of the map size it, those between two blocks say nothing
        (a handle goes with the widget after it: another one is beside the map once a block moved)."""
        splitter = self.splitter
        sizing = self._map_handles()
        for index in range(1, splitter.count()):
            handle = splitter.handle(index)
            handle.installEventFilter(self)  # its double click (once: installed again, it is moved first)
            tip = _tr("Drag to size the map. Double-click: its automatic width again") if handle in sizing else ""
            if handle.toolTip() != tip:
                handle.setToolTip(tip)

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
        """``page`` as the panel ``key``, at ``index`` of its panels (last without one); in the block of its duo
        when its mate is here."""
        self.flush_bands()  # what was just set in a band written while every panel is still in its place
        members = [name for name in self.members if name != key]
        at = len(members) if index is None else max(0, min(index, len(members)))
        self._columns[key] = _Column(key, page, self)
        self.members = members[:at] + [key] + members[at:]
        self._current = key
        if hasattr(page, "placer"):  # a panel of the project: its rows tell the board when they are built again
            page.placer = self.board
        self._arrange()
        self.board.decide()
        self.say_bands()

    def take(self, key: str) -> Optional[QWidget]:
        """The page of ``key``, out of the window (the bar of its buttons left before); None when it is not here."""
        column = self._columns.get(key)
        if column is None:
            return None
        self.flush_bands()  # what was just set in a band written while every panel is still in its place
        self.board.forget(key)  # its controls back in its rows before it leaves
        self._columns.pop(key, None)
        block = self.block_of(key, column)
        if block is not None:
            block.hold(*(None if half is column else half for half in (block.upper, block.lower)))
        page = column.release(getattr(self.dock, CONTENTS_NAME, None))
        column.hide()
        column.setParent(None)
        column.deleteLater()
        self.members = [name for name in self.members if name != key]
        if self._current == key:
            self._current = self.members[0] if self.members else None
        if getattr(page, "placer", None) is self.board and page not in self.board.lenders():
            page.placer = None
        configure = getattr(page, "_configure", None)
        if callable(configure):
            configure()  # off the page: its margin beside its rows again, as the dock shows it (ModuleTab)
        self._arrange()
        self.board.decide()
        if not self.members:
            self.kept_notes = []  # no block left to say it: not said again when a panel comes back
        self.say_bands()
        return page

    def open(self, key: Optional[str]) -> None:
        """``key`` the one asked for last, its block scrolled to when the blocks scroll across."""
        if key in self._columns:
            self._current = key
            block = self.block_of(key)
            if block is not None:
                self.show_block(block)

    def show_block(self, block: "_Block") -> None:
        """``block`` in view among the others, once they are laid out (moved, sized: the widths given first)."""
        self._shown_block = block.name
        self._show_timer.start()

    def _show_block_now(self) -> None:
        block = self._blocks.get(self._shown_block)
        if block is not None and _alive(block):
            self.columns_scroll.ensureWidgetVisible(block, 0, 0)

    def current(self) -> Optional[str]:
        return self._current

    def page(self, key: str) -> Optional[QWidget]:
        column = self._columns.get(key)
        return column.page if column is not None else None

    def box_layout(self, key: str) -> Any:
        """The half of ``key``: its line, its page, then the bar of its buttons."""
        column = self._columns.get(key)
        return column.layout() if column is not None else None

    def column(self, key: str) -> Optional[_Column]:
        return self._columns.get(key)

    def block_of(self, key: str, column: Optional[_Column] = None) -> Optional[_Block]:
        """The block that holds the panel ``key``."""
        column = column or self._columns.get(key)
        return next((block for block in self._blocks.values()
                     if column is not None and column in (block.upper, block.lower)), None)

    @staticmethod
    def title_of(key: str) -> str:
        section = REGISTRY.get(key)
        return section.title if section is not None else key

    def named(self, key: str, title: str) -> Tuple[str, str]:
        """``(who, name)`` of the panel ``key`` (its ``title``) as the band of a block of the panels window names it
        (PanelCriteria._namer): its block, as its title says it (the panel above of a duo), one name for both panels
        of a duo; a panel of the dock by its title, « (dock) » after it when a block of the window has that name: never
        taken for that block (« Sites, Sites »). ``who`` tells two blocks of the same name apart."""
        block = self.block_of(key)
        keys = block.keys() if block is not None else []
        if keys:
            return keys[0], self.title_of(keys[0])
        if title and any(other.keys() and title == self.title_of(other.keys()[0]) for other in self._blocks.values()):
            return key, _filled(_tr("{panel} (dock)"), "{panel} (dock)", panel=title)
        return key, title

    def retitle(self, key: Optional[str] = None) -> None:
        for block in self._blocks.values():
            if key is None or key in block.keys():
                block.retitle()
        self.board.retitle()

    def set_order(self, order: Sequence[str]) -> None:
        """Its panels in that order (a layout read): the blocks keep that of the tabs of the dock, or the one the user
        gave them."""
        wanted = [key for key in order if key in self._columns] + [key for key in self.members if key not in order]
        changed = wanted != self.members
        self.members = wanted
        if changed:
            self._arrange()
            self.board.decide()

    # --- its blocks ---------------------------------------------------------------------

    def _pairs(self) -> List[Tuple[str, str]]:
        """``(upper, lower)`` of each block, in their order (core/modules/panels_window.blocks): the panels of each
        stack in the order of the rails of the dock, its duos; the order the user gave the blocks first."""
        sections = getattr(self.dock, "_fm_sections", None)
        stacks = []
        for name, stack in (("top_rail", "top"), ("bottom_rail", "bottom")):
            rail = getattr(sections, name, None)
            try:
                stacks.append(list(rail.sections()) if callable(getattr(rail, "sections", None))
                              else list(REGISTRY.keys(stack=stack, custom=True)))
            except RuntimeError:  # the rail went with the dock
                stacks.append(list(REGISTRY.keys(stack=stack, custom=True)))
        mates = getattr(sections, "_mates", None)
        return blocks(self.members, stacks[0], stacks[1], mates if isinstance(mates, dict) else {},
                      self.adjustments.get("blocks", ()))

    def panel_order(self) -> List[str]:
        """Its panels block after block from the left, the upper one of a duo first: the order of its page."""
        keys = [key for name in self.block_names() for key in self._blocks[name].keys() if key in self.members]
        return keys + [key for key in self.members if key not in keys]

    def block_names(self) -> List[str]:
        """The blocks, from the left."""
        names = []
        for index in range(self.splitter.count()):
            widget = self.splitter.widget(index)
            if isinstance(widget, _Block) and self._blocks.get(widget.name) is widget:
                names.append(widget.name)
        return names

    def _arrange(self) -> None:
        """A block for each duo of the window and for each panel alone, in their order: the halves go where their
        duo puts them now, a block without a panel goes."""
        if self._arranging:
            return
        self._arranging = True
        try:
            coming = {block_key(pair): pair for pair in self._pairs()}
            for name, block in list(self._blocks.items()):
                if coming.get(name) != block.pair():  # it goes, or holds another duo: its band says another relation
                    block.band.flush()  # what was just set there written first (the panels after)
            pairs = self._pairs()
            names = [block_key(pair) for pair in pairs]
            if self.moving is not None and self.moving.name not in names:
                self.end_block_move(False)
            for block in self._blocks.values():
                block.empty()  # first: a half moves from one block to another without being in two layouts
            for name, (upper, lower) in zip(names, pairs):
                block = self._blocks.get(name)
                if block is None:
                    block = self._blocks[name] = _Block(name, self)
                block.hold(self._columns.get(upper) if upper else None, self._columns.get(lower) if lower else None)
            for name in [name for name in self._blocks if name not in names]:
                block = self._blocks.pop(name)
                block.hide()
                block.setParent(None)
                block.deleteLater()
            # The map at its place among them, shown or not (``_fit_map``): hidden, the blocks join. Not while it
            # is a tile of the page (``seat_map``).
            on_page = self.splitter.indexOf(self.window_map) < 0
            row = [name for name in with_map(names, self.adjustments.get("blocks", ())) if name != MAP or not on_page]
            for index, name in enumerate(row):
                widget = self.window_map if name == MAP else self._blocks[name]
                if self.splitter.indexOf(widget) != index:
                    self.splitter.insertWidget(index, widget)
                self.splitter.setCollapsible(index, False)
                if widget is not self.window_map:
                    widget.show()
        finally:
            self._arranging = False
        self._say_map_handles()
        self._fit_blocks()
        self.fit_soon()  # again once the layouts have taken what the halves show
        # On the page: the panels in the order of the blocks, the band of a duo made or undone in its head of now
        self.board.sync()

    def fit_soon(self) -> None:
        self._fit_timer.start()

    def _fit_blocks(self) -> None:
        """Each block as wide as what it shows asks, or as the user set it, never narrower than its panels need; what
        is left of the window shared among the automatic ones, the map among them as wide as the room gives it. Wider
        than the window, the row scrolls across (core/modules/panels_window.block_widths, map_split). In a duo, the
        half above as high as it needs."""
        self._fit_map()
        names = self.block_names()
        if not names:
            self.splitter.setMinimumWidth(0)
            return
        for name in names:
            self._blocks[name].fit_heights()
        sizes, handles, frame, map_width = self._block_sizes(self.adjustments.get("widths", {}))
        given = dict(zip(names, sizes))
        widths = [map_width if widget is self.window_map else given.get(getattr(widget, "name", None), 0)
                  for widget in map(self.splitter.widget, range(self.splitter.count()))]
        self.splitter.setMinimumWidth(sum(sizes) + map_width + handles + frame)
        if self._shown_sizes(self.splitter.sizes()) != self._shown_sizes(widths):
            self.splitter.setSizes(widths)
        self._fitted = self.splitter.sizes()

    def _shown_sizes(self, sizes: Sequence[int]) -> List[int]:
        """``sizes`` of the widgets of the row that show: the map hidden among them has none."""
        return [size for index, size in enumerate(sizes) if index < self.splitter.count()
                and not self.splitter.widget(index).isHidden()]

    def _block_sizes(self, widths: Dict[str, int]) -> Tuple[List[int], int, int, int]:
        """The width of each block with the widths set ``widths`` (core/modules/panels_window.block_widths), the
        handles and the frame of the splitter between and around them, and the width of the map among them (0 when it
        does not show): half the room, or as the user set it, never so wide that the blocks lack what they need
        (``map_split``)."""
        names = self.block_names()
        found = [self._blocks[name] for name in names]
        # The splitter lays them out in its contents: a frame the style gives it (6 px each side in QGIS 4.4) is not
        # theirs, else it took that much from the widths given
        frame = self.splitter.width() - self.splitter.contentsRect().width()
        shown = self.map_in_row() and bool(found)
        handles = self.splitter.handleWidth() * max(0, len(found) - 1 + int(shown))
        room = self.columns_scroll.viewport().width() - handles - frame
        least = [self._least(block) for block in found]
        map_width = 0
        if shown:
            map_width, room = map_split(room, self.map_width, round(room * MAP_SHARE), sum(least))
        return (block_widths([block.want() for block in found], room, [widths.get(name) for name in names], least),
                handles, frame, map_width)

    def _least(self, block: _Block) -> int:
        """The narrowest ``block`` shows: what its widgets need."""
        return max(block.minimumSizeHint().width(), block.minimumWidth())

    def _blocks_moved(self, _pos: int, index: int) -> None:
        """The user moved the handle between two blocks, or between a block and the map: both keep the widths he gave
        them, the handle stays where he let it go (kept with the window, not a step of the layout). Not the others,
        whose widths the room gives them: they still fill the window. On a smaller screen the widths set give way too
        (block_widths); the map is never wider than leaves the blocks what they need (``map_split``): held there."""
        sizes = self.splitter.sizes()
        if not 0 < index < len(sizes) or sizes == self._fitted:  # clicked, not dragged: nothing set
            return
        # The widget before the handle: the one that shows (the map hidden in its place has no handle of its own)
        before = next((at for at in range(index - 1, -1, -1) if not self.splitter.widget(at).isHidden()), None)
        given, map_width, moved_by = {}, None, {}
        for at in (before, index):
            widget = self.splitter.widget(at) if at is not None else None
            if isinstance(widget, _Block):
                # The splitter lets it go down to what its widgets need: never narrower
                given[widget.name], moved_by[widget.name] = max(sizes[at], self._least(widget)), sizes[at]
            elif widget is self.window_map:
                map_width = sizes[at]
        back = False  # what is kept is not where the handle was let go: the handle goes back to what shows
        if given:
            widths = dict(self.adjustments.get("widths", {}), **given)
            self.adjustments = clean_adjustments(dict(self.adjustments, widths=widths))
            back = any(self.adjustments.get("widths", {}).get(name) != width for name, width in moved_by.items())
            self.adjusted.emit()
        if map_width is not None:
            self.map_width = clean_map({"width": map_width}).get("width")
            shown = self._block_sizes(self.adjustments.get("widths", {}))[3]
            if shown != map_width:
                # Wider than the blocks leave it: kept as it shows
                self.map_width = clean_map({"width": shown}).get("width")
                back = True
            self.map_chosen.emit()
        if back:
            self._fit_blocks()

    def _row(self) -> List[str]:
        """The blocks from the left, the map at its place among them while it shows (core/modules/panels_window
        .with_map): what a block is moved among."""
        names = self.block_names()
        return with_map(names, self.adjustments.get("blocks", ())) if self.map_in_row() else names

    def _row_widgets(self) -> List[QWidget]:
        return [self.window_map if name == MAP else self._blocks[name] for name in self._row()]

    def move_block(self, block: _Block, step: int) -> None:
        """``block`` before or after its neighbour (``step``: -1, 1): the map, beside it, is crossed."""
        row = self._row()
        if block.name in row:
            self._put_block(block, row.index(block.name) + step)

    def _put_block(self, block: _Block, index: int) -> None:
        """``block`` at ``index`` among the others of the row (``_row``): on the other side of the map when it crosses
        it. The map hidden, it keeps its place after as many blocks as before."""
        names, kept = self.block_names(), self.adjustments.get("blocks", ())
        row = self._row()
        order = moved(row, block.name, index)
        if order == row:
            return
        if MAP not in order and MAP in kept:
            cut = map_cut(names, kept)
            order = [*order[:cut], MAP, *order[cut:]]
        elif MAP in order and MAP not in kept and order.index(MAP) == map_cut(names):
            order.remove(MAP)  # moved on one side of it: the map stays where it stands by itself, nothing to keep
        # The blocks of the panels in the dock keep their places among the others: back, they find them
        order = kept_order(order, kept)
        focused = block.header.hasFocus()
        self.set_adjustments(dict(self.adjustments, blocks=order), by_user=True)
        if _alive(block):
            if focused:
                block.header.setFocus()
            self.show_block(block)

    def widen_block(self, block: _Block, step: int) -> None:
        """``block`` wider or narrower by ``step`` pixels, as the user set it from then on. Nothing where that would
        change nothing shown (its menu greys it; its keys too): no width set that shows later, unasked."""
        if not self.widens(block, step):
            return
        widths = dict(self.adjustments.get("widths", {}), **{block.name: self._stepped(block, step)})
        self.set_adjustments(dict(self.adjustments, widths=widths), by_user=True)
        if _alive(block):
            self.show_block(block)

    def _stepped(self, block: _Block, step: int) -> int:
        """The width ``block`` is set to ``step`` pixels wider or narrower: from the width the layout gives it now (what
        is shown may be a few pixels less, steps never drift), as it was set or as it gave way on a smaller screen."""
        names = self.block_names()
        base = (self._block_sizes(self.adjustments.get("widths", {}))[0][names.index(block.name)]
                if block.name in names else block.width())
        return block_width(max(max(base, block.minimumSizeHint().width()) + step, self._least(block)))

    def widens(self, block: _Block, step: int) -> bool:
        """« Wider » or « Narrower » would change what is shown: not for a block alone, that the window fills, nor
        where the room gives the blocks the same widths all the same."""
        widths = dict(self.adjustments.get("widths", {}))
        before = self._block_sizes(widths)[0]
        widths[block.name] = self._stepped(block, step)
        return self._block_sizes(widths)[0] != before

    def automatic_width(self, block: _Block) -> None:
        widths = {name: width for name, width in self.adjustments.get("widths", {}).items() if name != block.name}
        self.set_adjustments(dict(self.adjustments, widths=widths), by_user=True)

    def bring_back(self, block: _Block) -> None:
        """The button of a block: its panels back to the dock together (SectionPanels.back_from_window)."""
        if block.keys():
            self.back_asked.emit(list(block.keys()))

    def bring_back_panel(self, key: str) -> None:
        """The button of the head of a panel on the page: its block back to the dock, its duo with it."""
        block = self.block_of(key)
        if block is not None:
            self.bring_back(block)

    def back_button(self, parent: QWidget) -> QWidget:
        """A button « Bring back to the dock » as that of a block, for the head of a panel on the page."""
        return _Button(_Button.BACK, self.dock, _tr("Bring back to the dock"), parent)

    def band_hosts(self) -> Dict[str, _Block]:
        """``{panel: block}``: the panel whose head holds the band of each block on the page: the lower one of a duo,
        the one that filters, as the band stands above it in the block; the panel alone."""
        return {block.keys()[-1]: block for block in self._blocks.values() if _alive(block) and block.keys()}

    def holds_block(self, block: Any) -> bool:
        return any(block is found for found in self._blocks.values())

    def seat_pencils(self) -> None:
        """The pencil of each panel where its block shows it: on the line of its half in a duo, on the title of its
        block alone (they were in the heads of the page)."""
        for block in self._blocks.values():
            for column in (block.upper, block.lower):
                if column is not None and _alive(column):
                    column.seat_pencil(None if column.place else block.tools)

    def begin_block_move(self, block: _Block) -> bool:
        """``block`` dragged by its title: a line shows where it lands among the others, on either side of the map.
        Escape cancels."""
        row = self._row()
        if self.moving is not None or len(row) < 2 or block.name not in row:
            return False
        self.moving = block
        self._moving_to = row.index(block.name)
        self._mark(block, True)
        block.header.setCursor(Qt.CursorShape.ClosedHandCursor)
        self._drop_line = QRubberBand(QRubberBand.Shape.Line, self.columns_scroll.viewport())
        self._escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._escape.setContext(Qt.ShortcutContext.WindowShortcut)
        self._escape.activated.connect(lambda: self.end_block_move(False))
        return True

    def follow_block(self, point: QPoint) -> None:
        """The pointer at ``point`` (of the screen): the block lands before the first one whose middle is at its right,
        the map counted as one (beyond its middle, the block crosses it); the line shows where (hidden where it is
        already)."""
        block, line = self.moving, self._drop_line
        if block is None or line is None:
            return
        row = self._row()
        others = [widget for widget in self._row_widgets() if widget is not block]
        x = self.splitter.mapFromGlobal(point).x()
        self._moving_to = sum(1 for other in others if other.geometry().center().x() < x)
        if block.name not in row or self._moving_to == row.index(block.name) or not others:
            line.hide()
            return
        half = self.splitter.handleWidth() // 2
        edge = (others[self._moving_to].geometry().left() - half if self._moving_to < len(others)
                else others[-1].geometry().right() + half + 1)
        viewport = self.columns_scroll.viewport()
        x = self.splitter.mapTo(viewport, QPoint(edge, 0)).x()
        line.setGeometry(QRect(x - 2, 0, 4, viewport.height()))
        line.show()
        line.raise_()
        self.columns_scroll.ensureVisible(self.splitter.mapFromGlobal(point).x(), 0, 40, 0)

    def end_block_move(self, keep: bool) -> None:
        """The block let go: at the place the line showed (``keep``), or where it was (Escape, the blocks changed)."""
        block, self.moving = self.moving, None
        line, self._drop_line = self._drop_line, None
        escape, self._escape = self._escape, None
        if line is not None and _alive(line):
            line.hide()
            line.deleteLater()
        if escape is not None:
            escape.setEnabled(False)
            escape.deleteLater()
        if block is None or not _alive(block):
            return
        self._mark(block, False)
        block.header.setCursor(Qt.CursorShape.OpenHandCursor)
        if keep:
            self._put_block(block, self._moving_to)

    @staticmethod
    def _mark(widget: QWidget, moving: bool) -> None:
        widget.setProperty("fm_moving", moving)  # mockup.qss: the block dragged, outlined
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def block_menu(self, block: _Block, place: Any) -> None:
        try:
            menu = self.menu_of(block)
            menu.aboutToHide.connect(menu.deleteLater)
            from ..widgets.bubble_menu import CURSOR, bubble
            bubble(menu, CURSOR)  # the bubble of the menus of FilterMate, as those of its tiles (Zones._popup)
            menu.popup(place)
        except RuntimeError:
            pass

    def _still(self, block: _Block) -> bool:
        """``block`` is still a block of the window: its menu, open, may outlive it (a duo made or undone)."""
        return _alive(block) and self._blocks.get(block.name) is block

    def menu_of(self, block: _Block) -> QMenu:
        """The "⋯" of a block: move it, its width, back to the dock, the layout of the window automatic again; then the
        menu of the chip of each of its panels (SectionPanels.build_menu)."""
        menu = QMenu(self.board)  # the parent of the menus of its tiles
        menu.setObjectName("menu_panels_window_block")
        row = self._row()  # the map among them: a block beside it moves across it
        index = row.index(block.name) if block.name in row else 0
        entries = (("move_left", _tr("Move left"), "Alt+Left", index > 0, lambda: self.move_block(block, -1)),
                   ("move_right", _tr("Move right"), "Alt+Right", index < len(row) - 1,
                    lambda: self.move_block(block, 1)),
                   ("wider", _tr("Wider"), "Alt+Shift+Right", self.widens(block, BLOCK_STEP),
                    lambda: self.widen_block(block, BLOCK_STEP)),
                   ("narrower", _tr("Narrower"), "Alt+Shift+Left", self.widens(block, -BLOCK_STEP),
                    lambda: self.widen_block(block, -BLOCK_STEP)),
                   ("automatic_width", _tr("Automatic width"), "", block.name in self.adjustments.get("widths", {}),
                    lambda: self.automatic_width(block)))
        for name, text, keys, able, run in entries:
            action = menu.addAction(text)
            action.setObjectName("action_panels_window_" + name)
            if keys:
                action.setShortcut(QKeySequence(keys))  # said in the menu: they act on its title with the focus
            action.setEnabled(able)
            action.triggered.connect(lambda _checked=False, act=run: act() if self._still(block) else None)
        menu.addSeparator()
        back = menu.addAction(_tr("Bring back to the dock"))
        back.setObjectName("action_panels_window_back")
        back.triggered.connect(lambda _checked=False: self.bring_back(block) if self._still(block) else None)
        reset = menu.addAction(_tr("Reset the layout of the window"))
        reset.setObjectName("action_panels_window_reset_layout")
        reset.setEnabled(self.is_set())
        reset.triggered.connect(lambda _checked=False: self.board.reset_layout())
        builder = self.menu_builder
        for key in block.keys() if callable(builder) else ():
            try:
                chip = builder(key, menu)
            except Exception:  # noqa: BLE001 - the menu of the chip is not needed for the rest
                logger.debug("The menu of panel %s was not built", key, exc_info=True)
                chip = None
            if chip is not None and chip.actions():
                chip.setTitle(self.title_of(key))
                if menu.actions() and not menu.actions()[-1].isSeparator():
                    menu.addSeparator()
                menu.addMenu(chip)
        return menu

    # --- the band of each block ---------------------------------------------------------

    def _criteria(self) -> Any:
        """What the band of the dock reads (ui/controllers/panel_criteria.py); None while no controller of panels is
        there (the plugin starts, or ends)."""
        view = getattr(getattr(self.dock, "_fm_modules", None), "_view", None)
        return getattr(view, "criteria", None)

    def follow_panels(self) -> None:
        """The panels changed (ModulesController._sync: a duo made or undone, their order): the blocks follow them
        once the change is over, not at the next saying of the bands (none during a pass)."""
        self._follow_timer.start()
        self.relations.changed()  # its map too, when it shows

    def _follow_now(self) -> None:
        if self._blocks and self._blocks_behind():
            self._arrange()
            self.say_bands()  # those of the blocks made, at once

    def _blocks_behind(self) -> bool:
        """The blocks are not those of the duos and the order of now."""
        pairs = self._pairs()
        return [block_key(pair) for pair in pairs] != self.block_names() or any(
            self._blocks[block_key(pair)].pair() != pair for pair in pairs)

    def bands(self) -> List[Tuple[List[str], Any]]:
        """``(its panels, its band)`` of each block, that the dock says and sets as its own (DuoView.say_bands): none
        while the window is hidden or minimized, nothing is read for them then. A duo made or undone in the dock
        meanwhile: the blocks follow it first."""
        if not self._blocks or not self.isVisible() or self.isMinimized() or self.tab() == RELATIONS:
            return []
        if self._blocks_behind():
            self._arrange()
        return [(self._blocks[name].keys(), self._blocks[name].band) for name in self.block_names()]

    def say_bands(self) -> None:
        """Its bands said before the next reading of the dock: a block made or undone, the window shown. Once, after
        the panels that come or go together (all to the window, all back to the dock)."""
        self._say_timer.start()

    def bands_told(self) -> None:
        """The dock just said the band of each block (``DuoView.say_bands``): each one shows it or not
        (``_Block.follow_band``), the heads of the page name the blocks that filtered their layers, and the banner
        says once what those layers keep: a sentence for all the blocks that would say the same."""
        kept: List[str] = []
        for name in self.block_names():
            block = self._blocks[name]
            block.follow_band()
            if block.kept:
                kept.append(block.kept)
        kept = list(dict.fromkeys(kept))
        self.board.say_heads()
        if kept != self.kept_notes:
            self.kept_notes = kept
            self.board.say_soon()

    def _say_bands_now(self) -> None:
        say = getattr(getattr(self.dock, "_fm_modules", None), "say_window_bands", None)
        if say is not None:  # none while the plugin starts, or ends
            say()

    def flush_bands(self) -> None:
        """What was just set in the band of each block (a distance, written once its arrows are let go) written now:
        before a Filter, wherever it is asked from (ModulesController.act, the banner of the window)."""
        for block in list(self._blocks.values()):
            if _alive(block):
                block.band.flush()

    def drop_criterion(self, key: str, widget: str) -> None:
        """The cross of a criterion in a band: its widget chooses nothing (PanelCriteria.drop)."""
        criteria = self._criteria()
        if criteria is not None:
            criteria.drop(key, widget)

    def clear_criteria(self, keys: Sequence[str]) -> None:
        """« Clear » of the band of a block: every choice of its panels taken back, those of the others kept."""
        criteria = self._criteria()
        if criteria is not None and keys:
            criteria.clear(keys[0], among=keys)

    def unfilter_block(self, block: _Block, layer_id: Optional[str] = None) -> None:
        """« Unfilter » of the band of ``block`` (``layer_id``: the cross of one of its layers): its layers lose their
        filter (PanelCriteria.take, its panels alone). When another block, or a panel of the dock, filters one of
        them too, asked once first: that filter removed too, or only what this block filtered (decided on
        20/12/2026); when this block filtered none of them itself, whether to remove that filter. One step of Undo
        either way. Nothing while a panel works: no question then; a panel that set to work while it was open has the
        answer wait, said."""
        criteria = self._criteria()
        if criteria is None or not self._still(block) or criteria.is_busy():
            return
        layers, found, own = criteria.shared(block.keys(), layer_id)  # for the question
        if not layers:
            return
        kept: List[str] = []
        if found:
            asked = self._ask_unfilter(block, found, not own)
            if asked is None or not self._still(block):
                return  # cancelled, or the block went while the question was open
            if criteria.is_busy():
                from ...infrastructure.feedback import show_warning
                show_warning(QCoreApplication.translate("Modules", "Wait for filtering to finish."))
                return
            # Read again: the layers may have changed while the question was open
            layers, found, own = criteria.shared(block.keys(), layer_id)
            kept = [one.layer_id for one in found] if asked else []
        criteria.take(block.keys(), layers, kept)

    def _ask_unfilter(self, block: _Block, found: Sequence[Any], theirs: bool) -> Optional[bool]:
        """Whether « Unfilter » of ``block`` keeps the filter of the other blocks on its layers (``found``: each layer
        another block filters too, PanelCriteria.Shared): True to keep it (the default), False to remove it too, None
        when the question is cancelled. ``theirs``: the block filtered none of its layers itself, keeping would do
        nothing: asked only whether to remove that filter (the default), False then. The names as they are, in plain
        text, an « & » in them no shortcut key; two blocks of the same name are two."""
        others = list(dict.fromkeys(other for one in found for other in one.others))
        other = others[0][1] if len(others) == 1 else ""
        name = self.title_of(block.keys()[0]) if block.keys() else block.name
        layers = ", ".join(one.name for one in found)
        listed = ", ".join(named for _who, named in others)
        box = QMessageBox(self)
        box.setObjectName("messageBox_panels_window_unfilter")
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(_tr("Unfilter"))
        box.setTextFormat(Qt.TextFormat.PlainText)  # the names of the panels and of the layers, as they are
        keep = None
        if theirs and other:
            box.setText(_filled(_tr("“{other}” filters {layers}."), "“{other}” filters {layers}.", other=other,
                                layers=layers))
            box.setInformativeText(_plain(_tr("Remove its filter?")))
            remove = box.addButton(_filled(_tr("Remove the filter of “{other}”"), "Remove the filter of “{other}”",
                                           other=_mnemonic_free(other)), QMessageBox.ButtonRole.DestructiveRole)
        elif theirs:
            box.setText(_filled(_tr("Other blocks filter {layers}: {others}."),
                                "Other blocks filter {layers}: {others}.", layers=layers, others=listed))
            box.setInformativeText(_plain(_tr("Remove their filters?")))
            remove = box.addButton(_tr("Remove their filters"), QMessageBox.ButtonRole.DestructiveRole)
        elif other:
            box.setText(_filled(_tr("“{other}” filters {layers} too."), "“{other}” filters {layers} too.", other=other,
                                layers=layers))
            box.setInformativeText(_plain(_filled(_tr("Remove its filter too, or only what “{block}” filtered?"),
                                                  "Remove its filter too, or only what “{block}” filtered?",
                                                  block=name)))
            remove = box.addButton(_tr("Remove it too"), QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton(_filled(_tr("Keep the filter of “{other}”"), "Keep the filter of “{other}”",
                                         other=_mnemonic_free(other)), QMessageBox.ButtonRole.AcceptRole)
        else:
            box.setText(_filled(_tr("Other blocks filter {layers} too: {others}."),
                                "Other blocks filter {layers} too: {others}.", layers=layers, others=listed))
            box.setInformativeText(_plain(_filled(_tr("Remove their filters too, or only what “{block}” filtered?"),
                                                  "Remove their filters too, or only what “{block}” filtered?",
                                                  block=name)))
            remove = box.addButton(_tr("Remove them too"), QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton(_tr("Keep their filters"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(keep if keep is not None else remove)
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked is remove:
            return False
        return True if keep is not None and clicked is keep else None

    # --- the widths of the columns of before -------------------------------------------

    def sizes(self) -> List[int]:
        """The width of the block of each panel, in the order of ``members``."""
        out = []
        for key in self.members:
            block = self.block_of(key)
            out.append(block.width() if block is not None else 0)
        return out if self.members else []

    def set_sizes(self, sizes: Sequence[int]) -> bool:
        """The widths of the columns of a layout of before the blocks: the blocks take theirs from what they show and
        from what the user set of them (``adjustments``). False when they do not fit the panels."""
        if len(sizes) != len(self.members) or not self.members or sum(sizes) <= 0:
            return False
        self._fit_blocks()
        return True

    def share(self) -> None:
        """Every block at its width again (``_fit_blocks``)."""
        self._fit_blocks()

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
        self.full_button.setAccessibleName(self.full_button.toolTip())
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

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self._seen()  # first: the margins back in the heads before the page is fitted again
        if self.board.active and self.tab() == DASHBOARD:
            self.board.shown()  # its figures and charts are in view: those that waited are read
        self.say_bands()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._say_full_screen()
            if not self.isMinimized():
                self.say_bands()  # nothing was read for them while it was minimized
            self._seen()
        elif event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.end_block_move(False)  # its button let go elsewhere (Alt+Tab, a dialog): where it was
            self.board.end_gesture(False)

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().hideEvent(event)
        self.end_block_move(False)
        self.board.end_gesture(False)
        self._seen()

    def _seen(self) -> None:
        """Its panels came into view or left it (the window shown, hidden, minimized or set back, the map of the
        relations over them or not): the margin of a duo with a half here stands where it shows, in the half of the
        dock while this one is out of view (``ModuleTab.margin_room``, PanelActions.holder); at once, not at the next
        turn of the status, which waits for an operation to end. Once, after the events that come together (a window
        shown is also set back). Started once: a window set back from minimized is shown first, its margins placed
        before the page is fitted again (``board.shown``); started again by the change of its state, they would be
        placed after it."""
        if not self._view_timer.isActive():
            self._view_timer.start()

    def _seen_now(self) -> None:
        seen = getattr(getattr(self.dock, "_fm_modules", None), "view_changed", None)
        if seen is None:  # none while the plugin starts, or ends
            return
        try:
            seen()
        except RuntimeError:  # a slot run later: a panel on its way out, with the plugin
            logger.debug("The margins were not placed again", exc_info=True)
        except Exception:  # noqa: BLE001 - a slot run later: placed at the next change of the panels
            logger.warning("The margins of the panels were not placed again", exc_info=True)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is getattr(self, "bar", None):
            if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
                self._fit_notes()
        elif event.type() == QEvent.Type.Resize:
            if watched is self.columns_scroll.viewport():
                self._fit_blocks()  # the room the blocks and the map share
        elif event.type() == QEvent.Type.MouseButtonDblClick and watched in self._map_handles():
            self._map_automatic()
            return True
        return False

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        # Only the keys no widget of a panel took: Escape in a field, or ending a layout session, stays theirs. The
        # map lets its Escape go on to here (ui/layout/window_map.py).
        if event.key() == Qt.Key.Key_Escape and self.board.editing:
            self.board.set_editing(False)  # as « Done »: what was set is kept
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.leave_full_screen()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().closeEvent(event)
        self.end_block_move(False)
        self.window_map.release()  # its canvas is made again when the window shows with the map
        # Its close button, Alt+F4: the window system asks, the event is spontaneous. Not so when the application
        # closes every window (QApplication.closeAllWindows, as QGIS quits): the user may still cancel its quitting.
        if event.spontaneous():
            self.closed_by_user.emit()
        else:
            self.closed_by_application.emit()
