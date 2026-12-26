# -*- coding: utf-8 -*-
"""One card for several widgets of a panel: « Choose » and its lists, « In figures » and its numbers.

Each widget stays a row of its own (its settings, its filter, its place); the card borrows its control while the panel
is used, and gives it back when the panel is edited or shown in the zones of the panels window (``ModuleTab``). The
figures stand two or three in a line, anything else takes the width.
"""
from __future__ import annotations

from typing import Any, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt
from qgis.PyQt.QtGui import QContextMenuEvent
from qgis.PyQt.QtWidgets import QGridLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...core.modules import kinds, model
from ...core.modules.widget_types import COMPARE
from ..layout.mockup_layout import fit_group
from .row_card import RowCard, layer_icon, layer_name

TILE = 92  # px: the least a figure and its name take
MOST_TILES = 3
LINE_GAP = 6  # px between two lists


def _unnamed(members: Sequence[Any]) -> str:
    """The title of a card named by a code (``model.card_title``): what the cards of figures of « + » are called,
    and nothing for the others, whose widgets say what they are."""
    if members and all(member.tile for member in members):
        return QCoreApplication.translate("ReadyDuos", "In figures")
    return ""


class Member(NamedTuple):
    row_id: str
    name: str  # "" for a widget that does not show its name
    control: Any
    error: QLabel
    tile: bool  # a figure: several in a line


