# -*- coding: utf-8 -*-
"""« Filter directly » in EXPLORING and FILTERING: a choice made in EXPLORING filters at once, as Filter would.

One option for the whole dock, kept with the project (Simon, 18/12/2026: « Une seule pour le dock », as the mockup has
it): the panels of widgets apply by themselves (``auto``, ``ModulesController.set_direct``), and EXPLORING with
FILTERING beside it does what this file says.

Only what the user does in EXPLORING starts a filter (``ChoiceCard.used``), and only when it changed the choice: the
choice before the first gesture is kept, and compared with the one after the pause. EXPLORING reads its lists again
when a project opens, after each filter and at each change of layer, and falls on a feature nobody chose; an arrow that
comes back, a list opened and closed, change nothing. After a short pause, Filter by the path of its button
(``launchTaskEvent``): the band follows it as after a click (``NativeDuo._on_task``), and each filter is a step of Undo.
One task at a time: a choice made while one runs is filtered once it is over, when the lists still hold it. A gesture
in EXPLORING gives it the bar, when a panel of widgets had it.

An expression is filtered once validated, never while it is typed: Enter in its field, a line of its list, or the
expression builder closed with OK (cancelled, it does nothing); and only when QGIS reads it and it is not the one last
validated or filtered. Enter keeps what is typed (``eventFilter``): the editable list of the field would add the text to
its lines, which it does not take, and empty the field. Off, or another group, Enter is left to the field, which keeps
the text too (ui/widgets/expression_enter.py, installed by the dock before this file).

Nothing filters by itself:

* while a layout is edited, while the bar serves a panel of widgets, while the dock is hidden, and when the dock does
  not show EXPLORING and FILTERING together with the row of tabs (``NativeDuo.joined``): with the rails and the stacked
  headers they are the sections of 5.1, with no band to say what a filter left;
* for a raster or a point cloud: their own groups and their own task, a clip that can be long;
* for a choice emptied: Filter with nothing chosen keeps the whole layer, it does not take a filter back; Unfilter
  does, and stays the gesture for it;
* for another group chosen (One, Several, Expression): what it holds was not chosen now;
* for a change in FILTERING (the layers to filter, the word, the relation, the distance): the dock and the agent write
  its fields too, with no sign of the user. The band says the choice waits, and Filter is on for it.

Filter of the bar stays: off while the band says nothing waits (blue, or at rest), with the tooltip of the panels, and
during the pause of a filter about to go. Undo, Redo, Compare and Unfilter are as before.
"""
from __future__ import annotations

from typing import Any

from qgis.core import QgsExpression, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QComboBox, QToolButton

from ...adapters.modules import store
from ...core.modules.band_words import KEPT, REST
from ..layout.action_context import active_module_id

PAUSE_MS = 400  # after the last gesture, as the passes of the panels (row_controls.APPLY_DELAY_MS)
AGAIN_MS = 300  # Filter looked at again until the band has taken the filter that keeps it off
FILTER = "pushButton_action_filter"
PICKER = "mFeaturePickerWidget_exploring_single_selection"  # the list of one feature (native_duo.PICKER)
EXPRESSION = "mFieldExpressionWidget_exploring_custom_selection"
TYPED = "custom_selection"  # the group of the expression
STATE = b"fm_state"  # the look of the band (STATE_PROPERTY, ui/widgets/selection_strip.py)
SLIPS = (AttributeError, KeyError, RuntimeError, TypeError)  # a list or a layer gone (as NativeDuo._on_task)
_UNSET = object()
_CHANGED = object()  # the choice before a gesture told once it changed it: a line of the list of one feature


