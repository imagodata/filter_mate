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
from typing import Any, Dict, List, Optional

from qgis.core import QgsFeatureRequest, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSlot

from ...adapters.modules.long_reads import Waits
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
        self._given_count = 0  # how many features that choice handed over
        self._tries = 0
        self._bare = False  # what is asked now is the layer of a panel, nothing was chosen in it (``leads``)
        self._watched: Any = None  # the layer of ``_given``, whose selection is followed until it is taken back
        # FILTERING under a panel replaced by another one (``_kept_filtering``): the panel that stood above it at the
        # last hand-over with the layer it gave it, and what each layer took of FILTERING that way
        self._above = ("", "")
        self._carried: Dict[str, Dict[str, Any]] = {}
        self._lead_later: Optional[tuple] = None  # a panel put above FILTERING while a choice was on its way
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
        self._above, self._carried, self._lead_later = ("", ""), {}, None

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

    @pyqtSlot()  # told without the features: Python makes sets of them, 0.03 s for 75,000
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

    def given_by(self, layer: Any, group: str = "", count: Any = None) -> str:
        """The panel EXPLORING and FILTERING hold the choice of, for ``layer``: what Filter filters by was chosen in
        it, the panel that stands above FILTERING. "" when they hold no choice of such a panel for that layer, when
        the panel no longer chooses anything, when
        the layer shows another selection than its choices made (features picked by hand on the map since), while a
        choice of a panel is on its way to them, or when EXPLORING is about to filter by something else than what it
        was handed (review of 20/12/2026: an expression typed, a feature unticked in its list, which leave the
        selection of the map alone when « Select » is off).

        Args:
            group: The group of EXPLORING that chooses, "" when it is not known.
            count: How many features it chose, None or 0 when unknown.
        """
        host = self._given_host if self._given and self._given == _id(layer) else ""
        if not host or self._chosen_here(host) is not True or self._choice_waits():
            return ""
        if not self._stands_above(host):
            # A panel shown beside EXPLORING, in its own panel of QGIS or in the panels window: the user may choose
            # other features in the lists of EXPLORING, « Select » off, and Filter filters by them (review of
            # 20/12/2026). Above FILTERING, the panel stands for EXPLORING, which does not show.
            return ""
        # A count of 0 says nothing: the list of EXPLORING may not have told its features yet, and Filter filters by
        # those it was handed all the same (seen in the headless scene of 20/12/2026, at the second Filter)
        if group == "custom_selection" or (count and self._given_count and count != self._given_count):
            return ""
        driver = getattr(self._panels, "_driver", None)
        try:
            # Nothing selected: Filter spent it (some providers), EXPLORING holds what it was handed
            if layer.selectedFeatureCount() and not driver._selected_by(layer, driver._together(host)):
                return ""
        except (RuntimeError, AttributeError, TypeError):
            return ""
        return host

    def chosen(self, host_id: str, layer_id: str) -> None:
        """The user chose something in a widget of ``host_id`` that reads ``layer_id``."""
        # A lead held back (``leads``) waits for the choices made before it only: this one is the last word
        self._asked, self._bare, self._lead_later = (host_id, layer_id), False, None
        self._timer.start()

    def follow_now(self) -> bool:
        """Filter is clicked: a choice on its way is handed over before it starts, not ``FOLLOW_MS`` later.

        Returns:
            Whether Filter may start: not when FILTERING took another layer meanwhile, whose layers to filter the user has
            not seen, nor from the choice of before while a panel that filters by itself holds the last one (``look``).
        """
        shown = _id(self._dock.current_layer)
        if self._timer.isActive() and not self._bare:
            self._timer.stop()
            self._follow(now=True)
        elif self._owed and self._again.isActive() and not self._owed_bare:
            self.look()
        waits = bool(self._owed) and self._again.isActive() and not self._owed_bare
        return _id(self._dock.current_layer) == shown and not waits

    def leads(self, host_id: str, layer_id: str) -> None:
        """The panel ``host_id`` stands above FILTERING and reads ``layer_id``: that layer is the active one and the
        source of FILTERING before anything is chosen there. The layer only: what happens to be selected in it on the
        map was not chosen in the panel, and EXPLORING does not take it as a choice (review of 20/12/2026: the band
        said nothing chosen, and Filter filtered by it). A choice says more, on its way or waiting for EXPLORING or
        FILTERING to show: it is not replaced."""
        if self._choice_waits():
            # Asked again once that choice is handed over (``look``): the tab of another panel clicked just after a
            # choice left FILTERING on the layer of the panel of before (third review of 20/12/2026)
            self._lead_later = (host_id, layer_id)
            return
        self._lead_later = None
        self._asked, self._bare = (host_id, layer_id), True
        self._timer.start()

    def _settle_lead(self, drop: bool = False) -> None:
        """The lead a choice held back (``leads``), once that choice is handed over or leads nowhere: asked now when
        its panel still stands above FILTERING, kept while another choice is on its way. ``drop``: the user went to
        another layer meanwhile: it is forgotten. Fourth review of 20/12/2026: it stayed behind a choice that was
        dropped, and was asked much later, over what the user had chosen since; behind a table linked to no layer it
        was never asked."""
        later = self._lead_later
        if later is None:
            return
        if drop or not self._stands_above(later[0]):
            self._lead_later = None
        elif not self._choice_waits():
            self.leads(*later)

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

    def _layer(self, host_id: str, layer_id: str, now: bool = False) -> Optional[Any]:
        """The layer on the map the choice is about; None for a table linked to none. ``Waits`` while the long layers it
        is read with are: its places are selected after. ``now``: they are read at once."""
        project = self._panels._project or QgsProject.instance()
        layer = project.mapLayer(layer_id)
        if layer is None or layer.isSpatial():
            return layer
        driver = self._panels._driver
        facets, reading = driver.facets, None
        if facets is not None:
            if not now and driver.owes(host_id):
                raise Waits
            # Which layers the panel reads together is all that is asked: as it was last read, nothing is read for it
            reading = facets.known(host_id)
            if reading is None or not reading.covers(layer_id):  # or it was read before its widget was put
                reading = facets.of(host_id) if now else driver._left_by(host_id)
        if reading is None or not reading.covers(layer_id):
            return None
        linked = [found for found in map(project.mapLayer, dict.fromkeys((*reading.told, *reading.layers)))
                  if isinstance(found, QgsVectorLayer) and found.isSpatial()]
        return next((found for found in linked if found.selectedFeatureCount()), None)

    def _follow(self, now: bool = False) -> None:
        bare, self._bare = self._bare, False  # said of this asking only, whatever becomes of it
        iface = getattr(self._dock, "iface", None)
        if self._panels._closed or not hasattr(iface, "setActiveLayer"):
            return
        try:
            try:
                layer, active = self._layer(*self._asked, now=now), iface.activeLayer()
            except Waits:
                # Asked again a moment later; not for ever, for a panel out of view, whose layers nobody has read
                self._tries += not self._panels._driver.loads(self._asked[0])
                if self._tries < MOST_AGAIN:
                    self._bare = bare
                    self._timer.start()
                    return
                layer = None
            if layer is None:
                self._tries = 0
                self._settle_lead()  # a table linked to no layer of the map: the choice leads nowhere
                return
            if _id(active) != _id(layer):
                if isinstance(active, QgsVectorLayer) and active.isEditable():
                    self._settle_lead()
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
                self._settle_lead(drop=True)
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
            try:
                self._hand_over(layer, bare)
            finally:
                self._settle_lead()  # the panel put above FILTERING while that choice was on its way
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

    def _stands_above(self, host: str) -> bool:
        explorer = getattr(getattr(self._panels, "_view", None), "explorer", None)
        try:
            return bool(host) and callable(explorer) and explorer() == host
        except Exception:  # noqa: BLE001 - a view half made: no panel is said to stand above FILTERING
            return False

    def _shown_filtering(self, layer: Any) -> Dict[str, Any]:
        """The options « filtering » of the layer FILTERING shows, with its layers to filter as they are ticked now.

        A tick in the list is written to the options of the layer when Filter runs, not before
        (``adapters/task_builder``): read from them, FILTERING gave the list of the last Filter, or none (review of
        20/12/2026). The layer left keeps what is ticked for it, as a Filter would have saved it: its panel shown
        again above FILTERING, its list is the one the user left. A layer to filter the list does not show now (a
        raster, by an option) stays one of the layer; and the list is saved with the project as the one of the layer
        it goes to is (third review of 20/12/2026: of the two, only the layer left had lost it after a save)."""
        dock = self._dock
        stored = ((getattr(dock, "PROJECT_LAYERS", None) or {}).get(_id(layer)) or {}).get("filtering")
        options = dict(stored) if isinstance(stored, dict) else {}
        combo = getattr(dock, "checkableComboBoxLayer_filtering_layers_to_filter", None)
        key = getattr(dock, "pushButton_checkable_filtering_layers_to_filter", None)
        if combo is None or key is None:
            return options
        from .property_controller import _checked_target_ids, _listed_target_ids
        ticked, listed = list(_checked_target_ids(combo)), set(_listed_target_ids(combo))
        options["has_layers_to_filter"], options["layers_to_filter"] = bool(key.isChecked()), ticked
        if isinstance(stored, dict) and options["has_layers_to_filter"]:
            kept = ticked + [target for target in stored.get("layers_to_filter") or []
                             if target not in listed and target not in ticked]
            if sorted(kept) != sorted(target for target in stored.get("layers_to_filter") or []
                                      if isinstance(target, str)):  # not for another order of the same layers
                stored["layers_to_filter"] = kept
                try:
                    dock.settingLayerVariable.emit(layer, [("filtering", "layers_to_filter")])
                except Exception:  # noqa: BLE001 - kept for the session all the same
                    logger.debug("The layers ticked for the layer left were not saved", exc_info=True)
        return options

    def _kept_filtering(self, previous: Any, layer: Any, host: str) -> Dict[str, Any]:
        """What ``layer`` takes of FILTERING as it stands for ``previous``, when the panel ``host`` takes above it the
        place of another one: its layers to filter, its relation, its distance, each where ``layer`` has none of its
        own (``kept_filtering.kept``; decided on 20/12/2026, « Tout garder »: the panel above is replaced, FILTERING
        below stays as it was set).

        Empty when no panel was replaced: a choice in a panel that does not stand above FILTERING, in the same panel
        on another of its layers, the first panel shown above FILTERING since the project opened, FILTERING on
        another layer than the one the panel of before gave it. Each layer keeps its own then. Empty too for a layer
        that is no vector layer (a raster or a point cloud filters with other options), and while the rows of
        FILTERING are being rearranged."""
        was, given = self._above
        if not was or was == host or _id(previous) != given or given == _id(layer) or not self._stands_above(host):
            return {}
        if not isinstance(layer, QgsVectorLayer):
            return {}
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None and editor.is_editing("filtering"):
            return {}
        from ...core.modules.kept_filtering import kept
        project = self._panels._project or QgsProject.instance()
        options = getattr(self._dock, "PROJECT_LAYERS", None) or {}
        now = (options.get(layer.id()) or {}).get("filtering") or {}
        return kept(self._shown_filtering(previous), now, layer.id(),
                    lambda target: isinstance(project.mapLayer(target), QgsVectorLayer),
                    self._carried.get(layer.id()), lambda target: project.mapLayer(target) is not None)

    def _keep_filtering(self, layer: Any, changes: Dict[str, Any]) -> Optional[tuple]:
        """``changes`` (``_kept_filtering``) written to the options of ``layer``, before the dock reads them: written
        once it shows the layer, the dock would read it a second time. Together, else one option at a time: a layer
        to filter the layer cannot take leaves it its relation and its distance. A layer that cannot be set keeps
        what it has.

        Returns:
            ``(what the options written were before, what the layer had taken before)``, to put back if the dock
            does not take the layer (``_give_back``); None when nothing was written.
        """
        from ...adapters.public_api.panel_options import set_layer_options
        from ...core.modules.kept_filtering import BOXES, KEPT
        project = self._panels._project or QgsProject.instance()
        filtering = ((getattr(self._dock, "PROJECT_LAYERS", None) or {}).get(layer.id()) or {}).get("filtering")
        before = dict(filtering) if isinstance(filtering, dict) else {}
        try:
            set_layer_options(self._dock, [dict(layer=layer.id(), filtering=dict(changes))], project)
            written = dict(changes)
        except Exception:  # noqa: BLE001 - one option refused: the others are tried by themselves
            written = {}
            for key, value in changes.items():
                try:
                    set_layer_options(self._dock, [dict(layer=layer.id(), filtering={key: value})], project)
                    written[key] = value
                except Exception:  # noqa: BLE001 - the layer is shown all the same, with the option it has
                    logger.info("FILTERING did not keep an option under another panel: %s", key, exc_info=True)
        if not written:
            return None
        took = dict(self._carried.get(layer.id()) or {})
        carried, boxes = self._carried.setdefault(layer.id(), {}), dict(KEPT)
        names = []
        for key, value in written.items():
            if key in BOXES:
                carried.pop(BOXES[key], None)  # turned off with FILTERING: it takes the option again when one is set
                names.append(key)
            else:
                carried[key] = value
                names += [key, boxes[key]]
        return {name: before.get(name) for name in names}, took

    def _give_back(self, layer: Any, written: tuple) -> None:
        """The dock did not take ``layer``: its options are as they were before FILTERING was to stand for it, and
        what it had taken the times before is still what it took (third review of 20/12/2026: all of it was
        forgotten, and held as its own from then on)."""
        before, took = written
        try:
            if took:
                self._carried[layer.id()] = dict(took)
            else:
                self._carried.pop(layer.id(), None)
            filtering = ((getattr(self._dock, "PROJECT_LAYERS", None) or {}).get(layer.id()) or {}).get("filtering")
            if not before or not isinstance(filtering, dict):
                return
            for name, value in before.items():
                if value is None:
                    filtering.pop(name, None)
                else:
                    filtering[name] = value
            self._dock.settingLayerVariable.emit(layer, [("filtering", name) for name in before])
        except Exception:  # noqa: BLE001 - what was written stays: the layer is not shown, and can be set again
            logger.info("The options of a layer FILTERING did not take were not put back", exc_info=True)

    def set_otherwise(self, layer_id: str, options: Any = None) -> None:
        """The options ``options`` of FILTERING (all of them by default) were set for the layer by something else
        than FILTERING kept under another panel (an offer of « + », which says its relation and its distance): its
        own from then on, even when the value is the one it had taken (third review of 20/12/2026)."""
        took = self._carried.get(layer_id)
        if not took:
            return
        for key in list(took) if options is None else options:
            took.pop(key, None)

    def carried(self, layer_id: str) -> Dict[str, Any]:
        """A copy of what the layer took of FILTERING kept under another panel (``_keep_filtering``)."""
        return dict(self._carried.get(layer_id) or {})

    def carry(self, layer_id: str, took: Dict[str, Any]) -> None:
        """``took`` is again what the layer took of FILTERING under another panel: the Undo of an offer of « + »
        whose ``set_otherwise`` had made it the layer's own (22/12/2026)."""
        if took:
            self._carried.setdefault(layer_id, {}).update(took)

    def _hand_over(self, layer: Any, bare: bool = False, host: Optional[str] = None) -> None:
        """EXPLORING and FILTERING take ``layer`` and what is chosen in it. ``bare``: the layer was asked for by the
        panel that stands above FILTERING (``leads``), and its selection is handed over only if that panel chose
        something. ``host``: the panel the choice is of; the one of the last asking by default."""
        from .selection_modes import group_for_count, select_quietly
        dock = self._dock
        host = self._host if host is None else host
        features = isinstance(layer, QgsVectorLayer)
        ids = list(layer.selectedFeatureIds()) if features else []
        # Said now: the dock reads a layer with the events running, and another tab may be clicked meanwhile
        stands = self._stands_above(host)
        if _id(dock.current_layer) != layer.id():
            written = None
            try:
                changes = self._kept_filtering(dock.current_layer, layer, host) if stands else {}
                written = self._keep_filtering(layer, changes) if changes else None
            except Exception:  # noqa: BLE001 - the layer is shown all the same, with the options it has
                logger.info("FILTERING did not keep its options under another panel", exc_info=True)
            try:
                dock.current_layer_changed(layer, manual_change=True)
            except Exception:
                if written:
                    self._give_back(layer, written)
                raise
            if _id(dock.current_layer) != layer.id():
                if written:
                    self._give_back(layer, written)
                return  # a layer FilterMate does not filter
        if stands:
            self._above = (host, layer.id())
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
        self._given_count = count  # how many features they were handed: Filter by another count is not that choice
        self._watch(layer if count and features else None)
        extras = getattr(dock, "_fm_native", None)
        if extras is not None:
            extras.sync()  # its card and the band say it
