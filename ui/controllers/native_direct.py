# -*- coding: utf-8 -*-
"""« Filter directly » in EXPLORING and FILTERING: a choice made in EXPLORING filters at once, as Filter would.

One option for the whole dock, kept with the project (Simon, 18/12/2026: « Une seule pour le dock », as the mockup has
it): the panels of widgets apply by themselves (``auto``, ``ModulesController.set_direct``), and EXPLORING with
FILTERING beside it does what this file says.

Only what the user does in EXPLORING starts a filter (``ChoiceCard.used``): EXPLORING reads its lists again when a
project opens, after each filter and at each change of layer, and falls on a feature nobody chose. After a short pause,
Filter by the path of its button (``launchTaskEvent``): the band follows it as after a click (``NativeDuo._on_task``),
and each filter is a step of Undo. One task at a time: a choice made while one runs is filtered once it is over, when
the lists still hold it.

Nothing filters by itself:

* while a layout is edited, while the bar serves a panel of widgets, and when the dock does not show EXPLORING and
  FILTERING together with the row of tabs (``NativeDuo.joined``): with the rails and the stacked headers they are the
  sections of 5.1, with no band to say what a filter left;
* for a raster or a point cloud: their own groups and their own task, a clip that can be long;
* for a choice emptied: Filter with nothing chosen keeps the whole layer, it does not take a filter back; Unfilter
  does, and stays the gesture for it;
* for a change in FILTERING (the layers to filter, the word, the relation, the distance): the dock and the agent write
  its fields too, with no sign of the user. The band says the choice waits, and Filter is on for it.

Filter of the bar stays: off while the band says nothing waits (blue, or at rest), with the tooltip of the panels.
Undo, Redo, Compare and Unfilter are as before.
"""
from __future__ import annotations

import time
from typing import Any

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QEvent, QObject, QTimer
from qgis.PyQt.QtWidgets import QApplication

from ...adapters.modules import store
from ...core.modules.band_words import KEPT, REST
from ..layout.action_context import active_module_id

PAUSE_MS = 400  # after the last gesture, as the passes of the panels (row_controls.APPLY_DELAY_MS)
LANDING_S = 1.5  # after a gesture, its choice may still be read (a list read in the background): looked at again
FILTER = "pushButton_action_filter"
STATE = b"fm_state"  # the look of the band (STATE_PROPERTY, ui/widgets/selection_strip.py)
_UNSET = object()


class NativeDirect(QObject):
    """``native``: the duo of the dock (ui/layout/native_duo.py), once it has its cards."""

    def __init__(self, dock: Any, native: Any) -> None:
        super().__init__(native)
        self._dock, self._native = dock, native
        self._layer = ""  # the source layer the last gesture was made in
        self._until = 0.0  # until when its choice may still come (``LANDING_S``)
        self._wanted: Any = _UNSET  # the choice the user left while a task ran: filtered once it is over
        self._greyed = False  # Filter turned off here: the dock says again what it does once something waits
        self._band: Any = None  # the band whose look is followed
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PAUSE_MS)
        self._timer.timeout.connect(self._apply)
        self._later = QTimer(self)  # once the band is drawn
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(self.sync_filter)
        native.choice.used.connect(self._touched)
        project = QgsProject.instance()
        project.cleared.connect(self._forget)
        project.readProject.connect(self._forget)  # nothing asked of the project before is filtered in this one
        self._watch_band()

    # --- when it filters ----------------------------------------------------------------------

    def _applies(self) -> bool:
        """« Filter directly » acts on EXPLORING now: on for the dock, EXPLORING and FILTERING shown together with the
        row of tabs, no layout edited, the bar theirs, a vector layer chosen in, a project read."""
        dock, native = self._dock, self._native
        editor = getattr(dock, "_fm_layout_editor", None)
        app = getattr(dock, "filter_mate_app", None) or getattr(dock, "app", None)
        return (store.direct() and native.joined is True and not (editor is not None and editor.editing)
                and getattr(dock, "widgets_initialized", False) is True
                and not any(getattr(app, name, False) is True
                            for name in ("_initializing_project", "_loading_new_project"))
                and isinstance(getattr(dock, "current_layer", None), QgsVectorLayer) and not native.choice._covered()
                and active_module_id(dock) is None)

    def _touched(self) -> None:
        """The user chose in EXPLORING (``ChoiceCard.used``, before the lists change): Filter after the pause."""
        try:
            if not self._applies():
                return
            self._layer = self._dock.current_layer.id()
        except RuntimeError:  # the dock or the layer went away
            return
        self._until = time.monotonic() + LANDING_S
        self._wanted = _UNSET  # the last gesture is the one taken
        self._timer.start(PAUSE_MS)

    def _apply(self) -> None:
        """The pause is over: Filter, unless the layers already hold the choice of EXPLORING."""
        dock, native = self._dock, self._native
        try:
            if not self._applies() or dock.current_layer.id() != self._layer:
                self._forget()  # another layer, the dock laid out otherwise, the option off: not for this
                return
            if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
                self._until = time.monotonic() + LANDING_S  # a list open, the expression builder: still choosing
                self._timer.start(PAUSE_MS)
                return
            choice = self._choice()
            if self._busy():
                if self._wanted is _UNSET:
                    self._wanted = choice  # what the user left, before the task ends and the lists are read again
                self._timer.start(PAUSE_MS)
                return
            if self._wanted is not _UNSET:
                # Once, at the end of the task, with the last choice: not when the lists, read again, fell on another
                wanted = self._wanted
                self._forget()
                if choice is not None and choice == wanted and not native.kept(choice):
                    dock.launchTaskEvent(False, "filter")
                return
            if choice is not None and not native.kept(choice):
                self._forget()
                dock.launchTaskEvent(False, "filter")  # as the button: a step of Undo, the band follows
            elif time.monotonic() < self._until:
                self._timer.start(PAUSE_MS)  # its choice may not be read yet
            else:
                self._forget()  # emptied, or the one the layers hold
        except RuntimeError:  # the dock or a layer went away
            self._forget()

    def _choice(self) -> Any:
        """The choice of EXPLORING and what FILTERING does with it (``NativeDuo.choice_key``); None when nothing is
        chosen."""
        extras = self._native.extras()
        if extras is None:
            return None
        group, names, _count, expression, _name = extras._vector_choice()
        if not names and not expression:
            return None
        return self._native.choice_key(group, names, expression)

    def _busy(self) -> bool:
        """A filter, a pass of a panel or an operation is under way, or the band has not taken the last Filter yet."""
        from ...adapters.public_api import operations
        dock, modules = self._dock, getattr(self._dock, "_fm_modules", None)
        return (self._native._launched is not None
                or any(getattr(dock, name, False) is True for name in ("_filtering_in_progress", "_plugin_busy"))
                or getattr(dock, "_pending_remote_filter", None) is not None
                or (modules is not None and modules.working()) or bool(operations.busy_reason()))

    def _forget(self, *_args: Any) -> None:
        self._timer.stop()
        self._layer, self._until, self._wanted = "", 0.0, _UNSET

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
        """Filter of the bar off while nothing waits for it; as the dock has it as soon as something does. At each look
        of the dock at its buttons (``ModulesController.update_actions``) and of the band at what it says."""
        button = getattr(self._dock, FILTER, None)
        if button is None:
            return
        try:
            if self.idle():
                if button.isEnabled():
                    self._greyed = True
                    button.setEnabled(False)
            elif self._greyed:
                self._greyed = False
                self._dock.select_tabTools_index()  # the dock says again what its buttons do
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
        return False