class NativeDirect(QObject):
    """``native``: the duo of the dock (ui/layout/native_duo.py), once it has its cards."""

    def __init__(self, dock: Any, native: Any) -> None:
        super().__init__(native)
        self._dock, self._native = dock, native
        self._layer = ""  # the source layer the gestures were made in
        self._from: Any = _UNSET  # the choice before the gestures of now: filtered only when they changed it
        self._wanted: Any = _UNSET  # the choice they left, read while a task ran: filtered once it is over
        self._said: Any = None  # the expression last validated or filtered: Enter on it again filters nothing
        self._moved = False  # the list of one feature changed its line in this turn of the event loop
        self._greyed = False  # Filter turned off here: the dock says again what it does once something waits
        self._band: Any = None  # the band whose look is followed
        self._typed: Any = None  # the line of the field of the expression: Enter there is watched (``eventFilter``)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PAUSE_MS)
        self._timer.timeout.connect(self._apply)
        self._later = QTimer(self)  # once the band is drawn
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(self.sync_filter)
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(AGAIN_MS)
        self._again.timeout.connect(self.sync_filter)
        self._turn = QTimer(self)  # the end of the turn of the event loop a line of the list changed in
        self._turn.setSingleShot(True)
        self._turn.setInterval(0)
        self._turn.timeout.connect(self._settled)
        native.choice.used.connect(self._touched)
        native.choice.switched.connect(self._forget)  # another group: no choice made
        launching = getattr(dock, "launchingTask", None)
        if launching is not None:
            launching.connect(self._launching)  # after NativeDuo._on_task, connected first
        self._hook_fields()
        project = QgsProject.instance()
        project.cleared.connect(self._new_project)
        project.readProject.connect(self._new_project)  # nothing asked of the project before is filtered in this one
        self._watch_band()

    def _hook_fields(self) -> None:
        """The list of one feature tells a line chosen once it changed to it (``activated``): the change is seen here
        first. The field of the expression is validated by Enter (``eventFilter``), a line of its list or its builder."""
        picker = getattr(self._dock, PICKER, None)
        box = picker.findChild(QComboBox) if picker is not None else None
        if box is not None:
            box.currentIndexChanged.connect(self._line_moved)
        field = getattr(self._dock, EXPRESSION, None)
        if field is None:
            return
        for box in field.findChildren(QComboBox):
            box.activated.connect(self._validated)
            if box.lineEdit() is not None:
                self._typed = box.lineEdit()
                self._typed.installEventFilter(self)
        for button in field.findChildren(QToolButton):  # the expression builder
            button.pressed.connect(self._building)

    # --- when it filters ----------------------------------------------------------------------

    def _applies(self, bar: bool = True) -> bool:
        """« Filter directly » acts on EXPLORING now: on for the dock, the dock shown, EXPLORING and FILTERING shown
        together with the row of tabs, no layout edited, a vector layer chosen in, a project read; and with ``bar``,
        the bar theirs."""
        dock, native = self._dock, self._native
        editor = getattr(dock, "_fm_layout_editor", None)
        app = getattr(dock, "filter_mate_app", None) or getattr(dock, "app", None)
        return (store.direct() and native.joined is True and dock.isVisible()
                and not (editor is not None and editor.editing)
                and getattr(dock, "widgets_initialized", False) is True
                and not any(getattr(app, name, False) is True
                            for name in ("_initializing_project", "_loading_new_project"))
                and isinstance(getattr(dock, "current_layer", None), QgsVectorLayer) and not native.choice._covered()
                and (not bar or active_module_id(dock) is None))

    def _gesture(self) -> bool:
        """A gesture of the user in EXPLORING: whether it may filter. EXPLORING and FILTERING take the bar from a panel
        of widgets that had it (one shown apart keeps it until it is clicked): Filter is theirs."""
        try:
            if not self._applies(bar=False):
                return False
            if active_module_id(self._dock) is not None:
                self._dock._fm_modules.section_opened("filtering")
            layer = self._dock.current_layer.id()
        except SLIPS:  # the dock or the layer went away
            return False
        if layer != self._layer:
            self._forget()  # gestures made in another layer: not compared with this one
            self._layer = layer
        return True

    def _touched(self) -> None:
        """The user chose in a list of EXPLORING (``ChoiceCard.used``, before the lists change; after, for a line of
        the list of one feature): Filter after the pause. An expression typed waits for its validation."""
        if self._group() == TYPED or not self._gesture():
            return
        if self._from is _UNSET:
            self._from = _CHANGED if self._moved else self._read()
        self._wanted = _UNSET  # the last gesture is the one taken
        self._timer.start(PAUSE_MS)

    def _validated(self, *_args: Any) -> bool:
        """Enter in the field of the expression, or a line of its list: filtered unless it is the one last validated.
        Whether it is taken so."""
        if self._group() != TYPED or not self._gesture():
            return False
        if self._from is _UNSET:
            self._from = self._said
        self._wanted = _UNSET
        self._timer.start(0)
        return True

    def _building(self) -> None:
        """The expression builder opens: what it is closed with is filtered when it changed, never when cancelled."""
        if self._group() != TYPED or not self._gesture():
            return
        if self._from is _UNSET:
            self._from = self._read()
        self._wanted = _UNSET
        self._timer.start(PAUSE_MS)  # its window is waited for (``_apply``)

    def _apply(self) -> None:
        """The pause is over: Filter when the gestures changed the choice, unless the layers already hold it."""
        dock, native = self._dock, self._native
        try:
            if not self._applies() or dock.current_layer.id() != self._layer:
                self._forget()  # another layer, the dock laid out otherwise, the option off, a panel has the bar
                return
            if (QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None
                    or QApplication.mouseButtons() != Qt.MouseButton.NoButton):
                self._timer.start(PAUSE_MS)  # a list open, the expression builder, an arrow held: still choosing
                return
            choice = self._read()
            if self._busy():
                if self._wanted is _UNSET:
                    self._wanted = choice  # what the gestures left, before the task ends and the lists are read again
                self._timer.start(PAUSE_MS)
                return
            before, wanted = self._from, self._wanted
            self._forget()
            if self._group() == TYPED and choice is not None:
                self._said = choice  # validated: Enter on it again filters nothing
            # After a task, the choice of EXPLORING the gestures left (the lists may have been read again since and
            # fallen on another one); what FILTERING says may have changed meanwhile
            left = wanted is _UNSET or (wanted is not None and choice is not None and choice[:4] == wanted[:4])
            if choice is not None and choice != before and left and not native.kept(choice):
                dock.launchTaskEvent(False, "filter")  # as the button: a step of Undo, the band follows
        except SLIPS:
            self._forget()

    def _group(self) -> str:
        return getattr(self._dock, "current_exploring_groupbox", "") or ""

    def _read(self) -> Any:
        try:
            return self._choice()
        except SLIPS:  # a list or a layer went away
            return None

    def _choice(self) -> Any:
        """The choice of EXPLORING and what FILTERING does with it (``NativeDuo.choice_key``); None when nothing is
        chosen, or for an expression QGIS cannot read."""
        extras = self._native.extras()
        if extras is None:
            return None
        group, names, _count, expression, _name = extras._vector_choice()
        if (not names and not expression) or (expression and QgsExpression(expression).hasParserError()):
            return None
        return self._native.choice_key(group, names, expression, getattr(extras, "_chosen_keys", ()))

    def _busy(self) -> bool:
        """A filter, a pass of a panel or an operation is under way, or the band has not taken the last Filter yet."""
        from ...adapters.public_api import operations
        dock, modules = self._dock, getattr(self._dock, "_fm_modules", None)
        return (self._native._launched is not None
                or any(getattr(dock, name, False) is True for name in ("_filtering_in_progress", "_plugin_busy"))
                or getattr(dock, "_pending_remote_filter", None) is not None
                # an expression the dock takes after its own pause (``_schedule_expression_change``)
                or getattr(dock, "_pending_expression_change", None) is not None
                or (modules is not None and modules.working()) or bool(operations.busy_reason()))

    def _line_moved(self, *_args: Any) -> None:
        self._moved = True
        self._turn.start()

    def _settled(self) -> None:
        self._moved = False

    def _launching(self, name: Any) -> None:
        """Filter clicked, here or on its button: its expression is the one last filtered."""
        launched = self._native._launched if name == "filter" else None
        if launched is not None and launched[0][1] == TYPED:
            self._said = launched[0]

    def _forget(self, *_args: Any) -> None:
        self._timer.stop()
        self._layer, self._from, self._wanted = "", _UNSET, _UNSET
        self._later.start()  # Filter as the band says, now that nothing is about to filter

    def _new_project(self, *_args: Any) -> None:
        self._said = None
        self._forget()

    def retire(self) -> None:
        """The dock goes (``ModulesController.teardown``): nothing waits any more, and the project, which stays, is
        left alone."""
        for timer in (self._timer, self._later, self._again, self._turn):
            try:
                timer.stop()
            except RuntimeError:  # gone with the dock
                pass
        project = QgsProject.instance()
        for signal in (project.cleared, project.readProject):
            try:
                signal.disconnect(self._new_project)
            except (TypeError, RuntimeError):  # not connected any more
                pass

    # --- Filter of the bar --------------------------------------------------------------------

    def idle(self) -> bool:
        """Filter has nothing to do: EXPLORING filters at each choice, and the band says nothing waits (blue, or at
        rest). What its tooltip then says (ui/controllers/action_tips.py)."""
        try:
            band = self._watch_band()
            return band is not None and band.state() in (KEPT, REST) and self._applies()
        except RuntimeError:  # the dock goes away
            return False

    def sync_filter(self) -> None:
        """Filter of the bar off while nothing waits for it; as the dock has it as soon as something does, but not
        during the pause of a filter about to go, nor until the band has taken it. At each look of the dock at its
        buttons (``ModulesController.update_actions``) and of the band at what it says."""
        button = getattr(self._dock, FILTER, None)
        if button is None:
            return
        try:
            if self.idle():
                if button.isEnabled():
                    self._greyed = True
                    button.setEnabled(False)
            elif self._greyed:
                if self._timer.isActive() or self._native._launched is not None:
                    self._again.start()
                    return
                self._greyed = False
                active = getattr(self._dock, "section_active", None)  # as the dock has it (select_tabTools_index)
                button.setEnabled(bool(active("filtering")) if callable(active) else True)
        except RuntimeError:  # the dock goes away
            pass

    def _watch_band(self) -> Any:
        """The band, made once by the dock (``CoverageDockExtras.ensure_strip``): its look is followed."""
        extras = self._native.extras()
        band = getattr(extras, "_strip", None) if extras is not None else None
        if band is not self._band:
            self._band = band
            if band is not None:
                band.installEventFilter(self)
        return band

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if event.type() == QEvent.Type.DynamicPropertyChange and bytes(event.propertyName()) == STATE:
            self._later.start()
        elif (watched is self._typed and event.type() == QEvent.Type.KeyPress
              and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._validated()):
            # The editable list of a QgsFieldExpressionWidget adds the text to its lines on Enter, which its model does
            # not take: it would show no line, the field emptied. Taken as a click out of the field takes it.
            try:
                getattr(self._dock, EXPRESSION).setExpression(watched.text())
            except SLIPS:  # the dock goes away
                self._forget()
            return True
        return False
