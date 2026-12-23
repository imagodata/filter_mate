# -*- coding: utf-8 -*-
"""The margin of the upper panel of a duo: what can be done on the map with its choice, as the margin of EXPLORING.

Buttons of actions only (zoom, choose, flash, follow, draw, write to a layer): none turns a widget on, a widget that
chooses nothing filters nothing. Which of them a panel shows goes by what its layers are (``set_tools``): features are
flashed and chosen on the map, a raster and a point cloud take the pipette, a cloud the place of its section; and by
what the user hid of them (More at the foot, or a right click on a button, ``core/modules/margin_tools.py``). The
first four stand where those of EXPLORING do for a vector layer, Zoom and Follow drawn as there, so that going from
the EXPLORING tab to a panel moves none of them (asked on 21/12/2026). Drawn like the mockup, without a background,
and in view however far the panel is scrolled: the margin is a child of the page, put beside what the page shows;
``room`` keeps its place in the layout. On the page of the panels window, the same margin stands in a row in the head
of its panel, its buttons as small as the others there (``seat``, ui/layout/panels_board.py): lent, never a copy.
Under the name of a head narrower than that row, its buttons go on as many lines as they need (``wrap``), none cut.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QAbstractScrollArea, QBoxLayout, QPushButton, QVBoxLayout, QWidget

FLASH, ZOOM, FOLLOW, PICK, DROP, OBJECT, ALIKE, ZONE, CUT, LAYER, MORE = (
    "flash", "zoom", "follow", "pick", "drop", "object", "alike", "zone", "cut", "layer", "more")
# In the order they stand in, that of ``core/modules/margin_tools.py``: Zoom, Choose where EXPLORING has Select, Flash
# where it has Identify, Follow; then those of the panels alone, and More at the foot as on its rail. Zoom, Flash and
# Follow are drawn as on that rail, More as in its menus (``exploring_tool_choice.icon_name``).
ICONS = {ZOOM: "zoom", PICK: "pick", FLASH: "identify", FOLLOW: "track", DROP: "drop", OBJECT: "outline_object",
         ALIKE: "find_alike", ZONE: "draw_zone", CUT: "cut_place", LAYER: "layer_add", MORE: "more"}
HELD = (FOLLOW, PICK, DROP, OBJECT, ZONE, CUT)  # those that stay pressed
FEATURES = (ZOOM, PICK, FLASH, FOLLOW, ZONE, LAYER)  # of a panel that reads layers with features, or none yet
BUTTON, GAP, ICON = 32, 2, 18
IN_ROW, IN_ROW_ICON = 22, 16  # in the head of a panel on the page: as its pencil and its way back (TITLE_BUTTON)


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class ActionMargin(QWidget):
    asked = pyqtSignal(str, bool)  # the action, and whether its button is pressed now
    shown = pyqtSignal()  # it comes into the panel: its buttons are to be said
    menu_asked = pyqtSignal(str, QPoint)

    def __init__(self, page: Any) -> None:
        super().__init__(page)
        self.setObjectName("widget_module_actions")
        self.setAccessibleName(_tr("Actions on the map"))
        self._page, self._viewport, self._dark = page, None, None
        self._head: Optional[QWidget] = None  # the head it stands in on the page of the panels window (``seat``)
        self._busy = False
        self._wrap: Optional[int] = None  # seated under the name of its head: the width of its lines; None, one line
        self._names: Optional[Tuple[str, ...]] = None
        self.room = QWidget(page)
        self.room.setFixedWidth(BUTTON)
        self.room.hide()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(GAP)
        self.buttons: Dict[str, QPushButton] = {}
        for name in ICONS:
            button = self.buttons[name] = QPushButton(self)
            button.setObjectName("pushButton_module_action_" + name)
            button.setProperty("fm_margin", "true")
            button.setFixedSize(BUTTON, BUTTON)
            button.setIconSize(QSize(ICON, ICON))
            button.setCheckable(name in HELD)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if name == MORE:  # no action on the map: the menu of the margin, under it as that of More of EXPLORING
                button.clicked.connect(lambda _checked=False, at=button: self.menu_asked.emit(
                    MORE, at.mapToGlobal(at.rect().bottomLeft())))
            else:
                button.clicked.connect(lambda checked=False, action=name: self.asked.emit(action, bool(checked)))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda place, action=name, at=button: self.menu_asked.emit(action, at.mapToGlobal(place)))
            column.addWidget(button)
        self.hide()
        self.set_tools(FEATURES)
        page.installEventFilter(self)
        self.room.installEventFilter(self)
        self.refresh_icons()

    def set_shown(self, shown: bool) -> None:
        if shown == self.isHidden():
            self.setVisible(shown)
            self.room.setVisible(shown and self._head is None)
            if shown:
                self.shown.emit()
        self.place()

    def tools(self) -> Tuple[str, ...]:
        return self._names or ()

    def set_tools(self, names: Iterable[str]) -> None:
        """The buttons this panel shows, in the order of the margin; the others take no place. More is under them
        whatever they are: it is where the user brings one back."""
        wanted = tuple(names)
        names = tuple(name for name in ICONS if name in wanted and name != MORE)
        if names == self._names:
            return
        self._names = names
        for name, button in self.buttons.items():
            button.setVisible(name in names or name == MORE)
        self._fit()
        self.place()

    def _fit(self) -> None:
        """As high as its buttons in its column, its room with it; as wide as them in a row, on the lines ``wrap``
        allows."""
        count = len(self._names or ()) + 1  # More too
        layout = self.layout()
        per = self._per_line(count)
        lines = -(-count // per)
        # In a column or on one line: by its layout, as ever. On more lines: each button where its line puts it, the
        # layout of a row wrapping none. Enabled before the size is set: a layout disabled drops the resize, and
        # enabled again it would not lay the buttons out until the next one (More left under the line it was on).
        layout.setEnabled(lines == 1)
        if self._head is None:
            height = count * BUTTON + (count - 1) * GAP
            self.setFixedSize(BUTTON, height)
            self.room.setMinimumHeight(height)
        else:
            self.setFixedSize(per * IN_ROW + (per - 1) * GAP, lines * IN_ROW + (lines - 1) * GAP)
            if self._per_line(count) != per:
                return  # its head, told of the resize, gave it another width (``wrap``): laid out there already
        if lines == 1:
            layout.invalidate()
            layout.activate()
            return
        names = self._names or ()
        shown = [button for name, button in self.buttons.items() if name in names or name == MORE]
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft  # mirrored, as the layout would
        for index, button in enumerate(shown):
            x = (index % per) * (IN_ROW + GAP)
            button.move(self.width() - x - IN_ROW if rtl else x, (index // per) * (IN_ROW + GAP))

    def _per_line(self, count: int) -> int:
        if self._head is None or self._wrap is None:
            return count
        return max(1, min(count, (self._wrap + GAP) // (IN_ROW + GAP)))

    def line_width(self) -> int:
        """How wide its buttons are on one line, in the head of its panel: what its name has to leave them there."""
        count = len(self._names or ()) + 1
        return count * IN_ROW + (count - 1) * GAP

    def wrap(self, wide: Optional[int]) -> None:
        """Seated under the name of its head, its buttons on as many lines of ``wide`` pixels as they need (one
        button a line at the least); None: on one line (beside the name, whose room the head keeps). Each line is a
        row of the page with the gap under it (22 + 2 px): the head measures the height it takes
        (``_PanelHead.need``)."""
        wide = None if wide is None else max(0, int(wide))
        if wide == self._wrap:
            return
        count = len(self._names or ()) + 1
        before = self._per_line(count)
        self._wrap = wide
        if self._per_line(count) != before:
            self._fit()

    def seated(self) -> bool:
        """Whether it stands in the head of its panel on the page of the panels window (``seat``)."""
        return self._head is not None

    def seat(self, head: Optional[QWidget]) -> bool:
        """In a row in ``head``, the head of its panel on the page of the panels window, which gives it its place
        there; or back in its column beside the rows of its panel (None). The same buttons, saying and doing the same,
        smaller in a row; shown or not as it was. Whether it moved."""
        if head is self._head:
            return False
        shown = not self.isHidden()
        self._head = head
        self._wrap = None  # its new head says its width (``wrap``)
        self.setParent(head if head is not None else self._page)
        row = head is not None
        self.layout().setDirection(QBoxLayout.Direction.LeftToRight if row else QBoxLayout.Direction.TopToBottom)
        side, icon = (IN_ROW, IN_ROW_ICON) if row else (BUTTON, ICON)
        for button in self.buttons.values():
            button.setProperty("fm_margin", "head" if row else "true")  # its size in the sheets (mockup.qss)
            button.setFixedSize(side, side)
            button.setIconSize(QSize(icon, icon))
            button.style().unpolish(button)
            button.style().polish(button)
        self._fit()
        self.setVisible(shown)  # Qt hides a widget given another parent
        self.room.setVisible(shown and not row)
        self.place()
        return True

    def set_busy(self, busy: bool) -> None:
        """Greyed while an operation of its panel runs (ModuleTab.set_busy)."""
        self._busy = bool(busy)
        self.setEnabled(not busy)

    def busy(self) -> bool:
        """Whether an operation of its panel runs: a session that froze the margin meanwhile did not see it greyed
        again (it already was), and leaves it greyed when it lets it go (LayoutEditor._release)."""
        return self._busy

    def say(self, name: str, text: str, enabled: bool = True, held: bool = False) -> None:
        """What a button does now, and whether it is pressed."""
        button = self.buttons[name]
        if button.toolTip() != text:
            button.setToolTip(text)
            button.setAccessibleName(text)
        # Its own state, not that of its parent: greyed while a session freezes the margin, it is told all the same
        if button.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled) == enabled:
            button.setEnabled(enabled)
        if button.isChecked() != (held and button.isCheckable()):
            button.setChecked(held)

    def refresh_icons(self) -> None:
        from ..styles.mockup_design import plugin_is_dark, render_icon
        dark = plugin_is_dark(self)
        if dark == self._dark:
            return
        self._dark = dark
        for name, button in self.buttons.items():
            icon = render_icon(ICONS[name], dark)
            if icon is not None:
                button.setIcon(icon)

    # --- beside what the page shows -----------------------------------------------------

    def place(self) -> None:
        if self.isHidden() or self._head is not None:  # in a row in a head: placed by its layout
            return
        viewport, page = self._follow(), self._page
        place = self.room.mapTo(page, QPoint(0, 0))
        top, least = place.y(), place.y()
        if viewport is not None and viewport.height() >= self.height():  # else it scrolls with the page
            top = max(top, -page.y())
        self.move(place.x(), max(least, min(top, least + self.room.height() - self.height())))
        self.raise_()

    def _follow(self) -> Any:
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

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.ParentChange):
            try:
                self.place()
            except RuntimeError:  # the page or its area goes away
                pass
        return False
