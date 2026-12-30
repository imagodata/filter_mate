# -*- coding: utf-8 -*-
"""The history of the project in one list, over the dock, and what Undo and Redo of the action bar would do.

Undo walks one of three histories, depending on what is open (``FilterMateApp.update_undo_redo_buttons``): the turns
of the agent while AGENT is open, the raster / point cloud filters of the current source, the vector filters of the
dock in the scope of the current layer; out of the focus of the agent, its last turn when that history has nothing to
take and the turn is the newest change (``focus``). The filters of the dock and those of the custom panels are one
history, the newest change first, from any of them (``walked_together``). Nothing showed which, nor what they held. Here:

- a right-click on Undo or Redo (enabled or not), or "History…" in the menu of Compare, opens a panel that lists
  everything the three histories hold, newest first (``core/domain/history_timeline.py``): what Undo and Redo would
  take now is marked, an item undone is dimmed, the steps of the last turn of the agent are under it. The map before
  the selected item can be compared or pinned (``CompareController``); a pin, when there is one, heads the list, to
  be compared or removed;
- the history page of the agent compares the map before one of its turns or steps the same way
  (``compare_agent_turn``);
- the tooltips of Undo and Redo say what they would undo or redo, from which history, and how far they can go
  (``history_tips.button_tip``);
- "go back to before this step" sets the map back in one new step of the history of the agent; Undo and Redo of the
  action bar take it first, whatever section is open, and refuse a step of another history it set back a layer of
  (``_with_go_back``, H7).

No "back to this step": that would undo across three histories at once, each with rules of its own.
"""
from __future__ import annotations

import logging
import time
from dataclasses import replace
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QGuiApplication, QIcon, QPainter, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
                                 QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ...core.domain.compare_states import pin_before, together
from ...infrastructure.wording import REDO_KEYS, UNDO_KEYS, keys_said, labelled
from ...core.domain.history_timeline import (KIND_AGENT, KIND_COVERAGE, KIND_STEP, KIND_VECTOR, TimelineItem,
                                             PANEL_KEY_PREFIX, back_first, can_go_back, changed_layers,
                                             effects_before, gone_back_over, holding, last_of_panel, states_before,
                                             step_key, UndoFocus, agent_item, agent_turns_next, counts, cross_items,
                                             label_of, link, linked_pairs, lost_for_redo, made_at, map_before,
                                             mark, of_panels, of_unfilter, redo_marks, redoable, timeline,
                                             UNFILTER_KEY, vector_items, walkable, walked_together, went_back)
from ..styles.mockup_design import plugin_is_dark, tokens
from .agent_card_texts import left_as_is
from .compare_controller import PIN_COLOUR, pin_label
from .history_tips import button_tip, history_name

logger = logging.getLogger("FilterMate.history")

UNDO_BUTTON, REDO_BUTTON = "pushButton_action_undo_filter", "pushButton_action_redo_filter"
PANEL_NAME = "frame_fm_history"
COLUMNS = 6  # origin, time, what, layers, features kept, mark
COLUMN_ORIGIN, COLUMN_TIME, COLUMN_WHAT, COLUMN_LAYERS, COLUMN_KEPT, COLUMN_MARK = range(COLUMNS)
INDEX_ROLE = Qt.ItemDataRole.UserRole
PIN_INDEX = -1  # the INDEX_ROLE of the line of the pin, which is no item of the history
PIN = "pin"  # its pictogram
PANEL_WIDTH, PANEL_HEIGHT = 520, 420  # at most; a smaller screen or dock gives less
LABEL_LENGTH = 40  # the label of the step, above the map compared
# What Undo walks when the next step is one of the custom panels, or a click on Unfilter (``HistoryController.walks``)
PANELS, UNFILTER = "panels", "unfilter"


def _tr(text: str) -> str:
    return QCoreApplication.translate("FilterMateDockWidget", text)


def _agent_tr(text: str) -> str:
    """A message the chat of the agent already says (context ``AgentChat``): the same words, translated there."""
    return QCoreApplication.translate("AgentChat", text)


def _clock(seconds: float) -> str:
    return time.strftime("%H:%M", time.localtime(seconds)) if seconds > 0 else ""


def _short(label: str) -> str:
    text = " ".join((label or "").split())
    return text if len(text) <= LABEL_LENGTH else text[:LABEL_LENGTH - 1].rstrip() + "…"


def refusal(items: List[TimelineItem], refs, undo: bool, name_of, first: bool = False, elsewhere=(),
            layers: Optional[FrozenSet[str]] = None) -> str:
    """Why Undo (``undo``) or Redo refuses ``refs``, what its history would take next: one of them changed a layer that
    a go-back of this panel, done after it and still applied, set back (``gone_back_over``, H7); "" when it does not.
    Then what Undo must take back first (``_undo_first``). ``name_of``: the name of a layer, or of a custom panel,
    from its id; ``first``: Undo takes a go-back first; ``elsewhere``: what the API recorded (``back_first``);
    ``layers``: the layers the first of ``refs`` would restore, when only a part of it."""
    for index, ref in enumerate(refs):
        part = layers if index == 0 and layers else None
        back = gone_back_over(items, ref, part)
        if back is None:
            continue
        names = []
        for layer_id in sorted((part or changed_layers(ref)) & changed_layers(back.ref)):
            name = name_of(layer_id) or layer_id
            if name not in names:
                names.append(name)
        text = (_tr("Undo refused: {} changed {}, set back since by the go-back to before: {}.") if undo else
                _tr("Redo refused: {} changed {}, set back since by the go-back to before: {}."))
        text = text.format(_short(label_of(ref)) or "—", ", ".join(names),
                           _short(getattr(back.ref, "went_back_before", "")) or "—")
        if not undo:
            # No way round: the go-back undone, Redo puts it back before this step, undone before it was (back_first)
            return text + " " + _tr("It cannot be redone while the go-back stands.")
        return text + " " + _undo_first(items, back, first, elsewhere, name_of)
    return ""


def _undo_first(items: List[TimelineItem], back: TimelineItem, first: bool, elsewhere, name_of) -> str:
    """What Undo must take back so that the go-back ``back`` no longer freezes the step refused: the go-back itself
    when Undo takes it first (``first``); else the newest change that keeps it from being first (``holding``: a step
    of a custom panel, a filter of the dock...), in the history it is undone from, which gives it its place again;
    else the last step of the history of the agent, over it (a turn of the agent; the go-back itself when what holds
    it is what the API recorded, which the dock does not undo).

    That last step from the history panel (its Undo, ``undo_latest_agent``): the action bar reaches the steps of the
    agent only with AGENT open, or out of it when the rules of its turns give one (``_with_agent_turns``), neither of
    which holds without the chat, nor with AGENT or FILTERING in a panel of their own, nor from a custom panel. Not
    taken from the section instead: a change after the go-back on its layers gave the section the hand (rule 4)."""
    if first:
        return _tr("Undo the go-back first.")
    holder = holding(items, back, back.key, elsewhere)
    if holder is None or not any(holder is item for item in items):
        latest = max((item for item in items if item.kind == KIND_AGENT and item.key == back.key and item.applied),
                     key=lambda item: item.position)
        return _tr("Undo first: {}, in the history of the project (right-click on Undo).").format(
            _short(label_of(latest.ref)) or "—")
    source = (name_of(holder.key) if holder.kind == KIND_COVERAGE or holder.key.startswith(PANEL_KEY_PREFIX)
              else "")
    return _tr("Undo first: {} ({}).").format(_short(label_of(holder.ref)) or "—",
                                              history_name(holder.kind, source))


