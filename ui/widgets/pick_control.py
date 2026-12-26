# -*- coding: utf-8 -*-
"""A list to choose one thing from, with the one before and the one after beside it: « ◀ [Port] ▶ ». Several of them in
a card follow one another, the places of the district chosen under the districts (the mockup of 16/12/2026).

The card « Choose » of EXPLORING, on three lines (lot 5, docs/superpowers/specs/2026-12-22-widget-choisir-une-plusieurs-
design.md): « One · Several · Expression »; the list, or the field of several that opens their list (« Port, Bar +2 »,
nothing ticked is all of them), or the expression; « Shown by » and the field the list is written with. What was chosen
stays when the mode changes, the first alone when it goes back to one.

The host gives what there is to choose (``set_options``), as the other choices leave it. A layer too large to read is
searched as the list of one feature of EXPLORING searches it (``set_searched``, QgsFeaturePickerWidget): what is chosen
is still a key."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import logging

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSize, Qt, QStringListModel, QTimer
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
from .row_controls import RowControl, SearchField, _tr, number_text
from .segments import Segments
from .tab_chain import chain, names_joined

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
# What the panel says of a layer it does not read (ui/controllers/widgets_driver.py), translated there
TOO_MANY = "This layer has too many features to list them."
WATCHED = "fm_pick_watched"  # a widget of the picker whose gestures are heard already


def _scalar(value: Any) -> Any:
    """A key as the project stores it: a number or a text; None for NULL or anything else."""
    return value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None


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


def neighbour_expression(field: str, key: str, value: Any, key_value: Any, forward: bool,
                         quote_field: Any, quote_value: Any) -> str:
    """What keeps the features after (``forward``) or before the one whose ``field`` is ``value`` and whose ``key`` is
    ``key_value``, in the order of their names then of their keys; "" without a name to start from."""
    if value is None or key_value is None:
        return ""
    side = ">" if forward else "<"
    name, own = quote_field(field), quote_field(key)
    return (f"{name} {side} {quote_value(value)} OR ({name} = {quote_value(value)} "
            f"AND {own} {side} {quote_value(key_value)})")


class PickControl(RowControl):
    def __init__(self, widget: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(widget, parent)
        self.options: List[Tuple[Any, str]] = []
        self._read = False  # whether its options were given once
        self._loading = False  # its fields are filled by the program, not typed
        self.searching = False  # its layer is searched (``set_searched``), not listed
        self.picker: Any = None  # the QgsFeaturePickerWidget of the search, made at the first one
        self._searched: Any = None  # (layer, field, key) the picker shows
        self._user_acted = False  # a hand on the picker since the program set it
        self._typing = False  # a name being typed in the picker: what it shows meanwhile is no choice
        self._settling = False  # an entry taken from its list: the name typed is not forgotten
        self._note = ""  # why its layer is not read (``set_unread``)
        self._title = ""  # the name of the widget, for a screen reader (``name_fields``)
        self._stage: Optional[str] = None  # the filter of its layer without what its panel wrote (``set_searched``)
        self._copy: Any = None  # (the layer, the filter, its copy with the filter) the picker reads
        self._old: Any = None  # the copy it read before, deleted once it reads the new one
        self._uncopied: Any = None  # (layer, filter) that could not be copied
        self._fid: Any = None  # the id of the feature chosen in the layer the picker reads, None for none
        self._hold = QTimer(self)  # the picker back on the choice once it read its list again
        self._hold.setSingleShot(True)
        self._hold.setInterval(0)
        self._hold.timeout.connect(self._hold_choice)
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
        self._row = row  # the picker comes beside the list, at the first search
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
        self.search = SearchField(box)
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
        if self._read and options == self.options and not self.searching:
            return
        self.options, self._read = options, True
        self._leave_search()
        self._note = ""
        self._fill()

    def set_unread(self, note: str = "") -> None:
        """Its layer is not read (too many features, a web service): what was chosen can be given up, not changed."""
        self._read = False
        self.options = []
        self._leave_search()
        self._note = note
        self._fill()

    def set_searched(self, stage: Optional[str] = None) -> None:
        """Its layer has too many features to list: it is searched as the list of one feature of EXPLORING searches
        it, by QGIS. Several of them are still too many to tick.

        Args:
            stage: The filter of the layer without what its panel wrote on it, read through a copy of the layer: its
                own choice does not hide the other features. None: the layer as it is.
        """
        if not self._fields_read:
            self._fill_fields()
        self._read = False
        self.options = []
        self.searching, self._stage = True, stage
        self._note = QCoreApplication.translate("AgentWidgets", TOO_MANY)
        self._fill()

    def _leave_search(self) -> None:
        """Its layer is listed again, or not read: the picker lets go of the layer it searched."""
        if not self.searching:
            return
        self.searching, self._stage = False, None
        if self.picker is not None:
            self._loading = True
            try:
                self.picker.setLayer(None)
            finally:
                self._loading = False
        self._searched = None
        self._drop_copy()

    def _searched_layer(self) -> Any:
        """The layer the picker reads: a copy of its layer with the filter of the stage, or with its own filter without
        a stage. Never the layer of the project, but when it cannot be copied: its filter changes under the picker
        while it reads (an access violation of QGIS that EXPLORING guards against, filter_mate_dockwidget.py)."""
        live = self._layer()
        if live is None:
            return None
        try:
            stage = self._stage if self._stage is not None else (live.subsetString() or "")
        except (AttributeError, RuntimeError):
            return live
        if self._copy is not None and self._copy[0] is live and self._copy[1] == stage:
            return self._copy[2]
        if self._uncopied == (live, stage):
            return live  # tried already: not at each reading
        copy = self._copy_of(live, stage)
        if copy is None:
            self._uncopied = (live, stage)
            return live
        if self._old is not None:
            self._old[2].deleteLater()  # never read by the picker: the one it reads is the current one
        self._copy, self._old = (live, stage, copy), self._copy
        return copy

    def _copy_of(self, live: Any, stage: str) -> Any:
        """``live`` filtered by ``stage``, owned by the control; None when it cannot be. A GeoPackage is opened again
        rather than cloned: while a clone lives, the layer of the project counts -1 features after each filter
        (``whole_layer._bare_ogr``)."""
        try:
            if live.providerType() == "ogr":
                from ...adapters.qgis import whole_layer
                copy = whole_layer._bare_ogr(live)
            else:
                copy = live.clone()
            if copy is None:
                return None
            if (copy.subsetString() or "") != stage and not copy.setSubsetString(stage):
                copy.deleteLater()
                return None
            copy.setParent(self)  # deleted with the control, whatever happens to the stage
            return copy
        except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("A layer searched was not copied", exc_info=True)
            return None

    def _drop_copy(self, kept: Any = None) -> None:
        """Delete the copies the picker no longer reads."""
        for held in (self._old, self._copy):
            if held is not None and held[2] is not kept:
                held[2].deleteLater()
        self._old = None
        if self._copy is not None and self._copy[2] is not kept:
            self._copy = None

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
        searched = self.searching and mode == SINGLE
        self.modes.set_current(mode)
        self._show_lines()
        for part in (self.previous, self.next):
            part.setVisible(mode == SINGLE)
        self.list.setVisible(mode == SINGLE and not searched)
        if self.picker is not None:
            self.picker.setVisible(searched)
        self.several.setVisible(several)
        # Not read: there is nothing to tick, and the field says why
        self.several.setEnabled(self._read or not self._note)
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
            if not self.several.isEnabled():
                self.several.setToolTip(self._note)
            return
        self.several.hidePopup()
        if searched:
            self._show_searched()
            return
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

    # --- a layer searched ----------------------------------------------------------------

    def _build_picker(self) -> None:
        """The list of one feature of EXPLORING, in the place of the list, between the arrows of the list: those of
        QGIS go through the first features it fetched only, then to its empty entry, which would clear the choice."""
        from qgis.gui import QgsFeaturePickerWidget  # late: the tests give their own
        self.picker = QgsFeaturePickerWidget(self)
        self.picker.setObjectName("mFeaturePickerWidget_widget_pick")
        self.picker.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.picker.setAllowNull(True)
        if hasattr(self.picker, "setShowBrowserButtons"):
            self.picker.setShowBrowserButtons(False)  # its own ◀ ▶ are those of the list (``_step``)
        try:
            from .custom_widgets import apply_feature_picker_fetch_limit
            apply_feature_picker_fetch_limit(self.picker)  # before its layer: its model fetches once, with the limit
        except (ImportError, AttributeError, RuntimeError, TypeError):
            logger.debug("The fetch limit of the search of a list is not set", exc_info=True)
        self._row.insertWidget(self._row.indexOf(self.list), self.picker, 1)
        chain(self.list, [self.picker])  # made after the order of Tab was
        from . import wheel_guard
        wheel_guard.guard_input_wheel(self.picker, lists=True)  # scrolling the panel over it chooses nothing
        self.picker.featureChanged.connect(self._found)
        self._watch(self.picker)
        combo = self.picker.findChild(QComboBox)
        if combo is not None:
            # Its empty entry is « NULL » in QGIS: its line stays empty, « All » in grey, a name is typed at once
            combo.currentIndexChanged.connect(lambda *_args: self._blank_null())
            listed = combo.model()
            # QGIS reads its list again when it likes (the text searched cleared, a slow source): it may then stand
            # on another entry; it is brought back to the choice once it is done (``spatial_row``)
            for signal in (listed.modelReset, listed.rowsInserted, listed.layoutChanged, combo.currentIndexChanged):
                signal.connect(lambda *_args: self._hold.start())
            if combo.lineEdit() is not None:
                combo.lineEdit().setPlaceholderText(_tr("All"))
        self._name_picker()

    def _show_searched(self, again: bool = False) -> None:
        """The picker on its layer, written with the field of the widget, on the feature chosen (on its empty entry
        when there is none, or when its key is no longer in the layer: the choice stays, as a list keeps one left
        out). What the picker reports of it is no choice."""
        layer = self._searched_layer()
        if self.picker is None:
            if layer is None:
                return
            self._build_picker()
        field, key = str(self.widget.get("field") or ""), self._chosen()
        shown = (layer, field, key)
        if shown == self._searched and not again:
            return
        self._loading = True
        try:
            if self._searched is None or self._searched[1] != field:
                from qgis.core import QgsExpression
                self.picker.setDisplayExpression(QgsExpression.quotedColumnRef(field) if field else "")
            if self._searched is None or self._searched[0] is not layer:
                self.picker.setLayer(layer)
                self._drop_copy(kept=layer)  # after the picker took the new one
            feature = self._feature_of(layer, key) if key is not None and layer is not None else None
            self._fid = feature.id() if feature is not None else None
            if feature is not None:
                self.picker.setFeature(feature.id())
            else:
                from .custom_widgets import clear_feature_picker_feature
                clear_feature_picker_feature(self.picker)
        finally:
            self._loading = False
        self._blank_null()
        self._searched = shown
        self._user_acted = self._typing = False
        self.previous.setEnabled(key is not None)
        self.next.setEnabled(layer is not None)

    def _blank_null(self) -> None:
        """The line of the picker empty on its empty entry, rather than « NULL »: what is typed is the name alone."""
        combo = self.picker.findChild(QComboBox) if self.picker is not None else None
        edit = combo.lineEdit() if combo is not None else None
        if edit is None or self._typing:
            return
        try:
            from qgis.core import QgsApplication
            null = QgsApplication.nullRepresentation()
        except (ImportError, AttributeError, RuntimeError):
            return
        if isinstance(null, str) and edit.text() == null:
            edit.clear()

    def _feature_of(self, layer: Any, key: Any) -> Any:
        """The feature of ``layer`` whose key is ``key``; None when there is none, or it cannot be read."""
        try:
            from qgis.core import QgsFeatureRequest
            from ...adapters.native_filter.choice import key_expression
            expression = key_expression(self.widget.get("key") or None, [key],
                                        isinstance(key, (int, float)) and not isinstance(key, bool), single=True)
            if not expression:
                return None
            request = QgsFeatureRequest()
            request.setFilterExpression(expression)
            request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
            request.setLimit(1)
            return next(iter(layer.getFeatures(request)), None)
        except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("The feature chosen in a list searched is not read", exc_info=True)
            return None

    def _found(self, feature: Any) -> None:
        """A feature taken in the picker by the user: its key and its name, read on the whole feature (the picker
        holds what it shows only). The empty entry is « All ». What the picker reports by itself, as it reads its
        model again (a slow source answers late), or while a name is typed, is no choice."""
        if self._loading or not self._user_acted or self._typing:
            return
        if (feature is None or not feature.isValid()) and not self._on_empty_entry():
            return  # a feature set by program and not read yet is told as none first
        self._user_acted = False
        self._take(feature)

    def _on_empty_entry(self) -> bool:
        try:
            from .custom_widgets import feature_picker_is_empty
            return bool(feature_picker_is_empty(self.picker))
        except (ImportError, AttributeError, RuntimeError, TypeError):
            return False

    def _take(self, feature: Any) -> None:
        """``feature`` of the layer searched becomes the choice (None: « All »)."""
        layer = self._searched_layer()
        key, name = None, ""
        if feature is not None and feature.isValid() and layer is not None:
            whole = layer.getFeature(feature.id())
            key = _scalar(whole.attribute(self.widget.get("key") or ""))
            if key is None:  # a feature without a key cannot be chosen: the picker goes back to the choice
                self._show_searched(again=True)
                return
            value = whole.attribute(self.widget.get("field") or "")
            name = said(value if _scalar(value) is not None else key, True)
        self._unsearch()
        if key == self._chosen():
            return
        self.widget = choose(self.widget, key, name)
        self._searched = (layer, str(self.widget.get("field") or ""), key)
        self._fid = feature.id() if key is not None else None
        self.previous.setEnabled(key is not None)
        self._emit()

    def _hold_choice(self) -> None:
        """The picker on the feature chosen again, when it stands on another one by itself; not while the user is at
        it (a name typed, an entry pressed)."""
        if self.picker is None or not self.searching or self._typing or self._loading or self._user_acted \
                or self._settling:
            return
        try:
            shown = self.picker.feature()
            fid = shown.id() if shown is not None and shown.isValid() else None
        except (AttributeError, RuntimeError):
            return
        if fid == self._fid:
            return
        self._loading = True
        try:
            if self._fid is not None:
                self.picker.setFeature(self._fid)
            else:
                from .custom_widgets import clear_feature_picker_feature
                clear_feature_picker_feature(self.picker)
        finally:
            self._loading = False
        self._blank_null()

    def _step_searched(self, forward: bool) -> None:
        """The feature after the one chosen, or before it, by name through the whole layer searched; before the first
        one is « All », as in the list. A layer that cannot be read, or a choice without a name, keeps the choice."""
        read, feature = self._neighbour(forward)
        if not read or feature is None and forward:
            return
        self._take(feature)
        if self.picker is not None:
            self._show_searched(again=True)

    def _neighbour(self, forward: bool) -> Tuple[bool, Any]:
        """``(read, feature)``: the feature whose name comes after the one of the choice (``forward``) or before it, by
        its key among the same names; the first one without a choice; None at the end of the layer. ``read`` is False
        when the layer cannot be read, or the choice has no name to follow."""
        layer, field, key = self._searched_layer(), str(self.widget.get("field") or ""), str(self.widget.get("key") or "")
        if layer is None or not field or not key:
            return False, None
        try:
            from qgis.core import QgsExpression, QgsFeatureRequest
            value = key_value = None
            chosen = self._chosen()
            current = self._feature_of(layer, chosen) if chosen is not None else None
            if current is not None:
                value, key_value = current.attribute(field), chosen
                if value is None or not isinstance(value, str) and callable(getattr(value, "isNull", None)) \
                        and value.isNull():
                    return False, None  # a choice without a name: no order to follow
            elif chosen is not None:
                return False, None  # its feature is not in the layer: no place to start from
            expression = neighbour_expression(field, key, value, key_value, forward, QgsExpression.quotedColumnRef,
                                              QgsExpression.quotedValue)
            request = QgsFeatureRequest()
            if expression:
                request.setFilterExpression(expression)
            request.addOrderBy(QgsExpression.quotedColumnRef(field), forward)
            request.addOrderBy(QgsExpression.quotedColumnRef(key), forward)
            request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
            request.setLimit(1)
            return True, next(iter(layer.getFeatures(request)), None)
        except (ImportError, AttributeError, RuntimeError, TypeError, ValueError, KeyError):
            logger.debug("The next feature of a list searched is not read", exc_info=True)
            return False, None

    def _unsearch(self) -> None:
        """The list of the picker no longer limited to the text searched, which QGIS keeps after a choice: the arrows
        go through the whole layer again (``spatial_row._unsearch``)."""
        combo = self.picker.findChild(QComboBox) if self.picker is not None else None
        if combo is None or combo.model().metaObject().className() != "QgsFeaturePickerModel":
            return  # cast only what is one
        try:
            from qgis.core import QgsFeaturePickerModel
            from qgis.PyQt import sip
            model = sip.cast(combo.model(), QgsFeaturePickerModel)
            if model.filterValue():
                model.setFilterValue("")
        except (ImportError, AttributeError, RuntimeError, TypeError):
            logger.debug("The text searched in a list was not cleared", exc_info=True)

    def _watch(self, widget: QWidget) -> None:
        """Hear the hand on the picker: a press or a key at it or at what it holds, its popups and the entries taken
        from its list; the widgets it makes later as they come."""
        for each in [widget, *widget.findChildren(QWidget)]:
            each.installEventFilter(self)  # once, however often: Qt keeps one filter per object
            if each.property(WATCHED):
                continue
            each.setProperty(WATCHED, True)
            if isinstance(each, QComboBox):
                each.activated.connect(self._settle)
                view = each.view()
                if view is not None:
                    view.installEventFilter(self)
                    view.viewport().installEventFilter(self)
            if isinstance(each, QLineEdit):
                each.textEdited.connect(self._name_typed)
        for completer in widget.findChildren(QCompleter):
            if not completer.property(WATCHED):
                completer.setProperty(WATCHED, True)
                completer.activated[str].connect(self._settle)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._user_acted = True
            if kind == QEvent.Type.MouseButtonPress and not isinstance(watched, QLineEdit):
                self._typing = False  # an arrow, the list: what the picker then shows is chosen
        elif kind == QEvent.Type.FocusOut and isinstance(watched, QLineEdit) and self._typing and event.reason() not in (
                Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
            self._name_left()  # the field left: its popup, or another window, is not leaving it
        elif kind == QEvent.Type.ChildPolished and isinstance(event.child(), QWidget) and self.picker is not None \
                and (watched is self.picker or self.picker.isAncestorOf(watched)):
            self._watch(event.child())
        return super().eventFilter(watched, event)

    def _name_typed(self, *_args: Any) -> None:
        if not self._loading:
            self._typing = True

    def _settle(self, *_args: Any) -> None:
        """An entry taken from the list of the picker (its popup, its completer): the feature it then shows is the
        choice, once the picker has taken it."""
        self._typing, self._user_acted, self._settling = False, True, True
        QTimer.singleShot(0, self._take_shown)

    def _take_shown(self) -> None:
        self._settling = False
        if self.picker is not None and self.searching:
            self._found(self.picker.feature())

    def _name_left(self) -> None:
        """A name typed and left without an entry taken is no choice: the picker goes back to the choice."""
        if self._typing and not self._settling:
            self._typing = False
            QTimer.singleShot(0, self._forget_name)

    def _forget_name(self) -> None:
        if not self._settling and self.searching:
            self._unsearch()
            self._show_searched(again=True)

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
        if self.searching and mode_of(self.widget) == SINGLE:
            self._step_searched(by > 0)
            return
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
        return True

    def name_fields(self, name: str) -> None:
        self._title = name
        for field in (self.list, self.ticks, self.expression, *self.expression.findChildren(QComboBox)):
            field.setAccessibleName(name)
        if self.picker is not None:
            self._name_picker()
        for field in (self.modes, self.several):
            field.name_fields(name)
        for button in (self.previous, self.next):
            button.setAccessibleName(names_joined(button.toolTip(), name))
        self.search.setAccessibleName(names_joined(self.search.placeholderText(), name))
        for field in (self.shown, *self.shown.findChildren(QComboBox)):
            field.setAccessibleName(names_joined(self.shown_label.text(), name))

    def _name_picker(self) -> None:
        for field in (self.picker, *self.picker.findChildren(QComboBox)):
            field.setAccessibleName(self._title)

    def name_width(self) -> int:
        self.name.ensurePolished()
        return min(MOST_NAME_WIDTH, self.name.sizeHint().width() + 2) if self.name.text() else 0

    def set_name_width(self, width: int) -> None:
        self.name.setFixedWidth(width) if width else self.name.setMinimumWidth(0)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        lines = [HEIGHT] + [part.sizeHint().height() for part in (self.modes, self.shown_by) if not part.isHidden()]
        return QSize(120, sum(lines) + LINES_GAP * (len(lines) - 1))
