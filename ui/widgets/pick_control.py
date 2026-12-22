# -*- coding: utf-8 -*-
"""A list to choose one thing from, with the one before and the one after beside it: « ◀ [Port] ▶ ». Several of them in
a card follow one another, the places of the district chosen under the districts (the mockup of 16/12/2026).

The card « Choose » of EXPLORING, on three lines (lot 5, docs/superpowers/specs/2026-12-22-widget-choisir-une-plusieurs-
design.md): « One · Several · Expression »; the list, or the field of several that opens their list (« Port, Bar +2 »,
nothing ticked is all of them), or the expression; « Shown by » and the field the list is written with. What was chosen
stays when the mode changes, the first alone when it goes back to one.

The host gives what there is to choose (``set_options``), as the other choices leave it."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import logging

from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt, QStringListModel
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QComboBox, QCompleter, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ...core.modules.choosers import (
    CUSTOM, MOST_SEVERAL, MULTIPLE, SINGLE, by_value, choose, choose_several, filters_by_expression, mode_of,
    with_mode,
)
from ...core.modules.spatial import MAX_EXPRESSION
from .check_field import CheckField
from .row_controls import RowControl, _tr, number_text
from .segments import Segments

logger = logging.getLogger(__name__)

HEIGHT, STEP = 30, 28  # px
TYPED_FROM = 50  # options: a longer list is searched by typing
MOST_OPTIONS = 20_000
MOST_NAME_WIDTH = 110  # px of the names at the left of the lists of a card
SEARCHED_FROM = 7  # options: the list of several has a search
SEVERAL_LINES = 12  # lines of the list of several in view, then it scrolls
LINES_GAP = 4  # px between its three lines
_KEY = Qt.ItemDataRole.UserRole
# The arrows of the list of one feature of EXPLORING (QgsFeaturePickerWidget)
ARROWS = {False: "/mActionArrowLeft.svg", True: "/mActionArrowRight.svg"}
# What the spatial filter says of an expression that does not select (ui/widgets/spatial_row.py), translated there
NOT_A_SELECTION = ("Not read as a selection: the filter is skipped. Write a comparison, such as "
                   "starts_with(\"name\", 'A') = true.")


def _words(text: str) -> str:
    """The words of the segments of EXPLORING (ui/layout/native_duo.py), translated there."""
    return QCoreApplication.translate("DockChrome", text)


def said(value: Any, name: bool = False) -> str:
    """A value as a list or a card shows it. A whole number that names a feature (a code, a year) is written as it is;
    elsewhere its thousands stand apart from five figures on, « 2026 » and « 12 000 »."""
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return _tr("Yes") if value else _tr("No")
    if isinstance(value, int) and (name or abs(value) < 10_000):
        return str(value)
    return number_text(value) if isinstance(value, (int, float)) else str(value)


def said_field(value: Any, date: bool = False, name: bool = False) -> str:
    """``said``, a day in the order of the language of QGIS."""
    if date and isinstance(value, str):
        from .period_control import said_day
        return said_day(value)
    return said(value, name)


def _arrow(forward: bool) -> Optional[QIcon]:
    """The arrow QGIS draws beside the list of one feature of EXPLORING; None outside QGIS."""
    try:
        from qgis.core import QgsApplication
        icon = QgsApplication.getThemeIcon(ARROWS[forward])
    except (ImportError, AttributeError, RuntimeError, TypeError):
        return None
    return icon if isinstance(icon, QIcon) and not icon.isNull() else None


def step_button(parent: QWidget, forward: bool) -> QPushButton:
    icon = _arrow(forward)
    button = QPushButton("" if icon is not None else ("›" if forward else "‹"), parent)
    if icon is not None:
        button.setIcon(icon)
    button.setObjectName("pushButton_step_next" if forward else "pushButton_step_previous")
    button.setProperty("fm_step", "true")
    button.setFixedSize(STEP, HEIGHT)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    tip = _tr("Next") if forward else _tr("Previous")
    button.setToolTip(tip)
    button.setAccessibleName(tip)
    button.setEnabled(False)
    return button


class PickControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self.options: List[Tuple[Any, str]] = []
        self._read = False  # whether its options were given once
        self._loading = False  # its fields are filled by the program, not typed
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(LINES_GAP)
        self.modes = Segments(((SINGLE, _words("One"), _words("One feature")),
                               (MULTIPLE, _words("Several"), _words("Several features, checked in a list")),
                               (CUSTOM, _words("Expression"), _words("The features an expression keeps"))), self)
        self.modes.setObjectName("frame_widget_pick_modes")
        self.modes.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.modes.set_current(mode_of(self.widget))
        self.modes.chosen.connect(self._choose_mode)
        column.addWidget(self.modes)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.name = QLabel(self)
        self.name.setObjectName("label_widget_pick_name")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setProperty("fm_muted", True)
        self.name.hide()
        self.previous, self.next = (step_button(self, forward) for forward in (False, True))
        self.list = QComboBox(self)
        self.list.setObjectName("comboBox_widget_pick")
        self.list.setFixedHeight(HEIGHT)
        self.list.setMinimumWidth(0)
        self.list.setMinimumContentsLength(6)
        self.list.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.list.setMaxVisibleItems(14)
        self._texts = QStringListModel(self)
        self.list.setModel(self._texts)
        self.several = CheckField(self, "comboBox_widget_pick_several",
                                  str(self.widget.get("title") or self.widget.get("field") or ""))
        self.several.setFixedHeight(HEIGHT)
        self.several.set_content(*self._several_list())
        # Nothing ticked keeps all of them: « All » unticks them, and « None » would say the same
        self.several.popup.buttons[1].hide()
        self.several.all_wanted.connect(self._tick_all)
        from qgis.gui import QgsFieldExpressionWidget  # late: the tests give their own
        self.expression = QgsFieldExpressionWidget(self)
        self.expression.setObjectName("mFieldExpressionWidget_widget_pick_expression")
        self.expression.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Each key: fieldChanged(str) alone comes only once the editing finishes (Return, focus out)
        self.expression.fieldChanged[str, bool].connect(self._expression_typed)
        self._named = False  # in a card of lists, its name at its left (``set_name``)
        for part, stretch in ((self.name, 0), (self.previous, 0), (self.list, 1), (self.next, 0), (self.several, 1),
                              (self.expression, 1)):
            row.addWidget(part, stretch)
        column.addLayout(row)
        self.shown_by = QWidget(self)
        self.shown_by.setObjectName("widget_pick_shown_by")
        line = QHBoxLayout(self.shown_by)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        self.shown_label = QLabel(_words("Shown by"), self.shown_by)
        self.shown_label.setObjectName("label_widget_pick_shown_by")
        self.shown_label.setProperty("fm_muted", "true")
        self.shown = QgsFieldExpressionWidget(self.shown_by)
        self.shown.setObjectName("mFieldExpressionWidget_widget_pick_shown_by")
        self.shown.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.shown_label.setBuddy(self.shown)
        try:  # once the editing is over (Return, focus out) or a field taken in its list, not at each key
            self.shown.fieldChanged[str].connect(self._shown_typed)
        except (KeyError, TypeError, AttributeError):  # the one of the tests says each change
            self.shown.fieldChanged[str, bool].connect(self._shown_typed)
        line.addWidget(self.shown_label)
        line.addWidget(self.shown, 1)
        column.addWidget(self.shown_by)
        self.list.activated.connect(lambda index: self._choose(index))
        self.previous.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        self._fields_read = False  # whether its fields have their layer (``_fill_fields``)
        self._fill_fields()
        self._fill()

    def _layer(self) -> Any:
        """Its layer in the project, None when it is not there (outside QGIS too)."""
        try:
            from ...adapters.modules.store import layer_of
            return layer_of(self.widget)
        except (ImportError, AttributeError, RuntimeError, TypeError):
            logger.debug("The layer of a list is not read", exc_info=True)
            return None

    def _fill_fields(self) -> None:
        """The layer of its expression and of « Shown by », and what they hold."""
        layer = self._layer()
        self._fields_read = layer is not None
        self._loading = True
        try:
            for field in (self.expression, self.shown):
                field.setLayer(layer)
            self.expression.setField(str(self.widget.get("expression") or ""))
            self.shown.setField(str(self.widget.get("field") or ""))
        finally:
            self._loading = False
        # A list of values: the field is what it filters, changed in its form; a list of features writes their names
        # with it, as in EXPLORING
        values = by_value(self.widget)
        self.shown.setEnabled(not values)
        self.shown.setToolTip(QCoreApplication.translate("Modules", "Edit widget") if values else "")

    def _several_list(self):
        """The values to tick, and a search above them when they are many: what the field of several opens."""
        box = QWidget(self)
        column = QVBoxLayout(box)
        column.setContentsMargins(4, 4, 4, 4)
        column.setSpacing(2)
        self.search = QLineEdit(box)
        self.search.setObjectName("lineEdit_widget_pick_search")
        self.search.setPlaceholderText(_tr("Type a name"))
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search_several)
        self.ticks = QListWidget(box)
        self.ticks.setObjectName("listWidget_widget_pick_several")
        self.ticks.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ticks.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.ticks.itemChanged.connect(self._ticked)
        column.addWidget(self.search)
        column.addWidget(self.ticks)
        return box, self.search

    # --- what there is to choose -------------------------------------------------------

    def set_options(self, options: Sequence[Tuple[Any, Any]]) -> None:
        """``[(key, name)]``, in their order."""
        options = [(key, said(name if name is not None else key, True)) for key, name in options[:MOST_OPTIONS]]
        if not self._fields_read:
            self._fill_fields()  # its layer came after it was built (a project being read)
        if self._read and options == self.options:
            return
        self.options, self._read = options, True
        self._fill()

    def set_unread(self, _note: str = "") -> None:
        """Its layer is not read (too many features, a web service): what was chosen can be given up, not changed."""
        self._read = False
        self.options = []
        self._fill()

    def _chosen(self) -> Any:
        return self.widget["chosen"][0] if self.widget.get("chosen") else None

    def _index(self) -> int:
        """The place of the choice in the list, 0 for none (« All »)."""
        chosen = self._chosen()
        return 0 if chosen is None else next(
            (index for index, (key, _name) in enumerate(self.options, 1) if key == chosen), -1)

    def _fill(self) -> None:
        mode = mode_of(self.widget)
        several = mode == MULTIPLE
        self.modes.set_current(mode)
        self._show_lines()
        for part in (self.previous, self.list, self.next):
            part.setVisible(mode == SINGLE)
        self.several.setVisible(several)
        self.expression.setVisible(mode == CUSTOM)
        if mode == CUSTOM:
            self.several.hidePopup()
            if not self._timer.isActive() and self._typed_expression() != (self.widget.get("expression") or ""):
                self._loading = True
                try:  # the field says what filters
                    self.expression.setField(str(self.widget.get("expression") or ""))
                finally:
                    self._loading = False
            self._say_expression(str(self.widget.get("expression") or ""))
            return
        if several:
            self._fill_several()
            return
        self.several.hidePopup()
        self.list.blockSignals(True)
        every = _tr("All ({})").format(number_text(len(self.options))) if self._read else _tr("All")
        names = [name for _key, name in self.options]
        index = self._index()
        if index < 0:  # chosen, and left out by another choice since: it is still said
            self.options = [(self._chosen(), said(self.widget.get("name") or self._chosen(), True))] + self.options
            names, index = [self.options[0][1]] + names, 1
        self._texts.setStringList([every] + names)
        self._typed(len(self.options) > TYPED_FROM)
        self.list.setCurrentIndex(index)
        self.list.setToolTip(self.list.itemText(index))
        self.list.blockSignals(False)
        self._update_steps(index)

    def _typed(self, typed: bool) -> None:
        if typed == self.list.isEditable():
            return
        self.list.setEditable(typed)
        if not typed:
            return
        self.list.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        completer = QCompleter(self._texts, self.list)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.list.setCompleter(completer)
        edit = self.list.lineEdit()
        edit.setPlaceholderText(_tr("Type a name"))
        edit.editingFinished.connect(self._leave_typed)
        completer.activated[str].connect(lambda text: self._choose(self.list.findText(text)))

    def _leave_typed(self) -> None:
        """What was typed is a name of the list, or it was nothing."""
        edit = self.list.lineEdit()
        if edit is None:
            return
        index = self.list.findText(edit.text(), Qt.MatchFlag.MatchFixedString)
        if edit.text().strip() and index >= 0:
            self._choose(index)
        else:
            self._fill()

    def _show_lines(self) -> None:
        """In a card of lists, the name of each stands where « One · Several » would: the modes come back on a list of
        several or an expression alone, to bring it back to one; « Shown by » is in its form there."""
        mode = mode_of(self.widget)
        self.modes.setVisible(mode != SINGLE or not self._named)
        self.shown_by.setVisible(mode != CUSTOM and not self._named)

    def take_row(self, row: Dict[str, Any]) -> None:
        """Another choice, made elsewhere. Boxes ticked, or an expression typed, not sent yet stay, and are sent:
        another row of the panel that changed meanwhile does not take them back."""
        waiting = self._timer.isActive()
        held = ("chosen", "name", "mode", "expression")
        mine = {key: self.widget[key] for key in held if key in self.widget}
        self.widget, self.applied = dict(row), dict(row)
        if waiting:
            self.widget = dict({key: value for key, value in row.items() if key not in held}, **mine)
        self._fill()

    # --- several -----------------------------------------------------------------------

    def _several_options(self) -> List[Tuple[Any, str]]:
        """What there is to tick: those chosen that other choices left out since stay, first, with their name."""
        known = {key for key, _name in self.options}
        chosen = list(self.widget.get("chosen") or [])
        kept = [(key, said(self.widget.get("name") if index == 0 and self.widget.get("name") else key, True))
                for index, key in enumerate(chosen) if key not in known]
        return kept + self.options

    def _fill_several(self) -> None:
        options, chosen = self._several_options(), set(self.widget.get("chosen") or [])
        self.ticks.blockSignals(True)
        self.ticks.clear()
        for key, name in options:
            item = QListWidgetItem(name, self.ticks)
            item.setToolTip(name)
            item.setData(_KEY, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if key in chosen else Qt.CheckState.Unchecked)
        self.ticks.blockSignals(False)
        self.search.setVisible(len(options) >= SEARCHED_FROM)
        self.several._focus = self.search if len(options) >= SEARCHED_FROM else self.ticks  # what the keyboard reaches
        self._search_several(self.search.text())
        line = self.ticks.sizeHintForRow(0) if options else self.ticks.fontMetrics().height() + 4
        self.ticks.setFixedHeight(max(1, min(len(options), SEVERAL_LINES)) * max(1, line) + 2 * self.ticks.frameWidth())
        self._say_several()

    def _say_several(self) -> None:
        """« Port, Bar +2 », or « All (N) » when nothing is ticked: it keeps all of them."""
        names = {key: name for key, name in self._several_options()}
        chosen = list(self.widget.get("chosen") or [])
        if chosen:
            self.several.set_names([names.get(key, said(key, True)) for key in chosen])
            return
        every = _tr("All ({})").format(number_text(len(self.options))) if self._read else _tr("All")
        self.several.set_names([every])

    def _search_several(self, text: str) -> None:
        needle = text.strip().casefold()
        for index in range(self.ticks.count()):
            item = self.ticks.item(index)
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    def _tick_all(self, _on: bool) -> None:
        """« All »: none ticked, which keeps all of them, as a list of one on « All (N) »."""
        self.ticks.blockSignals(True)
        for index in range(self.ticks.count()):
            self.ticks.item(index).setCheckState(Qt.CheckState.Unchecked)
        self.ticks.blockSignals(False)
        self._ticked()

    def _ticked(self, _item: Any = None) -> None:
        """Those ticked, those already chosen first in their order: the first keeps its name. More than a list holds
        are not taken: the box goes back, rather than a filter of a part of them."""
        ticked = [self.ticks.item(index).data(_KEY) for index in range(self.ticks.count())
                  if self.ticks.item(index).checkState() == Qt.CheckState.Checked]
        if len(ticked) > MOST_SEVERAL:
            self._fill_several()
            return
        held = set(ticked)
        before = [key for key in self.widget.get("chosen") or [] if key in held]
        kept = set(before)
        keys = before + [key for key in ticked if key not in kept]
        names = {key: name for key, name in self._several_options()}
        first = keys[0] if keys else None
        was = (self.widget.get("chosen") or [None])[0]
        name = self.widget.get("name") if first is not None and first == was and self.widget.get("name") \
            else names.get(first, "")
        self.widget = choose_several(self.widget, keys, name)
        self._say_several()
        self._timer.start()

    # --- the mode ------------------------------------------------------------------------

    def _choose_mode(self, mode: str) -> None:
        """One change: what waited for the pause (boxes ticked, an expression typed) is in the row it changes. Back
        on « Expression », the one its field kept filters again, as in EXPLORING."""
        if mode == mode_of(self.widget):
            return
        self._timer.stop()
        self.widget = with_mode(self.widget, mode)
        if mode == CUSTOM:
            typed = self._typed_expression()
            if len(typed) <= MAX_EXPRESSION and (not typed or self.expression.currentField()[2]):
                self.widget["expression"] = typed
        self._fill()
        self._emit()

    # --- an expression -----------------------------------------------------------------

    def _typed_expression(self) -> str:
        text, is_expression, _valid = self.expression.currentField()
        return (text if is_expression else self.expression.asExpression()).strip() if text else ""

    def _expression_typed(self, *_args: Any) -> None:
        """Sent once the typing pauses. Not taken while QGIS cannot read it (« "stars" > » being typed), nor longer
        than a project keeps: the one before filters, and the field says why."""
        if self._loading or mode_of(self.widget) != CUSTOM:
            return
        typed = self._typed_expression()
        valid = not typed or self.expression.currentField()[2]
        too_long = len(typed) > MAX_EXPRESSION
        self._say_expression(typed, too_long)
        if too_long or not valid:
            # What filters stays; anything else waiting is still sent
            self.widget = dict(self.widget, expression=self.applied.get("expression") or "")
            if self.widget == self.applied:
                self._timer.stop()
            return
        if typed != (self.widget.get("expression") or ""):
            self.widget = dict(self.widget, expression=typed)
            self._timer.start()

    def _say_expression(self, typed: str, too_long: bool = False) -> None:
        """Why the expression in its field does not filter, as the spatial filter says it."""
        shows = bool(typed) and not filters_by_expression(dict(self.widget, expression=typed))
        self.expression.setToolTip(_tr("The widget expression is too long.") if too_long else
                                   QCoreApplication.translate("Modules", NOT_A_SELECTION) if shows else "")

    # --- « Shown by » --------------------------------------------------------------------

    def _shown_typed(self, *_args: Any) -> None:
        """Another field of the layer to write the list of features with, as in EXPLORING: the widget is made again
        with it, and its layer read again; what was chosen stays, by its key. An expression, or what is not a field,
        goes back to the field."""
        if self._loading or by_value(self.widget):
            return
        text, is_expression, _valid = self.shown.currentField()
        field = str(self.widget.get("field") or "")
        if is_expression or not text:
            self._loading = True
            try:
                self.shown.setField(field)
            finally:
                self._loading = False
            return
        if text == field:
            return
        self.flush()
        # The name of the choice was written with the other field: the list gives the new one
        self.widget = dict({key: value for key, value in self.widget.items() if key != "name"}, field=text)
        self._emit()

    # --- chosen ------------------------------------------------------------------------

    def _choose(self, index: int) -> None:
        key, name = self.options[index - 1] if 0 < index <= len(self.options) else (None, "")
        if index < 0:
            return
        if key == self._chosen():
            self._fill()
            return
        self.widget = choose(self.widget, key, name)
        self._fill()
        self._emit()

    def _step(self, by: int) -> None:
        self._choose(max(0, min(len(self.options), self._index() + by)))

    def _update_steps(self, index: int) -> None:
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(0 <= index < len(self.options))

    # --- in a card of several ----------------------------------------------------------

    def set_name(self, text: str) -> bool:
        self.name.setText(text)
        self.name.setToolTip(text)
        self.name.setVisible(bool(text))
        self._named = bool(text)
        self._show_lines()
        self.list.setAccessibleName(text or str(self.widget.get("title") or self.widget.get("field") or ""))
        return True

    def name_width(self) -> int:
        self.name.ensurePolished()
        return min(MOST_NAME_WIDTH, self.name.sizeHint().width() + 2) if self.name.text() else 0

    def set_name_width(self, width: int) -> None:
        self.name.setFixedWidth(width) if width else self.name.setMinimumWidth(0)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        lines = [HEIGHT] + [part.sizeHint().height() for part in (self.modes, self.shown_by) if not part.isHidden()]
        return QSize(120, sum(lines) + LINES_GAP * (len(lines) - 1))