def origin_icon(kind: str, colour: QColor, size: int = 16) -> QIcon:
    """Where an item comes from, drawn: a funnel for a filter of the dock, a grid for a raster / point cloud filter,
    a speech bubble for a turn of the agent, a dot for one of its steps, a push pin for the pin."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    unit = size / 16.0
    if kind == KIND_VECTOR:
        painter.drawPolygon(QPolygonF([QPointF(x * unit, y * unit) for x, y in
                                       ((2, 3), (14, 3), (9.5, 8.5), (9.5, 14), (6.5, 12.5), (6.5, 8.5))]))
    elif kind == KIND_COVERAGE:
        for x in (2.5, 8.5):
            for y in (2.5, 8.5):
                painter.drawRect(QRect(round(x * unit), round(y * unit), round(5 * unit), round(5 * unit)))
    elif kind == KIND_AGENT:
        painter.drawRoundedRect(QRect(round(2 * unit), round(2.5 * unit), round(12 * unit), round(8.5 * unit)),
                                2.5 * unit, 2.5 * unit)
        painter.drawPolygon(QPolygonF([QPointF(4.5 * unit, 10 * unit), QPointF(4.5 * unit, 14 * unit),
                                       QPointF(8.5 * unit, 10 * unit)]))
    elif kind == PIN:  # a round head, a collar, a needle
        painter.drawEllipse(QPointF(8 * unit, 4.5 * unit), 3.5 * unit, 3.5 * unit)
        painter.drawPolygon(QPolygonF([QPointF(x * unit, y * unit) for x, y in
                                       ((5.5, 7), (10.5, 7), (12.5, 10.5), (3.5, 10.5))]))
        painter.drawRect(QRectF(7.25 * unit, 10.5 * unit, 1.5 * unit, 4.5 * unit))
    else:
        painter.drawEllipse(QPointF(8 * unit, 8 * unit), 2.5 * unit, 2.5 * unit)
    painter.end()
    return QIcon(pixmap)


class HistoryPanel(QFrame):
    """The history of the project, newest first, in a window over the dock that closes when the user clicks out."""

    def __init__(self, parent) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName(PANEL_NAME)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.items: List[TimelineItem] = []
        # Why "go back" refuses a step of a custom panel under a go-back (H7), set by the controller: the Undo of the
        # panel would say it (HistoryController._refusal)
        self.refusal: Optional[Callable[[Any], str]] = None
        self.pinned_at: Optional[float] = None  # when the pin listed first was taken; None: no pin
        self.pin_automatic = False  # that pin was taken by itself, before a request of the agent
        self._dark: Optional[bool] = None  # the theme of the sheet set
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)
        head = QHBoxLayout()
        self.title = QLabel(_tr("History of the project"), self)
        self.title.setObjectName("label_fm_history_title")
        self.counts = QLabel(self)
        self.counts.setObjectName("label_fm_history_counts")
        head.addWidget(self.title)
        head.addStretch(1)
        # The list narrowed to the turns of the agent and their steps: shown only where the agent did something.
        self.agent_only = QCheckBox(_tr("Agent only"), self)
        self.agent_only.setObjectName("checkBox_fm_history_agent_only")
        self.agent_only.setToolTip(_tr("List only what the agent did, under the request that asked it."))
        self.agent_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agent_only.hide()
        self.agent_only.toggled.connect(self._refill)
        self._listed: Optional[tuple] = None  # what set_timeline was last given
        head.addWidget(self.agent_only)
        head.addWidget(self.counts)
        layout.addLayout(head)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("treeWidget_fm_history")
        self.tree.setColumnCount(COLUMNS)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setIconSize(QSize(16, 16))
        header = self.tree.header()
        header.setStretchLastSection(False)
        for column in range(COLUMNS):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COLUMN_WHAT, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COLUMN_LAYERS, QHeaderView.ResizeMode.Interactive)
        layout.addWidget(self.tree, 1)
        self.empty = QLabel(_tr("Nothing done in this project yet."), self)
        self.empty.setObjectName("label_fm_history_note")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.note = QLabel(_tr("Undone: the map no longer holds it."), self)
        self.note.setObjectName("label_fm_history_note")
        layout.addWidget(self.note)
        buttons = QHBoxLayout()
        self.compare_button = QPushButton(_tr("Compare with the map before this step"), self)
        self.pin_button = QPushButton(_tr("Pin the map before this step"), self)
        # The line of the pin selected: these two instead.
        self.compare_pin_button = QPushButton(_tr("Compare with the pin"), self)
        self.unpin_button = QPushButton(_tr("Remove the pin"), self)
        for button in (self.compare_button, self.pin_button, self.compare_pin_button, self.unpin_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        # A line of their own: these change the project, the two above only show it.
        changes = QHBoxLayout()
        self.back_button = QPushButton(_tr("Go back to before this step"), self)
        self.back_button.setObjectName("pushButton_fm_history_back")
        self._back_tip = _tr("The map as it was before this step: the filters, styles and layers changed "
                             "since go back. A new step of the history, that Undo here takes back.")
        self.back_button.setToolTip(self._back_tip)
        self.undo_back_button = QPushButton(_tr("Undo"), self)
        self.undo_back_button.setObjectName("pushButton_fm_history_undo")
        self.latest_agent: Optional[int] = None  # index of the last step of the agent's history applied
        for button in (self.back_button, self.undo_back_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            changes.addWidget(button)
        changes.addStretch(1)
        layout.addLayout(changes)
        self.tree.itemSelectionChanged.connect(self._sync_buttons)

    def selected(self) -> Optional[TimelineItem]:
        rows = self.tree.selectedItems()
        index = rows[0].data(COLUMN_ORIGIN, INDEX_ROLE) if rows else None
        return self.items[index] if isinstance(index, int) and 0 <= index < len(self.items) else None

    def pin_row_selected(self) -> bool:
        """The line of the pin is selected."""
        rows = self.tree.selectedItems()
        return bool(rows) and rows[0].data(COLUMN_ORIGIN, INDEX_ROLE) == PIN_INDEX

    def _sync_buttons(self) -> None:
        """Compare and pin the map before an item the map still holds; nothing for an item undone. The pin: compare
        with it, or remove it."""
        item, pin = self.selected(), self.pin_row_selected()
        for button in (self.compare_button, self.pin_button):
            button.setVisible(not pin)
            button.setEnabled(item is not None and item.applied)
        for button in (self.compare_pin_button, self.unpin_button):
            button.setVisible(pin)
        self.back_button.setVisible(not pin)
        goes_back = can_go_back(self.items, item)
        self.back_button.setEnabled(goes_back)
        # H10: a step of a custom panel goes back through the Undo of the panel, one step: say why the others cannot;
        # H7: nor its last one from under a go-back that set back one of its layers since
        refused = (self.refusal(item.ref) if not goes_back and item is not None and item.applied and callable(
            self.refusal) and item.key.startswith(PANEL_KEY_PREFIX) and last_of_panel(self.items, item) else "")
        self.back_button.setToolTip(self._back_tip if goes_back or item is None or not item.applied else refused or _tr(
            "A panel goes back one step at a time, from its last one: undo its later steps first."))
        # Going back is a step of the history of the agent (its turns are restored the same way): the last one
        # applied there is undone from here, whatever section of the dock is open.
        rows = self.tree.selectedItems()
        index = rows[0].data(COLUMN_ORIGIN, INDEX_ROLE) if rows else None
        self.undo_back_button.setVisible(not pin and self.latest_agent is not None and index == self.latest_agent)
        self.note.setVisible(item is not None and not item.applied)

    def set_timeline(self, items: List[TimelineItem], focus: UndoFocus, sources: dict,
                     pinned_at: Optional[float] = None, pin_automatic: bool = False) -> None:
        """List ``items`` (newest first, the steps of a turn after it), what Undo and Redo take marked; the pin first,
        apart, when there is one.

        ``sources``: the name of the layer of each raster / point cloud history, by key. ``pinned_at``: when the pin
        was taken (0: not known), None without a pin; ``pin_automatic``: taken by itself before a request of the agent.
        """
        kept, kept_pin = self.selected(), self.pin_row_selected()
        self._listed = (items, focus, sources, pinned_at, pin_automatic)
        of_agent = (KIND_AGENT, KIND_STEP)
        self.agent_only.setVisible(any(item.kind in of_agent for item in items))
        narrowed = not self.agent_only.isHidden() and self.agent_only.isChecked()
        if narrowed and kept is not None and kept.kind not in of_agent:
            kept = None  # its row is not listed
        dark = bool(plugin_is_dark(self.parentWidget() or self))
        palette = tokens(dark)
        if dark != self._dark:  # the sheet again only when the theme changed: a refill must not restyle the panel
            self._dark = dark
            self._style(palette)
        scroll = self.tree.verticalScrollBar()
        position = scroll.value() if self.isVisible() else 0  # open, the list stays where the user scrolled it
        colours = {KIND_VECTOR: palette["fm_strip_vector_text"], KIND_COVERAGE: palette["fm_strip_raster_text"],
                   KIND_AGENT: palette["fm_accent"], KIND_STEP: palette["fm_accent"]}
        muted, accent = QColor(palette["fm_text_muted"]), QColor(palette["fm_accent"])
        icons = {kind: origin_icon(kind, QColor(colour)) for kind, colour in colours.items()}
        self.tree.clear()
        self.items = list(items)
        self.pinned_at = pinned_at
        turns = [(item.position, index) for index, item in enumerate(self.items)
                 if item.kind == KIND_AGENT and item.applied]
        self.latest_agent = max(turns)[1] if turns else None
        self.pin_automatic = pinned_at is not None and bool(pin_automatic)
        to_select, turn = None, None
        if pinned_at is not None:
            pin = self._pin_row(pinned_at, self.pin_automatic)
            self.tree.addTopLevelItem(pin)
            if kept_pin:
                to_select = pin
        for index, item in enumerate(self.items):
            if narrowed and item.kind not in of_agent:
                continue  # still in self.items: what Undo takes and "go back" allows look at every history
            row = QTreeWidgetItem()
            row.setData(COLUMN_ORIGIN, INDEX_ROLE, index)
            row.setIcon(COLUMN_ORIGIN, icons.get(item.kind, icons[KIND_STEP]))
            row.setText(COLUMN_TIME, _clock(item.time) if item.kind != KIND_STEP else "")
            row.setText(COLUMN_WHAT, item.label or "—")
            row.setText(COLUMN_LAYERS, ", ".join(item.layers))
            row.setText(COLUMN_KEPT, _tr("{} features kept").format(item.count) if item.count else "")
            marked = mark(item, focus)
            if marked:
                row.setText(COLUMN_MARK, _tr("Undo") if marked == "undo" else _tr("Redo"))
                row.setForeground(COLUMN_MARK, QBrush(accent))
            font = QFont(self.tree.font())
            font.setItalic(not item.applied)
            font.setBold(bool(marked))
            tip = self._tip(item, marked, sources)
            for column in range(COLUMNS):
                row.setFont(column, font)
                row.setToolTip(column, tip)
                if not item.applied and column != COLUMN_MARK:
                    row.setForeground(column, QBrush(muted))
            if item.kind == KIND_STEP and turn is not None:
                turn.addChild(row)
            else:
                self.tree.addTopLevelItem(row)
                turn = row if item.kind == KIND_AGENT else None
            if kept is not None and item.ref is kept.ref and item.kind == kept.kind and item.position == kept.position:
                to_select = row
            elif to_select is None and kept is None and marked == "undo":
                to_select = row  # what Undo would undo: the step most likely compared
        self.tree.expandAll()
        self.tree.setVisible(bool(self.items) or pinned_at is not None)
        self.empty.setVisible(not self.items and pinned_at is None)
        if to_select is not None:
            self.tree.setCurrentItem(to_select)
            to_select.setSelected(True)
        scroll.setValue(position)
        to_undo, to_redo = counts(item for item in self.items if not narrowed or item.kind in of_agent)
        self.counts.setText(_tr("{} to undo · {} to redo").format(to_undo, to_redo))
        self._sync_buttons()

    def _refill(self, *_args) -> None:
        """The same list again, as the box "Agent only" now asks it."""
        if self._listed is not None:
            self.set_timeline(*self._listed)

    @staticmethod
    def _pin_row(pinned_at: float, automatic: bool = False) -> QTreeWidgetItem:
        """The line of the pin: what Compare shows, not a step of a history."""
        clock = _clock(pinned_at)
        row = QTreeWidgetItem()
        row.setData(COLUMN_ORIGIN, INDEX_ROLE, PIN_INDEX)
        row.setIcon(COLUMN_ORIGIN, origin_icon(PIN, PIN_COLOUR))
        row.setText(COLUMN_WHAT, pin_label(clock, automatic))
        tip = _tr("Map pinned at {}: Compare shows it left of the line.").format(clock) if clock else _tr("Pinned")
        for column in range(COLUMNS):
            row.setToolTip(column, tip)
        return row

    @staticmethod
    def _tip(item: TimelineItem, marked: str, sources: dict) -> str:
        if item.key.startswith(PANEL_KEY_PREFIX):  # H14: a custom panel, not the filters of the dock
            title = sources.get(item.key, "")
            first = _tr("History: panel {}").format(title) if title else _tr("History: a panel")
        else:
            first = _tr("History: {}").format(history_name(KIND_AGENT if item.kind == KIND_STEP else item.kind,
                                                           sources.get(item.key, "") if item.kind == KIND_COVERAGE
                                                           else ""))
        lines = [first,
                 " ".join(part for part in (_clock(item.time), item.label) if part)]
        if item.layers:
            lines.append(", ".join(item.layers))
        if item.count:
            lines.append(_tr("{} features kept").format(item.count))
        if marked:
            lines.append(_tr("Undo would undo this step now.") if marked == "undo" else
                         _tr("Redo would redo this step now."))
        elif not item.applied:
            lines.append(_tr("Undone: the map no longer holds it."))
        return "\n".join(lines)

    def _style(self, palette: dict) -> None:
        """The colours of the theme of the dock, light or dark."""
        self.setStyleSheet(
            f"QFrame#{PANEL_NAME} {{ background: {palette['fm_group']}; border: 1px solid {palette['fm_group_border']}; }}"
            f"QLabel#label_fm_history_title {{ font-weight: 600; color: {palette['fm_text']}; }}"
            f"QLabel#label_fm_history_counts, QLabel#label_fm_history_note {{ color: {palette['fm_text_muted']}; }}"
            f"QCheckBox#checkBox_fm_history_agent_only {{ color: {palette['fm_text']}; }}"
            f"QTreeWidget#treeWidget_fm_history {{ background: {palette['fm_list']}; color: {palette['fm_text']};"
            f" border: 1px solid {palette['fm_group_border']}; }}"
            f"QTreeWidget#treeWidget_fm_history::item:selected {{ background: {palette['fm_active']};"
            f" color: {palette['fm_text']}; }}"
            # Its buttons as those of the dock, not the grey ones of the platform (A13)
            f"QFrame#{PANEL_NAME} QPushButton {{ background: {palette['fm_list']}; color: {palette['fm_text']};"
            f" border: 1px solid {palette['fm_group_border']}; border-radius: 4px; padding: 5px 10px; }}"
            f"QFrame#{PANEL_NAME} QPushButton:hover, QFrame#{PANEL_NAME} QPushButton:pressed"
            f" {{ background: {palette['fm_active']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton:focus {{ border-color: {palette['fm_accent']}; }}"
            f"QFrame#{PANEL_NAME} QPushButton:disabled {{ background: transparent;"
            f" color: {palette['fm_text_disabled']}; }}")


def same_revision(old: Optional[tuple], new: tuple) -> bool:
    """Whether two ``HistoryController.stacks_revision`` keys describe the same stacks: the entries by identity (they
    are immutable once recorded, and equality would walk their snapshots), the keys and counts by value."""
    if old is None or len(old) != len(new):
        return False
    for before, after in zip(old, new):
        if len(before) != len(after):
            return False
        for one, other in zip(before, after):
            if one is not other and not (isinstance(one, (str, int)) and one == other):
                return False
    return True


class HistoryController(QObject):
    """The history panel, its ways in (right-click on Undo and Redo, the menu of Compare) and the tooltips of Undo
    and Redo."""

    _turns_cache: Optional[tuple] = None  # (stacks_revision, read, what was computed from it) of the last ask
    # What tells the steps Redo lost in the one history of the custom panels, the dock and Unfilter (``redo_lost``):
    # the newest step seen, and for each step undone the newest one known when it was (``redo_marks``; never changed
    # in place)
    _seen: Tuple[float, int] = (0.0, 0)
    _marks: Dict[Any, Tuple[float, int]] = {}

    def __init__(self, dockwidget, integration=None, compare=None) -> None:
        super().__init__(dockwidget)
        self._dock = dockwidget
        self._integration = integration
        self._compare = compare
        self.panel: Optional[HistoryPanel] = None  # made when first opened
        # By ``step_key`` of a go-back undone, what the other histories had undone when it was (``_with_go_back``, H7)
        self._undone_with: Dict[Any, FrozenSet[Any]] = {}
        self._connections = []
        self._timer = QTimer(self)  # the buttons set first: their tooltips once their state is final
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.refresh)
        self.buttons = []
        self.history_action = self._separator = None
        try:
            self._install()
        except Exception:
            self.teardown()  # nothing left half installed: the dock goes on without the history
            raise

    def _install(self) -> None:
        dock = self._dock
        undo, redo = getattr(dock, UNDO_BUTTON, None), getattr(dock, REDO_BUTTON, None)
        if undo is not None and redo is not None and getattr(dock, "_fm_undo_tooltips", None) is None:
            # The tooltips of the .ui, before this controller says anything in them: put back at its teardown.
            dock._fm_undo_tooltips = (undo.toolTip(), redo.toolTip())
        for button in (undo, redo):
            if button is not None:
                # A disabled button swallows its right-click (QAbstractButton): the panel opens from here, enabled
                # or not.
                button.installEventFilter(self)
                self.buttons.append(button)
        menu = getattr(self._compare, "menu", None)
        if menu is not None:
            self._separator = menu.addSeparator()
            self.history_action = menu.addAction(_tr("History…"))
            self.history_action.triggered.connect(self._open_from_compare)
        # At once, before the refresh: a step just undone is marked before another one is made (``redo_marks``)
        self._connect(getattr(dock, "undoRedoStateRequested", None), self._note_steps)
        self._connect(getattr(dock, "undoRedoStateRequested", None), self.schedule_refresh)
        self._connect(getattr(dock, "currentLayerChanged", None), self.schedule_refresh)
        self._connect(getattr(self._compare, "pinChanged", None), self.schedule_refresh)  # the line of the pin
        self._connect(QgsProject.instance().cleared, self.close_panel)

    def _connect(self, signal, slot) -> None:
        if signal is not None:
            signal.connect(slot)
            self._connections.append((signal, slot))

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        try:
            if event.type() == QEvent.Type.ContextMenu and watched in self.buttons:
                self.open(watched)
                return True
        except RuntimeError:  # the dock is being deleted
            pass
        return False

    # --- the histories --------------------------------------------------------------

    def _app(self):
        # The app is ``filter_mate_app`` (the initializer of the plugin), ``app`` on the former path.
        return getattr(self._dock, "filter_mate_app", None) or getattr(self._dock, "app", None)

    def _coverage(self):
        return getattr(self._integration, "coverage_controller", None) if self._integration is not None else None

    @staticmethod
    def _name(layer_id: str) -> str:
        if layer_id.startswith("filtermate_module:"):
            from ...adapters.modules.store import read_modules
            return next((tab["title"] for tab in read_modules() if tab["id"] == layer_id.split(":", 1)[1]), "")
        layer = QgsProject.instance().mapLayer(layer_id)
        try:
            return layer.name() if layer is not None else ""
        except RuntimeError:  # deleted meanwhile
            return ""

    def read(self) -> List[TimelineItem]:
        """Everything the three histories hold, newest first."""
        groups = []
        app = self._app()
        vector = getattr(app, "history_manager", None) if app is not None else None
        if vector is not None:
            groups.append(vector_items(vector.get_undo_stack(), vector.get_redo_stack(), self._name))
        from ...core.services.cross_filter_service import get_cross_filter_service
        history = get_cross_filter_service().history
        for key in history.sources():
            items = cross_items(key, history.undo_stack(key), history.redo_stack(key), self._name)
            if key.startswith("filtermate_module:"):
                items = [replace(item, kind=KIND_VECTOR) for item in items]
            groups.append(items)
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        from ...adapters.public_api.operations import _api_service
        agent = _api_service().history
        groups.append(cross_items(HISTORY_KEY, agent.undo_stack(HISTORY_KEY), agent.redo_stack(HISTORY_KEY),
                                  self._name, agent=True))
        groups.append([replace(item, kind=KIND_VECTOR) for item in cross_items(
            UNFILTER_KEY, agent.undo_stack(UNFILTER_KEY), agent.redo_stack(UNFILTER_KEY), self._name)])
        items = [item for group in groups for item in group]
        return timeline(link(items, self._linked(vector, history)) if vector is not None else items)

    def stacks_revision(self) -> tuple:
        """What ``read`` is built from, as a key that changes when a stack of any history does: each stack as a tuple
        (its key first), and the runs that link a vector filter to a raster / point cloud step. Cheap to build, unlike
        the timeline, so Undo and Redo ask it at every refresh."""
        app = self._app()
        vector = getattr(app, "history_manager", None) if app is not None else None
        stacks = []
        if vector is not None:
            stacks += [("vector-undo", *vector.get_undo_stack()), ("vector-redo", *vector.get_redo_stack())]
        from ...core.services.cross_filter_service import get_cross_filter_service
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        from ...adapters.public_api.operations import _api_service
        cross = get_cross_filter_service().history
        for key in cross.sources():
            stacks += [(key, *cross.undo_stack(key)), (key, *cross.redo_stack(key))]
        agent = _api_service().history
        stacks += [(HISTORY_KEY, *agent.undo_stack(HISTORY_KEY)), (HISTORY_KEY, *agent.redo_stack(HISTORY_KEY))]
        stacks += [(key, *agent.undo_stack(key)) for key in agent.sources() if key != HISTORY_KEY]  # _elsewhere
        stacks.append((UNFILTER_KEY, *agent.redo_stack(UNFILTER_KEY)))
        coverage = self._coverage()
        for name in ("_linked_runs", "_linked_redo"):
            runs = (getattr(coverage, name, None) or {}) if coverage is not None else {}
            stacks.append((name, *(item for source_id in sorted(runs) for item in
                                   (source_id, *(run.op_id for run in runs[source_id])))))
        return tuple(stacks)

    def _memo(self, name: str, compute):
        """``compute`` of the whole timeline (``read``), kept under ``name`` until a stack changes: every refresh of
        Undo and Redo (twice a click, once per ``last_operation`` of Compare) asked it, and each time rebuilt the three
        histories."""
        revision = self.stacks_revision()
        cache = self._turns_cache
        if cache is None or not same_revision(cache[0], revision):
            cache = self._turns_cache = (revision, self.read(), {})
        if name not in cache[2]:
            cache[2][name] = compute(cache[1])
        return cache[2][name]

    def agent_turns_left(self) -> tuple:
        """``agent_turns_next`` of the whole timeline, kept until a stack changes (``_memo``)."""
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        return self._memo("turns", lambda items: agent_turns_next(items, HISTORY_KEY))

    def _elsewhere(self) -> List[TimelineItem]:
        """What the API recorded beside the turns of the agent (a filter of a script; what a turn did there too, which
        ``back_first`` leaves to that turn): not listed (H14), but a change all the same for a go-back
        (``back_first``). The clicks on Unfilter are listed."""
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        from ...adapters.public_api.operations import _api_service
        history = _api_service().history
        return [item for key in history.sources() if key not in (HISTORY_KEY, UNFILTER_KEY)
                for item in cross_items(key, history.undo_stack(key), (), str)]

    def _linked(self, vector, cross) -> list:
        """Each vector filter of the dock with the raster / point cloud operation it ran with, as Undo pairs them (the
        runs of the source the raster / point cloud mode keeps)."""
        coverage = self._coverage()
        runs = (getattr(coverage, "_linked_runs", None) or {}) if coverage is not None else {}
        undone = (getattr(coverage, "_linked_redo", None) or {}) if coverage is not None else {}
        pairs = []
        for source_id in set(runs) | set(undone):
            pairs += linked_pairs(vector.get_undo_stack(), source_id,
                                  [run.op_id for run in runs.get(source_id) or ()], cross.undo_stack(source_id))
            pairs += linked_pairs(vector.get_redo_stack(), source_id,
                                  [run.op_id for run in undone.get(source_id) or ()], cross.redo_stack(source_id))
        return pairs

    def focus(self) -> UndoFocus:
        """What Undo and Redo take now, chosen as ``FilterMateApp.update_undo_redo_buttons`` chooses: the agent while
        AGENT is open, else nothing out of FILTERING, else the current raster / point cloud source, else the vector
        filters in the scope of the current layer (``_entry_in_scope``). Out of the focus of the agent, either of them
        that has nothing to take there takes the last turn of the agent when that is the newest change
        (``_with_agent_turns``). A go-back of this panel first, whatever is open (``_with_go_back``). The rule of the
        buttons, of their tooltips, of a click and of Ctrl+Z / Ctrl+Y (``FilterMateDockWidget.undo_walks_agent``,
        ``take_first``)."""
        self._note_steps()  # whatever section is open: AGENT and EXPORTING read none of the stacks below
        return self._with_go_back(*self._section_focus())

    def _section_focus(self) -> Tuple[UndoFocus, bool]:
        """What Undo and Redo take in the section open (``focus``), a go-back aside; and whether a turn of the agent
        may follow there (``_with_agent_turns``)."""
        dock = self._dock
        modules = getattr(dock, "_fm_modules", None)
        owns = getattr(modules, "owns_actions", None)
        if callable(owns) and owns() is True:
            own = walked_together(self._panels_focus(modules), self._dock_focus(), self._unfilter_focus())
            under_agent = getattr(modules, "under_agent", None)
            return (self._with_agent_in_view(own) if callable(under_agent) and under_agent() else own), False
        agent_focus = getattr(dock, "agent_has_focus", None)
        if callable(agent_focus) and agent_focus():
            return self._agent_focus(), False
        own = self._own_focus()
        if own.kind:  # FILTERING acts: "" with EXPORTING or CONFIGURATION, where Undo and Redo are off
            own = walked_together(own, self._panels_focus(modules, anywhere=True), self._unfilter_focus())
        may = getattr(dock, "agent_turn_may_follow", None)
        if callable(may) and may() is True:
            return self._with_agent_turns(own), True
        return own, False

    def _panels_focus(self, modules, anywhere: bool = False) -> UndoFocus:
        """What Undo and Redo take in the history of the custom panels, one for them all (``DuoActions.walked``).

        ``anywhere``: though none of them has the buttons, EXPLORING and FILTERING being open."""
        steps = getattr(modules, "steps", None)
        found = (steps(anywhere=True) if anywhere else steps()) if callable(steps) else None
        if not isinstance(found, tuple):
            return UndoFocus(KIND_VECTOR)
        undo, redo, undo_left, redo_left, title = found
        return UndoFocus(KIND_VECTOR, undo, redo, undo_left, redo_left, title)

    def _unfilter_focus(self) -> UndoFocus:
        """The clicks on Unfilter that no custom panel took (``UnfilterMenuController``). One that panels took a part
        of is one step with theirs (``DuoActions.together_since``): counted once, with them."""
        from ...adapters.public_api.operations import _api_service
        history = _api_service().history
        undo, redo = history.undo_stack(UNFILTER_KEY), history.redo_stack(UNFILTER_KEY)
        redo_left = redoable(redo, self.redo_lost())
        joined = getattr(getattr(self._dock, "_fm_modules", None), "joined", None)
        try:
            with_undo, with_redo = joined(UNFILTER_KEY) if callable(joined) and (undo or redo) else ((), ())
        except Exception:  # the count of the tooltips is a help
            with_undo, with_redo = (), ()
        return UndoFocus(KIND_VECTOR, tuple(undo[-1:]), tuple(redo[-1:]) if redo_left else (),
                         sum(operation.op_id not in with_undo for operation in undo),
                         sum(operation.op_id not in with_redo for operation in redo[len(redo) - redo_left:]))

    def redo_lost(self) -> FrozenSet[Any]:
        """The steps undone that Redo no longer takes in the one history of the custom panels, the filters of the dock
        and the clicks on Unfilter (``lost_for_redo``): undone before another step was made in any of those Undo and
        Redo walk now (``_view``). Read at each ask, from their stacks: ``DuoActions`` asks it too, for the panels."""
        common, views = self._one_history()
        parts = (common, *views.values())
        self._seen, self._marks = redo_marks([ref for done, _undone in parts for ref in done],
                                             [ref for _done, undone in parts for ref in undone],
                                             self._seen, self._marks)
        view = self._view()
        done, undone = views.get(view, ((), ()))
        beside = [ref for key, part in views.items() if key != view for stack in part for ref in stack]
        return lost_for_redo([*common[0], *done], [*common[1], *undone], self._marks, beside)

    def _note_steps(self, *_args) -> None:
        """The stacks are read (``redo_lost``) whatever asks: a step undone is marked when it is, and not at the next
        ask of a section that walks it."""
        try:
            self.redo_lost()
        except Exception:  # whatever a history raises: Redo keeps what it had
            logger.debug("History: steps undone not marked", exc_info=True)

    def _view(self) -> Optional[str]:
        """Which filters of the dock Undo and Redo walk with the custom panels and Unfilter (``_dock_focus``): the id
        of the current raster / point cloud source, "" for the vector filters; None for a source that went."""
        coverage = self._coverage()
        layer = getattr(coverage, "active_layer", None) if coverage is not None else None
        if layer is None:
            return ""
        try:
            return layer.id()
        except RuntimeError:
            return None

    def _one_history(self) -> Tuple[Tuple[List[Any], List[Any]], Dict[str, Tuple[List[Any], List[Any]]]]:
        """Every step applied, and every step undone, that Undo and Redo walk as one (``walked_together``): those of
        the custom panels and of the Unfilter button, walked whatever the layer; then, for each view (``_view``), the
        filters of the dock walked with them there: the vector ones, or those of one raster / point cloud source. Not
        the turns of the agent, which keep their own rules (``_with_agent_turns``)."""
        from ...core.services.cross_filter_service import get_cross_filter_service
        from ...adapters.public_api.operations import _api_service
        app = self._app()
        vector = getattr(app, "history_manager", None) if app is not None else None
        views = {"": (list(vector.get_undo_stack()), list(vector.get_redo_stack())) if vector is not None else ([], [])}
        cross, api = get_cross_filter_service().history, _api_service().history
        common = (list(api.undo_stack(UNFILTER_KEY)), list(api.redo_stack(UNFILTER_KEY)))
        for key in cross.sources():
            done, undone = common if key.startswith(PANEL_KEY_PREFIX) else views.setdefault(key, ([], []))
            done += cross.undo_stack(key)
            undone += cross.redo_stack(key)
        return common, views

    def _with_agent_in_view(self, own: UndoFocus) -> UndoFocus:
        """``own``, the steps of the panels AGENT stands over, with those of the agent as one history: both are in
        view, and Undo takes the newest change, Redo the first one undone. ``own`` holds the filters of the dock too,
        which have no ``op_id``: by ``made_at``."""
        agent = self._agent_focus()
        last = made_at(own.undo) if own.undo else None
        take_undo = bool(agent.undo) and (last is None or made_at(agent.undo) > last)
        following = made_at(own.redo) if own.redo else None
        take_redo = bool(agent.redo) and (made_at(agent.redo) < following if following is not None
                                          else last is None or made_at(agent.redo) > last)
        if not (take_undo or take_redo):
            return own
        undone, redone = agent if take_undo else own, agent if take_redo else own
        return replace(own, kind=KIND_AGENT if take_undo else own.kind, undo=undone.undo, undo_left=undone.undo_left,
                       redo=redone.redo, redo_left=redone.redo_left,
                       redo_kind=KIND_AGENT if take_redo else own.history_of(False))

    def agent_walk(self) -> tuple:
        """For Undo and Redo (``focus``): None when it walks another history than the turns of the agent, else whether
        it has a turn to take now (False while the agent works)."""
        return tuple(takes if where == KIND_AGENT else None for where, takes in self.walks())

    def walks(self) -> tuple:
        """For Undo, then Redo (``focus``): the history it walks, ``PANELS`` for the custom panels, ``UNFILTER``, else
        its kind, "" for none; and whether it has something to take there."""
        focus = self.focus()
        found = []
        for undo in (True, False):
            refs, kind = focus.undo if undo else focus.redo, focus.history_of(undo)
            if kind == KIND_VECTOR and refs:
                kind = PANELS if of_panels(refs) else UNFILTER if of_unfilter(refs) else kind
            found.append((kind, bool(refs)))
        return tuple(found)

    def _own_focus(self) -> UndoFocus:
        """What Undo and Redo take out of the focus of the agent, from the history of the dock they walk."""
        dock = self._dock
        sections = getattr(dock, "_fm_sections", None)
        on_filtering = (getattr(sections, "acting_key", sections.bottom_key)() == "filtering" if sections is not None
                        else getattr(dock, "tabTools_current_index", 0) == 0)
        if (not on_filtering
                and getattr(dock, "filtering_detached", False) is not True):  # FILTERING in its own panel acts
            return UndoFocus()
        return self._dock_focus()

    def _dock_focus(self) -> UndoFocus:
        """What Undo and Redo take in the filters of the dock, whatever section is open: the current raster / point
        cloud source, else the vector filters in the scope of the current layer."""
        coverage = self._coverage()
        layer = getattr(coverage, "active_layer", None) if coverage is not None else None
        if layer is not None:
            try:
                layer_id, name = layer.id(), layer.name()
            except RuntimeError:
                return UndoFocus(KIND_COVERAGE)
            history = coverage.service.history
            undo, redo = history.undo_stack(layer_id), history.redo_stack(layer_id)
            redo_left = redoable(redo, self.redo_lost())
            return UndoFocus(KIND_COVERAGE, undo[-1:], redo[-1:] if redo_left else (), len(undo), redo_left, name)
        return self._vector_focus(coverage)

    def _agent_focus(self) -> UndoFocus:
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        from ...adapters.public_api.operations import _api_service
        chat = getattr(self._dock, "_agent_chat", None)
        state = chat.undo_state() if chat is not None else None
        if state is None:
            return UndoFocus(KIND_AGENT)
        history = _api_service().history
        undo = history.undo_stack(HISTORY_KEY) if state["can_undo"] else ()
        redo = history.redo_stack(HISTORY_KEY) if state["can_redo"] else ()  # nothing while the agent works
        return UndoFocus(KIND_AGENT, undo[-1:], redo[-1:], len(undo), len(redo))

    def _with_agent_turns(self, own: UndoFocus) -> UndoFocus:
        """``own``, with Undo (Redo) given the last turn of the agent applied (the next one undone) when ``own`` has
        nothing for it and that turn is the newest change of the project (``agent_turns_next``). 2026-11-29: a
        filter of the agent, EXPLORING opened to look at it, and Undo was off ("Nothing to undo"), the history of the
        filters of the dock being empty.

        Which history a button walks does not depend on the agent being at work: while it works, the button walks its
        turns and has nothing to take (``undo_state``), as with AGENT open, and a click does nothing."""
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        from ...adapters.public_api.operations import _api_service
        history = _api_service().history
        undo_stack, redo_stack = tuple(history.undo_stack(HISTORY_KEY)), tuple(history.redo_stack(HISTORY_KEY))
        if (own.undo or not undo_stack) and (own.redo or not redo_stack):
            return own  # nothing to read: the common case, the agent unused or the dock with filters to take
        undo_left, redo_left = self.agent_turns_left()
        take_undo, take_redo = undo_left > 0 and not own.undo, redo_left > 0 and not own.redo
        if not (take_undo or take_redo):
            return own
        chat = self._chat()
        state = chat.undo_state() if chat is not None else None
        can_undo = bool(state["can_undo"]) if state is not None else False
        can_redo = bool(state["can_redo"]) if state is not None else False
        if take_undo:
            undo, undo_left = (undo_stack[-1:], undo_left) if can_undo else ((), 0)
        else:
            undo, undo_left = own.undo, own.undo_left
        if take_redo:
            redo, redo_left = (redo_stack[-1:], redo_left) if can_redo else ((), 0)
        else:
            redo, redo_left = own.redo, own.redo_left
        return replace(own, kind=KIND_AGENT if take_undo else own.kind, undo=undo, redo=redo, undo_left=undo_left,
                       redo_left=redo_left, redo_kind=KIND_AGENT if take_redo else own.history_of(False))

    def _with_go_back(self, focus: UndoFocus, follows: bool = False) -> UndoFocus:
        """``focus``, with a go-back of this panel taken first (``back_first``), and a step of another history refused
        when a go-back set back one of its layers since (``refusal``).

        H7 (audit of 2026-12-08, rule of 2026-12-10): going back pushes one step on the history of the agent and leaves
        the other stacks as they are. Three filters of the dock, then back to before the first: Undo with FILTERING
        open took the third filter and applied the result of the second, a map nobody asked for. Right after a
        go-back, Undo takes it back whatever section is open (FILTERING, EXPLORING, a custom panel, AGENT...) and
        without the chat too (``take_first``); Redo puts it back the same way. It loses that place once a change made
        after it touches one of its layers. The other histories are frozen on those layers only: a step on other
        layers stays undoable.

        A step refused is no dead end: where a turn of the agent may follow (``follows``), Undo (Redo) takes the turn
        of the agent the rules of its turns give, a turn done over the go-back; else the refusal names what to undo
        first (``refusal``). A go-back the history of the section takes itself (AGENT open: the turns of the agent)
        keeps the count of that history. Nothing to take while the agent works, as with AGENT open (``undo_state``).
        """
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        from ...adapters.public_api.operations import _api_service
        history = _api_service().history
        undo_stack, redo_stack = tuple(history.undo_stack(HISTORY_KEY)), tuple(history.redo_stack(HISTORY_KEY))
        if not any(went_back(operation) for operation in undo_stack) and not (redo_stack and went_back(redo_stack[-1])):
            return focus  # the common case: no go-back applied, nor one next to redo
        # A go-back just undone: what the other histories had undone then, before a click undoes more of them (every
        # click on Undo or Redo asks here first, take_first), so that Redo puts back what was undone last first. By
        # their keys: an operation is rebuilt when a layer is forgotten, and Python gives the id of an object again.
        undone_with = self._undone_with
        waiting = {step_key(operation) for operation in redo_stack if went_back(operation)}
        for known in [known for known in undone_with if known not in waiting]:
            del undone_with[known]
        if redo_stack and went_back(redo_stack[-1]) and step_key(redo_stack[-1]) not in undone_with:
            undone_with[step_key(redo_stack[-1])] = frozenset(
                step_key(item.ref) for item in self._memo("items", list)
                if not item.applied and not (item.kind == KIND_AGENT and item.key == HISTORY_KEY))
        first = self._backs_first()
        states = []  # what the chat says, asked once and only when needed

        def free(undo: bool) -> bool:
            if not states:
                chat = self._chat()
                states.append(chat.undo_state() if chat is not None else None)
            return states[0] is None or bool(states[0]["can_undo" if undo else "can_redo"])
        sides = []
        for side, (undo, stack, left) in enumerate(((True, undo_stack, first[0]), (False, redo_stack, first[1]))):
            kind, refs = focus.history_of(undo), focus.undo if undo else focus.redo
            steps, refused = focus.undo_left if undo else focus.redo_left, ""
            if left and not (kind == KIND_AGENT and refs and refs[0] is stack[-1]):
                kind = KIND_AGENT
                refs, steps = (stack[-1:], left) if free(undo) else ((), 0)
            elif not left and refs and kind != KIND_AGENT:
                refused = self._refusal(refs, undo, focus.parts[side])
                if refused:
                    refs, steps = (), 0
                else:  # the count stops at the first step a go-back freezes
                    steps = min(steps, self._unfrozen(refs[0], focus.parts[side]))
                if refused and follows:
                    turns = self._with_agent_turns(replace(focus, **({"undo": (), "undo_left": 0} if undo else {
                        "redo": (), "redo_left": 0})))
                    if turns.history_of(undo) == KIND_AGENT:
                        kind, refused = KIND_AGENT, ""
                        refs, steps = (turns.undo, turns.undo_left) if undo else (turns.redo, turns.redo_left)
            sides.append((kind, tuple(refs), steps, refused, bool(left) and kind == KIND_AGENT))
        (kind, undo, undo_left, undo_refused, undo_first), (redo_kind, redo, redo_left, redo_refused, redo_first) = sides
        return replace(focus, kind=kind, undo=undo, redo=redo, undo_left=undo_left, redo_left=redo_left,
                       redo_kind=None if redo_kind == kind else redo_kind, refused=(undo_refused, redo_refused),
                       first=(undo_first, redo_first))

    def _backs_first(self) -> tuple:
        """``back_first`` of the whole timeline, what the API recorded with it, kept until a stack changes."""
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        return self._memo("backs", lambda items: back_first(items, HISTORY_KEY, self._api_items(), self._undone_with))

    def _api_items(self) -> List[TimelineItem]:
        """``_elsewhere``, kept until a stack changes (``_memo``)."""
        return self._memo("elsewhere", lambda _items: self._elsewhere())

    def _unfrozen(self, ref, layers: FrozenSet[str]) -> int:
        """How many steps of its history Undo (Redo) takes one after the other from ``ref`` before one a go-back
        freezes (``gone_back_over``; ``layers``: the part of ``ref`` restored, empty for all). Each step after it, on
        all its layers: a part restored later is not known here, the count may stop early, never late."""
        items = self._memo("items", list)
        item = next((item for item in items if item.ref is ref), None)
        if item is None:
            return 1
        stack = sorted((other for other in items if other.kind == item.kind and other.key == item.key
                        and other.applied == item.applied), key=lambda other: -other.position)
        start = next(index for index, other in enumerate(stack) if other is item)
        count = 0
        for other in stack[start:]:
            if gone_back_over(items, other.ref, (layers or None) if other is item else None) is not None:
                break
            count += 1
        return count

    def _refusal(self, refs, undo: bool, layers: Optional[FrozenSet[str]] = None) -> str:
        """``refusal`` of ``refs`` over the whole timeline (``focus``, the go-back of the history panel)."""
        return refusal(self._memo("items", list), refs, undo, self._name, self._backs_first()[0] > 0,
                       self._api_items(), layers or None)

    def take_first(self, undo: bool) -> bool:
        """A click on Undo (``undo``) or Redo, or Ctrl+Z / Ctrl+Y, before the section open takes it
        (``FilterMateDockWidget.launchTaskEvent``): the go-back the button names (``_with_go_back``) is undone (redone),
        through the chat when there is one, which keeps its thread in step, else through its history; a step a go-back
        set back a layer of is refused, and the user told why. True when the click was taken here."""
        try:
            focus = self.focus()
        except Exception:  # whatever a history raises: the click goes to the section, as before
            logger.warning("History: not read", exc_info=True)
            return False
        refused = focus.refused[0 if undo else 1]
        if refused:  # what keeps the dock from taking anything first (a task under way, the agent at work)
            self._say(self._busy() or refused, warning=True)
            return True
        refs = focus.undo if undo else focus.redo
        if focus.history_of(undo) != KIND_AGENT:
            if of_unfilter(refs):  # a click on Unfilter: no section has it
                self._take_unfilter(undo, refs[0])
                return True
            if not undo and not refs and self._dock_redoes_lost():  # Ctrl+Y: the button is off (show_panel_steps_state)
                self._say(_agent_tr("Nothing to redo."), warning=True)
                return True
            return False
        if not refs:  # the go-back first, nothing to take while the agent works: the click takes nothing either
            if not focus.first[0 if undo else 1]:
                return False  # the turns of the agent: their own way (FilterMateDockWidget.launchTaskEvent)
            self._say(self._busy() or _agent_tr("The agent is working: wait until it is done."), warning=True)
            return True
        if not went_back(refs[0]):
            return False
        chat = self._chat()
        step = getattr(self._dock, "_step_agent_from_dock", None)
        if chat is not None and callable(step):
            step(chat, undo)  # out of the focus of the agent, what the chat says goes to the message bar too
        else:
            busy = self._busy()
            if busy:
                self._say(busy, warning=True)
                return True
            from ...adapters.agent.turn_checkpoint import TurnCheckpoint
            checkpoint = TurnCheckpoint()
            changed, left = checkpoint.undo() if undo else checkpoint.redo()
            if undo:
                text = _agent_tr("Restored: {}.").format(", ".join(changed)) if changed else _agent_tr(
                    "Nothing to restore.")
            else:
                text = _agent_tr("Applied again: {}.").format(", ".join(changed)) if changed else _agent_tr(
                    "Nothing to redo.")
            text += left_as_is(left, undo=undo)
            label = label_of(refs[0])
            self._say(labelled(label, text) if label else text, warning=not changed or bool(left))
        self._after_change()
        return True

    def _dock_redoes_lost(self) -> bool:
        """Whether Redo of the dock itself (``FilterMateApp._handle_undo_redo``, or the raster / point cloud source)
        would put back a step the one history lost (``redo_lost``)."""
        coverage = self._coverage()
        layer = getattr(coverage, "active_layer", None) if coverage is not None else None
        if layer is not None:
            try:
                following = coverage.service.history.peek_redo(layer.id())
            except RuntimeError:  # deleted meanwhile
                return False
        else:
            app = self._app()
            history = getattr(app, "history_manager", None) if app is not None else None
            following = history.peek_redo() if history is not None else None
        return following is not None and step_key(following) in self.redo_lost()

    def _take_unfilter(self, undo: bool, operation, alone: bool = False, said: Sequence[str] = ()) -> bool:
        """Undo (``undo``) or Redo of a click on Unfilter: its layers as they were, but those changed since. What the
        same click took from custom panels follows, as one step (``DuoActions.take_with``).

        Args:
            alone: The steps of the panels are taken already (``take_unfilter_of``).
            said: Their words, said with those of the click.

        Returns:
            False when nothing was tried: FilterMate is busy, or a panel of the click is.
        """
        busy = self._busy()
        if busy:
            self._say(busy, warning=True)
            return False
        modules = None if alone else getattr(self._dock, "_fm_modules", None)
        take_with, op_id = getattr(modules, "take_with", None), getattr(operation, "op_id", None)
        if callable(take_with) and modules.ready_with(UNFILTER_KEY, op_id) is False:
            return False  # said there
        from ...adapters.public_api.operations import _api_service
        service = _api_service()
        restored = (service.undo if undo else service.redo)(UNFILTER_KEY)
        skipped = list(service.last_skipped)
        try:
            taken = list(take_with(UNFILTER_KEY, op_id, undo) or ()) if callable(take_with) else []
        except Exception:  # the click is taken: the steps of the panels stay next
            logger.warning("History: steps of the panels not taken with Unfilter", exc_info=True)
            taken = []
        label = label_of(operation)
        labels = [*said, *(text for _id, text in sorted(taken)), *([label] if label else [])]  # as they were made
        if not restored and not skipped and not taken and not said:
            # Its layers all gone since: nothing changed, the step taken
            text = _agent_tr("Nothing to restore.") if undo else _agent_tr("Nothing to redo.")
            self._say(labelled(label, text) if label else text, warning=True)
            self._after_change()
            return True
        text = (_tr("Undone: {}") if undo else _tr("Done again: {}")).format(together(labels, labelled))
        if skipped:
            text += " " + _agent_tr("Changed since, left as is: {}.").format(", ".join(skipped))
        self._say(text, warning=bool(skipped))
        self._reload_exploring(restored)
        self._after_change()
        return True

    def take_unfilter_of(self, op_id: int, undo: bool, said: Sequence[str] = ()) -> bool:
        """The click on Unfilter that made the operation ``op_id`` follows the steps of the custom panels it was made
        with, just undone (redone) from the bar (``DuoActions.act``): when it is the next one of its history, and
        Redo did not lose it. ``said``: the words of those steps, for one message. True when it was taken."""
        from ...adapters.public_api.operations import _api_service
        history = _api_service().history
        operation = history.peek_undo(UNFILTER_KEY) if undo else history.peek_redo(UNFILTER_KEY)
        if operation is None or getattr(operation, "op_id", None) != op_id:
            return False
        if not undo and step_key(operation) in self.redo_lost():
            return False
        return self._take_unfilter(undo, operation, alone=True, said=said)

    def _click_words(self, refs: Sequence[Any], undo: bool) -> List[str]:
        """The words of what a click on Undo (``undo``) or Redo takes with the steps of the panels, or the click on
        Unfilter, ``refs``: what the same click made in the other history goes with them (``DuoActions.take_with``,
        ``take_unfilter_of``), and the tooltip says it all, in the order it was made."""
        modules = getattr(self._dock, "_fm_modules", None)
        if of_unfilter(refs):
            words = [label_of(refs[0])]
            said_with = getattr(modules, "said_with", None)
            try:
                return [*(said_with(UNFILTER_KEY, refs[0].op_id, undo) if callable(said_with) else ()), *words]
            except Exception:  # the tooltip is a help: the click says its own words
                logger.debug("History: words of the panels not read", exc_info=True)
                return words
        words = [label_of(ref) for ref in sorted(refs, key=lambda ref: ref.op_id)]
        click_of = getattr(modules, "click_of", None)
        try:
            op_id = click_of(UNFILTER_KEY, [ref.op_id for ref in refs]) if callable(click_of) else None
            if op_id is None:
                return words
            from ...adapters.public_api.operations import _api_service
            history = _api_service().history
            click = history.peek_undo(UNFILTER_KEY) if undo else history.peek_redo(UNFILTER_KEY)
            if getattr(click, "op_id", None) == op_id and (undo or step_key(click) not in self.redo_lost()):
                return [*words, label_of(click)]
        except Exception:
            logger.debug("History: words of the click on Unfilter not read", exc_info=True)
        return words

    def _reload_exploring(self, restored) -> None:
        """The lists of EXPLORING follow the filter put back on the layer they read, as after Undo and Redo of
        FILTERING (FilterResultHandler.reload_exploring_after_history_step)."""
        try:
            layer = getattr(self._dock, "current_layer", None)
            results = getattr(self._app(), "_filter_result_handler", None)
            if layer is not None and results is not None and layer.id() in restored:
                results.reload_exploring_after_history_step(layer)
        except Exception:  # the layers are restored: the lists are a help
            logger.debug("History: EXPLORING not reloaded", exc_info=True)

    def _vector_focus(self, coverage) -> UndoFocus:
        from ...adapters.undo_redo_handler import _entry_in_scope
        dock = self._dock
        app = self._app()
        history = getattr(app, "history_manager", None) if app is not None else None
        current = getattr(dock, "current_layer", None)
        if history is None or current is None or getattr(app, "_undo_redo_handler", None) is None:
            return UndoFocus(KIND_VECTOR)
        try:
            current_id = current.id()
        except RuntimeError:
            return UndoFocus(KIND_VECTOR)
        if current_id not in (getattr(dock, "PROJECT_LAYERS", None) or {}):
            return UndoFocus(KIND_VECTOR)
        # Undo / Redo also restore the layers to filter checked on screen when their button is on.
        button = getattr(dock, "pushButton_checkable_filtering_layers_to_filter", None)
        targets = (dock.get_layers_to_filter() or []) if button is not None and button.isChecked() else []

        def takes(entry) -> bool:
            return _entry_in_scope(entry, current_id, targets)

        def whole(entry) -> bool:
            # Without layers to filter, the current layer's part alone (UndoRedoHandler._perform_layer_undo): the
            # rest of the entry stays next, without this layer
            return bool(targets) or set(entry.layer_ids) <= {current_id}
        undo_stack, redo_stack = history.get_undo_stack(), history.get_redo_stack()
        undo_left = walkable(undo_stack, takes, whole)
        redo_left = min(walkable(redo_stack, takes, whole), redoable(redo_stack, self.redo_lost()))
        undo = tuple(undo_stack[-1:]) if undo_left else ()
        redo = tuple(redo_stack[-1:]) if redo_left else ()
        # The raster / point cloud targets of a vector source follow its Undo and Redo when the run they recorded is
        # the next one (CoverageModeController.run_vector_source_task).
        if coverage is not None:
            try:
                cross = coverage.service.history
                runs = (getattr(coverage, "_linked_runs", None) or {}).get(current_id) or []
                done = (getattr(coverage, "_linked_redo", None) or {}).get(current_id) or []
                if undo and undo[0].ran_from(current_id) and runs:
                    operation = cross.peek_undo(current_id)
                    if coverage._run_is_next(runs[-1], operation):
                        undo += (operation,)
                if redo and redo[0].ran_from(current_id) and done:
                    operation = cross.peek_redo(current_id)
                    if coverage._run_is_next(done[-1], operation):
                        redo += (operation,)
            except (AttributeError, RuntimeError):
                pass
        # Without layers to filter, the current layer's part alone of a filter of several layers: a go-back refuses it
        # on what it restores (``_with_go_back``)
        parts = tuple(frozenset({current_id}) if taken and not whole(taken[0]) else frozenset()
                      for taken in (undo, redo))
        return UndoFocus(KIND_VECTOR, undo, redo, undo_left, redo_left, parts=parts)

    # --- the tooltips and the panel -----------------------------------------------------

    def schedule_refresh(self, *_args) -> None:
        """Say again what Undo and Redo would do, and list the history again if it is open, once the buttons are set
        (the next pass of the event loop, once for a burst of changes)."""
        self._timer.start()

    def refresh(self) -> None:
        try:
            focus = self.focus()
        except Exception:  # whatever a history raises, the dock goes on: the tooltips stay as they were
            logger.warning("History: not read", exc_info=True)
            return
        self._show_tips(focus)
        if self.panel is not None and self.panel.isVisible():
            self._fill(focus)

    def _show_tips(self, focus: UndoFocus) -> None:
        """What each button would do, from ``focus`` alone: the state of a button says nothing more (it is also off
        while the action bar or the dock is, for a moment)."""
        for button, undo in zip((getattr(self._dock, UNDO_BUTTON, None), getattr(self._dock, REDO_BUTTON, None)),
                                (True, False)):
            if button is None:
                continue
            refs = focus.undo if undo else focus.redo
            back = (getattr(refs[0], "went_back_before", "") if refs and focus.history_of(undo) == KIND_AGENT
                    and went_back(refs[0]) else None)
            try:
                label = (together(self._click_words(refs, undo), labelled) if of_panels(refs) or of_unfilter(refs)
                         else label_of(refs[0]) if refs else "")
                button.setToolTip(button_tip(undo, label, focus.history_of(undo),
                                             focus.undo_left if undo else focus.redo_left, focus.source_of(undo),
                                             available=bool(refs), went_back=back,
                                             refused=focus.refused[0 if undo else 1],
                                             first=focus.first[0 if undo else 1],
                                             keys=keys_said(UNDO_KEYS if undo else REDO_KEYS)))
            except RuntimeError:  # the dock is being deleted
                return

    def _fill(self, focus: UndoFocus) -> None:
        items = self.read()
        sources = {item.key: self._name(item.key) for item in items
                   if item.kind == KIND_COVERAGE or item.key.startswith(PANEL_KEY_PREFIX)}
        pin = getattr(self._compare, "pinned", None)
        self.panel.set_timeline(items, focus, sources, pin.taken_at if pin is not None else None,
                                bool(getattr(self._compare, "pinned_automatically", False)))

    def _make_panel(self) -> HistoryPanel:
        if self.panel is None:
            self.panel = HistoryPanel(self._dock)
            self.panel.compare_button.clicked.connect(self.compare_selected)
            self.panel.pin_button.clicked.connect(self.pin_selected)
            self.panel.compare_pin_button.clicked.connect(self.compare_pin)
            self.panel.unpin_button.clicked.connect(self.remove_pin)
            self.panel.back_button.clicked.connect(self.go_back_selected)
            self.panel.undo_back_button.clicked.connect(self.undo_latest_agent)
            self.panel.refusal = lambda ref: self._refusal((ref,), True)
        return self.panel

    def _open_from_compare(self, *_args) -> None:
        self.open(getattr(self._compare, "button", None))

    def open(self, anchor=None) -> Optional[HistoryPanel]:
        """Show the history over the dock, above ``anchor`` (a button of the action bar); never modal."""
        panel = self._make_panel()
        try:
            self._fill(self.focus())
        except Exception:
            logger.warning("History: not read", exc_info=True)
            return None
        self._place(panel, anchor or getattr(self._dock, UNDO_BUTTON, None))
        panel.show()
        panel.raise_()
        panel.tree.setFocus()
        return panel

    def _host(self, anchor):
        """The dock, or the QGIS panel that holds ``anchor`` when its section is shown in its own panel
        (ui/layout/section_panels.py): the history opens over the buttons, wherever they are."""
        widget = anchor
        for _level in range(32):
            if widget is None or widget is self._dock:
                break
            inherits = getattr(widget, "inherits", None)
            if callable(inherits) and inherits("QDockWidget") is True:
                return widget
            parent = getattr(widget, "parentWidget", None)
            widget = parent() if callable(parent) else None
        return self._dock

    def _place(self, panel: HistoryPanel, anchor) -> None:
        """Over the dock (or the panel of the section of ``anchor``), its bottom on the top of ``anchor``, inside
        the screen."""
        dock = self._host(anchor)
        top_left = dock.mapToGlobal(QPoint(0, 0))
        bottom = anchor.mapToGlobal(QPoint(0, 0)).y() if anchor is not None else top_left.y() + dock.height()
        screen = QGuiApplication.screenAt(top_left) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1600, 1000)
        width = min(max(dock.width(), PANEL_WIDTH), area.width() - 16)
        height = min(PANEL_HEIGHT, area.height() - 16)
        x = min(max(top_left.x(), area.left() + 8), area.right() - 8 - width)
        y = min(max(bottom - height, area.top() + 8), area.bottom() - 8 - height)
        panel.setGeometry(x, y, width, height)

    def close_panel(self, *_args) -> None:
        if self.panel is not None:
            try:
                self.panel.close()
            except RuntimeError:
                pass

    # --- the map before an item ---------------------------------------------------------

    def _selected(self) -> Optional[TimelineItem]:
        item = self.panel.selected() if self.panel is not None else None
        return item if item is not None and item.applied else None

    @property
    def can_compare(self) -> bool:
        """The map before an item can be compared: the dock has Compare, and its button (without it the comparison
        would not end with the operations of the action bar)."""
        return self._compare is not None and getattr(self._compare, "button", None) is not None

    def compare_selected(self, *_args) -> int:
        """Compare the map now with the map before the selected item; the number of layers drawn otherwise."""
        item = self._selected()
        if item is None or self._compare is None:
            return 0
        items = self.panel.items
        self.close_panel()
        return self._compare_item(items, item)

    def compare_agent_turn(self, turn: int, step: Optional[int] = None) -> int:
        """Compare the map now with the map before a turn of the agent, or one of its steps, as the panel does for the
        item selected: ``turn`` its rank in the history of the agent, oldest first (as the history page of the agent
        lists it), ``step`` its rank in that turn. The number of layers drawn otherwise; 0: nothing compared."""
        if self._compare is None:
            return 0
        from ...adapters.agent.turn_checkpoint import HISTORY_KEY
        try:
            items = self.read()
        except Exception:  # whatever a history raises: nothing compared
            logger.warning("History: not read", exc_info=True)
            return 0
        item = agent_item(items, HISTORY_KEY, turn, step)
        if item is None:  # undone meanwhile: said, rather than a click that does nothing
            logger.debug("History: turn %s, step %s no longer applied", turn, step)
            self._say(_tr("Nothing to compare: nothing this step changed can be drawn."), warning=True)
            return 0
        self.close_panel()
        return self._compare_item(items, item)

    def _compare_item(self, items: List[TimelineItem], item: TimelineItem) -> int:
        """Compare with the map before ``item`` of ``items``, labelled with what it did."""
        before = map_before(items, item)
        text = _short(item.label)
        count = self._compare.compare_with(before, (_tr("Before: {}").format(text) if text else "", _tr("Now")))
        if not count and not self._compare.named:  # what it cannot draw is named instead
            self._say(_tr("Nothing to compare: nothing this step changed can be drawn."), warning=True)
        return count

    def compare_pin(self, *_args) -> int:
        """Compare with the pin, as a click on Compare does; the number of layers drawn otherwise."""
        if self._compare is None or self._compare.pinned is None:
            return 0
        self.close_panel()
        return self._compare.compare_pin()

    def remove_pin(self, *_args) -> None:
        """Remove the pin: the panel, still open, lists the history without it (``pinChanged``)."""
        if self._compare is not None:
            self._compare.unpin()

    def pin_selected(self, *_args):
        """Pin the map before the selected item: the map now, the layers changed since as they were then."""
        item = self._selected()
        if item is None or self._compare is None:
            return None
        before = map_before(self.panel.items, item)
        self.close_panel()
        from ...adapters.qgis.compare_swipe import map_state
        try:
            state = pin_before(map_state(self._canvas()), before, item.begun)  # when it began (a turn, a step)
        except Exception:  # whatever a layer raises: nothing is pinned, and the user is told
            logger.warning("History: map not pinned", exc_info=True)
            self._say(_tr("The map could not be pinned."), warning=True)
            return None
        self._compare.pin_state(state)
        self._say(_tr("The map before this step is pinned: Compare shows it left of the line."))
        return state

    # --- back to before an item ------------------------------------------------------------

    def _chat(self):
        """The chat of the AGENT section (it shows the history of the agent), None without it."""
        return getattr(self._dock, "_agent_chat", None)

    def _busy(self) -> str:
        """Why the project cannot be changed now ("" when it can): the agent at work, a filter running."""
        chat = self._chat()
        try:
            if chat is not None and chat.chat_busy():
                return _agent_tr("The agent is working: wait until it is done.")
        except Exception:  # a chat half set up: the filters below still say whether one runs
            logger.debug("History: state of the chat not read", exc_info=True)
        from ...adapters.agent.turn_checkpoint import TurnCheckpoint
        return TurnCheckpoint.busy() or ""

    def _after_change(self) -> None:
        """The history changed from here: the page of the agent, the buttons and this panel follow."""
        chat = self._chat()
        try:
            if chat is not None:
                chat._refresh_history()
        except Exception:
            logger.debug("History: page of the agent not refreshed", exc_info=True)
        # What follows the state of Undo follows this too: the buttons of the action bar, and a comparison under
        # way, which showed the map before an operation that is no longer the last (CompareController.refresh).
        request = getattr(self._dock, "undoRedoStateRequested", None)
        try:
            if request is not None:
                request.emit()
        except Exception:
            logger.debug("History: state of Undo not asked again", exc_info=True)
        self.schedule_refresh()

    def go_back_selected(self, *_args):
        """The map as it was before the selected item: each layer changed since given its filter and source of then,
        and what the turns of the agent did since beside the filters undone (``effects_before``).

        2026-11-14, asked by the user: not a chain of undos across three histories with three scopes, but one new
        step that sets the map back, as "undo back to here" of the agent does, undone from this panel. Returns
        ``(changed, left as they are)``, None when nothing was tried.
        """
        item = self._selected()
        if item is None:
            return None
        if item.key.startswith("filtermate_module:"):
            controller = getattr(self._dock, "_fm_modules", None)
            if controller is None or not item.applied:
                return None
            from ...core.services.cross_filter_service import get_cross_filter_service
            stack = get_cross_filter_service().history.undo_stack(item.key)
            if not stack or stack[-1] is not item.ref:
                return None
            refused = self._refusal((item.ref,), True)  # H7: as the Undo of the panel would
            if refused:
                self._say(refused, warning=True)
                return None
            return controller.undo_alone(item.key.split(":", 1)[1])
        busy = self._busy()
        if busy:
            self._say(busy, warning=True)
            return None
        from ...adapters.agent.turn_checkpoint import TurnCheckpoint
        from ...adapters.public_api.operations import layer_kind
        try:
            from ...filtermate_core.domain.filter_state import LayerSnapshot
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.filter_state import LayerSnapshot
        items = self.panel.items
        project = QgsProject.instance()
        targets = {}
        for state in states_before(items, item):
            snapshot = state.snapshot
            if snapshot is None and state.subset is not None:  # a vector filter of the dock: its subset of then
                layer = project.mapLayer(state.layer_id)
                if layer is None:
                    continue
                snapshot = LayerSnapshot(state.layer_id, layer_kind(layer).value, subset=state.subset)
            if snapshot is not None:
                targets[state.layer_id] = snapshot
        label = _agent_tr("Back to before: {}").format(_short(item.label))
        try:
            changed, left = TurnCheckpoint().back_to(targets, effects_before(items, item), label,
                                                     went_back_before=item.label)
        except Exception:  # whatever a layer raises: said, the panel stays usable
            logger.warning("History: not gone back", exc_info=True)
            self._say(_agent_tr("Nothing to restore."), warning=True)
            return None
        message = label if changed else _agent_tr("Nothing to restore.")
        self._say(message + left_as_is(left), warning=not changed or bool(left))
        self._after_change()
        return changed, left

    def undo_latest_agent(self, *_args):
        """Undo the last step of the history of the agent (a turn, or a "back to before"), from this panel: going
        back must be taken back whatever section of the dock is open. Through the chat when there is one, which keeps
        its thread in step."""
        busy = self._busy()
        if busy:
            self._say(busy, warning=True)
            return None
        chat = self._chat()
        undo = getattr(chat, "_on_undo", None) if chat is not None else None
        if callable(undo):
            step = getattr(self._dock, "_step_agent_from_dock", None)
            if callable(step):
                step(chat, True, named=False)  # out of the focus of the agent, what the chat says goes to the bar too
            else:
                undo()
            self._after_change()
            return True
        from ...adapters.agent.turn_checkpoint import TurnCheckpoint
        restored, left = TurnCheckpoint().undo()
        message = (_agent_tr("Restored: {}.").format(", ".join(restored)) if restored
                   else _agent_tr("Nothing to restore."))
        self._say(message + left_as_is(left, undo=True), warning=not restored or bool(left))
        self._after_change()
        return bool(restored)

    def _canvas(self):
        iface = getattr(self._dock, "iface", None)
        if iface is None:
            from qgis.utils import iface
        return iface.mapCanvas() if iface is not None else None

    def _say(self, text: str, warning: bool = False) -> None:
        try:
            from ...infrastructure.feedback import show_success, show_warning
            (show_warning if warning else show_success)(text)
        except Exception:
            logger.debug("History: %s", text)

    def teardown(self) -> None:
        self._turns_cache = None
        self._timer.stop()
        for signal, slot in self._connections:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._connections = []
        for button in self.buttons:
            try:
                button.removeEventFilter(self)
            except RuntimeError:
                pass
        self.buttons = []
        menu = getattr(self._compare, "menu", None)
        if self.history_action is not None:
            try:
                self.history_action.triggered.disconnect(self._open_from_compare)
            except (TypeError, RuntimeError):  # never connected (a setup stopped half way), or deleted
                pass
        for action in (self.history_action, self._separator):
            try:
                if action is not None and menu is not None:
                    menu.removeAction(action)
            except RuntimeError:
                pass
        self.history_action = self._separator = None
        saved = getattr(self._dock, "_fm_undo_tooltips", None)
        try:
            for name, tip in zip((UNDO_BUTTON, REDO_BUTTON), saved or ()):
                button = getattr(self._dock, name, None)
                if button is not None:
                    button.setToolTip(tip)  # without the history, the tooltips of the .ui
        except RuntimeError:  # the dock is being deleted
            pass
        self.close_panel()
