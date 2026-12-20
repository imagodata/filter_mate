# -*- coding: utf-8 -*-
"""What is chosen in a widget of a panel carries on everywhere: its layer becomes the active one, and EXPLORING and
FILTERING start from what it selected.

Asked on 17/12/2026: « select in a pie chart, then filter from that selection in another panel ». A click in a widget
selects, and only selects. Its layer then is the active layer of QGIS (the one Unfilter acts on), and the layer of
EXPLORING and FILTERING, which show the features selected: Filter keeps them, or filters other layers from them, with a
predicate and a buffer. A table without geometry leads to the layer of the map linked to it.

EXPLORING reads a layer again when it changes, which takes time on a large one: while neither it nor FILTERING is in
view, it waits for one of them to open (``look``), and the clicks stay quick.

Asked on 18/12/2026: « EXPLORING of another tab has to be in step with the widgets (a place chosen: EXPLORING holds
that place) ». It is, whether its own button links it to the selection of the map or not (it does not by default),
and for a panel that filters at each choice too: nothing is selected then, and EXPLORING takes the features the
filter of the panel leaves of the layer, when they are few.
"""
from __future__ import annotations

import json
import logging
from typing import Any, List, Optional

from qgis.core import QgsFeatureRequest, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, QTimer

from ...core.modules import apply_plan, model
from ..layout.action_context import section_open

logger = logging.getLogger("FilterMate.Modules")

FOLLOW_MS = 200  # several values ticked in a row are followed once
AGAIN_MS = 400  # a filter runs, or a layer is being changed: asked again a moment later
MOST_AGAIN = 50
MOST_BACK = 1500  # ten minutes: Undo or Unfilter of a large layer is over long after the selection went
MOST_KEPT = 200  # the features a filter of a panel leaves that EXPLORING takes as chosen; beyond, it shows the layer
TREE = ["QGIS", "LAYER_TREE_VIEW"]


def _id(layer: Any) -> str:
    try:
        return layer.id() if layer is not None else ""
    except RuntimeError:  # removed since
        return ""


