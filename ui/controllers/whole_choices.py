# -*- coding: utf-8 -*-
"""« Add » offers what the filter of the layer hides.

The lists of EXPLORING read the active layer, its filter included: once it is filtered, everything they offer is already
shown, and there is nothing left to add. While « Add » is the word of the layer, they read a copy of it without its
filter (``adapters/qgis/whole_layer.py``), where the features have the same ids; so do the readings of what is chosen
there. The engines already read the whole layer for the choice of an « Add » or a « Replace ».

« Replace » reads the whole layer too while « Filter directly » is on (``store.direct``): each choice is the filter then,
and after the first one the lists offered only the feature it left, and NULL; another one could be chosen only after
Unfilter (the bench of 20/12/2026). Without the option, and with « Refine » and « Exclude », nothing is read otherwise
than before: the lists show what the filter left, to explore it.

Not for a web service, which would be asked for everything, nor for a layer being edited: its copy is what is saved.

The list of several features is also read again here when the filter of the layer changes, whoever changes it. Filter
and Undo asked for it, each on its own; Unfilter, the panels, the agent and the Query Builder did not, and the list went
on offering what the filter before had left (25/12/2026). In the field of the card it is read as the field opens
(``ui/layout/native_duo.py``). The list of one feature follows by itself (``_on_feature_picker_subset_changed`` of the
dock).

And the rows ticked that Undo or Redo hides are no longer chosen (``step_taken``, 26/12/2026).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, QTimer

from ...adapters.modules import store
from ...adapters.qgis.whole_layer import shows, whole_copy
from ...infrastructure.utils import is_layer_valid
from ..widgets.custom_widgets import clear_feature_picker_feature, feature_picker_is_empty

logger = logging.getLogger("FilterMate")

ADD = 2  # the place of OR in the list of the operators
COMBINE_KEY = "pushButton_checkable_filtering_current_layer_combine_operator"
SOURCE_OPERATOR = "comboBox_filtering_source_layer_combine_operator"
PICKER = "mFeaturePickerWidget_exploring_single_selection"
GROUPS = ("single_selection", "multiple_selection", "custom_selection")


class WholeChoices(QObject):
    def __init__(self, dock: Any) -> None:
        super().__init__(dock)
        self._dock = dock
        # {layer id: (the layer, the state it was made in, the copy or None)}: another project may give another layer
        # the same id, on other data
        self._copies: Dict[str, Tuple[Any, Any, Any]] = {}
        self._followed: Dict[str, Any] = {}  # {layer id: the layer whose changes are heard}
        self._heard: Dict[str, Any] = {}  # {layer id: the layer whose filter is heard}
        self._listed: Dict[str, bool] = {}  # {layer id: its lists hold the features its filter hides}
        self._stepped: Dict[str, str] = {}  # {layer id: the filter Undo or Redo put back, its list not read since}
        self._hidden_by: Any = None  # (layer id, its filter, what is chosen): this filter hides all that is chosen
        self._filters: Dict[str, str] = {}  # {layer id: its filter, as last followed}
        self._reselect: Any = None  # the layer id whose ticked rows are still to be selected on the map again
        self._link_awaited = False  # a task reads whether the filter shows what is chosen: its rows are ticked after it
        self._beyond: Any = None  # (what was asked, the answer): ``hidden_choice``
        self._named: Any = None  # the layer the list of one feature answers for
        self._read: Any = None  # the one it reads: kept as long as QGIS reads it
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.follow)
        picker = getattr(dock, PICKER)
        self._picker_set, self._picker_layer = picker.setLayer, picker.layer
        picker.setLayer, picker.layer = self._set_picker_layer, self._layer_of_picker
        self._list: Any = None  # the list of several features: the dock makes another when a layer goes
        self._take_list()
        getattr(dock, COMBINE_KEY).toggled.connect(self._changed)
        # Not the signal the dock takes off and puts back at each change of layer (ui/layout/native_filtering.py).
        getattr(dock, SOURCE_OPERATOR).currentTextChanged.connect(self._changed)
        # A copy keeps its file open: none outlives its layer, nor the project
        project = QgsProject.instance()
        project.layersWillBeRemoved.connect(self._layers_leave)
        project.cleared.connect(self.forget)

    def _several(self) -> Any:
        return self._dock.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]

    def _take_list(self) -> bool:
        """True for another list than before: its rows were read without the features the filter hides."""
        several = self._several()
        if several is self._list:
            return False
        self._list, several.reads = several, self.of
        several.shown.connect(self._changed)
        several.populationFinished.connect(self._rows_came)
        return True

    # --- what is read ---------------------------------------------------------------------------

    def adds(self, layer: Any) -> bool:
        """The word of ``layer`` may take what its filter hides: « Add », or « Replace » while each choice filters."""
        props = self._dock.PROJECT_LAYERS.get(layer.id(), {}).get("filtering", {})
        if props.get("has_combine_operator") is not True:
            return store.direct()
        return self._dock._combine_operator_to_index(props.get("source_layer_combine_operator")) == ADD

    def wanted(self, layer: Any) -> bool:
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        return (isinstance(layer, QgsVectorLayer) and is_layer_valid(layer) and bool(layer.subsetString())
                and not layer.isEditable() and self.adds(layer) and counts_cheaply(layer))

    def of(self, layer: Any) -> Any:
        """The layer to read the features of ``layer`` from, to choose among them: itself, but for an « Add »."""
        try:
            return (self._copy(layer) if self.wanted(layer) else None) or layer
        except RuntimeError:  # the layer went away
            return layer

    def hides(self, layer: Any) -> bool:
        """What is read for ``layer`` holds features its filter hides."""
        return self.of(layer) is not layer

    def without_filter(self, layer: Any) -> Any:
        """The copy of ``layer`` without its filter, where Filter finds what is chosen and hidden: « Exclude » hides
        what it was made from, and the next one starts from it again. Kept from one reading to the next: the band asks
        for what is chosen each time it is written. None for a layer without a filter, being edited (``wanted``) or
        that cannot be copied, and for another source than a file: Filter starts from what is shown there."""
        if not layer.subsetString() or layer.providerType() != "ogr" or layer.isEditable():
            return None
        return self._copy(layer)

    def hidden_choice(self) -> Tuple[int, List[str]]:
        """``(how many, the names of the first ones)`` of what Filter starts from again while no row of « Several » is
        ticked and the filter of the layer hides all of it: the field said « Nothing chosen » (26/12/2026).

        What the dock keeps, else what is selected on the map while « Several » is in use, as Filter. The layer
        answers, once for a choice and a filter, not the list: its rows may be cut
        at a limit, searched, or not read since. Read where Filter reads them (``without_filter``); nowhere for a web
        service or a database, where it does not start from them. Asked each time the band is written: without a
        choice nothing is opened nor read."""
        from ...adapters.native_filter.choice import keys_let_through, read_for_key
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        from ..widgets.check_field import HIDDEN_NAMES
        dock, several = self._dock, self._several()
        layer = dock.current_layer
        if several.layer is not layer or not counts_cheaply(layer) or several.awaitsTicks():
            return 0, []
        kept = dock._last_multiple_selection_fids if dock._last_multiple_selection_layer_id == layer.id() else None
        on_map = [] if kept or dock.current_exploring_groupbox != "multiple_selection" else sorted(
            layer.selectedFeatureIds())
        if not (kept or on_map) or several.getCheckedFeatureIds():
            return 0, []
        beyond = self.without_filter(layer)
        if beyond is None:
            return 0, []
        # The keys as texts and the ids in QGIS as numbers: one is never taken for the other.
        asked = (layer.id(), layer.subsetString(), several.list_widgets[layer.id()].getDisplayExpression(),
                 [str(key) for key in kept or ()], on_map)
        if self._beyond is None or self._beyond[0] != asked:
            infos, answer = dock.PROJECT_LAYERS[layer.id()]["infos"], (0, [])
            # One of the map first: it is shown most often, and a selection of thousands is not read to learn it.
            tries = [kept] if kept else (dock._exploring_ctrl._keys_of(read_for_key(layer, infos, ids))
                                         for ids in (on_map[:1], on_map))
            for keys in tries:
                if keys_let_through(layer, infos, keys, at_most=1)[1]:
                    break
            else:
                answer = (keys_let_through(beyond, infos, keys, at_most=len(keys))[1],
                          [str(row[0]) for row in several.rowsOf(keys[:HIDDEN_NAMES], beyond)])
            self._beyond = (asked, answer)
        return self._beyond[1]

    def _copy(self, layer: Any) -> Any:
        # The features of a memory layer are handed over to its copy: another copy once they may have changed.
        state = layer.subsetString() if layer.providerType() == "memory" else None
        known = self._copies.get(layer.id())
        if known is None or known[0] is not layer or known[1] != state:
            known = self._copies[layer.id()] = (layer, state, whole_copy(layer))
            self._follow_layer(layer)
        return known[2]

    def _follow_layer(self, layer: Any) -> None:
        if self._followed.get(layer.id()) is layer:
            return
        self._followed[layer.id()] = layer
        # editingStarted: a copy would keep the file open under the edits, and is not read then (``wanted``)
        for name in ("dataChanged", "editingStarted", "editingStopped", "updatedFields", "dataSourceChanged"):
            getattr(layer, name).connect(self._stale)

    def _stale(self) -> None:
        try:
            layer = self.sender()
            layer_id = layer.id() if layer is not None else None
        except RuntimeError:  # the layer is being deleted
            return
        self._copies.pop(layer_id, None)
        self._beyond = None
        native = getattr(self._dock, "_fm_native", None)
        extras = native.extras() if native is not None else None
        if extras is not None:
            extras.schedule_strip()  # what the filter hides of the choice is said again

    def _layers_leave(self, layer_ids: Any) -> None:
        self._beyond = None
        if self._reselect in layer_ids:
            self._reselect = None
        for kept in (self._copies, self._followed, self._heard, self._listed, self._stepped, self._filters):
            for layer_id in layer_ids:
                kept.pop(layer_id, None)

    def forget(self) -> None:
        """Another project, or the dock closes: no copy is kept, no file left open."""
        self._hidden_by = self._beyond = self._reselect = None
        for kept in (self._copies, self._followed, self._heard, self._listed, self._stepped, self._filters):
            kept.clear()

    def forget_layers(self) -> None:
        for kept in (self._copies, self._followed, self._heard, self._listed, self._stepped, self._filters):
            for layer_id in [layer_id for layer_id in kept if QgsProject.instance().mapLayer(layer_id) is None]:
                del kept[layer_id]

    # --- the list of one feature ----------------------------------------------------------------

    def _set_picker_layer(self, layer: Any) -> None:
        """Every path of the dock gives this list the layer of the project: it reads the one the choice is made in."""
        read = self.of(layer) if layer is not None else None
        self._picker_set(read)
        self._named, self._read = layer, read

    def _layer_of_picker(self) -> Any:
        """The layer of the project, whichever is read: the dock compares it with the active one."""
        read = self._picker_layer()
        return self._named if read is not None and read is self._read and read is not self._named else read

    # --- when the word changes --------------------------------------------------------------------

    def _changed(self, *_args: Any) -> None:
        self._timer.start()

    def schedule(self) -> None:
        self._timer.start()

    def follow(self) -> None:
        """The lists read again when they no longer hold what there is to choose from."""
        dock = self._dock
        layer = getattr(dock, "current_layer", None)
        if not getattr(dock, "widgets_initialized", False) or not isinstance(layer, QgsVectorLayer) \
                or not is_layer_valid(layer):
            return
        if self._heard.get(layer.id()) is not layer:  # never let go of: that would read a layer QGIS may have deleted
            self._heard[layer.id()] = layer
            layer.subsetStringChanged.connect(self._changed)
        if getattr(dock, "_filtering_in_progress", False) is True or self._several().awaitsTicks():
            self._timer.start(300)
            return
        self._timer.setInterval(0)
        self.forget_layers()
        subset = layer.subsetString() or ""
        if self._filters.get(layer.id(), subset) != subset:
            self._reselect = layer.id()
            cache = getattr(dock, "_exploring_cache", None)  # read with the filter before: Filter took it for 5 minutes
            if cache is not None:
                for group in GROUPS:
                    cache.invalidate(layer.id(), group)
        self._filters[layer.id()] = subset
        self._link_awaited = False
        another, hides = self._take_list(), self.hides(layer)
        try:
            self.let_go(layer)
        except (RuntimeError, KeyError, AttributeError):  # as below
            logger.debug("The rows Undo or Redo hid are still chosen", exc_info=True)
        if hides == self._listed.get(layer.id(), False) and not (another and hides):
            try:
                self._follow_filter(layer)
                self._select_again(layer)
            except (RuntimeError, KeyError, AttributeError):  # as below
                logger.debug("The lists of EXPLORING did not follow the filter", exc_info=True)
            return
        self._listed[layer.id()] = hides
        cache = getattr(dock, "_exploring_cache", None)
        if cache is not None:
            for group in GROUPS:
                cache.invalidate(layer.id(), group)
        dock.invalidate_expression_cache(layer.id())
        try:
            self._read_one_again(layer)
            self._read_several_again()
            self._select_again(layer)
        except (RuntimeError, KeyError, AttributeError):  # a layer change in between: it reads them itself
            logger.debug("The lists of EXPLORING were not read again", exc_info=True)

    def _select_again(self, layer: Any) -> None:
        """The rows ticked in « Several » are selected on the map again once its filter changed: QGIS empties the
        selection then, and only Filter put it back. Undo, Unfilter and the Query Builder left the rows ticked, the map
        bare (27/12/2026). Not over a selection made since, nor while « Select » is off or another group is in use."""
        if self._reselect != layer.id():
            return
        from ...adapters.native_filter.choice import ids_shown
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        from .selection_modes import select_quietly
        dock, several, controller = self._dock, self._several(), self._dock._exploring_ctrl
        button = getattr(dock, "pushButton_checkable_exploring_selecting", None)
        if (controller is None or several.layer is not layer or button is None or not button.isChecked()
                or dock.current_exploring_groupbox != "multiple_selection" or not controller._has_the_map()
                or not counts_cheaply(layer) or layer.selectedFeatureIds()):
            self._reselect = None
            return
        if several.awaitsRows() or self._link_awaited:
            return  # as they come (``_rows_came``), or as the lists follow that task
        self._reselect = None
        keys = [row[1] for row in several.checkedItems()]
        if keys:  # never one the filter hides: deleted with the selection, it would go unseen
            select_quietly(layer, ids_shown(layer, dock.PROJECT_LAYERS[layer.id()]["infos"], keys))

    def _follow_filter(self, layer: Any) -> None:
        several, controller = self._several(), self._dock._exploring_ctrl
        if several.layer is not layer:
            return
        # Else as it is shown: a large layer takes a while. After Undo or Redo its rows are already asked for, and the
        # ones they hide are not kept (``let_go``), unless that read failed: it is asked again as for any filter
        if (several.isVisible() or self._shows_choice_again(several)) \
                and not (layer.id() in self._stepped and several.awaitsRows()):
            several.follow_filter()
        if controller is not None:
            # Linked to it, the list of one feature offered what a text searched there had let through before, or
            # nothing when the filter hides all that is ticked there
            controller.exploring_link_widgets()

    def _shows_choice_again(self, several: Any) -> bool:
        """The filter shows what « Exclude » had hidden, all that is chosen: the field of the closed list said « Nothing
        chosen », while Filter started from it. Not of a web service: it is asked for nothing here, and Filter starts
        from the ticked rows alone there. Nothing is asked of a layer whose list was read with this filter, nor twice of
        one whose filter hides them."""
        controller = self._dock._exploring_ctrl
        if controller is None or not several.hidesChoice():
            return False
        layer, rows = several.layer, several.currentSelectedFeatures()
        subset = layer.subsetString() or ""
        asked = (layer.id(), subset, [str(row[1]) for row in rows])
        if asked == self._hidden_by or several.list_widgets[layer.id()].getSubsetString() == subset:
            return False
        offered = controller._expression_of_rows(several, rows)[1]
        self._link_awaited = offered is None
        if offered is None:
            return False  # a task reads it, then the lists follow again
        shown = bool(offered)
        self._hidden_by = None if shown else asked
        return shown

    # --- after Undo and Redo ----------------------------------------------------------------------

    def step_taken(self, layer: Any) -> None:
        """Undo or Redo put back a filter of ``layer``, whose list of several features is about to be read again: the
        rows ticked that go with that read are no longer chosen (``let_go``).

        They left the list, and stayed the choice: Filter went to features nothing showed as chosen, « One » offered
        them alone, and they were selected again once the layer was left and opened again (26/12/2026). Not the ones a
        Filter took away before: with « Exclude » it hides what it was made from, and the next one starts from it
        again, after an Undo that only put back other layers too, and after an Undo and a Redo of this Filter, that
        gave them back in between (``takenAway`` of the list)."""
        self._stepped[layer.id()] = layer.subsetString() or ""
        listed = self._several().list_widgets.get(layer.id())
        if listed is not None:
            listed.taken_away = set()

    def _rows_came(self) -> None:
        if self._stepped or self._reselect:  # a list of a service, or of PostgreSQL, comes later than the step
            self._changed()

    def let_go(self, layer: Any) -> None:
        """Once the list of ``layer`` was read after a step: now, or as its rows come."""
        if layer.id() not in self._stepped:
            return
        several, controller = self._several(), self._dock._exploring_ctrl
        if self._stepped[layer.id()] != (layer.subsetString() or ""):
            del self._stepped[layer.id()]  # another filter since, that is no step
        elif several.layer is layer and controller is not None:
            hidden = several.takenAway()
            if hidden is None:
                return  # its rows are awaited
            del self._stepped[layer.id()]
            if hidden:
                controller.forget_ticks(hidden)

    def give_one_its_layer_back(self, layer: Any) -> None:
        """« One », emptied while another layer left the project: its layer and its names, the feature it still holds.

        Not looked for in the layer: one the filter hides (« Exclude ») stays chosen, and no web service is waited for.
        """
        picker = getattr(self._dock, PICKER)
        if picker.layer() is None:
            shown_by = picker.displayExpression()
            picker.setLayer(layer)
            picker.setDisplayExpression(shown_by)

    def _read_one_again(self, layer: Any) -> None:
        picker, controller = getattr(self._dock, PICKER), self._dock._exploring_ctrl
        feature = picker.feature()
        chosen = feature.id() if feature is not None and feature.isValid() and not feature_picker_is_empty(picker) \
            else None
        shown_by = picker.displayExpression()
        picker.setLayer(None)
        picker.setLayer(layer)
        picker.setDisplayExpression(shown_by)
        if chosen is None:
            return
        if shows(self.of(layer), chosen):
            picker.setFeature(chosen)
            return
        clear_feature_picker_feature(picker)  # one the filter hides, and it cannot be added any more
        if controller is not None:
            controller.single_selection_emptied()

    def _read_several_again(self) -> None:
        self._several().read_again()
        controller = self._dock._exploring_ctrl
        if controller is not None:
            controller.exploring_link_widgets()  # the list of one feature follows what the other offers


def whole_choices(dock: Any) -> Optional[WholeChoices]:
    """The one of ``dock``; None for a dock without it (a test)."""
    found = getattr(dock, "_fm_whole", None)
    return found if isinstance(found, WholeChoices) else None


def choice_layer(dock: Any, layer: Any) -> Any:
    """The layer what is chosen in EXPLORING is read from (``WholeChoices.of``)."""
    whole = whole_choices(dock)
    return whole.of(layer) if whole is not None and layer is not None else layer
