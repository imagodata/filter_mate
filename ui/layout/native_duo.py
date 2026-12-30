# -*- coding: utf-8 -*-
"""EXPLORING and FILTERING as the mockup of 16/12/2026 shows them, with the row of tabs.

The same fields, moved and dressed: every field of the form keeps its name, its object and its signals, which the
agent, the favorites and the history drive. ``refresh`` puts each part where the state of the dock asks for it and can
be called at any time:

* with the rails, with the headers stacked, or while the layout of a panel is edited, the two sections are as they
  were in 5.1.1: a row and its button for each field, each row a thing to move;
* with the row of tabs, the source layer stands at the top of EXPLORING and one card says how to choose in it;
  FILTERING is three cards (``native_filtering.py``); and with the two sections in the dock, the band over the splitter
  names the choice and holds the relation and the distance.

A raster or a point cloud has its own groups in EXPLORING (``CoverageModeController``): the card gives them its place,
and they are cards as well (``ui/widgets/coverage_panels/panel_cards.py``).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QComboBox, QHBoxLayout, QLabel, QToolButton

from ..widgets.card_titles import CardTitles
from .mockup_layout import BARE

logger = logging.getLogger("FilterMate")

GROUPS = {"single_selection": "mGroupBox_exploring_single_selection",
          "multiple_selection": "mGroupBox_exploring_multiple_selection",
          "custom_selection": "mGroupBox_exploring_custom_selection"}
SHOWN_BY = {"single_selection": "mFieldExpressionWidget_exploring_single_selection",
            "multiple_selection": "mFieldExpressionWidget_exploring_multiple_selection"}
PICKER = "mFeaturePickerWidget_exploring_single_selection"
SEVERAL = "checkableComboBoxFeaturesListPickerWidget_exploring_multiple_selection"
MOST_ROWS = 10  # of the list of several features, then it scrolls
LIST_HOME = "horizontalLayout_exploring_multiple_feature_picker"
EXPORTED = "checkableComboBoxLayer_exporting_layers"
EXPORTED_KEY = "pushButton_checkable_exporting_layers"
FIELDS = {key: "mFieldExpressionWidget_exploring_" + key for key in GROUPS}
FOLLOW = "pushButton_checkable_filtering_auto_current_layer"
SELECT = "pushButton_checkable_exploring_selecting"
TAKES_AWAY = re.compile(r"[\s(]*NOT\b", re.IGNORECASE)  # a condition of a filter that hides what was chosen
BAND_ROWS = ("filtering.predicates", "filtering.buffer")  # their fields are in the band
FID_NULL = -(2 ** 63)  # the id of the empty row of the list of one feature (custom_widgets._FID_NULL)
TAKEN_BACK = ("single_selection", "multiple_selection")  # the groups « Clear » empties; an expression is the user's


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class _Hand(QObject):
    """Tells that the user clicked or typed in a list: what it holds changes by itself too, when it is read again."""

    def __init__(self, parent: Any, used: Any) -> None:
        super().__init__(parent)
        self._used = used

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if event.type() in (QEvent.Type.MouseButtonRelease, QEvent.Type.KeyPress):
            self._used()
        return False


class ChoiceCard(CardTitles):
    """The three groups of EXPLORING as one card, « Choose »: the group in use is shown, its segments name the three.

    The groups stay where they are and what they are (checked, folded, their fields): the dock, the agent and the
    favorites go on driving them. Each one has its own line of segments, so none of them moves while it is clicked.
    """

    used = pyqtSignal()  # the user chose here: not a list read again after a filter
    switched = pyqtSignal(str)  # to another group, by its segments
    listed = pyqtSignal()  # the rows of the list of several features came

    def __init__(self, dock: Any) -> None:
        super().__init__(dock)
        self._dock = dock
        self._titles: Dict[str, str] = {}
        self._segments: Dict[str, Any] = {}
        self._lines: Dict[str, Any] = {}
        self._follows_list = False
        self.several: Any = None  # the field of the features checked one by one
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(self._say_several)
        self._hand = _Hand(self, self.used.emit)

    def group(self, key: str) -> Any:
        return getattr(self._dock, GROUPS[key], None)

    def set_on(self, on: bool) -> None:
        groups = {key: self.group(key) for key in GROUPS}
        if on == self.on or any(group is None or group.layout() is None for group in groups.values()):
            return
        self.on = on
        if on:
            self._titles = {key: group.title() for key, group in groups.items()}
        for key, group in groups.items():
            if key not in self._segments:
                self._make(key, group)
            self._segments[key].setVisible(on)
            if key == "multiple_selection" and self.several is not None:
                self.several.setVisible(on)
            group.setTitle(_tr("Choose") if on else self._titles.get(key, group.title()))
            self.dress(group, on)
            self._name_the_list(key, on)
        self._arrows_around(on)
        self.sync()

    def _make(self, key: str, group: Any) -> None:
        from ..widgets.segments import Segments
        segments = Segments((("single_selection", _tr("One"), _tr("One feature")),
                             ("multiple_selection", _tr("Several"), _tr("Several features, checked in a list")),
                             ("custom_selection", _tr("Expression"), _tr("The features an expression keeps"))), group)
        segments.set_current(key)
        segments.chosen.connect(lambda wanted, own=key: self._choose(own, wanted))
        group.layout().insertWidget(0, segments)
        self._segments[key] = segments
        field = getattr(self._dock, FIELDS[key], None)
        if key == "custom_selection" and field is not None:
            for box in field.findChildren(QComboBox):
                box.activated.connect(lambda _row=0: self.used.emit())
                if box.lineEdit() is not None:
                    box.lineEdit().textEdited.connect(lambda _text="": self.used.emit())
            for button in field.findChildren(QToolButton):  # the expression builder
                button.pressed.connect(self.used)

    def segments(self, key: str) -> Any:
        return self._segments.get(key)

    def _choose(self, own: str, wanted: str) -> None:
        self._segments[own].set_current(own)  # its line names its own group: the other one comes with its own
        if wanted == own:
            return
        self.used.emit()
        button = self._segments[own].button(wanted)
        focused = button is not None and button.hasFocus()
        self._dock.exploring_groupbox_changed(wanted)
        self.sync()
        self.switched.emit(wanted)
        if focused:  # the keyboard stays on the segments
            self._segments[wanted].button(wanted).setFocus(Qt.FocusReason.OtherFocusReason)
        room = getattr(getattr(self._dock, "_fm_sections", None), "room", None)
        if room is not None:
            room.changed("exploring", True)

    # --- which group is shown ---------------------------------------------------------------

    def current(self) -> str:
        checked = [key for key in GROUPS if self.group(key) is not None and self.group(key).isChecked()]
        if len(checked) == 1:
            return checked[0]
        kept = getattr(self._dock, "current_exploring_groupbox", None)
        return kept if kept in GROUPS else "single_selection"

    def _covered(self) -> bool:
        """A raster or a point cloud is the source layer: its own groups are shown instead."""
        integration = getattr(self._dock, "_controller_integration", None)
        coverage = getattr(integration, "coverage_controller", None)
        return getattr(coverage, "active_layer", None) is not None

    def sync(self) -> None:
        """The group in use alone, with the card; the three of them without it."""
        if self.on:
            self._keep_title()
            self._wake_arrows()
        self._place_list()
        if self._covered():
            return
        current = self.current()
        for key in GROUPS:
            group = self.group(key)
            if group is None:
                continue
            shown = not self.on or key == current
            if group.isHidden() == shown:
                blocked = group.blockSignals(True)  # QGIS says « unfolded » on a first show: nobody unfolded it
                try:
                    group.setVisible(shown)
                finally:
                    group.blockSignals(blocked)
            if shown:
                self._mend(key, group)
        if self.on:
            self.order_words()

    def order_words(self) -> None:
        """The words in the order the project gives the groups."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        order = editor.exploring_group_order("vector") if editor is not None else tuple(GROUPS.values())
        names = {name: key for key, name in GROUPS.items()}
        for segments in self._segments.values():
            segments.set_order([names[name] for name in order if name in names])

    def words(self) -> Dict[Any, str]:
        """``{word: object name of its group}``, of the three lines of words."""
        return {line.button(key): GROUPS[key] for line in self._segments.values() for key in line.keys()}

    def _place_list(self) -> None:
        """The features checked one by one are in the list a field opens: the card is as high as with one feature. The
        dock makes the list again when it loads the project again, and one list inside it for each layer."""
        picker = getattr(self._dock, SEVERAL, None)
        if picker is None or not hasattr(picker, "items_le"):
            return
        if self.on:
            if self.several is None:
                self._make_field()
            if not self.several.holds(picker):
                self.several.let_go()
                self.several.set_content(picker, picker.filter_le)
        elif self.several is not None and self.several.holds(picker):
            self.several.let_go()
            home = getattr(self._dock, LIST_HOME, None)
            if home is not None:
                home.insertWidget(0, picker, 1)
                picker.show()
        self._shape_list(picker)
        self._say_several()

    def _make_field(self) -> None:
        from ..widgets.check_field import CheckField
        group = self.group("multiple_selection")
        self.several = CheckField(group, "comboBox_option_several", _tr("Several features, checked in a list"))
        self.several.all_wanted.connect(self._check_features)
        self.several.opening.connect(self._fit_list)
        group.layout().insertWidget(1, self.several)  # under the segments

    def _fit_list(self) -> None:
        """As high as its features when there are few of them; a search that finds less leaves it as it is."""
        picker = getattr(self._dock, SEVERAL, None)
        if picker is not None:
            picker.follow_filter()  # first: the filter may have changed while it was closed
        layer = picker.currentLayer() if picker is not None else None
        part = picker.list_widgets.get(layer.id()) if layer else None
        if part is None:
            return
        row = part.sizeHintForRow(0) + 2 * part.spacing() if part.count() else part.fontMetrics().height() + 8
        rows = MOST_ROWS if not part.count() or picker.filter_le.text() else min(MOST_ROWS, part.count())
        part.setFixedHeight(rows * row + 2 * part.frameWidth() + part.spacing())

    def _fit_open_list(self) -> None:
        """Its features came once it was open: read in a task, or again as the filter of the layer changed."""
        picker = getattr(self._dock, SEVERAL, None)
        if self.on and self.several is not None and self.several.popup.isVisible() and not picker.filter_le.text():
            self._fit_list()

    def _check_features(self, on: bool) -> None:
        picker = getattr(self._dock, SEVERAL, None)
        if picker is not None:
            self.used.emit()
            picker.select_all("Select All") if on else picker.deselect_all("De-select All")

    def _shape_list(self, picker: Any) -> None:
        """In what the field opens, the list goes without the line that writes again what is checked."""
        shape = "field" if self.on else "row"
        if picker.property("fm_shape") != shape and (self.on or picker.property("fm_shape") is not None):
            if picker.property("fm_shape") is None:
                picker.setProperty("fm_least", picker.minimumHeight())
            picker.setProperty("fm_shape", shape)
            picker.items_le.setVisible(not self.on)
            picker.setMinimumHeight(0 if self.on else picker.property("fm_least"))
        if not picker.property("fm_measured"):
            picker.setProperty("fm_measured", True)
            picker.populationFinished.connect(self._fit_open_list)
            picker.populationFinished.connect(self._rows_came)
        for part in picker.list_widgets.values():
            if part.spacing() != (2 if self.on else 0):
                part.setSpacing(2 if self.on else 0)
            if part.property("fm_least") is None:
                part.setProperty("fm_least", part.minimumHeight())
            elif not self.on and part.minimumHeight() == part.maximumHeight():
                part.setMaximumHeight(16777215)
                part.setMinimumHeight(part.property("fm_least"))
            if not part.property("fm_followed"):
                part.setProperty("fm_followed", True)
                part.itemChanged.connect(lambda _item=None: self._later.start())
                part.installEventFilter(self._hand)
                part.viewport().installEventFilter(self._hand)

    def _rows_came(self) -> None:
        """One that comes ticked is no change of a row: the field and the band still said that nothing was chosen."""
        self._say_several()
        self.listed.emit()

    def _say_several(self) -> None:
        """Said again as the rows change, and each time the band is written (``NativeDuo.sync``): a choice, a filter or
        a layer changed."""
        from ..widgets.check_field import hidden_lines, said_hidden
        picker = getattr(self._dock, SEVERAL, None)
        if picker is None or picker.awaitsTicks():  # what it said before stays until they come
            return
        try:
            count, first = self.hidden()
            said = said_hidden(count)
            picker.items_le.setPlaceholderText(said)  # the line under the list, while it is a row
            if self.on and self.several is not None:
                names = [str(row[0]) for row in picker.tickedRows()]
                self.several.set_names(names, hidden_lines(count, first), nothing=said)
        except RuntimeError:  # the list was made again
            return

    def hidden(self) -> Tuple[int, List[str]]:
        """What is still chosen in « Several » while no row is ticked (``WholeChoices.hidden_choice``)."""
        whole = getattr(self._dock, "_fm_whole", None)
        try:
            return whole.hidden_choice() if whole is not None else (0, [])
        except (RuntimeError, KeyError, AttributeError):  # a layer change in between: said again after it
            return 0, []

    def said_hidden(self) -> str:
        """« 2 hidden by the filter »; "" when nothing chosen is."""
        from ..widgets.check_field import said_hidden
        return said_hidden(self.hidden()[0])

    def _mend(self, key: str, group: Any) -> None:
        """QGIS hides and shows what a group holds only while the group itself is shown: one unfolded out of sight came
        back empty. And a group folded as a card has no border any more once it is a row."""
        field = getattr(self._dock, FIELDS[key], None)
        if field is None or not hasattr(group, "isCollapsed") or not group.isVisible():
            return
        folded = group.isCollapsed()
        if (not self.on and BARE not in group.styleSheet()) if folded else field.isHidden():
            blocked = group.blockSignals(True)
            try:
                if not folded:
                    group.setCollapsed(True)
                group.setCollapsed(folded)
            finally:
                group.blockSignals(blocked)

    def _keep_title(self) -> None:
        """The texts of the form, written again (start of the dock, language), are the titles to give back."""
        for key in GROUPS:
            group = self.group(key)
            if group is not None and group.title() != _tr("Choose"):
                self._titles[key] = group.title()
                group.setTitle(_tr("Choose"))

    # --- the rows of a group ----------------------------------------------------------------

    def _name_the_list(self, key: str, on: bool) -> None:
        """« Shown by » before the field the list is written with."""
        field = getattr(self._dock, SHOWN_BY.get(key, ""), None)
        layout = self.group(key).layout()
        if field is None:
            return
        if on:
            at = layout.indexOf(field)
            if at < 0 or key in self._lines:
                return
            layout.removeWidget(field)
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(6)
            label = QLabel(_tr("Shown by"), self.group(key))
            label.setObjectName("label_exploring_shown_by")
            label.setProperty("fm_muted", "true")
            label.setBuddy(field)
            line.addWidget(label)
            line.addWidget(field, 1)
            layout.insertLayout(at, line)
            self._lines[key] = (line, label)
        elif key in self._lines:
            line, label = self._lines.pop(key)
            at = next((index for index in range(layout.count()) if layout.itemAt(index).layout() is line), 1)
            line.removeWidget(field)
            line.removeWidget(label)
            label.hide()
            label.deleteLater()
            layout.takeAt(at)
            layout.insertWidget(at, field)

    def _arrows(self) -> tuple:
        """``(the list of one feature, its two arrows)``; the previous one is first in its row, on the left or not."""
        picker = getattr(self._dock, PICKER, None)
        row = picker.layout() if picker is not None else None
        arrows = [button for button in picker.findChildren(QToolButton)
                  if button.parentWidget() is picker and row.indexOf(button) >= 0] if row is not None else []
        if len(arrows) != 2 or not hasattr(row, "insertWidget"):
            return picker, []
        return picker, sorted(arrows, key=row.indexOf)

    def _arrows_around(self, on: bool) -> None:
        """The arrows of the list of one feature on each side of it (QGIS puts both at its right)."""
        picker, arrows = self._arrows()
        if not arrows:
            return
        row, previous = picker.layout(), arrows[0]
        row.removeWidget(previous)
        row.insertWidget(0 if on else row.count() - 1, previous)
        if not self._follows_list and hasattr(picker, "modelUpdated"):
            self._follows_list = True
            picker.modelUpdated.connect(self._wake_arrows)
            box = picker.findChild(QComboBox)
            if box is not None:
                box.activated.connect(lambda _row=0: self.used.emit())
            for arrow in arrows:
                arrow.pressed.connect(self.used)

    def _wake_arrows(self) -> None:
        """QGIS greys both arrows until the feature changes once: they are there to choose the first one too."""
        picker, arrows = self._arrows()
        box = picker.findChild(QComboBox) if arrows else None
        if self.on and box is not None:
            at, count = box.currentIndex(), box.count()
            for arrow, ready in zip(arrows, (at > 0, 0 <= at < count - 1)):
                if arrow.isEnabled() != ready and picker.isEnabled():
                    arrow.setEnabled(ready)