class FigureGrid(QWidget):
    """The figures of a card: three in one line, or two in each, as its width allows."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cells: List[QWidget] = []
        self._across = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(8)
        self._grid.setVerticalSpacing(4)

    def add(self, cell: QWidget) -> None:
        self._cells.append(cell)
        self._across = 0
        self._arrange()

    def across(self) -> int:
        """How many stand in a line: three figures in one, four in two lines of two."""
        most = MOST_TILES if len(self._cells) % 2 else 2
        return max(1, min(len(self._cells), most, max(1, self.width() // TILE)))

    def _arrange(self) -> None:
        across = self.across()
        if across == self._across:
            return
        self._across = across
        for cell in self._cells:
            self._grid.removeWidget(cell)
        for index, cell in enumerate(self._cells):
            self._grid.addWidget(cell, index // across, index % across, Qt.AlignmentFlag.AlignTop)
        for column in range(MOST_TILES):
            self._grid.setColumnStretch(column, 1 if column < across else 0)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._arrange()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(0, super().minimumSizeHint().height())


class SharedCard(RowCard):
    """Args:
        name: Its title.
        members: The widgets, in their order.
    """

    def __init__(self, name: str, members: Sequence[Member], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.members: Tuple[Member, ...] = tuple(members)
        # What a right click on one of its widgets asks (``SharedCards``): (row id, the card, where the pointer is,
        # None from the keyboard) -> whether a menu was shown
        self.menu_asked: Any = None
        self.setObjectName("groupBox_module_card_" + self.members[0].row_id.replace(".", "_"))
        self.setTitle(name)
        # Without a title, the names of its widgets say what it is to who does not see it
        self.say_name(name or ", ".join(member.name for member in self.members if member.name))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.body = QWidget(self)
        column.addWidget(self.body)
        self._lines = QVBoxLayout(self.body)
        self._lines.setContentsMargins(0, 0, 0, 0)
        self._lines.setSpacing(LINE_GAP)
        self._hold()

    def signature(self) -> Tuple[Any, ...]:
        """What another card of the same widgets would be: the same controls, under the same names."""
        return self.title(), tuple((member.row_id, member.name, id(member.control)) for member in self.members)

    def _hold(self) -> None:
        grid = None
        for member in self.members:
            cell = QWidget(self.body)
            cell.setProperty("fm_card_row", member.row_id)
            lines = QVBoxLayout(cell)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(2)
            named = member.control.set_name(member.name) if hasattr(member.control, "set_name") else False
            if member.name and not named:
                title = QLabel(member.name, cell)
                title.setTextFormat(Qt.TextFormat.PlainText)
                title.setProperty("fm_row_name", True)  # drawn as the title of a group (mockup.qss)
                title.setWordWrap(True)
                lines.addWidget(title)
            lines.addWidget(member.control)
            lines.addWidget(member.error)
            member.control.setVisible(True)
            member.error.setVisible(bool(member.error.text()))
            if not member.tile:
                grid = None
                self._lines.addWidget(cell)
                continue
            if grid is None:
                grid = FigureGrid(self.body)
                self._lines.addWidget(grid)
            grid.add(cell)
        self.line_up()

    def row_at(self, point: Any) -> str:
        """The widget of the card under ``point``, "" on its title or between two of them."""
        child = self.childAt(point)
        while child is not None and child is not self:
            row_id = child.property("fm_card_row")
            if row_id:
                return str(row_id)
            child = child.parentWidget()
        return ""

    def contextMenuEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        """A right click on one of its widgets that the widget did not take: the menu of that widget, as on a card of
        its own (26/12/2026, « Ask the agent about … »: the card of each is hidden while this one holds them)."""
        row_id = self.row_at(event.pos())
        by_key = event.reason() == QContextMenuEvent.Reason.Keyboard
        try:
            shown = bool(row_id and callable(self.menu_asked)
                         and self.menu_asked(row_id, self, None if by_key else event.globalPos()))
        except Exception:  # noqa: BLE001 - a menu that cannot open leaves the click to Qt
            shown = False
        if shown:
            event.accept()
        else:
            super().contextMenuEvent(event)

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self.line_up()  # in the font they are shown with

    def line_up(self) -> None:
        """The names at the left of the lists of the card, one as wide as the other: the lists start together."""
        lists = [member.control for member in self.members if hasattr(member.control, "name_width")]
        width = max((control.name_width() for control in lists), default=0)
        for control in lists:
            control.set_name_width(width)

    def give_back(self) -> Tuple[Member, ...]:
        """The widgets, that show their name by themselves no more; the caller puts them back in their own cards."""
        for member in self.members:
            if hasattr(member.control, "set_name"):
                member.control.set_name("")
            if hasattr(member.control, "set_name_width"):
                member.control.set_name_width(0)
        return self.members

    def fold(self, folded: bool) -> None:
        self.body.setVisible(not folded)
        if hasattr(self, "setCollapsed") and self.isCollapsed() != folded:
            self.blockSignals(True)
            self.setCollapsed(folded)
            self.blockSignals(False)
            self._say_arrow()


class SharedCards:
    """The shared cards of a panel (``ModuleTab``): its widgets joined while it is used, each in a card of its own
    while it is edited (its settings, its tools, its place) or shown in the zones of the panels window.

    The cards of the members stay children of the panel, hidden and out of its column. Asked again, nothing moves: a
    widget with the keyboard keeps it.
    """

    def __init__(self, tab: Any) -> None:
        self._tab = tab
        self._cards: List[SharedCard] = []

    def cards(self) -> List[SharedCard]:
        return list(self._cards)

    def _ask_menu(self, row_id: str, card: Any, place: Any) -> bool:
        """The menu of a widget of a shared card, out of a session: the one a card of its own would open
        (``LayoutEditor.ask_menu``). False in a dock that edits no layout."""
        ask = getattr(getattr(self._tab, "_layout_editor", None), "ask_menu", None)
        return bool(callable(ask) and ask(row_id, card, place))

    def of(self, row_id: str) -> Optional[SharedCard]:
        """The card that holds the widget ``row_id`` now."""
        return next((card for card in self._cards if any(member.row_id == row_id for member in card.members)), None)

    def rows_of(self, card: Any) -> List[str]:
        return [member.row_id for member in card.members] if card in self._cards else []

    # --- joined ------------------------------------------------------------------------

    def join(self) -> bool:
        """The widgets that name the same card, one after the other in the column, in one card. True when the column
        changed."""
        wanted = self._wanted()
        kept = {card.signature(): card for card in self._cards}
        signatures = [(name, tuple((member.row_id, member.name, id(member.control)) for member in members))
                      for name, members in wanted]
        changed = self.part([card for signature, card in kept.items() if signature not in signatures])
        for signature, (name, members) in zip(signatures, wanted):
            card = kept.get(signature)
            if card is None:
                card = SharedCard(name, members, self._tab.values)
                card.menu_asked = self._ask_menu
                if hasattr(card, "collapsedStateChanged"):
                    card.collapsedStateChanged.connect(
                        lambda folded, key=members[0].row_id: self._tab._collapsed(key, folded))
                self._cards.append(card)
            changed = self._place(card) or changed
            self._style(card)
        return changed

    def _wanted(self) -> List[Tuple[str, List[Member]]]:
        """What is joined: the widgets of this panel shown in its column, each with its control, without a button."""
        tab = self._tab
        rows = []
        holders = {view[3]: row_id for row_id, view in tab._views.items()}
        column = [tab._values.itemAt(index).widget() for index in range(tab._values.count())]
        for widget in column:
            if widget is None:
                continue
            ids = self.rows_of(widget) or [holders.get(widget, "")]
            for row_id in ids:
                row = tab._rows.get(row_id, {})
                joined = bool(row) and self._may_join(row_id)
                rows.append({"id": row_id, "card": row.get("card", "") if joined else ""})
        cards = [(name, [self._member(row_id) for row_id in ids]) for name, ids in model.shared_cards(rows)]
        return [(model.card_title(name) or _unnamed(members), members) for name, members in cards]

    def _may_join(self, row_id: str) -> bool:
        button, control, _error, holder = self._tab._views[row_id]
        return bool(button.property("fm_keyless")) and (
            holder.layout().indexOf(control) >= 0 or self.of(row_id) is not None)

    def _member(self, row_id: str) -> Member:
        row = self._tab._rows[row_id]
        _button, control, error, _holder = self._tab._views[row_id]
        name = str(row.get("title") or row.get("field") or row.get("layer_name") or "")
        tile = row.get("kind") == "stat" and row.get("look") != COMPARE
        # A figure of several says what it is; a list says it when asked to, as in a card of its own
        named = row.get("show_title", True) or kinds.shows_only(row.get("kind"))
        return Member(row_id, name if named else "", control, error, tile)

    def _place(self, card: SharedCard) -> bool:
        """The card where its first widget was; their own cards out of the column."""
        column = self._tab._values
        holders = [self._tab._views[member.row_id][3] for member in card.members]
        places = [index for index in (column.indexOf(holder) for holder in holders) if index >= 0]
        if not places and column.indexOf(card) >= 0:
            return False
        if column.indexOf(card) < 0:
            column.insertWidget(min(places), card)
        for holder in holders:
            column.removeWidget(holder)
            holder.hide()
        card.show()
        return True

    def _style(self, card: SharedCard) -> None:
        tab = self._tab
        rows = [tab._rows[member.row_id] for member in card.members]
        layers = [tab.layer_resolver(row) if tab.layer_resolver is not None else None for row in rows]
        names = {layer_name(layer, row) for layer, row in zip(layers, rows)}
        name = names.pop() if len(names) == 1 else ""
        fresh = not card.property("fm_row_group")
        if fresh:
            fit_group(card)  # its arrow, as that of the card of one widget
        card.setProperty("fm_row_group", True)
        card.say_layer(name if name != card.title() else "", layer_icon(layers[0]))
        card.fold(bool(rows[0].get("collapsed")))
        if fresh:
            card.style().unpolish(card)
            card.style().polish(card)
            card.line_up()

    # --- each in its own ---------------------------------------------------------------

    def part(self, cards: Optional[Sequence[SharedCard]] = None) -> bool:
        """Each widget of ``cards`` (None: of all of them) back in its own card, where the shared one was. True when
        there were some."""
        cards = [card for card in (self._cards if cards is None else cards)]
        column = self._tab._values
        for card in cards:
            place = column.indexOf(card)
            for member in card.give_back():
                view = self._tab._views.get(member.row_id)
                if view is None or view[1] is not member.control:
                    continue  # built again: its control goes with the card
                holder = view[3]
                after = holder.layout().indexOf(holder.findChild(
                    QLabel, "label_module_row_settings_" + member.row_id.replace(".", "_"),
                    Qt.FindChildOption.FindDirectChildrenOnly))
                after = after if after >= 0 else holder.layout().count()
                holder.layout().insertWidget(after, member.error)
                holder.layout().insertWidget(after, member.control)
                if place >= 0 and column.indexOf(holder) < 0:
                    column.insertWidget(place, holder)
                    place += 1
                    holder.show()
            column.removeWidget(card)
            self._cards.remove(card)
            card.hide()
            card.deleteLater()
        return bool(cards)

    def part_of(self, row_ids: Iterable[str]) -> bool:
        """The cards that hold one of these widgets, parted."""
        gone = set(row_ids)
        return self.part([card for card in self._cards if any(member.row_id in gone for member in card.members)])