class ChoiceFollower(QObject):
    """Args: the controller of the panels, whose driver knows the layers linked to those of a duo."""

    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels, self._dock = panels, panels._dock
        self._asked = ("", "")  # (host id, layer id) of the last choice
        self._owed = ""  # the layer EXPLORING and FILTERING have not taken yet
        self._owed_bare = False  # that layer was asked for by a panel (``leads``): nothing was chosen in it
        self._host = ""  # the panel of the last asking
        self._given = ""  # the layer whose choice they hold: taken back in the panel, it is taken back there
        self._given_host = ""  # the panel that choice was made in: its criteria say whether it still holds
        self._tries = 0
        self._bare = False  # what is asked now is the layer of a panel, nothing was chosen in it (``leads``)
        self._watched: Any = None  # the layer of ``_given``, whose selection is followed until it is taken back
        self._back_tries = 0
        self._timer, self._again, self._back = QTimer(self), QTimer(self), QTimer(self)
        for timer, delay, run in ((self._timer, FOLLOW_MS, self._follow), (self._again, AGAIN_MS, self.look),
                                  (self._back, AGAIN_MS, self._take_back)):
            timer.setSingleShot(True)
            timer.setInterval(delay)
            timer.timeout.connect(run)

    def forget(self) -> None:
        """Another project, or the plugin unloads."""
        self._timer.stop()
        self._again.stop()
        self._back.stop()
        self._watch(None)
        self._asked, self._owed, self._host, self._given, self._given_host = ("", ""), "", "", "", ""
        self._bare = self._owed_bare = False

    # --- what was handed over and is chosen no more ---------------------------------------------

    def _watch(self, layer: Any) -> None:
        """The selection of ``layer`` is followed (None: of none): the one EXPLORING and FILTERING hold a choice of."""
        if self._watched is layer:
            return
        if self._watched is not None:
            try:
                self._watched.selectionChanged.disconnect(self._selection_changed)
            except (RuntimeError, TypeError):  # removed since, or never connected
                pass
        self._watched = None
        if layer is not None and hasattr(layer, "selectionChanged"):
            layer.selectionChanged.connect(self._selection_changed)
            self._watched = layer

    def _selection_changed(self, *_args: Any) -> None:
        """Nothing is selected any more in the layer handed over, by another way than a choice in a widget (Undo,
        Unfilter, « Clear »): EXPLORING held the features of before, the band said « nothing chosen » and Filter
        filtered by them all the same (seen on 20/12/2026). A choice in a widget is followed as before."""
        try:
            if self._watched is not None and not self._watched.selectedFeatureCount():
                self._back_tries = 0
                self._back.start()
        except RuntimeError:  # removed since
            self._watched = None

    def _chosen_here(self, host: str) -> Optional[bool]:
        """The panel ``host`` still holds a criterion: what was chosen in it is chosen. The selection went all the
        same when Filter spent it (its task removes it from the layers of some providers), when the user emptied the
        list of EXPLORING or the selection of the map: EXPLORING keeps what it was handed, and Filter filters by it
        again, with another distance. That panel, not any panel of the project: what another one chooses on another
        layer says nothing of this one (review of 20/12/2026). None when it cannot be told."""
        criteria = getattr(getattr(self._panels, "_view", None), "criteria", None)
        if criteria is None or not host:
            return None
        try:
            return bool(criteria.every().get(host))
        except Exception:  # noqa: BLE001 - a panel that cannot be read
            logger.debug("The criteria of the panel were not read", exc_info=True)
            return None

    def _take_back(self) -> None:
        dock, layer = self._dock, self._watched
        try:
            if layer is None or self._panels._closed or not self._given or layer.id() != self._given:
                return
            if layer.selectedFeatureCount():
                return  # chosen again since: followed as a choice
            panels = self._panels
            if self._timer.isActive() or self._again.isActive() or panels.working() \
                    or getattr(panels, "_auto", None) or any(getattr(dock, name, False) is True for name in (
                        "_filtering_in_progress", "_plugin_busy", "_updating_current_layer")):
                # A choice on its way, an Undo that runs, a layer being changed: asked again once it is over, the
                # panels say then what is left
                self._back_tries += 1
                if self._back_tries < MOST_BACK:
                    self._back.start()
                return
            if _id(dock.current_layer) != self._given:
                return  # EXPLORING shows another layer: what it holds is not from here
            # The panel the choice handed over was made in: another one may have asked for a layer since
            if self._chosen_here(self._given_host) is not False:
                return  # still chosen in its panel, or it cannot be told: nothing is taken back
            self._hand_over(layer, host=self._given_host)
        except (RuntimeError, AttributeError, TypeError):
            logger.debug("EXPLORING did not take back what was chosen", exc_info=True)

    def chosen(self, host_id: str, layer_id: str) -> None:
        """The user chose something in a widget of ``host_id`` that reads ``layer_id``."""
        self._asked, self._bare = (host_id, layer_id), False
        self._timer.start()

    def leads(self, host_id: str, layer_id: str) -> None:
        """The panel ``host_id`` stands above FILTERING and reads ``layer_id``: that layer is the active one and the
        source of FILTERING before anything is chosen there. The layer only: what happens to be selected in it on the
        map was not chosen in the panel, and EXPLORING does not take it as a choice (review of 20/12/2026: the band
        said nothing chosen, and Filter filtered by it). A choice says more, on its way or waiting for EXPLORING or
        FILTERING to show: it is not replaced."""
        if self._choice_waits():
            return
        self._asked, self._bare = (host_id, layer_id), True
        self._timer.start()

    def _choice_waits(self) -> bool:
        """Something chosen in a widget is not handed over yet: its timer runs, or its layer is owed and still the
        active one."""
        if self._timer.isActive() and not self._bare:
            return True
        if not self._owed or self._owed_bare:
            return False
        try:
            return _id(self._dock.iface.activeLayer()) == self._owed
        except (AttributeError, RuntimeError):
            return False

    def _layer(self, host_id: str, layer_id: str) -> Optional[Any]:
        """The layer on the map the choice is about; None for a table linked to none."""
        project = self._panels._project or QgsProject.instance()
        layer = project.mapLayer(layer_id)
        if layer is None or layer.isSpatial():
            return layer
        facets = self._panels._driver.facets
        reading = facets.of(host_id) if facets is not None else None
        if reading is None or not reading.covers(layer_id):
            return None
        linked = [found for found in map(project.mapLayer, dict.fromkeys((*reading.told, *reading.layers)))
                  if isinstance(found, QgsVectorLayer) and found.isSpatial()]
        return next((found for found in linked if found.selectedFeatureCount()), None)

    def _follow(self) -> None:
        bare, self._bare = self._bare, False  # said of this asking only, whatever becomes of it
        iface = getattr(self._dock, "iface", None)
        if self._panels._closed or not hasattr(iface, "setActiveLayer"):
            return
        try:
            layer, active = self._layer(*self._asked), iface.activeLayer()
            if layer is None:
                return
            if _id(active) != _id(layer):
                if isinstance(active, QgsVectorLayer) and active.isEditable():
                    return  # the tools of QGIS are drawing in it
                self._activate(iface, layer)
            self._owed, self._host, self._tries, self._owed_bare = layer.id(), self._asked[0], 0, bare
            self.look()
        except (RuntimeError, AttributeError, TypeError):
            logger.debug("The active layer did not follow the choice", exc_info=True)

    def _activate(self, iface: Any, layer: Any) -> None:
        """The dock linked to the legend would take the layer now, whether it is in view or not (``look``)."""
        props = getattr(self._dock, "project_props", None) or {}
        linked = props.get("OPTIONS", {}).get("LAYERS", {}).get("LINK_LEGEND_LAYERS_AND_CURRENT_LAYER_FLAG", False)
        if linked:
            self._dock.manageSignal(TREE, "disconnect")
        try:
            iface.setActiveLayer(layer)
        finally:
            if linked:
                self._dock.manageSignal(TREE, "connect")

    def look(self) -> None:
        """EXPLORING and FILTERING take the layer and its selection, when one of them is in view."""
        if not self._owed or self._panels._closed:
            return
        dock = self._dock
        try:
            layer = dock.iface.activeLayer()
            if _id(layer) != self._owed:
                self._owed, self._owed_bare = "", False  # the user went to another one since
                return
            if not any(section_open(dock, key) for key in ("exploring", "filtering")):
                return
            # A panel that filters at each choice: its pass is asked or runs, the layer is not what it will be
            panels = self._panels
            if panels.working() or getattr(panels, "_auto", None) or any(
                    getattr(dock, name, False) is True for name in (
                        "_filtering_in_progress", "_plugin_busy", "_updating_current_layer")):
                self._tries += 1
                if self._tries < MOST_AGAIN:
                    self._again.start()
                return
            self._owed = ""
            bare, self._owed_bare = self._owed_bare, False
            self._hand_over(layer, bare)
        except (RuntimeError, AttributeError, TypeError):
            logger.debug("EXPLORING did not take what was chosen", exc_info=True)

    def _kept(self, layer: Any, host: str) -> List[Any]:
        """The features of ``layer`` chosen in ``host``, a panel that filters at each choice: those its filter leaves
        there.

        Empty for a panel that waits for Filter (the map holds its selection), one that chooses nothing in this
        layer (the filter it has is not from here), a layer that is slow to read, or more features than EXPLORING
        would list as chosen.
        """
        read = getattr(self._panels, "modules", None)
        try:
            module = next((item for item in read() if model.section_key(item["id"]) == host), None) if read else None
            if module is None or not module.get("auto"):
                return []
            from ...adapters.qgis.source_capability_probe import counts_cheaply
            if layer.id() not in apply_plan.plan(module, json.dumps, json.dumps).conditions:
                return []
            if not counts_cheaply(layer):
                return []
            # Read, not counted: the count of a GeoPackage may be the one of the layer without its filter
            found = list(layer.getFeatures(QgsFeatureRequest().setLimit(MOST_KEPT + 1)))
        except Exception:  # noqa: BLE001 - a panel that cannot be read hands nothing over
            logger.debug("What the panel left of the layer was not read", exc_info=True)
            return []
        return found if len(found) <= MOST_KEPT else []

    def _hand_over(self, layer: Any, bare: bool = False, host: Optional[str] = None) -> None:
        """EXPLORING and FILTERING take ``layer`` and what is chosen in it. ``bare``: the layer was asked for by the
        panel that stands above FILTERING (``leads``), and its selection is handed over only if that panel chose
        something. ``host``: the panel the choice is of; the one of the last asking by default."""
        from .selection_modes import group_for_count, select_quietly
        dock = self._dock
        host = self._host if host is None else host
        features = isinstance(layer, QgsVectorLayer)
        ids = list(layer.selectedFeatureIds()) if features else []
        if _id(dock.current_layer) != layer.id():
            dock.current_layer_changed(layer, manual_change=True)
            if _id(dock.current_layer) != layer.id():
                return  # a layer FilterMate does not filter
        if bare and not self._chosen_here(host):
            # The layer was asked for, nothing was chosen in the panel: its selection is not handed over, and the
            # map keeps it as it was (EXPLORING, linked to the map, selects again what it held of the layer)
            if features and sorted(layer.selectedFeatureIds()) != sorted(ids):
                select_quietly(layer, ids)
            return
        # Nothing selected: the panel may have filtered the layer by what was chosen instead
        kept = self._kept(layer, host) if features and not ids else []
        count = len(kept) or len(ids)
        if not count and self._given != layer.id():
            return  # nothing chosen, and what EXPLORING shows is not from here
        if features and sorted(layer.selectedFeatureIds()) != sorted(ids):
            select_quietly(layer, ids)  # EXPLORING selected what it showed of the layer before
        explorer = getattr(dock, "_exploring_ctrl", None)
        if explorer is None:
            return
        # Whether the button of EXPLORING links it to the selection of the map or not: what is chosen in a widget
        # is chosen in FilterMate, and EXPLORING holds it.
        group = dock.current_exploring_groupbox
        group = "multiple_selection" if not count else group_for_count(
            "single_selection" if group == "custom_selection" else group, count)
        if kept:
            explorer._sync_widgets_from_qgis_selection(kept, group=group)
        else:
            explorer._sync_widgets_from_qgis_selection(group=group)
        self._given, self._given_host = (layer.id(), host) if count else ("", "")
        self._watch(layer if count and features else None)
        extras = getattr(dock, "_fm_native", None)
        if extras is not None:
            extras.sync()  # its card and the band say it