def said_count(count: int) -> str:
    from ..controllers.target_counts import number
    return _tr("One feature") if count == 1 else _tr("{count} features").format(count=number(count))


class NativeDuo(QObject):
    def __init__(self, dock: Any) -> None:
        super().__init__(dock)
        from ..controllers.target_counts import ShownCounts
        self._dock, self._sections = dock, dock._fm_sections
        self.choice = ChoiceCard(dock)
        self.filtering: Any = None  # the cards of FILTERING, once the rows they stand on are there
        self.counts: Any = None  # what the choice designates in the layers to filter
        self.shown = ShownCounts()
        self.exported: Any = None  # the field of the layers to export
        self.exporting: Any = None  # the cards of EXPORTING, once its rows are there
        self._strip_home: Any = None  # where the band is when it is not over the splitter
        self._busy = False
        self._criteria_wanted = False  # the band of the panels to say again once a refresh is over
        self.cards = self.joined = False
        self._lent_placed: Any = ()  # the rows lent when the rows were last placed from here (``_place_lent``)
        self._synced = False
        self._told: Any = None  # what EXPLORING was last told of ``cards``
        self._chosen_here = False  # the last choice of the user was made in EXPLORING
        self._follows_targets = False
        self._covered_panels: List[Any] = []  # those of a raster and of a point cloud, followed
        # {source layer id: (the choice, {layer id: the filter Filter left on it}, {layer id: its filter before})}
        self._made: Dict[str, tuple] = {}
        # {source layer id: ({layer id: its filter before Filter}, the panel of widgets the choice was made in, what
        # that panel chose then)}: what a panel above FILTERING reads its layer without, and gives back (``left_by``,
        # ``taken_back``). Of one project: another one may hold layers of the same ids, filtered the same.
        self._origin: Dict[str, tuple] = {}
        self._cut: Dict[str, tuple] = {}  # {source layer id: ((its filter, the one before), what Filter added)}
        try:
            from qgis.core import QgsProject
            QgsProject.instance().cleared.connect(self._forget_origins)
        except (ImportError, AttributeError, RuntimeError, TypeError):  # outside QGIS
            logger.debug("The project does not say when it is closed", exc_info=True)
        # The panel of widgets what Filter filters by was chosen in, and its choices then: ("", ()) for none
        self._launched_in: tuple = ("", ())
        self._near: Dict[str, tuple] = {}  # {source layer id: (its source, the distance to try around its features)}
        self._tries: Any = None  # the band of the panels whose link « try 150 m » is followed
        self._launched: Any = None  # (the choice, the filters before, the task seen running) since Filter was clicked
        self._settler = QTimer(self)  # until the task of Filter is over
        self._settler.setInterval(250)
        self._settler.timeout.connect(self._settle_later)
        launching = getattr(dock, "launchingTask", None)
        if launching is not None:
            launching.connect(self._on_task)
        self.choice.used.connect(self.choose_here)
        self.choice.switched.connect(lambda _group: self.follow_expression())
        self.choice.listed.connect(self._settings_changed)
        button = getattr(dock, SELECT, None)
        if button is not None:
            button.pressed.connect(self.choose_here)
        editor = self._editor()
        if editor is not None:
            editor.session_changed.connect(self.refresh)

    def _editor(self) -> Any:
        return getattr(self._dock, "_fm_layout_editor", None)

    def _rows_edited(self) -> bool:
        """The rows of FILTERING are being edited: those of the band are back among them, to be moved and hidden as
        the others. The cards stay while a panel is edited: it is laid out as it will be seen."""
        editor = self._editor()
        return editor is not None and editor.is_editing("filtering") is True

    def refresh(self) -> None:
        """Every part where the dock, as it is now, asks for it."""
        if self._busy:
            return
        self._busy = True
        try:
            self.cards = self._sections._has_tabs()
            self.joined = self.cards and self._sections.together() and not self._rows_edited()
            self._synced = False  # the editor placed the rows in this refresh (``_place_lent``)
            for step in (lambda: self.choice.set_on(self.cards), self.choice.sync, self.place_coverage, self._place_source,
                         self._tell_exploring, self._place_filtering, self._place_export, self._place_lent):
                try:
                    step()
                except RuntimeError:  # the dock went away
                    return
                except Exception:  # one part left as it was never keeps the others from their place
                    logger.warning("EXPLORING and FILTERING: a part did not take its place", exc_info=True)
        finally:
            self._busy = False
        if getattr(self, "_criteria_wanted", False):
            self._criteria_wanted = False
            view = getattr(self._sections, "view", None)
            try:
                if getattr(view, "update_criteria", None) is not None:
                    view.update_criteria()
            except RuntimeError:  # the dock went away
                return

    # --- whose choice is on the map --------------------------------------------------------------

    def choose_here(self) -> None:
        self._chosen_here = True

    def _filter_from_here(self) -> None:
        """The layers to filter are about to be chosen: what they are filtered by is the choice of the user, whether
        EXPLORING proposed it or not, and the map shows both."""
        button = getattr(self._dock, SELECT, None)
        if self._chosen_here or not self.cards or self.choice._covered() or button is None or not button.isChecked():
            return
        if self.under_panel():  # the choice is the one of the panel above FILTERING, not of EXPLORING
            return
        self._chosen_here = True
        if self.expression_selects():
            self.follow_expression()
        elif self.selects() and getattr(self._dock, "current_layer", None) is not None:
            from ..controllers.selection_modes import select_quietly
            features, _expression = self._dock.get_current_features()
            select_quietly(self._dock.current_layer, [feature.id() for feature in features or []])

    def leave_map(self) -> bool:
        """A choice was made in a panel of widgets, or by the agent: the selection on the map is not the one of
        EXPLORING, which leaves it alone until it is used. False: « Select » goes on selecting, as in 5.1.1."""
        self._chosen_here = False
        return self._sections._has_tabs()

    def selects(self) -> bool:
        """Whether « Select » puts what EXPLORING holds on the map: once the user chose there, until a choice is made
        elsewhere. EXPLORING reads its lists again when a project opens, after every filter and every change of layer,
        and falls back on a feature nobody chose: selected, the figures of a panel would be those of that feature."""
        if not self._sections._has_tabs():
            return True
        modules = getattr(self._dock, "_fm_modules", None)
        if not self._chosen_here or modules is None or not modules.shown():
            return self._chosen_here
        group = self.choice.group(self.choice.current())
        return group is not None and group.isVisible()

    def expression_selects(self) -> bool:
        """The expression is the choice, and ``follow_expression`` selects for it: a feature the hidden list of one
        feature falls back on, filtered by that expression, is nobody's choice."""
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        layer = getattr(self._dock, "current_layer", None)
        return (self.cards and layer is not None and counts_cheaply(layer)
                and getattr(self._dock, "current_exploring_groupbox", "") == "custom_selection")

    def follow_expression(self) -> None:
        """With « Select » on, the features an expression keeps are selected on the map, as one feature or several are
        (their own way: ``ExploringController``). A field alone chooses nothing: nothing is selected."""
        dock = self._dock
        button, layer = getattr(dock, SELECT, None), getattr(dock, "current_layer", None)
        if (not self.cards or button is None or not button.isChecked() or self.choice._covered() or layer is None
                or getattr(dock, "current_exploring_groupbox", "") != "custom_selection" or not self.selects()):
            return
        from qgis.core import QgsExpression, QgsFeatureRequest, QgsVectorLayer

        from ...adapters.backends.source_refusal import with_layer_context
        from ...adapters.qgis.async_query import submit_query
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        from ...adapters.qgis.feature_count import count_up_to
        from ...adapters.qgis.target_matches import MOST_CHOSEN, read_request
        try:
            from ...filtermate_core.domain.expression_kind import is_filter_expression
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.expression_kind import is_filter_expression
        from ..controllers.selection_modes import select_quietly
        if not isinstance(layer, QgsVectorLayer) or not layer.isValid() or not counts_cheaply(layer):
            return
        text = (getattr(dock, FIELDS["custom_selection"]).expression() or "").strip()
        if not is_filter_expression(text) or QgsExpression(text).hasParserError():
            select_quietly(layer, [])
            return
        request = read_request(layer, text)
        if request is None:  # it reads the layer or the project (an aggregate, get_feature()…): here, if it is short
            request = with_layer_context(QgsFeatureRequest().setFilterExpression(text), layer)
            select_quietly(layer, [feature.id() for feature in layer.getFeatures(request)]
                           if 0 <= count_up_to(layer, MOST_CHOSEN, 0) <= MOST_CHOSEN else [])
            return

        def deliver(ids: List[int]) -> None:
            if (getattr(dock, "current_layer", None) is layer and button.isChecked() and self.selects()
                    and getattr(dock, "current_exploring_groupbox", "") == "custom_selection"):
                select_quietly(layer, ids)  # still the choice: nothing was chosen elsewhere meanwhile

        submit_query(self, "_expression_slot", layer, dock.tr("Loading selected values…"),
                     lambda task: [feature.id() for feature in task.features(QgsFeatureRequest(request))], deliver)

    def extras(self) -> Any:
        return getattr(self._coverage(), "_extras", None)

    def place_coverage(self) -> None:
        """The groups of a raster and of a point cloud, as those of a vector layer."""
        coverage, editor = self._coverage(), self._editor()
        for kind, panel in (coverage.coverage_panels() if coverage is not None else {}).items():
            if panel not in self._covered_panels:
                self._covered_panels.append(panel)
                panel.cardChanged.connect(self.fit_cards)
                if editor is not None:
                    panel.cardWordsChanged.connect(editor.exploring_words_changed)
            if not self.cards:
                panel.set_cards(False)
            if editor is not None:
                editor.arrange_exploring_groups(kind)  # before the cards: what they add goes between the groups
            if self.cards:
                panel.set_cards(True, editor.chosen_group_order(kind) if editor is not None else ())

    def order_words(self, kind: str) -> None:
        """The groups of ``kind`` were put in another order: their words follow."""
        if kind == "vector":
            self.choice.order_words()
            return
        coverage, editor = self._coverage(), self._editor()
        panel = coverage.coverage_panels().get(kind) if coverage is not None else None
        if panel is not None and editor is not None:
            panel.order_cards(editor.chosen_group_order(kind))

    def words(self, kind: str) -> Dict[Any, str]:
        """``{word: object name of its group}``: with the cards, the words say the order of the groups."""
        if kind == "vector":
            return self.choice.words()
        coverage = self._coverage()
        panel = coverage.coverage_panels().get(kind) if coverage is not None else None
        return panel.card_choices() if panel is not None else {}

    def fit_cards(self) -> None:
        """The cards of EXPLORING are higher or lower than they were: FILTERING starts under them."""
        room = getattr(self._sections, "room", None)
        if room is not None and self.cards:
            room.changed("exploring", True)

    def _coverage(self) -> Any:
        return getattr(getattr(self._dock, "_controller_integration", None), "coverage_controller", None)

    def _tell_exploring(self) -> None:
        """The card of the layer and the buttons of the margin, which depend on ``cards``."""
        extras = self.extras()
        if extras is not None and self._told is not self.cards:
            self._told = self.cards
            extras.show_card()
            extras.apply_tool_choice()

    # --- FILTERING ---------------------------------------------------------------------------

    def _place_filtering(self) -> None:
        editor, extras = self._editor(), self.extras()
        if editor is None:
            return
        if self.filtering is None:
            if not self.cards:
                return
            from .native_filtering import FilteringCards
            from ..controllers.target_counts import TargetCounts
            self.filtering = FilteringCards(self._dock, editor)
            self.filtering.on_change = self._settings_changed
            self.counts = TargetCounts(self._dock, self)
            self.counts.on_figures = self._say_figures
            from ..controllers.native_direct import NativeDirect
            self._dock._fm_direct = NativeDirect(self._dock, self)  # « Filter directly »: a choice here filters at once
        cards = self.filtering
        coverage = self._coverage()
        if self.cards and coverage is not None:
            coverage._ensure_coverage_spin()  # beside the relation, before the relation goes to the band
        strip = extras._strip if extras is not None else None
        changed = False
        panel_band = None if self._asks_band() else self._panel_band()
        if not self._asks_band():  # first out of the band: what is given back must find its row
            if panel_band is None or cards.holder() is not panel_band:
                changed = cards.set_joined(None)
            if panel_band is None and self.counts.stop():
                self._say_figures()  # the list of the layers to filter and the words say their numbers no longer
        changed = cards.set_on(self.cards) or changed
        if self.cards and not self._follows_targets:
            self._follows_targets = True
            cards.field.opening.connect(self._filter_from_here)
        if coverage is not None:
            cards.take_coverage(coverage._coverage_spin)
        if self._asks_band():
            changed = cards.set_joined(strip) or changed
        elif panel_band is not None:
            changed = cards.set_joined(panel_band, panel=True) or changed
            if changed:
                self.counts.schedule()  # what the panel chooses is counted in the layers to filter as well
            if self._tries is not panel_band and hasattr(panel_band, "tried"):
                self._tries = panel_band  # it lives as long as the dock
                panel_band.tried.connect(self.try_distance)
        self._place_strip(extras)
        self._sections.view.show_slot()
        if changed:
            editor.sync()
            self._synced = True
            if extras is not None:
                extras.schedule_strip()  # what it says is not the same on both sides
            # The band of the panels holds them, or no longer: it is seen at rest or not. Said once this refresh is
            # over: what it moves asks for another refresh, that would be lost while this one runs
            self._criteria_wanted = True

    def _place_export(self) -> None:
        """The layers to export, in the same field as the layers to filter, and EXPORTING in cards as FILTERING."""
        editor, combo = self._editor(), getattr(self._dock, EXPORTED, None)
        row = editor.rows.get("exporting.layers") if editor is not None else None
        if row is None or combo is None or (self.exported is None and not self.cards):
            return
        if self.exported is None:
            from ..widgets.layer_list import LayersField
            from .native_exporting import ExportingCards
            self.exported = LayersField(combo, row.control, "comboBox_option_exported", row.title)
            self.exported.list.used.connect(self._use_export)
            self.exported.opening.connect(self._count_exported)
            row.control.layout().addWidget(self.exported)
            self.exporting = ExportingCards(self._dock, editor, self.exported)
        self.exported.setVisible(self.cards)
        combo.setVisible(not self.cards)
        if self.exporting.set_on(self.cards):
            self._lent_placed, self._synced = None, False  # what is lent is not the same any more: ``_place_lent``
        self.exporting.sync()
        self._sync_export()

    def _sync_export(self) -> None:
        key, combo = getattr(self._dock, EXPORTED_KEY, None), getattr(self._dock, EXPORTED, None)
        if self.exported is not None and key is not None and combo is not None:
            self.exported.list.set_in_use(key.isChecked() or not combo.checkedItems())

    def sync_export_keys(self) -> None:
        """The boxes of EXPORTING say what its keys hold: Export and the agent set them without their signals."""
        self._sync_export()  # the layers to export: in use, or not
        if getattr(self, "exporting", None) is not None:
            self.exporting.sync()

    def _use_export(self) -> None:
        key = getattr(self._dock, EXPORTED_KEY, None)
        if key is not None and not key.isChecked():
            key.setChecked(True)

    def _count_exported(self) -> None:
        """At the right of each layer, the features it shows: those Export writes."""
        from qgis.core import QgsProject, QgsVectorLayer
        from ...adapters.qgis.result_notes import result_note
        from ..controllers.target_counts import number
        layers = [QgsProject.instance().mapLayer(layer_id or "") for layer_id in self.exported.list.layer_ids()]
        layers = [layer for layer in layers if isinstance(layer, QgsVectorLayer)]
        self.exported.list.set_figures({
            layer_id: _tr("{count} shown").format(count=number(count)) for layer_id, count
            in self.shown.of(layers).items() if count is not None},
            {layer.id(): result_note(layer) for layer in layers if result_note(layer)})

    def _asks_band(self) -> bool:
        """The relation and the distance are in the band: not when the project shows one of their rows elsewhere."""
        extras = self.extras()
        return (self.joined and extras is not None and extras._strip is not None
                and not any(self._moved(name) for name in BAND_ROWS))

    def under_panel(self) -> bool:
        """A panel of widgets stands above FILTERING in the place of EXPLORING: FILTERING is the one of the duo of the
        dock, simplified the same way (asked by the user on 18/12/2026: « utiliser version simplifiée »). What is
        chosen in the panel is its source (ui/controllers/choice_follower.py), counted in its layers to filter."""
        view = getattr(self._sections, "view", None)
        try:
            return bool(self.cards and not self.joined and view is not None and view.explorer()
                        and not self._rows_edited())
        except RuntimeError:  # the dock went away
            return False

    def _panel_band(self) -> Any:
        """The band of the panels, while a panel of widgets stands above FILTERING in the place of EXPLORING: the
        relation and the distance in it, as in the band of EXPLORING (asked by the user on 18/12/2026: « pour encart
        dans panel type exploring ou duo doit faire apparaître la proposition de filtre intersect par défaut et
        buffer »). None otherwise, or when the project shows one of their rows elsewhere."""
        if not self.under_panel() or any(self._moved(name) for name in BAND_ROWS):
            return None
        band = getattr(self._sections.view, "band", None)
        return band if band is not None and hasattr(band, "form") else None

    def lends_to_panels(self) -> bool:
        """The relation and the distance of FILTERING are in the band of the panels (``_panel_band``)."""
        cards = self.filtering
        return cards is not None and not cards.joined and cards.holder() is not None

    def matching(self, layer_ids: Any = ()) -> tuple:
        """``(« 484 matching », what each layer would show, the distance to try or None)`` for the band of the panels,
        while it holds the relation and the distance of FILTERING: as the band of EXPLORING says it after the choice.
        Empty otherwise, and while the source layer is none of ``layer_ids``, those the band counts: another layer made
        active since (the legend), whose numbers are not those of the choice of the panel."""
        if not self.lends_to_panels() or self.counts is None:
            return "", ""
        layer = getattr(self._dock, "current_layer", None)
        try:
            if layer is None or layer.id() not in set(layer_ids):
                return "", ""
        except (AttributeError, RuntimeError):  # removed meanwhile
            return "", ""
        from .native_filtering import told
        cards = self.filtering
        said = told(cards.outcomes_of(cards.way()))
        return self.counts.total(), "\n".join(part for part in (said, self.counts.why()) if part), self.nearer()

    def nearer(self) -> Optional[int]:
        """The distance to try, in metres, when what is chosen keeps nothing in the layers to filter without one:
        points seldom touch the buildings or the roads beside them, and Filter would empty those layers (20/12/2026).
        Twice the distance between the features of the source layer, as a duo of « + » around a layer
        (``ready_duos.near_metres``: 150 m for the 272 amenities of La Valette). None when something matches, when a
        distance is set, for « Disjoint », that a distance narrows, and where a duo proposes none: polygons, a layer
        of a server (``PanelCriteria._proposed``)."""
        cards, counts = self.filtering, self.counts
        if cards is None or counts is None or not counts.none():
            return None
        try:
            relation = cards.relation()
            layer = getattr(self._dock, "current_layer", None)
            if relation is None or relation.distance or "Disjoint" in relation.predicates or layer is None:
                return None
            known = self._near.get(layer.id())
            if known is None or known[0] != layer.source():
                from ...adapters.modules.project_profile import layer_span
                from ...adapters.qgis.source_capability_probe import counts_cheaply, is_remote_layer
                kind = layer.geometryType()  # an int enum before QGIS 3.30, a Python enum under Qt 6
                if not layer.isSpatial() or getattr(kind, "name", "") in ("Polygon", "PolygonGeometry") or kind == 2:
                    return None  # a table, or polygons that touch nothing: no distance is proposed, as in a duo
                if is_remote_layer(layer) or not counts_cheaply(layer):
                    return None  # its extent and its count would be asked of a server, in the middle of the band
                from ...core.modules.ready_duos import near_metres
                count = layer.featureCount()
                known = self._near[layer.id()] = (layer.source(), int(near_metres(
                    layer_span(layer), count if count >= 0 else None)))
            return known[1]
        except (AttributeError, RuntimeError):  # the layer went away
            return None
        except Exception:  # an extent that cannot be read: nothing is proposed
            logger.debug("The distance to try was not read", exc_info=True)
            return None

    def try_distance(self, metres: float) -> None:
        """The link of the band, « try 150 m »: the distance set as when it is typed, its key and the one of the
        relation turned on."""
        cards = self.filtering
        if cards is None or not self.lends_to_panels() or metres <= 0 \
                or getattr(self._dock, "_filtering_in_progress", False) is True:
            return
        from .native_filtering import DISTANCE
        try:
            cards.live[1].use()
            getattr(self._dock, DISTANCE).setValue(float(metres))
        except (AttributeError, IndexError, RuntimeError):  # the fields went away
            logger.debug("The distance proposed was not set", exc_info=True)

    def lent_rows(self) -> tuple:
        """The rows of FILTERING whose field is in a band: the one of EXPLORING or the one of the panels. Those the
        band of EXPLORING waits for as well (``_band_to_come``), and those of EXPORTING in its cards."""
        if self.filtering is None:
            return ()
        exporting = getattr(self, "exporting", None)
        return (BAND_ROWS if self.filtering.holder() is not None or self._band_to_come() else ()) + (
            exporting.lent() if exporting is not None else ())

    def _band_to_come(self) -> bool:
        """The relation and the distance go to the band of EXPLORING, and it is not built yet: it comes with the
        first layer. Until then their two rows stood alone under the cards of FILTERING, greyed, in a project
        without a layer (2026-12-23): they stay out of sight, as once the band has their fields."""
        extras = self.extras()
        return bool(self.cards and self.joined and extras is not None and extras._strip is None
                    and not any(self._moved(name) for name in BAND_ROWS))

    def _place_lent(self) -> None:
        """The rows lent are no longer those of the last refresh: the editor places the rows again.

        ``_place_filtering`` and ``_place_source`` ask for it when a band takes or gives back the fields, or the
        source layer its row. The band to come (``_band_to_come``) can be awaited no longer, or again, with neither:
        in a project without a layer whose row of the source layer is shown in another panel, the rows of
        FILTERING edited or its section apart left the relation and the distance out of sight (2026-12-23)."""
        lent = self.lent_rows()
        if lent == self._lent_placed:
            return
        self._lent_placed = lent
        editor = self._editor()
        if editor is not None and not self._synced and editor.sync() is False:
            self._lent_placed = None  # it could not place them (a project opens): asked again at the next refresh

    def _place_strip(self, extras: Any) -> None:
        """The band over the splitter, under EXPLORING or what stands in its place; else at the foot of EXPLORING."""
        host, strip = getattr(extras, "_strip_host", None), getattr(extras, "_strip", None)
        slot = self._sections.view.slot
        if host is None or strip is None:
            return
        over = self.filtering is not None and self.filtering.joined
        if over == (host.parentWidget() is slot):
            return
        if over:
            self._strip_home = host.parentWidget().layout()
            self._home_margins = host.layout().contentsMargins()
            self._strip_home.removeWidget(host)
            host.layout().setContentsMargins(0, 0, 0, 0)
            slot.layout().addWidget(host)
            strip.resized.connect(self._band_resized)
            strip.folded.connect(self.filtering.keep_folded)
        else:
            strip.resized.disconnect(self._band_resized)
            strip.folded.disconnect(self.filtering.keep_folded)
            slot.layout().removeWidget(host)
            host.layout().setContentsMargins(self._home_margins)
            self._strip_home.addWidget(host, 0)

    def _band_resized(self) -> None:
        self._sections._fit()
        room = getattr(self._sections, "room", None)
        if room is not None:
            room.again()

    def _settings_changed(self) -> None:
        extras = self.extras()
        if extras is not None:
            extras.schedule_strip()

    def sync(self) -> None:
        """The dock wrote the fields of a layer without their signals."""
        self.choice.sync()
        whole = getattr(self._dock, "_fm_whole", None)
        if whole is not None:
            whole.schedule()
        self.sync_export_keys()
        if self.filtering is not None:
            self.filtering.sync()
            self.filtering.list.set_figures(self.counts.figures(), self.counts.reasons())
            self.filtering.say_outcomes(self.counts.outcomes())
            self.counts.follow_select()
            if self.filtering.holder() is not None:  # in the band of EXPLORING or in the one of the panels
                self.counts.schedule()

    def release(self) -> None:
        """The band is about to be deleted: the fields it holds go back to their rows first."""
        if self.filtering is None or not self.filtering.joined:  # the band of the panels lives as long as the dock
            return
        self.counts.stop()
        extras = self.extras()
        self.filtering.set_joined(None)
        self._place_strip(extras)
        self._sections.view.show_slot()

    # --- what the band says -----------------------------------------------------------------

    def _say_figures(self) -> None:
        self.filtering.list.set_figures(self.counts.figures(), self.counts.reasons())
        self.filtering.say_outcomes(self.counts.outcomes())
        extras = self.extras()
        if extras is not None and self.filtering.joined:
            extras.say_joined()
        elif self.lends_to_panels():
            self._say_to_panels()

    def _say_to_panels(self) -> None:
        """The band of the panels says the numbers of the layers to filter: once this refresh is over, if one runs."""
        if self._busy:
            self._criteria_wanted = True
            return
        view = getattr(self._sections, "view", None)
        try:
            if getattr(view, "update_criteria", None) is not None:
                view.update_criteria()
        except RuntimeError:  # the dock went away
            pass
        except Exception:  # said at the end of a count, in a task: never an error of QGIS for numbers
            logger.debug("The band of the panels did not say the numbers of FILTERING", exc_info=True)

    def band(self, group: str, names: List[str], count: Optional[int], has_expression: str, layer: str,
             kept: Optional[bool] = None, labelled: bool = False, alone: bool = False) -> tuple:
        """``(what is chosen, what it keeps)`` for a vector layer. ``names``: those of the features chosen, when they
        have one; ``count``: how many there are, None when unknown; ``kept``: the layers hold the filter of the choice
        (``state``), « 33 kept », not « 33 matching »; ``labelled``: the band shows the features as labels, that
        count them: « 33 matching » alone, room for the labels.

        The features chosen are counted whatever the layers to filter say: « 3 features · 162 matching », not the
        162 of the layers to filter alone, which read as the choice (Simon, 2026-12-17). ``alone``: the band at the foot
        of EXPLORING, FILTERING not beside it: nothing said of its layers to filter, that Filter does not use then."""
        kept = self.counts.total(kept) if self.counts is not None and not alone else ""

        def both(own: str) -> str:
            return " · ".join(part for part in (own, kept) if part)
        if names:
            said = ", ".join(names[:3]) + (f" + {len(names) - 3}" if len(names) > 3 else "")
            return said, both(said_count(count) if count and count > 1 and not labelled else "")
        if group in ("single_selection", "multiple_selection"):
            # What « Exclude » hid, as the field says it: Filter starts from it again. Else Filter stops: it does not
            # take the whole layer
            hidden = self.choice.said_hidden() if group == "multiple_selection" else ""
            return hidden or _tr("Nothing chosen"), ""
        if has_expression:
            return has_expression, both(said_count(count) if count is not None else "")
        return self.whole(layer), kept

    @staticmethod
    def whole(layer: str) -> str:
        return _tr("All of {layer}").format(layer=layer)

    # --- its look and its link: those of the band of the panels (chosen by the user on 18/12/2026) ---------------

    def state(self, choice: Any, chosen: bool, filtered: bool, alone: bool = False) -> str:
        """The look of the band for a vector layer (core/modules/band_words.py). ``KEPT`` while the layers hold the
        filters Filter left for the choice of now; ``CHOSEN`` while something chosen, or the whole layer with layers to
        filter, waits for Filter; ``KEPT`` too with nothing chosen and a layer filtered by something else, that the band
        says with « Unfilter »; ``REST`` otherwise.

        Args:
            choice: What tells the choice of now from another one (``choice_key``).
            chosen: Features or an expression are chosen in EXPLORING.
            filtered: The source layer or a layer to filter holds a filter (``filtered_layers``).
            alone: The band at the foot of EXPLORING, FILTERING not beside it: its layers to filter wait for nothing.
        """
        from ...core.modules.band_words import CHOSEN, KEPT, REST
        self._settle()
        if self.kept(choice, alone):
            return KEPT
        counts = self.counts
        if chosen or (not alone and counts is not None and counts.pending()):
            return CHOSEN
        return KEPT if filtered else REST

    # --- what Filter left: the choice it filtered by and the filters it set ---------------------------------------

    def choice_key(self, group: str, names: List[str], expression: str, ids: Any = ()) -> Any:
        """The choice of now and what Filter does with it: the source layer, the features or the expression, the word,
        the relation, what else FILTERING filters with, and the layers to filter (last). None without a vector source
        layer. ``ids``: those of the features of ``names`` (``CoverageDockExtras._chosen_keys``)."""
        from qgis.core import QgsVectorLayer
        layer = getattr(self._dock, "current_layer", None)
        if not isinstance(layer, QgsVectorLayer) or self.filtering is None:
            return None
        try:
            return (layer.id(), group, self._chosen(names, ids), expression, self.filtering.way(),
                    self.filtering.relation(), self.filtering.unsaid(), tuple(self._target_ids()))
        except RuntimeError:  # a layer or a field went away
            return None

    def _chosen(self, names: List[str], ids: Any) -> tuple:
        """The features chosen by their ids, in one order: two features of the same name are two choices, and several
        are the same whatever the order they were checked in. The one of the list of one feature (its id None) is
        read from it. Their names when the ids are not known."""
        ids = tuple(ids or ())
        if ids == (None,) and len(names) == 1:
            picker = getattr(self._dock, PICKER, None)
            feature = picker.feature() if picker is not None else None
            ids = (feature.id(),) if feature is not None and feature.isValid() else ()
        known = bool(names) and len(ids) == len(names) and None not in ids
        return tuple(sorted(ids if known else names, key=str))

    def _target_ids(self) -> List[str]:
        from .native_filtering import TARGETS_KEY
        key = getattr(self._dock, TARGETS_KEY, None)
        return list(self._dock.get_layers_to_filter() or []) if key is not None and key.isChecked() else []

    @staticmethod
    def _filters(layer_ids: Any) -> Dict[str, Optional[str]]:
        """``{layer id: its filter}``; None for a layer that went away."""
        from qgis.core import QgsProject
        project, found = QgsProject.instance(), {}
        for layer_id in layer_ids:
            layer = project.mapLayer(layer_id)
            try:
                found[layer_id] = layer.subsetString() if layer is not None and hasattr(layer, "subsetString") else None
            except RuntimeError:
                found[layer_id] = None
        return found

    def _on_task(self, name: Any) -> None:
        """Filter clicked: what it is asked to filter by, and the filters before it, to tell what it changed."""
        if self._launched is not None:
            # Another task asked for while the dock still holds its flag for the Filter of before (Export, Undo, F5
            # within a second and a half): that Filter is over, what it left is said now. It was dropped, and the
            # panel kept bars nothing could take back (review of 20/12/2026)
            busy = getattr(getattr(self._dock, "_unfilter_menu", None), "busy", None)
            if callable(busy) and busy() is False:
                self._settle(over=True)
        self._launched = None
        if name != "filter":
            return
        extras = self.extras()
        try:
            group, names, count, expression, _name = extras._vector_choice()
        except (AttributeError, KeyError, RuntimeError, TypeError):  # no vector layer, a list that went away
            return
        choice = self.choice_key(group, names, expression, getattr(extras, "_chosen_keys", ()))
        if choice is not None:
            self._launched = (choice, self._filters((choice[0], *choice[-1])),
                              getattr(self._dock, "_filtering_in_progress", False) is True)
            # A raster, a point cloud among the layers to filter: their filter is not given back as the one of a
            # layer of features is (a raster is clipped, it holds no filter to read): the panel reads its layer as
            # it is filtered
            asked = (choice[0], *choice[-1])
            self._launched_in = self._choice_host(group, count) if self._features_only(asked) else ("", ())
            self._settler.start()

    def _choice_host(self, group: str = "", count: Any = None) -> tuple:
        """``(panel, its choices)``: the panel of widgets above FILTERING what Filter filters by was chosen in, with
        what it and the panels that choose with it chose on that layer (``ModulesController.choice_host``,
        ``choice_said``); ``("", ())`` when it was chosen in EXPLORING or by hand on the map. ``group`` and
        ``count``: what EXPLORING is about to filter by."""
        modules = getattr(self._dock, "_fm_modules", None)
        told, said = getattr(modules, "choice_host", None), getattr(modules, "choice_said", None)
        try:
            layer = getattr(self._dock, "current_layer", None)
            host = told(layer, group, count) if callable(told) else ""
            words = said(host, layer.id()) if host and isinstance(host, str) and callable(said) else None
        except Exception:  # noqa: BLE001 - Filter runs all the same: the panel then reads its layer as filtered
            logger.debug("The panel of the choice of Filter was not read", exc_info=True)
            return "", ()
        return (host, tuple(words)) if isinstance(words, (tuple, list)) and words else ("", ())

    def _still(self, host: str, source: str, said: tuple) -> bool:
        """The panels still choose on ``source`` what a filter was made from (``ModulesController.choice_still``)."""
        still = getattr(getattr(self._dock, "_fm_modules", None), "choice_still", None)
        try:
            return bool(said) and callable(still) and still(said, host, source) is True
        except Exception:  # noqa: BLE001 - read as it is filtered
            logger.debug("The choices of a panel were not read", exc_info=True)
            return False

    def chosen_anew(self, source: str) -> bool:
        """Whether the panel the filter of ``source`` was made from a choice of, or one that chooses with it,
        chooses now something it did not choose then (``ModulesController.choice_new``): what gives that filter
        back (``WidgetsDriver._free``). A choice only taken back leaves it: « its cross takes the choice back, the
        filter stays », as before the panel kept its bars."""
        trace = self._traces().get(source)
        new = getattr(getattr(self._dock, "_fm_modules", None), "choice_new", None)
        try:
            return trace is not None and callable(new) and new(trace[2], trace[1], source) is True
        except Exception:  # noqa: BLE001 - nothing is taken back
            logger.debug("The choices of a panel were not read", exc_info=True)
            return False

    def _settle_later(self) -> None:
        self._settle()
        if self._launched is None:
            self._settler.stop()
            extras = self.extras()
            if extras is not None:
                extras.schedule_strip()  # the band says what Filter left

    def _settle(self, over: bool = False) -> None:
        """Once the task of Filter is over: the filters it left are those of its choice. Not when nothing changed and
        the task was never seen running (refused: the layer being edited, another task). ``over``: its task is over,
        whatever the dock still says of it (it holds its flag a moment longer)."""
        launched = self._launched
        if launched is None:
            return
        choice, before, seen = launched
        if getattr(self._dock, "_filtering_in_progress", False) is True and not over:
            if not seen:
                self._launched = (choice, before, True)
            return
        self._launched = None
        now = self._filters(before)
        if (seen or now != before) and any(now.values()):
            # The layers whose filter is Filter's: those it changed, and those it left as it had set them the time
            # before (the same choice filtered again). Not one it skipped or was refused, which holds its own.
            earlier = self._made.get(choice[0])
            were = {layer_id: earlier[1].get(layer_id) for layer_id in earlier[2]} if earlier is not None else {}
            own = tuple(layer_id for layer_id, subset in now.items()
                        if subset and (subset != before.get(layer_id) or were.get(layer_id) == subset))
            self._made[choice[0]] = (choice, now, own)
            source, (host, said), first = choice[0], self._launched_in, self._origin.get(choice[0])
            if now == before:
                return  # seen running, nothing changed (cancelled, failed): what a panel made before still holds
            if not host:
                # Chosen in EXPLORING or on the map, or filtered with a raster or a point cloud (``_on_task``): the
                # panel reads its layer as it is filtered
                self._origin.pop(source, None)
                return
            # The same choice filtered again (another distance): the source layer holds the filter of the first time,
            # which was not there before it. A layer something else filtered between the two keeps what it was given
            # (review of 20/12/2026: it was given back the filter of before the first time).
            again = (first is not None and earlier is not None and first[1:] == (host, said)
                     and before.get(source) == earlier[1].get(source) == now.get(source))
            start = dict(before)
            if again:
                start.update({layer_id: subset for layer_id, subset in first[0].items()
                              if before.get(layer_id) == earlier[1].get(layer_id)})
            self._origin[source] = (start, host, said)

    def _forget_origins(self) -> None:
        self._origin.clear()
        self._cut.clear()

    @staticmethod
    def _features_only(layer_ids: Any) -> bool:
        from qgis.core import QgsProject, QgsVectorLayer
        project = QgsProject.instance()
        return all(isinstance(project.mapLayer(layer_id), QgsVectorLayer) for layer_id in layer_ids)

    def _traces(self) -> Dict[str, tuple]:
        """``{source layer: (filters before, panel, its choices then, filters left, layers Filter filtered)}`` for
        what Filter made from a choice of a panel of widgets: once its task is over (``_settle``), and while it runs
        as soon as the source layer holds its filter. The panels read their layer when its filter changes, which is
        before the dock says its task over (seen on 20/12/2026: the chart was read with one bar, and kept it)."""
        found = {source: (before, host, said, self._made[source][1], self._made[source][2])
                 for source, (before, host, said) in self._origin.items()
                 if source in self._made and source in self._made[source][2]}
        launched, (host, said) = self._launched, self._launched_in
        if launched is not None and host:
            choice, before, _seen = launched
            source, now = choice[0], self._filters(launched[1])
            if now.get(source) and now.get(source) != before.get(source):
                own = tuple(layer_id for layer_id, subset in now.items() if subset and subset != before.get(layer_id))
                found[source] = (before, host, said, now, own)
        return found

    def _added(self, source: str, before: Dict[str, Any], left: Dict[str, Any]) -> Tuple[str, ...]:
        """The conditions Filter added to the filter of ``source``, while the layer holds its filter as Filter left
        it. None for a filter that replaced the one the layer held (the panel would count features it never showed),
        for one that takes features away (« AND NOT »: what is chosen is what the map hides), nor once anything else
        wrote the filter of the layer (Unfilter, Undo, the agent, the user in QGIS)."""
        from ...core.agent.widgets import conjuncts
        held = left.get(source)
        try:
            if not held or self._filters((source,)) != {source: held}:
                return ()
            # Asked at each reading of a panel, and three times at a click: a filter of thousands of ids is cut once
            key = (held, before.get(source) or "")
            cached = self._cut.get(source)
            if cached is not None and cached[0] == key:
                return cached[1]
            was, parts = list(conjuncts(key[1])), list(conjuncts(held))
        except Exception:  # noqa: BLE001 - a layer removed, a filter that is not read: read as it is filtered
            logger.debug("What Filter added to a layer was not read", exc_info=True)
            return ()
        added = tuple(part for part in parts if part not in was)
        if not all(part in parts for part in was) or any(TAKES_AWAY.match(part) for part in added):
            added = ()
        self._cut[source] = (key, added)
        return added

    def made_by(self, hosts: Any) -> Dict[str, str]:
        """``{source layer: panel}`` for the layers that hold the filter Filter made from a choice of one of the
        panels of widgets ``hosts``, whatever those panels choose now (``left_by`` says whether it is still that)."""
        hosts = set(hosts or ())
        return {source: host for source, (before, host, _said, left, _own) in self._traces().items()
                if host in hosts and self._added(source, before, left)}

    def left_by(self, host: str) -> Dict[str, Tuple[str, ...]]:
        """``{source layer: the conditions Filter added to its filter}`` for what was chosen in the panel of widgets
        ``host``, while the layer holds its filter as Filter left it and the panel still chooses what that filter
        was made from: what the panel reads its layer without, so that its charts keep all their bars, the one chosen
        put forward, and another one can be chosen without unfiltering (decided by the user on 20/12/2026, « Toutes
        ses barres »). The map shows the features kept.

        None once the panel, or one that chooses with it, chooses something else on that layer or on one that leads
        to it (Undo of the filter taken back, Redo of Filter after another choice, choices cleared by a selection on
        the map or by « Clear »: the panel would put forward a choice the map is not filtered by, review of
        20/12/2026): the panel reads the layer as it is filtered then (``_added`` for the other cases)."""
        found: Dict[str, Tuple[str, ...]] = {}
        for source, (before, chosen_in, said, left, _own) in self._traces().items():
            if not host or chosen_in != host or not said:
                continue
            added = self._added(source, before, left)
            if added and self._still(host, source, said):
                found[source] = added
        return found

    def taken_back(self, hosts: Any, sources: Any) -> Dict[str, str]:
        """``{layer: the filter it had before Filter}`` for the layers ``sources`` Filter filtered from a choice of
        one of the panels of widgets ``hosts``, and the layers it filtered with each: what ``give_back`` gives them
        back. A layer something else filtered since keeps its filter. Nothing while Filter runs, nor when one of them
        is being edited (QGIS would refuse its filter, and the others would be given back alone)."""
        if self._launched is not None:
            busy = getattr(getattr(self._dock, "_unfilter_menu", None), "busy", None)
            if not callable(busy) or busy():
                return {}
            self._settle(over=True)
        hosts, back = set(hosts or ()), {}
        for source in sources:
            origin, made = self._origin.get(source), self._made.get(source)
            if origin is None or made is None or origin[1] not in hosts or source not in made[2] \
                    or not self._added(source, origin[0], made[1]):
                continue
            before, left, own = origin[0], made[1], made[2]
            now = self._filters(own)
            back.update({layer_id: before.get(layer_id) or "" for layer_id in own
                         if left.get(layer_id) and now.get(layer_id) == left[layer_id]})
        return {} if self._edited(back) else back

    @staticmethod
    def _edited(layer_ids: Any) -> bool:
        """One of the layers is being edited, or went away."""
        from qgis.core import QgsProject
        project = QgsProject.instance()
        try:
            return any(project.mapLayer(layer_id).isEditable() is True for layer_id in layer_ids)
        except (AttributeError, RuntimeError):  # removed since
            return True

    def give_back(self, filters: Dict[str, str]) -> List[str]:
        """The layers of ``filters`` (``taken_back``) get the filter they had before Filter, in one step of Undo.
        Asked when the choice a filter was made from changes in its panel (``WidgetsDriver._free``): its features
        hidden by the filter of the choice of before, another bar could be neither selected nor filtered by without
        unfiltering first (decided on 20/12/2026, « Toutes ses barres »).

        Returns:
            The layers that changed.
        """
        give = getattr(getattr(self._dock, "_unfilter_menu", None), "give_back", None)
        return list(give(dict(filters))) if filters and callable(give) else []

    def kept(self, choice: Any, alone: bool = False) -> bool:
        """The layers still hold the filters Filter left for ``choice``: not after Unfilter, Undo, nor a filter set by
        something else (a panel, the agent); again after Redo. ``alone`` (the band at the foot of EXPLORING, FILTERING
        not beside it): the source layer alone, whatever became of the layers to filter, the relation or the
        targets."""
        made = self._made.get(choice[0]) if choice is not None else None
        if made is None:
            return False
        if alone:
            source = choice[0]
            held = made[1].get(source)
            return made[0][:4] == choice[:4] and bool(held) and self._filters((source,)) == {source: held}
        return made[0] == choice and self._filters(made[1]) == made[1]

    def left_filtered(self) -> List[str]:
        """The layers to filter that still hold the filter Filter left on them, from the layer that is the source
        now: what the band of a panel above FILTERING says once « Unfilter » freed the source layer alone. Not a
        filter set by something else (the user in QGIS, another panel, the agent), which is not Filter's to say nor
        to remove; none after Unfilter or Undo, as ``kept``."""
        layer = getattr(self._dock, "current_layer", None)
        try:
            source = layer.id() if layer is not None else ""
        except RuntimeError:  # removed meanwhile
            return []
        made = self._made.get(source)
        if made is None:
            return []
        # A layer Filter left as it was (skipped, refused) holds the filter it had: not one Filter set (``_settle``)
        left = {layer_id: made[1][layer_id] for layer_id in made[2] if layer_id != source and made[1].get(layer_id)}
        now = self._filters(left)
        return [layer_id for layer_id, subset in left.items() if now.get(layer_id) == subset]

    def beside(self) -> bool:
        """FILTERING is beside EXPLORING in the dock, its rows lent or not (edited, shown in a panel of widgets): its
        layers to filter are what the band says. Not over a panel, AGENT or EXPORTING, nor FILTERING out of the
        dock: the band is alone then."""
        try:
            return bool(self.cards) and bool(self._sections.together())
        except RuntimeError:  # the dock went away
            return False

    def filtered_layers(self, alone: bool = False) -> List[str]:
        """The source layer and the layers to filter (vector, point cloud) that hold a filter: those « Unfilter »
        frees. ``alone``: the band at the foot of EXPLORING, FILTERING not beside it: the source layer only."""
        layer = getattr(self._dock, "current_layer", None)
        ids = ([layer.id()] if layer is not None and hasattr(layer, "id") else []) + ([] if alone else self._target_ids())
        try:
            return [layer_id for layer_id, subset in self._filters(dict.fromkeys(ids)).items() if subset]
        except RuntimeError:  # removed meanwhile
            return []

    def take_back(self) -> None:
        """« Clear »: no feature chosen any more, as when the user empties its field."""
        group = getattr(self._dock, "current_exploring_groupbox", "") or ""
        try:
            if group == "multiple_selection":
                self.choice._check_features(False)
            elif group == "single_selection":
                picker = getattr(self._dock, PICKER, None)
                if picker is not None:
                    self.choice.used.emit()
                    picker.setFeature(FID_NULL)  # with its signals: the empty row chosen empties the choice
        except (RuntimeError, TypeError, OverflowError):  # the list went away meanwhile
            logger.debug("The choice of EXPLORING was not taken back", exc_info=True)

    def drop_feature(self, group: str, fid) -> None:
        """The cross of the label of a feature in the band: that one is not chosen any more, the others stay.
        ``group`` and ``fid``: those of the label when it was shown; nothing when EXPLORING chooses otherwise now."""
        if group != (getattr(self._dock, "current_exploring_groupbox", "") or ""):
            return
        if group == "single_selection":
            self.take_back()
            return
        picker = getattr(self._dock, SEVERAL, None)
        if group != "multiple_selection" or picker is None or fid is None:
            return
        try:
            checked = {row[1] for row in picker.checkedItems() or []}
            if fid in checked:
                self.choice.used.emit()
                picker.uncheck_feature(fid)
        except (AttributeError, IndexError, RuntimeError, TypeError):  # the list went away or was read again
            logger.debug("A feature of EXPLORING was not taken back", exc_info=True)

    def unfilter(self, alone: bool = False) -> None:
        """« Unfilter »: the source layer and the layers to filter lose their filter, in one step of Undo; ``alone``
        (the band at the foot of EXPLORING): the source layer only."""
        menu, layers = getattr(self._dock, "_unfilter_menu", None), self.filtered_layers(alone)
        if menu is not None and layers:
            menu.unfilter(layers)

    # --- the source layer -------------------------------------------------------------------

    def _moved(self, row: str) -> bool:
        """The project shows the row in another panel than FILTERING."""
        editor = self._editor()
        rows = editor._state.get("rows", {}) if editor is not None else {}
        return any(row in names for host, names in rows.items()
                   if host != "filtering" and (editor is None or host in editor.hosts))

    def holds_source(self) -> bool:
        """The source layer is chosen at the top of EXPLORING, unless the project shows its row in another panel.
        Under a panel of widgets too: what is chosen in the panel makes its layer the source (``under_panel``)."""
        if self._moved("filtering.source"):
            return False
        # EXPLORING out of the dock, in its own panel of QGIS: its chooser would be seen there, and not FILTERING's
        return self.joined or self.under_panel() and "exploring" not in getattr(self._sections, "detached", ())

    def _place_source(self) -> None:
        sections, editor = self._sections, self._editor()
        lent = sections._source_row is not None
        sections.place_source_layer()
        follow = getattr(self._dock, FOLLOW, None)
        row = sections._source_row
        if follow is not None and row is not None:
            follow.setVisible(not self.holds_source())  # it is in the menu of EXPLORING
        if lent != (row is not None) and editor is not None:
            editor.sync()
            self._synced = True
        sections._place_layer_mirror()

    def add_to_menu(self, menu: Any) -> None:
        """What the cards leave out of the panel stays in the menu of EXPLORING: the source layer that follows the
        active layer, the engine that filters (its badge was on the card of the layer)."""
        if not self.cards:
            return
        follow = getattr(self._dock, FOLLOW, None)
        if follow is not None and self.holds_source():
            action = menu.addAction(_tr("Follow the active layer"))
            action.setObjectName("action_exploring_follow_layer")
            action.setCheckable(True)
            action.setChecked(follow.isChecked())
            action.setEnabled(follow.isEnabled())
            action.triggered.connect(lambda _checked=False: follow.click())
        extras, badge = self.extras(), getattr(self._dock, "backend_indicator_label", None)
        if badge is not None and extras is not None and extras._card_kind == "vector":
            action = menu.addAction(_tr("Engine: {0}…").format(badge.text()))
            action.setObjectName("action_exploring_engine")
            action.setToolTip(badge.toolTip())
            action.triggered.connect(lambda _checked=False: self._dock._on_backend_indicator_clicked(None))


def groups_shown(dock: Any) -> Optional[List[str]]:
    """The groups of EXPLORING a vector layer shows now; None for a raster or a point cloud."""
    shown = [key for key, name in GROUPS.items() if getattr(dock, name, None) is not None
             and not getattr(dock, name).isHidden()]
    return shown or None
