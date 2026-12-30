# -*- coding: utf-8 -*-
"""What the margin of the upper panel of a duo does (ui/widgets/action_margin.py), on the layers its widgets read. On
the page of the panels window, the same margin is a row of buttons in the head of the panel (ui/layout/panels_board.py).

* Flash: what is chosen in those layers, and the zones drawn for the duo, flash on the map, as with Identify of
  EXPLORING.
* Zoom: to what is selected in those layers, else to what their filter left.
* Follow: the map goes to the choice each time it changes (``zoom`` of the panel, as « Follow the choice » of its menu).
* Choose, or draw a zone: the selection tools of QGIS, on one layer of the duo. What the user selects with them is a
  choice of the duo, that its Filter applies: it goes to the spatial filter that starts from this layer when the duo
  has one, else it is kept as a choice of the panel (``core/modules/map_choice.py``). A selection made any other way
  stays what it was, a selection.
* The zone of a duo that reads a raster or a point cloud is drawn with the tool of FilterMate (``panel_zone.py``): it
  cuts the pixels of each raster, keeps the points of each cloud in the box around it (``core/modules/map_zone.py``)
  and chooses the features it touches in the other layers.
* Write to a layer: what is chosen becomes a layer of its own, in memory; of a raster, the pixels the panels keep, as
  one multipolygon read in the background (``adapters/modules/raster_choice.py``).
* The pipette, of a duo that reads a raster or a point cloud: the range of a raster is set around the value clicked,
  the class clicked is ticked in the list of the classes, or unticked (``core/modules/map_drop.py``).
* Move the section: the section of a point cloud passes through the point clicked.

Which buttons a duo shows goes by what its layers are (``_tools``), and by what the user hid of them from the menu of
the margin (More at its foot, or a right click on a button): for the panel, kept with it in the project, or for every
panel of a kind of layer, kept in the configuration of FilterMate (``core/modules/margin_tools.py``).

The first four of a panel of features stand where those of EXPLORING do: Zoom, Choose on the map where EXPLORING has
Select, Flash where it has Identify, Follow. Zoom and Follow of a panel that reads features alone are said in the
words of EXPLORING (``_as_exploring``): they are the same buttons (asked on 21/12/2026).
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional, Tuple

from qgis.core import QgsExpression, QgsFeatureRequest, QgsGeometry, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QMenu

from ...adapters.modules import (
    cloud_cuts, layer_filter, margin_defaults, raster_choice, raster_object, raster_rows, store,
)
from ...adapters.qgis.point_cloud_capability import is_point_cloud_layer
from ...core.modules import clicked_object, map_drop, map_zone, margin_tools, model, raster_filter, roles
from ...core.modules.clicked_object import CLICKED_OBJECT, COLOUR
from ...core.modules import similar_objects
from ...core.modules.similar_objects import SIMILAR_OBJECTS
from ...core.modules.cloud_cut import CLOUD_CUT, STEPS, at_of
from ...core.modules.cross import MAX_CHOSEN
from ...core.modules.map_choice import MAP_CHOICE, MAX_KEYS
from ...core.modules.map_zone import MAP_ZONE
from ...core.modules.spatial import CUSTOM, MULTIPLE, SINGLE, SPATIAL
from ...core.modules.widget_types import LAS, PIXELS, RANGE, VALUES
from ..widgets.action_margin import ALIKE, CUT, DROP, FLASH, FOLLOW, LAYER, MORE, OBJECT, PICK, ZONE, ZOOM

logger = logging.getLogger("FilterMate.Modules")

HAND_MS = 200  # after a click on the map, the time a tool of QGIS takes to select: it does in the same event
FOLLOW_MS = 250  # a list ticked twice moves the map once
NEAR_WAIT_MS = 300  # « Keep nearby » waits for the operation under way to end, looking again this often
MOST_WRITTEN = 100000  # features written to a layer in memory at once: more would hold QGIS for long
ZONE_TOOLS = ("actionSelectPolygon", "actionSelectFreehand", "actionSelectRadius")
OWN = ""  # no action of QGIS: a tool of FilterMate, that draws a zone or gives the point clicked
POINTED = (DROP, OBJECT, CUT)  # the buttons that wait for a point of the map
HINT_MS = 8000  # what a click will do, said under the map
MOST_FLASHED = 500  # features flashing at once, as flash_features of the agent: more is a zoom
FLASHES, FLASH_MS = 6, 400  # as Identify of EXPLORING


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _as_exploring(name: str) -> str:
    """Zoom or Follow in the words of the rail of EXPLORING for a vector layer, already in every catalogue."""
    from ...core.domain import exploring_tools
    from .exploring_tool_choice import labels
    return labels(exploring_tools.VECTOR)[margin_tools.AS_EXPLORING[name]]


def _tool_word(name: str, features: bool = False) -> str:
    """The name of a button of the margin, in the menu that shows or hides it.

    Args:
        features: Of a panel, or of the panels, that read features alone: Zoom and Follow are named as in EXPLORING.
    """
    if features and name in margin_tools.SAME_AS_EXPLORING:
        return _as_exploring(name)
    return {
        FLASH: _tr("Flash"), ZOOM: _tr("Zoom"), FOLLOW: _tr("Follow the choice"), PICK: _tr("Choose on the map"),
        DROP: _tr("Pipette"), OBJECT: _tr("Outline an object"),
        ALIKE: QCoreApplication.translate("ExploringTools", "Similar objects"), ZONE: _tr("Draw a zone"),
        CUT: _tr("Move the section"), LAYER: _tr("Write to a layer"),
    }.get(name, name)


def _kind_title(kind: str) -> str:
    return {
        margin_tools.FEATURES: _tr("Buttons of every panel of vector layers"),
        margin_tools.RASTER: _tr("Buttons of every panel of rasters"),
        margin_tools.CLOUD: _tr("Buttons of every panel of point clouds"),
    }[kind]


class PanelActions(QObject):
    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels = panels
        self._iface = getattr(panels._dock, "iface", None)
        self._canvas = self._iface.mapCanvas() if hasattr(self._iface, "mapCanvas") else None
        self._tool: Optional[Tuple[str, str, str]] = None  # (panel id, its button, name of the action of QGIS)
        self._zone = ZONE_TOOLS[0]
        self._drawer: Any = None  # the zones of the rasters, made when a panel reads one (``PanelZone``)
        self._hand = False  # the user just clicked on the map
        self._hinted = False  # the status bar of QGIS says what a click will do
        self._hand_timer, self._follow_timer = QTimer(self), QTimer(self)
        for timer, delay, run in ((self._hand_timer, HAND_MS, self._hand_over), (self._follow_timer, FOLLOW_MS,
                                                                                  self._go)):
            timer.setSingleShot(True)
            timer.setInterval(delay)
            timer.timeout.connect(run)
        self._followed = ""  # the panel whose choice the map goes to next
        self._writing: dict = {}  # id of a raster -> the task that reads the pixels of its choice for a layer
        self._outlining: dict = {}  # id of a panel -> the task in which SAM outlines the object clicked for its duo
        self._alike: dict = {}  # id of a panel -> the task in which SAM looks for the objects like it for its duo
        self._running: List[Any] = []  # every task started, until its callback runs (``_release``)
        self._keeping = ""  # the panel a zone is being made the choice of (``_keep_drawn``)
        self._quiet = False  # « Keep nearby » selects what it chose itself: no selection by hand (``near``)
        self._near_said: dict = {}  # panel -> what « Keep nearby » said there last (``near``)
        self._map_said: dict = {}  # panel -> what a click on the map came to, said there last (``_tell``)
        self._cloud_copy: Any = None  # (what it copies, a copy of a cloud under its filter of before the panels)
        self._asked = 0  # the clicks and zones made: one made while a cloud is read takes the place of its object
        self._kind_choice: Optional[dict] = None  # the buttons hidden for each kind of layer, read once
        self._reading = False  # a click is heard: the loop of Qt may turn meanwhile (a remote cloud, a WFS)
        self._later: Any = None  # the point clicked meanwhile with the same tool, heard once that one is over
        self._touched: set = set()  # the panels the gesture going on changed (``_change``)
        self._viewport = self._canvas.viewport() if hasattr(self._canvas, "viewport") else None
        if self._viewport is not None:
            self._viewport.installEventFilter(self)
        signal = getattr(self._canvas, "mapToolSet", None)
        if signal is not None:
            signal.connect(self._tool_set)
        driver = panels._driver
        driver.claims = self._claims
        driver.user_selected.connect(self._selected)
        driver.chosen.connect(self._chosen)
        driver.cut_moved.connect(self._show_cuts)

    @property
    def reading(self) -> bool:
        """A click on the map is heard, the loop of Qt may turn meanwhile (a remote cloud): the passes of the panels
        wait."""
        return self._reading

    def forget(self, module_id: Optional[str] = None) -> None:
        """The panel ``module_id`` is gone, or (None) all of them, with their project. A panel made later may take its
        id: what is selected then, with the tool still in hand, is not its choice."""
        if module_id is None or (self._tool is not None and self._tool[0] == module_id):
            self.release()
        self._map_said = {name: said for name, said in self._map_said.items() if module_id not in (None, name)}
        if module_id in (None, self._followed):
            self._follow_timer.stop()
            self._followed = ""
        if module_id is None:  # the pixels of a raster of the project left: their layer would go to the next one
            self._stop_writing(list(self._writing))
            self._cloud_copy = None
        self._stop(self._outlining, list(self._outlining) if module_id is None else [module_id])
        self._stop(self._alike, list(self._alike) if module_id is None else [module_id])

    def _stop_writing(self, raster_ids: List[str]) -> None:
        """The layers of the choice of these rasters are no longer awaited: their tasks end, and are not heard."""
        self._stop(self._writing, raster_ids)

    @staticmethod
    def _stop(tasks: dict, keys: List[str]) -> None:
        """The tasks of ``keys`` in ``tasks`` are no longer awaited: they end, and are not heard. One that runs is
        cancelled, one still in the queue of QGIS flagged (``SegmentationController._stop``: QGIS 3.22 crashes on a
        queued task cancelled); ``_running`` keeps each until its callback."""
        from .segmentation_controller import SegmentationController
        for key in keys:
            task = tasks.pop(key, None)
            if task is not None:
                SegmentationController._stop(task)

    def teardown(self) -> None:
        self.forget()
        self._hand_timer.stop()
        raster_object.forget_encoded()
        driver = self._panels._driver
        driver.claims = None
        if self._drawer is not None:
            self._drawer.teardown()
        for run in (lambda: self._canvas.mapToolSet.disconnect(self._tool_set),
                    lambda: driver.user_selected.disconnect(self._selected),
                    lambda: driver.chosen.disconnect(self._chosen),
                    lambda: driver.cut_moved.disconnect(self._show_cuts),
                    lambda: self._viewport.removeEventFilter(self)):
            try:
                run()
            except (AttributeError, RuntimeError, TypeError):  # gone, or never there
                pass

    def watch(self, tab: Any) -> None:
        """The margin of a panel just made."""
        tab.actions.asked.connect(lambda name, on, page=tab: self.act(page.module_id(), name, on))
        tab.actions.menu_asked.connect(lambda name, place: self._menu(tab.module_id(), name, place))
        # Its buttons are those of its layers as soon as it shows, not at the next turn of the status
        tab.actions.shown.connect(lambda page=tab: QTimer.singleShot(0, lambda: self._say_one(page)))

    def holder(self, module_id: str, modules: Optional[List[Any]] = None, mates: Any = None) -> Optional[str]:
        """The panel in which the margin of buttons stands for ``module_id``: in a duo, the half in which features are
        chosen (``roles.margin``), never both; alone, itself when it is an upper panel. None for a lower panel alone.

        The lower half folded, its rows shown elsewhere with no head to hold the margin, or with a column of buttons
        of its own (a spatial filter turned off), the margin stays in view: above, as before the roles (reviews of
        21/12/2026). On the page of the panels window, the head of each panel has room for it (``margin_room``) while
        the page is in view. A half the panels window holds and does not show (the window hidden or minimized, the map
        of its relations over it) gives the margin of the duo to the half in the dock, whichever half explores
        (``ModuleTab.hidden_by_window``, PanelsWindow._seen).

        Args:
            mates: What ``DuoActions.mates(modules)`` said, for a caller that asks for every panel.
        """
        panels = self._panels
        modules = panels.modules() if modules is None else modules
        held = {module["id"]: module for module in modules}
        names = panels._duos.duo(module_id, modules, mates)
        if len(names) == 2 and all(name in held for name in names):
            wanted = roles.margin(held[names[0]], held[names[1]])
            upper, lower = panels.tab(names[0]), panels.tab(names[1])
            if upper is not None and lower is not None:
                if wanted == names[1] and upper.margin_room() and not lower.margin_room():
                    return names[0]
                if (wanted == names[0] and upper.hidden_by_window() and not lower.hidden_by_window()
                        and lower.margin_room() and lower.has_widgets()):
                    return names[1]  # the window does not show it: in the half of the dock, with widgets to act for
            return wanted
        return module_id if held.get(module_id, {}).get("place") == "top" else None

    def place(self, modules: Optional[List[Any]] = None) -> None:
        """Each panel is told whether the margin stands in it (``holder``): the panels changed, those that work
        together, or what shows. A tool held from a margin that leaves goes with it to the other half of the duo,
        whose button shows it and puts it away; with no margin left, it is put away."""
        panels = self._panels
        modules = panels.modules() if modules is None else modules
        mates = panels._duos.mates(modules)
        for module in modules:
            tab = panels.tab(module["id"])
            if tab is None:
                continue
            holder = self.holder(module["id"], modules, mates)
            was, here = tab.holds_margin(), holder == module["id"]
            tab.set_margin(here)
            if was and not here and self._tool is not None and self._tool[0] == module["id"]:
                if holder is None:
                    self.release()
                else:
                    self._tool = (holder,) + tuple(self._tool[1:])

    def _own(self, module_id: str, modules: Optional[List[Any]] = None) -> dict:
        """The buttons the user chose for the margin of the duo of ``module_id``: one choice for the duo, kept with
        both panels (``_show_own``). Read with the upper one, else with the lower one, wherever the margin stands: two
        panels that each kept a choice of their own before they worked together do not show one then the other as the
        margin goes from a half to the other."""
        panels = self._panels
        modules = panels.modules() if modules is None else modules
        held = {module["id"]: module for module in modules}
        names = panels._duos.duo(module_id, modules)
        return next((dict(held[name]["margin"]) for name in names if held.get(name, {}).get("margin")), {})

    def _upper(self, module_id: str) -> str:
        """The upper panel of the duo of ``module_id``, itself when it works alone: where the duo keeps what a tool of
        its margin makes (a choice on the map, a zone), wherever the margin stands. A panel shown without its mate
        (the halves chosen separately, a link undone) finds it there, and the duo never holds two once together
        again."""
        return self._panels._duos.duo(module_id)[0]

    def _say_one(self, tab: Any) -> None:
        panels = self._panels
        try:
            module = next((item for item in panels.modules() if item["id"] == tab.module_id()), None)
            if module is not None and not panels._closed and panels.tab(module["id"]) is tab:
                self._say(tab, module)
        except Exception:  # noqa: BLE001 - a slot run later: the panel or a layer may be on its way out
            logger.debug("The margin of a panel was not said", exc_info=True)

    def release(self) -> None:
        """No panel holds a tool any more: one of FilterMate does not stay on the map, where its clicks would do
        nothing. A selection tool of QGIS stays: it is the user's as any other."""
        self._tool = None
        self._later = None  # a click made while one was heard: its tool is put away
        try:
            if self._drawer is not None and self._drawer.holds_map():
                pan = self._action("actionPan")
                if pan is not None:
                    pan.trigger()
                else:
                    self._drawer.put_away()
            self._hint_over()
        except (AttributeError, RuntimeError):  # the map or the window of QGIS is going
            logger.debug("A tool of a panel was not put away", exc_info=True)

    def _status_bar(self) -> Any:
        bar = getattr(self._iface, "statusBarIface", None)
        return bar() if callable(bar) else None

    def _hint_over(self) -> None:
        """The hint of a tool put away goes with it; what another tool of QGIS says there is left alone."""
        if self._hinted:
            self._hinted = False
            bar = self._status_bar()
            if bar is not None:
                bar.clearMessage()

    def _seen(self, module_id: str) -> bool:
        """Whether the panel a tool is held for is in view: closed with the dock, or behind another, what is clicked
        on the map is not for it."""
        tab = self._panels.tab(module_id)
        return tab is not None and tab.in_view()

    def _holds(self, module_id: str, name: str) -> bool:
        """Whether the tool in hand is the button ``name`` of the duo of ``module_id``: taken in one half, it goes to
        the other one with the margin (``place``), be it while an object is awaited."""
        return (self._tool is not None and self._tool[1] == name
                and self._tool[0] in self._panels._duos.duo(module_id))

    def _tell(self, module_id: str, text: str, error: bool = False) -> None:
        """What a click, a zone or an object awaited comes to, said in the half of the duo of ``module_id`` in view,
        that of the margin first: the one it was made from may have left the view since. What was said so before goes
        from both halves (``_untell``)."""
        self._untell(module_id)
        here = min(self._tabs(module_id), default=None, key=lambda tab: (
            not tab.in_view(), not tab.holds_margin(), tab.module_id() != module_id))
        if here is not None:
            here.set_status(text, error)
            if text:
                self._map_said[here.module_id()] = here.status()

    def _untell(self, module_id: str) -> None:
        """What ``_tell`` said last goes from the duo of ``module_id``; not what a panel says of itself since."""
        for tab in self._tabs(module_id):
            before = self._map_said.pop(tab.module_id(), None)
            if before is not None and tab.status() == before:
                tab.set_status("")

    # --- the layers of a duo ------------------------------------------------------------

    def _tabs(self, module_id: str) -> List[Any]:
        return [tab for tab in map(self._panels.tab, self._panels._duos.duo(module_id)) if tab is not None]

    def shown(self, module_id: str) -> List[Any]:
        """The layers drawn on the map that the widgets of the duo read, those its spatial filters start from first."""
        starts, others = [], []
        for tab in self._tabs(module_id):
            for row in tab.widgets():
                (starts if row.get("kind") == SPATIAL else others).append(row)
        found = {}
        for row in starts + others:
            layer = store.layer_of(row, self._panels._project) if row.get("layer_id") else None
            if layer is not None and layer.isSpatial():
                found.setdefault(layer.id(), layer)
        return list(found.values())

    def layers(self, module_id: str) -> List[QgsVectorLayer]:
        """Those with features: the only ones something is chosen in on the map, followed, or written to a layer. A
        point cloud and a raster have none."""
        return [layer for layer in self.shown(module_id) if layer_filter.has_features(layer)]

    def rasters(self, module_id: str) -> List[Any]:
        """Those a zone cuts."""
        return [layer for layer in self.shown(module_id) if raster_rows.is_raster(layer)
                and not raster_rows.refusal(layer)] if self._viewport is not None else []

    def zoned(self, module_id: str) -> List[Any]:
        """The layers without features that keep the zone drawn for the duo: its rasters cut by its polygon, its point
        clouds by the box around it."""
        if self._viewport is None:
            return []
        return self.rasters(module_id) + [layer for layer in self.shown(module_id) if is_point_cloud_layer(layer)]

    def pictures(self, module_id: str) -> List[Tuple[str, Any, Any]]:
        """The orthophotos of the duo a « Clicked object » or a « Similar objects » shows, ``(its panel, its row, the
        raster)``, the clicked objects first: an object clicked there goes to the first card, its like are looked for
        for the others."""
        found, project = [], self._panels._project
        for tab in self._tabs(module_id) if self._viewport is not None else ():
            for row in tab.widgets():
                layer = store.layer_of(row, project) \
                    if row.get("kind") in (CLICKED_OBJECT, SIMILAR_OBJECTS) and row.get("layer_id") else None
                if layer is not None and raster_rows.is_raster(layer):
                    found.append((tab.module_id(), row, layer))
        return sorted(found, key=lambda entry: entry[1].get("kind") != CLICKED_OBJECT)

    def _layer(self, layers: List[QgsVectorLayer]) -> Optional[QgsVectorLayer]:
        """The one the tools work on: the active layer of QGIS when the duo reads it, else the first."""
        active = self._iface.activeLayer() if hasattr(self._iface, "activeLayer") else None
        if active is not None and any(layer is active or layer.id() == active.id() for layer in layers):
            return active
        return layers[0] if layers else None

    @staticmethod
    def _picked(layers: List[QgsVectorLayer]) -> List[QgsVectorLayer]:
        return [layer for layer in layers if layer.selectedFeatureCount() > 0]

    # --- what the buttons say -----------------------------------------------------------

    def refresh(self) -> None:
        """The margins in view say what they would do now, each where it stands (``place``: a half folded or shown
        again since); on the page of the panels window, in the head of its panel, whose page of the dock does not
        show (ActionMargin.seat)."""
        panels, zones, objects = self._panels, [], []
        try:
            self.place()
        except RuntimeError:  # a panel on its way out: the margins are placed at the next turn, the rest is said
            logger.debug("The margins of the panels were not placed", exc_info=True)
        self._drop_copy()
        for module in panels.modules():
            tab = panels.tab(module["id"])
            if tab is None or not (tab.isVisible() or tab.actions.seated() and tab.in_view()):
                continue
            try:
                zones += self._drawn(tab)
                objects += self._objects(tab)
                if not tab.actions.isHidden():
                    self._say(tab, module)
            except RuntimeError:  # a layer on its way out of the project: said again at the next turn
                logger.debug("The margin of a panel was not said", exc_info=True)
        if zones or self._drawer is not None:
            self._zones().show(zones)
        if objects or self._drawer is not None:
            self._zones().show_objects(objects)
        self._show_cuts()

    def _drop_copy(self) -> None:
        """The copy of a cloud goes once it no longer reads it as it is: the cloud left the project, took another
        source, or no panel filters it any more. Its file is no longer held open (Windows locks it)."""
        if self._cloud_copy is None or self._reading:
            return
        layer_id, source, provider, _base = self._cloud_copy[0]
        try:
            layer = self._panels._project.mapLayer(layer_id)
            gone = (layer is None or layer.source() != source or layer.providerType() != provider
                    or not any(layer_id in (module.get("applied") or {}) for module in self._panels.modules()))
        except (AttributeError, RuntimeError):  # a project on its way out
            gone = True
        if gone:
            self._cloud_copy = None

    def _show_cuts(self) -> None:
        """The line of each section a panel in view shows, on the map."""
        from .panel_zone import cut_shape
        if self._viewport is None:
            return
        try:
            cuts = [(cut_shape(where, half), layer.crs()) for where, layer, half in self._panels._driver.cut_lines()]
        except RuntimeError:  # a cloud on its way out of the project
            cuts = []
        if cuts or self._drawer is not None:
            self._zones().show_cuts(cuts)

    def _drawn(self, tab: Any) -> List[Tuple[str, Any]]:
        """The zones a panel keeps, each with the CRS of its raster."""
        found = []
        for row in tab.choices() if self._viewport is not None else ():
            layer = store.layer_of(row, self._panels._project) if row.get("kind") == MAP_ZONE and row["wkt"] else None
            if layer is not None:
                found.append((row["wkt"], layer.crs()))
        return found

    def _objects(self, tab: Any) -> List[Tuple[Any, ...]]:
        """The objects its « Clicked object » cards hold, each with the CRS of its orthophoto; those its « Similar
        objects » keep, in the pink of the mockup."""
        from .panel_zone import ALIKE as PINK
        found: List[Tuple[Any, ...]] = []
        for row in tab.widgets() if self._viewport is not None else ():
            kept = similar_objects.kept(row) if row.get("kind") == SIMILAR_OBJECTS else []
            held = row.get("kind") == CLICKED_OBJECT and row.get("object_wkt")
            layer = store.layer_of(row, self._panels._project) if held or kept else None
            if layer is None:
                continue
            if held:
                found.append((row["object_wkt"], layer.crs()))
            found += [(item["wkt"], layer.crs(), PINK) for item in kept]
        return found

    def _drawn_for(self, module_id: str) -> List[Tuple[str, Any]]:
        return [zone for tab in self._tabs(module_id) for zone in self._drawn(tab)]

    def _zones(self) -> Any:
        if self._drawer is None:
            from .panel_zone import PanelZone
            self._drawer = PanelZone(self._canvas, self)
            self._drawer.drawn.connect(self._zone_drawn)
            self._drawer.clicked.connect(self._clicked)
        return self._drawer

    @staticmethod
    def _tools(shown: List[Any], layers: List[QgsVectorLayer], cut: List[Any], pictures: Any = (),
               alike: bool = False) -> Tuple[str, ...]:
        """The buttons of a duo, by what its layers are (the mockup of 16/12/2026): features are chosen on the map and
        written to a layer, a raster and a point cloud take the pipette, a cloud the place of its section, an
        orthophoto the object clicked. A duo that reads no layer yet shows those of features.

        Args:
            cut: Its rasters and its clouds a zone cuts (``zoned``): an object clicked in one is its zone.
            pictures: Its orthophotos a « Clicked object » shows (``pictures``): no value of theirs to set.
            alike: A « Similar objects » shows one of them: the objects like the one clicked are looked for again.
        """
        held = {layer.id() for layer in pictures}
        clouds = any(map(is_point_cloud_layer, shown))
        rasters = any(raster_rows.is_raster(layer) and layer.id() not in held for layer in shown)
        features = bool(layers) or not (clouds or rasters or held)
        cut_rasters = any(map(raster_rows.is_raster, cut))
        written = features or cut_rasters or bool(held)  # the pixels of a raster a panel filters, objects outlined
        return tuple(name for name, wanted in (
            (ZOOM, True), (PICK, features), (FLASH, features), (FOLLOW, True), (DROP, clouds or rasters),
            (OBJECT, bool(cut or held)), (ALIKE, alike), (ZONE, features or bool(cut)), (CUT, clouds),
            (LAYER, written)) if wanted)

    @staticmethod
    def _kinds(shown: List[Any], layers: List[QgsVectorLayer], pictures: Any = ()) -> Tuple[str, ...]:
        """The kinds of layers of a duo (``margin_tools.KINDS``), whose choices of buttons it follows. A duo that reads
        no layer yet is one of features, as its buttons (``_tools``)."""
        rasters = any(raster_rows.is_raster(layer) for layer in shown) or bool(pictures)
        clouds = any(map(is_point_cloud_layer, shown))
        return tuple(kind for kind, wanted in (
            (margin_tools.FEATURES, bool(layers) or not (rasters or clouds)), (margin_tools.RASTER, rasters),
            (margin_tools.CLOUD, clouds)) if wanted)

    def _available(self, module_id: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
        """The buttons the layers of a duo give it, and its kinds of layers."""
        shown, layers, cut, found = self.shown(module_id), self.layers(module_id), self.zoned(module_id), \
            self.pictures(module_id)
        pictures = [layer for _owner, _row, layer in found]
        alike = any(row.get("kind") == SIMILAR_OBJECTS for _owner, row, _layer in found)
        return self._tools(shown, layers, cut, pictures, alike), self._kinds(shown, layers, pictures)

    def _kind_choices(self) -> dict:
        if self._kind_choice is None:
            self._kind_choice = margin_defaults.read_all(self._panels._dock)
        return self._kind_choice

    def kind_choices_changed(self) -> None:
        """The configuration says other buttons for the kinds of layers (edited in its tab, or put back from the
        file): the margins in view say them."""
        self._kind_choice = None
        self.refresh()

    def _say(self, tab: Any, module: Any) -> None:
        margin, shown, layers = tab.actions, self.shown(module["id"]), self.layers(module["id"])
        cut, pictures = self.zoned(module["id"]), self.pictures(module["id"])
        held_pictures = [layer for _owner, _row, layer in pictures]
        alike = [layer for _owner, row, layer in pictures if row.get("kind") == SIMILAR_OBJECTS]
        kinds = self._kinds(shown, layers, held_pictures)
        alone = kinds == (margin_tools.FEATURES,)  # what is chosen is features: Zoom and Follow as in EXPLORING
        margin.set_tools(margin_tools.shown(self._tools(shown, layers, cut, held_pictures, bool(alike)), kinds,
                                            self._own(module["id"]), self._kind_choices()))
        layer, picked = self._layer(layers), self._picked(layers)
        held = self._tool is not None and self._tool[0] == module["id"] and self._is_on()
        name = layer.name() if layer is not None else ""
        none = _tr("No widget of these panels reads a layer drawn on the map")
        chosen = picked or self._drawn_for(module["id"])
        margin.say(FLASH, _tr("Flash what is chosen") if chosen else _tr("Nothing is chosen to flash"), bool(chosen))
        zooms = _as_exploring(ZOOM) if alone else _tr("Zoom to what is chosen")
        margin.say(ZOOM, zooms if chosen else _tr("Zoom to what is shown") if shown else none, bool(shown))
        margin.say(FOLLOW, _as_exploring(FOLLOW) if alone
                   else _tr("Follow the choice: the map goes to it each time it changes"), bool(layers),
                   self.follows(module["id"]))
        margin.say(PICK, _tr("Choose on the map: {layer}").format(layer=name) if layers else none, bool(layers),
                   held and self._tool[1] == PICK)
        drops = self._drops(module["id"])
        margin.say(DROP, _tr("Pipette: {layer}").format(layer=self._names(target[0] for target in drops)) if drops
                   else _tr("Pipette: these panels have no range of a raster nor list of classes to set"), bool(drops),
                   held and self._tool[1] == DROP)
        outlined = self._names(layer for layer in cut if raster_rows.is_raster(layer))
        clouds = [layer for layer in cut if is_point_cloud_layer(layer)]
        listed = self._names(layer for layer in clouds if self._class_lists(module["id"], layer))
        if pictures:  # its card says what outlines the next one
            margin.say(OBJECT, _tr("Outline an object: {layer}").format(
                layer=self._names(layer for _owner, _row, layer in pictures)), True, held and self._tool[1] == OBJECT)
        elif outlined:
            margin.say(OBJECT, (_tr("Outline an object with SAM 2.1: {layer}") if raster_object.ready()
                                else _tr("Outline an object by its colour: {layer}")).format(layer=outlined), True,
                       held and self._tool[1] == OBJECT)
        elif clouds:  # its points are those of its class: a duo without a list of the classes of the cloud has none
            margin.say(OBJECT, _tr("Choose the points of an object: {layer}").format(layer=listed) if listed
                       else self._unlisted(clouds), bool(listed), held and self._tool[1] == OBJECT)
        self._near_layers(pictures, layers)
        if alike:
            known = self._names(layer for layer in alike if self._reference(module["id"], layer)[0])
            margin.say(ALIKE, _tr("Look for similar objects in the map: {layer}").format(layer=known) if known
                       else _tr("Look for similar objects: outline an object first, with the button above"), bool(known))
        zoned = " · ".join(item.name() for item in cut + layers) if cut else name
        margin.say(ZONE, _tr("Draw a zone: {layer}").format(layer=zoned) if zoned else none, bool(zoned),
                   held and self._tool[1] == ZONE)
        moved = self._cut_rows(module["id"])
        margin.say(CUT, _tr("Move the section: {layer}").format(layer=self._names(target[0] for target in moved))
                   if moved else _tr("Move the section: these panels show no section of a point cloud"), bool(moved),
                   held and self._tool[1] == CUT)
        written = self._written(module["id"], layers) + [raster for raster, _chosen in self._pixels(module["id"], cut)] \
            + [layer for _owner, row, layer in pictures if row.get("object_wkt") or similar_objects.kept(row)]
        margin.say(LAYER, _tr("Write the choice to a new layer: {layer}").format(layer=self._names(written))
                   if written else _tr("Nothing is chosen to write to a layer"), bool(written))
        margin.say(MORE, _tr("Buttons of this panel"))
        if held:
            name = self._tool[1]
            if name not in margin.tools() or not margin.buttons[name].isEnabled() and not margin.busy():
                # Its layers changed under the tool: a button that is gone, or greyed, could not put it away (greyed
                # with the others while an operation runs, it will)
                self.release()
                margin.buttons[name].setChecked(False)

    @staticmethod
    def _names(layers: Any) -> str:
        return " · ".join(dict.fromkeys(layer.name() for layer in layers))

    def _is_on(self) -> bool:
        if self._tool is not None and self._tool[2] == OWN:
            return self._drawer is not None and self._drawer.is_on(self._tool[1] in POINTED)
        action = self._action(self._tool[2]) if self._tool is not None else None
        return action is not None and action.isChecked()

    def _action(self, name: str) -> Any:
        make = getattr(self._iface, name, None)
        return make() if callable(make) else None

    # --- what they do -------------------------------------------------------------------

    def act(self, module_id: str, name: str, on: bool) -> None:
        panels = self._panels
        if panels._closed or panels.tab(module_id) is None:
            return
        try:
            if name == FLASH:
                if not self.flash(module_id):
                    panels.tab(module_id).set_status(_tr("Nothing is chosen to flash"), True)
            elif name == ZOOM:
                self.zoom(module_id, clouds=True)
            elif name == FOLLOW:
                # Not by the command of the menu, that edits the layout of the panel. Up, neither panel of the duo
                # moves the map any more: the lower one may have been told to from its menu.
                modules = panels.modules()
                for name in [module_id] if on else panels._duos.duo(module_id):
                    modules = model.changed_module(modules, name, zoom=on)
                panels.save(modules)
                if on:
                    self.zoom(module_id, chosen=True)
            elif name in (PICK, ZONE) + POINTED:
                self._use(module_id, name, on)
            elif name == LAYER:
                self.write(module_id)
            elif name == ALIKE:
                said = self.alike_again(module_id)
                if said:
                    panels.tab(module_id).set_status(said, True)
        except (model.ModuleError, RuntimeError) as exc:
            panels.tab(module_id).set_status(str(exc), True)
        self.refresh()

    def flash(self, module_id: str) -> int:
        """What is chosen in the layers of the duo, and the zones drawn for it, flash on the map, in the colours of
        Identify of EXPLORING; how many shapes did. At most ``MOST_FLASHED`` features: their shapes are read here,
        without their fields, the map would read each of them again."""
        flash = getattr(self._canvas, "flashGeometries", None)
        if not callable(flash):
            return 0
        start, end = QColor(235, 49, 42, 255), QColor(237, 97, 62, 25)
        count, room = 0, MOST_FLASHED
        for layer in self._picked(self.layers(module_id)):
            if room <= 0:
                break
            ids = sorted(layer.selectedFeatureIds())[:room]
            room -= len(ids)
            request = QgsFeatureRequest().setFilterFids(ids)
            request.setNoAttributes()
            shapes = [QgsGeometry(feature.geometry()) for feature in layer.getFeatures(request)
                      if feature.hasGeometry() and not feature.geometry().isEmpty()]
            if shapes:
                flash(shapes, layer.crs(), start, end, FLASHES, FLASH_MS)
                count += len(shapes)
        for wkt, crs in self._drawn_for(module_id):
            shape = QgsGeometry.fromWkt(wkt)
            if not shape.isEmpty():
                flash([shape], crs, start, end, FLASHES, FLASH_MS)
                count += 1
        return count

    def zoom(self, module_id: str, chosen: bool = False, clouds: bool = False) -> bool:
        """To what is selected in the layers of the duo, else to the zone drawn, else to what they show (not when
        ``chosen``). Its ``clouds`` and its rasters count when the user asks for it only: neither says where the points
        or the pixels its filter keeps are, and a map that follows the choice must not go back to the whole of it."""
        from ...adapters.modules.result_zoom import zoom_to_layers, zoom_to_zones
        layers = self.layers(module_id)
        picked = self._picked(layers)
        if clouds and not picked:
            layers, zones = self.shown(module_id), self._drawn_for(module_id)
            if zones:
                return zoom_to_zones(zones, self._panels._project, self._iface)
        if not picked and chosen:
            return False
        filtered = [layer for layer in layers if layer_filter.read(layer)]
        return zoom_to_layers(picked or filtered or layers, bool(picked), self._panels._project, self._iface)

    def _use(self, module_id: str, name: str, on: bool) -> None:
        if not on and self._tool is not None and self._tool[:2] != (module_id, name):
            return  # a button left pressed by a panel out of view: the tool in hand is another's
        self._asked += 1  # a tool put away or taken again: the object of a cloud read meanwhile is not wanted…
        self._later = None  # …nor the click that waited for it
        layer, own = self._layer(self.layers(module_id)), name == ZONE and bool(self.zoned(module_id))
        if on and name in POINTED:
            self._tool = (module_id, name, OWN)
            self._zones().point()
            self._zones().unmark()  # the point clicked for the other button
            self._hint(module_id, name)
            return
        if on and own:
            self._tool = (module_id, name, OWN)
            self._zones().start()
            return
        if not on or layer is None or name in POINTED:
            self._tool = None
            pan = self._action("actionPan")
            if pan is not None:
                pan.trigger()
            self._hint_over()
            return
        wanted = "actionSelect" if name == PICK else self._zone
        action = self._action(wanted)
        if action is None:
            return
        self._iface.setActiveLayer(layer)
        self._tool = (module_id, name, wanted)
        if not action.isChecked():
            action.trigger()

    def _menu(self, module_id: str, name: str, place: Any) -> Optional[QMenu]:
        """The menu of a button of the margin, and of More at its foot: under Draw a zone, the other ways to draw it, in
        the words of QGIS; then which buttons the margin shows, for this panel and for every panel of each kind of
        layer it reads."""
        tab, panels = self._panels.tab(module_id), self._panels
        if tab is None or panels._closed:
            return None
        menu = QMenu(panels._dock)
        menu.setObjectName("menu_module_actions")
        if name == ZONE and tab.actions.buttons[ZONE].isEnabled():
            self._zone_entries(module_id, menu)
            if not menu.isEmpty():
                menu.addSeparator()
        self._buttons_entries(module_id, tab, menu)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(place)
        return menu

    def _zone_entries(self, module_id: str, menu: QMenu) -> None:
        if self.zoned(module_id):
            self._shape_menu(module_id, menu)
        for tool in ZONE_TOOLS if menu.isEmpty() else ():
            found = self._action(tool)
            if found is None:
                continue
            entry = menu.addAction(found.icon(), found.text())
            entry.setCheckable(True)
            entry.setChecked(tool == self._zone)
            entry.triggered.connect(lambda _checked=False, wanted=tool: self._draw_with(module_id, wanted))

    def _buttons_entries(self, module_id: str, tab: Any, menu: QMenu) -> None:
        """A button the margin shows is ticked; the last one shown cannot be unticked: the margin is where this menu
        is opened."""
        available, kinds = self._available(module_id)
        own, choices = self._own(module_id), self._kind_choices()
        visible = margin_tools.shown(available, kinds, own, choices)
        alone = kinds == (margin_tools.FEATURES,)
        mine = menu.addMenu(_tr("Buttons of this panel"))
        mine.setObjectName("menu_module_actions_panel")
        for name in available:
            self._tick(mine, tab, name, name in visible, len(visible) > 1,
                       lambda on, wanted=name: self._show_own(module_id, wanted, on), alone)
        mine.addSeparator()
        back = mine.addAction(_tr("As for every panel of its layers"))
        back.setEnabled(bool(own))
        back.triggered.connect(lambda _checked=False: self._show_own(module_id, None, False))
        for kind in kinds:
            choice = choices.get(kind, {})
            names = margin_tools.OF_KIND[kind]
            showing = [name for name in names if choice.get(name, True)]
            sub = menu.addMenu(_kind_title(kind))
            sub.setObjectName("menu_module_actions_" + kind)
            for name in names:
                self._tick(sub, tab, name, name in showing, len(showing) > 1,
                           lambda on, wanted=name, of=kind: self._show_kind(of, wanted, on),
                           kind == margin_tools.FEATURES)

    @staticmethod
    def _tick(menu: QMenu, tab: Any, name: str, ticked: bool, more: bool, run: Any, features: bool = False) -> None:
        button, word = tab.actions.buttons.get(name), _tool_word(name, features)
        entry = menu.addAction(button.icon(), word) if button is not None else menu.addAction(word)
        entry.setObjectName("action_margin_" + name)
        entry.setCheckable(True)
        entry.setChecked(ticked)
        entry.setEnabled(not ticked or more)
        entry.triggered.connect(lambda checked=False: run(bool(checked)))

    def _show_own(self, module_id: str, name: Optional[str], on: bool) -> None:
        """A button of the margin shown or hidden for this panel; no name: its choice is forgotten, its margin is as
        those of its kinds of layers."""
        panels = self._panels
        if panels._closed or panels.tab(module_id) is None:
            return
        modules = panels.modules()
        module = next((item for item in modules if item["id"] == module_id), None)
        if module is None:
            return
        try:
            panels.save(self.with_buttons(modules, module_id, {name: on} if name else {}))
        except (model.ModuleError, margin_tools.MarginError, RuntimeError) as exc:
            panels.tab(module_id).set_status(str(exc), True)
        self.refresh()

    def with_buttons(self, modules: List[Any], module_id: str, changes: dict) -> List[Any]:
        """``modules`` with the buttons ``changes`` shows or hides in the margin of this panel (the menu of the margin,
        set_module of the agent); none: its choice is forgotten.

        One choice for the duo, kept with both panels: each has it once they part, and none keeps an older one that
        would come back once this one is as that of its kinds of layers."""
        choice = self._own(module_id, modules) if changes else {}
        for name, on in changes.items():
            choice = margin_tools.toggled(choice, name, on)
        for other in {*self._panels._duos.duo(module_id, modules), module_id}:
            modules = model.changed_module(modules, other, margin=choice)
        return modules

    def buttons(self, module_id: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
        """``(the buttons the layers of the duo give its margin, those it shows)``; none where it has no margin."""
        if self.holder(module_id) is None:
            return (), ()
        available, kinds = self._available(module_id)
        return available, margin_tools.shown(available, kinds, self._own(module_id), self._kind_choices())

    def _show_kind(self, kind: str, name: str, on: bool) -> None:
        """A button of the margin shown or hidden for every panel of a kind of layer. Only what is hidden is kept: a
        button shown is as one no choice speaks of."""
        choice = {key: value for key, value in dict(self._kind_choices().get(kind, {}), **{name: bool(on)}).items()
                  if not value}
        try:
            margin_defaults.write(kind, choice, self._panels._dock)
            self._kind_choice = None  # read again from the configuration, which the write changed
        except (ValueError, RuntimeError, ImportError, OSError):
            logger.debug("The buttons of the panels of a kind of layer were not kept", exc_info=True)
            held = self._kind_choices()  # not kept: it holds in this session, in the choices in use now
            if choice:
                held[kind] = choice
            else:
                held.pop(kind, None)
        self.refresh()

    def _shape_menu(self, module_id: str, menu: QMenu) -> None:
        from .panel_zone import shape_names
        for shape, words in shape_names():
            entry = menu.addAction(words)
            entry.setCheckable(True)
            entry.setChecked(shape == self._zones().shape)
            entry.triggered.connect(lambda _checked=False, wanted=shape: self._draw_shape(module_id, wanted))
        menu.addSeparator()
        entry = menu.addAction(_tr("Clear the zone"))
        entry.setEnabled(bool(self._drawn_for(module_id)))
        entry.triggered.connect(lambda _checked=False: self.clear_zone(module_id))

    def _draw_shape(self, module_id: str, shape: str) -> None:
        self._zones().shape = shape
        self.act(module_id, ZONE, True)

    def _draw_with(self, module_id: str, tool: str) -> None:
        self._zone = tool
        self.act(module_id, ZONE, True)

    def _tool_set(self, *_args: Any) -> None:
        """Another tool of QGIS was taken: the button of the margin comes up."""
        QTimer.singleShot(0, self._tool_checked)

    def _tool_checked(self) -> None:
        if self._panels._closed:
            return
        if self._tool is not None and not self._is_on():
            self._tool = None
        if self._tool is None:
            # A tool of FilterMate back on the map with no panel to hold it: another tool gave the map back to it
            self.release()
        self.refresh()

    # --- what is chosen on the map ------------------------------------------------------

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.MouseButtonRelease and self._tool is not None:
            self._hand = True
            self._hand_timer.start()
        return False

    def _hand_over(self) -> None:
        self._hand = False

    def _choosing(self, layer_id: str) -> str:
        """The panel the selection being made on ``layer_id`` is for, "" for none."""
        panels = self._panels
        if self._keeping:  # a zone is being made the choice of this duo (``_keep_drawn``)
            return self._keeping if any(layer.id() == layer_id for layer in self.layers(self._keeping)) else ""
        if self._tool is None or not self._hand or panels._closed or panels._loading or panels._feedback is not None:
            return ""
        if self._tool[1] in POINTED:  # a point was asked, not features: what is selected then is no choice of the duo
            return ""
        if not self._seen(self._tool[0]):
            return ""
        module_id = self._tool[0]
        # Either panel may hold what is chosen (``_start_of``): edited, it would take it as a part of its session
        if panels.tab(module_id) is None or not self._is_on() or self._edited(module_id):
            return ""
        return module_id if any(layer.id() == layer_id for layer in self.layers(module_id)) else ""

    def _claims(self, layer_id: str) -> Optional[str]:
        """The host a selection made by hand belongs to: the choices of its charts stay, crossed with it."""
        module_id = self._choosing(layer_id)
        return model.section_key(module_id) if module_id else None

    def _selected(self, layer_id: str) -> None:
        if self._quiet:  # « Keep nearby » shows what it chose: it chose it itself, read without the filters
            return
        module_id = self._choosing(layer_id)
        if not module_id:
            return
        try:
            self.choose(module_id, next(layer for layer in self.layers(module_id) if layer.id() == layer_id))
        except (model.ModuleError, ValueError) as exc:
            self._panels.tab(module_id).set_status(str(exc), True)
        except Exception:  # a slot of the driver: what is selected stays, as a selection
            logger.warning("What was selected on the map is not a choice of the panel", exc_info=True)

    def choose(self, module_id: str, layer: QgsVectorLayer,
               found: Optional[Tuple[QgsVectorLayer, List[int]]] = None, hold: bool = False) -> Optional[List[Any]]:
        """What is selected in ``layer`` is what the duo of ``module_id`` chooses there.

        Args:
            found: ``(where they are read, ids of features there)``, chosen instead of the selection, and selected in
                ``layer`` where it shows them: those « Keep nearby » found in a copy of ``layer`` without the filters
                of the panels (``near``).
            hold: A call of the agent chooses, not the user (``ModulesController._row_changed``).

        Returns:
            The keys chosen; None for more than a choice holds (said in the panel).
        """
        panels = self._panels
        owner, row = self._start_of(module_id, layer)
        if row is None:
            owner, row = self._kept(module_id, layer)
        most = MAX_CHOSEN if row["kind"] == SPATIAL else MAX_KEYS
        count = layer.selectedFeatureCount() if found is None else len(found[1])
        if count > most:
            self._tell(module_id, _tr("{count} features selected: a choice holds {most} at most.").format(
                count=count, most=most), True)
            return None
        field = row["key"] if row["kind"] == SPATIAL else row["field"]
        keys = self._keys(layer, field) if found is None else self._keys(found[0], field, found[1])
        if found is not None:
            self._show_found(layer, found, field, keys)
        if keys == row.get("chosen"):
            return keys
        changed = dict(row, chosen=keys)
        if row["kind"] == SPATIAL and row.get("mode") == SINGLE and len(keys) > 1:
            changed["mode"] = MULTIPLE
        if not any(held["id"] == row["id"] for module in panels.modules() for held in module["rows"]):
            panels.save(model.with_row(panels.modules(), owner, row))  # without a choice: nothing waits for Filter yet
        panels._row_changed(panels._generation, panels.tab(owner), changed, hold=hold)
        panels.refresh_status()
        return keys

    @staticmethod
    def _show_found(layer: QgsVectorLayer, found: Tuple[QgsVectorLayer, List[int]], field: str, keys: List[Any]) -> None:
        """The features ``found`` chose selected in ``layer``, those its filter shows: by their ids when they were read
        in it, else by their keys (the ids of a copy may be others)."""
        reader, ids = found
        if reader is layer or not keys:
            layer.selectByIds(ids if keys else [])
            return
        expression = "{} IN ({})".format(QgsExpression.quotedColumnRef(field),
                                         ", ".join(QgsExpression.quotedValue(key) for key in keys))
        request = QgsFeatureRequest().setFilterExpression(expression).setSubsetOfAttributes([field], layer.fields())
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        layer.selectByIds([feature.id() for feature in layer.getFeatures(request)])

    # --- the pipette, and the place of a section ----------------------------------------

    def _drops(self, module_id: str) -> List[Tuple[Any, List[Tuple[str, Any]]]]:
        """What the pipette sets, ``(layer, [(its panel, its row)])``, that of the active layer of QGIS first: the
        lists of the classes of a point cloud or of a raster, else the ranges of a raster."""
        found, project = {}, self._panels._project
        for tab in self._tabs(module_id):
            for row in tab.widgets():
                layer = store.layer_of(row, project) if row.get("layer_id") and row.get("on", True) else None
                if layer is None:
                    continue
                kind = row.get("kind")
                if is_point_cloud_layer(layer):
                    rank = 0 if kind == VALUES and row.get("coding") == LAS else None
                elif raster_rows.is_raster(layer):
                    rank = 0 if kind == VALUES and row.get("coding") == PIXELS else 1 if kind == RANGE else None
                else:
                    rank = None
                if rank is None:
                    continue
                held = found.setdefault(layer.id(), (rank, layer, []))
                if rank < held[0]:
                    held = found[layer.id()] = (rank, layer, [])
                if rank == held[0]:
                    held[2].append((tab.module_id(), row))
        targets = [held[1:] for held in found.values()]
        first = self._layer([target[0] for target in targets])
        return sorted(targets, key=lambda target: target[0].id() != first.id())

    def _cut_rows(self, module_id: str) -> List[Tuple[Any, str, Any]]:
        """The sections of the duo, ``(cloud, its panel, its row)``."""
        found, project = [], self._panels._project
        for tab in self._tabs(module_id):
            for row in tab.widgets():
                layer = store.layer_of(row, project) if row.get("kind") == CLOUD_CUT and row.get("layer_id") else None
                if layer is not None and is_point_cloud_layer(layer):
                    found.append((layer, tab.module_id(), row))
        return found

    def _hint(self, module_id: str, name: str) -> None:
        """What a click on the map will do, said under it."""
        if name == CUT:
            text = _tr("Click on the map: the section passes through this point.")
        elif name == OBJECT:
            text = _tr("Click an object: it is outlined in its card.") if self.pictures(module_id) \
                else _tr("Click an object: its outline becomes the zone.") if self.rasters(module_id) \
                else _tr("Click a building: its points are chosen.")
        elif any(row["kind"] == RANGE for _layer, rows in self._drops(module_id)[:1] for _owner, row in rows):
            text = _tr("Click a point: the range is set around its value.")
        else:
            text = _tr("Click a point: its class is chosen.")
        bar = self._status_bar()
        if bar is not None:
            bar.showMessage(text, HINT_MS)
            self._hinted = True

    def _clicked(self, point: Any) -> None:
        """A point of the map, for the button held: a choice of the duo, or the place of its section."""
        panels, tool = self._panels, self._tool
        self._asked += 1  # whatever it does: the object of a cloud read meanwhile is no longer wanted
        if self._reading:  # clicked while one is heard, the loop of Qt turning (a remote cloud): once it is over
            self._later = point
            return
        self._later = None  # one left by a click that failed: this click is the one wanted
        module_id = tool[0] if tool is not None and tool[1] in POINTED else ""
        if not module_id or panels._closed or panels._loading or panels.tab(module_id) is None or self._edited(module_id):
            return
        if not self._seen(module_id):
            self.release()
            return
        if panels._feedback is not None:
            self._tell(module_id, QCoreApplication.translate("Modules", "Wait for filtering to finish."), True)
            return
        self._tell(module_id, "")
        # Until the click is heard to its end: a click made meanwhile waits for it, so do the passes of the panels
        self._reading = True
        try:
            said = (self._drop if tool[1] == DROP else self._outline if tool[1] == OBJECT else self._cut_through)(
                module_id, point)
        except (model.ModuleError, ValueError) as exc:
            said = str(exc)
        except RuntimeError:  # a layer on its way out of the project
            logger.debug("The point clicked was not read", exc_info=True)
            said = ""
        finally:
            self._reading = False
        if said:
            self._tell(module_id, said, True)
        self.refresh()
        later, self._later = self._later, None
        if later is not None:  # with the tool still in hand (``release``, ``_use``)
            self._clicked(later)

    def _drop(self, module_id: str, point: Any) -> str:
        """The pipette at ``point``: the first layer of the duo read there sets its widgets. What went wrong, "" else."""
        panels, targets, missed = self._panels, self._drops(module_id), ""
        crs, context = self._canvas.mapSettings().destinationCrs(), panels._project.transformContext()
        for layer, rows in targets:
            if is_point_cloud_layer(layer):
                read = self._class_under(layer, point)
            else:
                found = raster_rows.value_under(layer, point, crs, context)
                read = found[0] if found is not None else None
            if read is None:
                continue
            taken, before = False, self._begin_gesture()  # once read: a remote cloud may take a while
            for owner, row in rows:
                changed = map_drop.toggled(row, read) if row["kind"] == VALUES else map_drop.around(row, read)
                tab = panels.tab(owner)
                if changed is None:
                    missed = missed or _tr("{value} is not in the list “{title}”.").format(
                        value=f"{read:g}", title=row.get("title", ""))
                    continue
                taken = True
                if changed != row and tab is not None:
                    self._change(tab, changed)
            if taken:
                panels.refresh_status()
                self._one_step(module_id, before)
                return ""
        return missed or (_tr("Nothing to read under the click in {layers}.").format(
            layers=self._names(target[0] for target in targets)) if targets else "")

    def _class_under(self, layer: Any, point: Any) -> Optional[int]:
        """The class of the points of a cloud drawn under ``point``, as the class pipette of EXPLORING reads it; else
        that of its points around it, read in the file (the map has not drawn them yet)."""
        from ...adapters.qgis.coverage_layers.point_cloud_objects import class_under
        from ...adapters.qgis.point_cloud_layer_adapter import class_at
        code = class_at(layer, self._canvas, point)
        if code is None and not cloud_cuts.refusal(layer):
            here, radius = self._in_layer(point, layer, True)
            if here is not None:
                code = class_under(layer, here.x(), here.y(), radius)
        return code

    def _in_layer(self, point: Any, layer: Any, searched: bool = False) -> Any:
        """``point`` of the map in the CRS of ``layer``, None when QGIS cannot take it there; with the radius QGIS
        searches around a click, in the units of the layer, when ``searched``."""
        from qgis.core import QgsCoordinateTransform, QgsPointXY
        from qgis.gui import QgsMapTool
        crs = self._canvas.mapSettings().destinationCrs()
        try:
            transform = QgsCoordinateTransform(crs, layer.crs(), self._panels._project.transformContext())
            here = transform.transform(point)
            if not searched:
                return here
            radius = float(QgsMapTool.searchRadiusMU(self._canvas))
            there = transform.transform(QgsPointXY(point.x() + radius, point.y()))
            return here, here.distance(there)
        except Exception:  # noqa: BLE001 - QgsCsException: clicked out of what the CRS of the layer covers
            logger.debug("A point clicked could not be taken to the CRS of a layer", exc_info=True)
            return (None, 0.0) if searched else None

    def _outline(self, module_id: str, point: Any) -> str:
        """The object under ``point`` in the first raster of the duo there, else in the first of its point clouds there
        whose classes a list of the duo keeps: the zone of the duo, as a zone drawn by hand. What went wrong, "" else."""
        self._stop(self._outlining, self._panels._duos.duo(module_id))  # the last click is the object wanted
        self._stop(self._alike, self._panels._duos.duo(module_id))  # and its like, not those of the one before
        beside, unlisted = [], []
        for owner, row, layer in self.pictures(module_id):  # an orthophoto: the object goes to its card
            here = self._in_layer(point, layer)
            if here is not None and layer.extent().contains(here):
                return self._outline_raster(module_id, layer, here, (owner, row))
            beside.append(layer)
        for layer in self.zoned(module_id):  # its rasters first
            if raster_rows.is_raster(layer):
                here = self._in_layer(point, layer)
                if here is not None and layer.extent().contains(here):
                    return self._outline_raster(module_id, layer, here)
            else:
                here, radius = self._in_layer(point, layer, True)
                box = cloud_cuts.box_of(layer)
                if here is not None and box[0] <= here.x() <= box[2] and box[1] <= here.y() <= box[3]:
                    if self._class_lists(module_id, layer):
                        return self._cloud_object(module_id, layer, point, here, radius)
                    unlisted.append(layer)  # no class of it to choose: another cloud there may have some
                    continue
            beside.append(layer)
        if unlisted:
            return self._unlisted(unlisted)
        return _tr("The click is beside {layers}.").format(layers=self._names(beside)) if beside else ""

    def _outline_raster(self, module_id: str, raster: Any, here: Any, card: Optional[Tuple[str, Any]] = None) -> str:
        """The object under ``here`` (CRS of ``raster``): SAM 2.1 outlines it in the background when it is here, the
        colour at once else.

        Args:
            card: ``(its panel, its row)``, the « Clicked object » of an orthophoto that takes it, and says which of
                them outlines it; None: the object is the zone of the duo.
        """
        sam = raster_object.model() if card is None or card[1].get("engine") != COLOUR else None
        if sam is not None:
            try:
                task = raster_object.start(raster, here.x(), here.y(), self._visible_side(raster), sam,
                                           self._outlined)
            except (RuntimeError, ValueError):  # the raster cannot be read again, or has no size of a pixel
                logger.warning(f"SAM could not look at '{raster.name()}'", exc_info=True)
                return QCoreApplication.translate("SegmentationController", "This raster cannot be segmented")
            task.card = None if card is None else (card[0], card[1]["id"])
            self._outlining[module_id] = task
            self._running.append(task)
            self._tell(module_id, QCoreApplication.translate("SegmentationController",
                                                             "Preparing the segmentation of this area…"))
            return ""
        # The pixels the panels keep of a raster they filter; an orthophoto, they filter none of
        chosen = self._panels._driver.raster_choice(model.section_key(module_id), raster) if card is None else None
        try:
            found = raster_object.patch(raster, here.x(), here.y(), chosen)
        except Exception:  # noqa: BLE001 - what the provider of the raster raises: no object, and QGIS goes on
            logger.warning(f"No object was outlined in '{raster.name()}'", exc_info=True)
            found = raster_object.Patch(QgsGeometry())
        if card is not None:
            return self._take_card(module_id, (card[0], card[1]["id"]), raster, found.geometry,
                                   [here.x(), here.y()], found.truncated)
        return self._take_object(module_id, raster, found.geometry, found.truncated)

    def _cloud_object(self, module_id: str, cloud: Any, point: Any, here: Any, radius: float) -> str:
        """The building (or tree…) under ``here`` (CRS of ``cloud``, ``point`` on the map) as the object detector of
        EXPLORING reads it: the points of the class clicked around it (``point_cloud_objects.clicked_object``). The box
        around them is the zone of the duo, their class the only one its lists of the classes of the cloud keep: its
        points are chosen (a cloud is filtered by boxes and attributes, not by an outline). On the main thread, as in
        EXPLORING: some seconds at most."""
        from ...adapters.qgis.coverage_layers.point_cloud_objects import class_under, clicked_object
        from ..cursors import CursorLease, canvas_viewport

        def exploring(text: str) -> str:
            return QCoreApplication.translate("CoverageModeController", text)
        if not self._class_lists(module_id, cloud):
            return self._unlisted([cloud])
        panels, asked = self._panels, self._asked
        generation = panels._generation

        def stale() -> bool:
            """A remote cloud is read with the loop of Qt turning: the panel, its project, the tool may have gone
            since, or another click or zone taken its place. Not a tool gone to the other half of the duo: one of
            them is in view, though the margin may not be placed there yet (PanelsWindow._seen)."""
            return (asked != self._asked or panels._closed or panels._loading or panels._generation != generation
                    or panels.tab(module_id) is None or self._edited(module_id)
                    or not self._holds(module_id, OBJECT) or not any(map(self._seen, panels._duos.duo(module_id))))
        try:  # a click made meanwhile waits for this one to be heard (``_clicked``), so do the passes of the panels
            with CursorLease([panels.tab(module_id), canvas_viewport()]):
                reader = self._cloud_reader(cloud)
                code = self._class_under(cloud, point) if reader is cloud \
                    else class_under(reader, here.x(), here.y(), radius)
                found = clicked_object(reader, here.x(), here.y(), code, seed_radius=radius) \
                    if code is not None else None
        except RuntimeError as exc:  # the cloud cannot be read point by point (a VPC, not indexed), or is gone
            return "" if stale() else exploring("Object not read: {0}").format(exc)
        except Exception:  # noqa: BLE001 - what the provider of the cloud raises: no object, and QGIS goes on
            logger.warning(f"No object was read in '{cloud.name()}'", exc_info=True)
            return "" if stale() else _tr("No object under the click in {layers}.").format(layers=cloud.name())
        if stale():
            return ""
        if panels._feedback is not None:  # a pass started meanwhile, of another panel
            return QCoreApplication.translate("Modules", "Wait for filtering to finish.")
        lists = self._class_lists(module_id, cloud)  # as they are now: changed, or taken away, meanwhile
        if not lists:
            return self._unlisted([cloud])
        if found is None:
            return exploring("No classified point under the click")
        if found.message:
            return exploring("Object not read: {0}").format(found.message)
        shape = found.geometry
        if shape is None or shape.isEmpty():
            return exploring("Too many points around the click: the object could not be read") if found.truncated \
                else exploring("No point of class {0} under the click: click on the object itself").format(code)
        if found.truncated:  # a forest, cut at the side of the window read: its box is no object
            return _tr("The object clicked in {layers} is too large: draw a zone.").format(layers=cloud.name())
        made = [(owner, row, map_drop.only(row, code)) for owner, row in lists]
        missed = next((row for _owner, row, changed in made if changed is None), None)
        if missed is not None:
            return _tr("{value} is not in the list “{title}”.").format(value=f"{code:g}", title=missed.get("title", ""))
        box = shape.boundingBox()
        box.grow(float(found.cell_size or 0.0))  # its cells hold the points read; the box keeps every point of them
        drawn = self._to_map(QgsGeometry.fromRect(box), cloud)
        crs, context = self._canvas.mapSettings().destinationCrs(), panels._project.transformContext()
        if drawn is None or not self._zone_for(drawn, crs, cloud, context)[0]:  # the zone and the lists stay
            return _tr("The zone is beside {layers}.").format(layers=cloud.name())
        before = self._begin_gesture()
        if cloud.id() not in self._keep_drawn(module_id, drawn, before):
            return ""  # the zone was not kept: it said why, and the lists keep what they chose
        for owner, row, changed in made:
            tab = panels.tab(owner)
            if tab is not None and changed != row:
                self._change(tab, changed)
        panels.refresh_status()
        self._one_step(module_id, before)
        self._unmark()
        return ""

    def _class_lists(self, module_id: str, cloud: Any) -> List[Tuple[str, Any]]:
        """The lists of the classes of ``cloud`` the duo shows, ``[(its panel, its row)]``."""
        return [(owner, row) for layer, rows in self._drops(module_id) if layer.id() == cloud.id()
                for owner, row in rows if row["kind"] == VALUES]

    @staticmethod
    def _unlisted(clouds: List[Any]) -> str:
        return _tr("Choose the points of an object: these panels have no list of the classes of {layer}").format(
            layer=" · ".join(dict.fromkeys(cloud.name() for cloud in clouds)))

    def _begin_gesture(self) -> frozenset:
        """A gesture begins to change the panels: the panels whose passes wait already (``ModulesController._auto``),
        for what was done before it."""
        self._touched = set()
        waiting = getattr(self._panels, "_auto", None)
        return frozenset(waiting) if isinstance(waiting, dict) else frozenset()

    def _change(self, tab: Any, row: Any) -> None:
        """``row`` changed in the panel of ``tab`` by the gesture going on (``_begin_gesture``)."""
        if tab is not None:
            self._touched.add(tab.module_id())
        self._panels._row_changed(self._panels._generation, tab, row)

    def _one_step(self, module_id: str, before: frozenset = frozenset()) -> None:
        """What one click changed in the two panels of the duo is one step of Undo when they filter by themselves:
        their passes wait together, in one lot (``ModulesController._row_changed`` keeps one for each panel).

        Args:
            before: The panels that waited before the click (``_begin_gesture``): one it did not change keeps its lot,
                for another gesture.
        """
        panels = self._panels
        waiting = getattr(panels, "_auto", None)
        if not isinstance(waiting, dict):
            return
        names = [name for name in panels._duos.duo(module_id) if name in waiting
                 and (name not in before or name in self._touched)]
        if len(names) > 1:
            lot = next((waiting[name] for name in names if waiting[name] is not None), {})
            for name in names:
                waiting[name] = lot

    def _cloud_reader(self, cloud: Any) -> Any:
        """What the objects of ``cloud`` are read in: the cloud, or a copy of it under the filter it had before the
        panels while one of theirs is in its place (``identify`` reads only the points a filter keeps: the building
        clicked would be another one's, or none), as EXPLORING reads one under its preview.

        Raises:
            RuntimeError: It cannot be read point by point; why, in English (``point_cloud_objects``).
        """
        from ...adapters.qgis.coverage_layers.point_cloud_objects import _readable_reason, base_copy
        current = cloud.subsetString() or ""
        base = self._before_panels(cloud, current)
        if base == current:
            self._cloud_copy = None
            reason = _readable_reason(cloud)
            if reason:
                raise RuntimeError(reason)
            return cloud
        key = (cloud.id(), cloud.source(), cloud.providerType(), base)
        if self._cloud_copy is None or self._cloud_copy[0] != key:
            self._cloud_copy = None  # the one before goes first: one copy at a time
            self._cloud_copy = (key, base_copy(cloud, base))
        return self._cloud_copy[1]

    def _before_panels(self, cloud: Any, current: str) -> str:
        """The filter ``cloud`` had before the panels wrote theirs (``pass_state.unfilter_subset``), one after the other
        back: a panel filters it over what another one wrote (the zone of one, the class of its mate).

        Once a panel filtered it again over its mate, what one kept from before holds what the other wrote: the
        filter left then loses the conditions of the panels still in it, as it does when something else wrote over
        them (a preview of EXPLORING, the agent). ``current`` when no panel wrote there."""
        from ...adapters.agent import agent_widgets
        from ...core.agent.widgets import recomposed
        from ...core.modules.pass_state import own_conditions, unfilter_subset
        entries = [module["applied"][cloud.id()] for module in self._panels.modules()
                   if cloud.id() in (module.get("applied") or {})]
        text, words = current, agent_widgets.filter_of(cloud)  # QGIS may rewrite it: the panels know it by theirs
        while entries:
            step = next(((entry, before) for entry in entries
                         for before in (unfilter_subset(text, entry, words),) if before is not None), None)
            if step is None:
                break
            entries.remove(step[0])
            text, words = step[1], None
        if entries:
            held = text if words is None else words
            left = recomposed(held, [part for entry in entries for part in own_conditions(entry)], ())
            if left != held:
                return left
        return text

    def _take_object(self, module_id: str, raster: Any, shape: Any, truncated: bool = False) -> str:
        """``shape``, an object found in ``raster`` (its CRS), is the zone of the duo; what went wrong, "" else."""
        if truncated:  # its outline would be the side of the pixels read around the click
            return _tr("The object clicked in {layers} is too large: draw a zone.").format(layers=raster.name())
        drawn = self._to_map(shape, raster) if shape is not None and not shape.isEmpty() else None
        if drawn is None:
            return _tr("No object under the click in {layers}.").format(layers=raster.name())
        self._keep_drawn(module_id, drawn)  # it says itself what went wrong
        if self._holds(module_id, OBJECT):
            self._unmark()  # its outline is drawn where the point was
        return ""

    def _take_card(self, module_id: str, card: Tuple[str, str], raster: Any, shape: Any, at: List[float],
                   truncated: bool = False) -> str:
        """``shape``, an object found in ``raster`` (its CRS) clicked at ``at``, goes to the « Clicked object » ``card``
        (its panel, the id of its row); what went wrong, "" else."""
        if truncated:
            return _tr("The object clicked in {layers} is too large to be outlined.").format(layers=raster.name())
        drawn = self._to_map(shape, raster) if shape is not None and not shape.isEmpty() else None
        if drawn is None:
            return _tr("No object under the click in {layers}.").format(layers=raster.name())
        panels = self._panels
        wkt, area = self._zone_for(drawn, self._canvas.mapSettings().destinationCrs(), raster,
                                   panels._project.transformContext())
        if not wkt:
            return _tr("No object under the click in {layers}.").format(layers=raster.name())
        tab = panels.tab(card[0])
        row = next((item for item in tab.widgets() if item.get("id") == card[1]), None) if tab is not None else None
        if row is None:
            return ""  # its card went while the object was outlined
        changed = clicked_object.clicked(row, wkt, area, at) if row.get("kind") == CLICKED_OBJECT else row
        if changed != row:
            panels._row_changed(panels._generation, tab, changed)
            soon = getattr(panels._driver, "figures_soon", None)
            if callable(soon):
                soon()  # its picture, drawn in the background
        if self._holds(module_id, OBJECT):
            self._unmark()
        return self._find_alike(module_id, raster, wkt, at)

    def _reference(self, module_id: str, layer: Any) -> Tuple[str, Any]:
        """The object the like of are looked for in ``layer`` (WKT, its CRS) and where it was clicked: that of its
        « Clicked object » in the duo, else the one its « Similar objects » looked from; ("", None) without one."""
        pictures = [(row, held) for _owner, row, held in self.pictures(module_id) if held.id() == layer.id()]
        for row, _held in pictures:
            if row.get("kind") == CLICKED_OBJECT and row.get("object_wkt"):
                return row["object_wkt"], row.get("object_at")
        return next(((row["searched_from"], None) for row, _held in pictures
                     if row.get("kind") == SIMILAR_OBJECTS and row.get("searched_from")), ("", None))

    def alike_again(self, module_id: str) -> str:
        """The objects like the one clicked, looked for again in the map in view (moved since); what went wrong."""
        said, done = "", set()
        for _owner, row, layer in self.pictures(module_id):
            if row.get("kind") != SIMILAR_OBJECTS or layer.id() in done:
                continue
            done.add(layer.id())
            reference, at = self._reference(module_id, layer)
            if reference:
                said = self._find_alike(module_id, layer, reference, at) or said
        return said

    def _find_alike(self, module_id: str, raster: Any, reference: str, at: Any) -> str:
        """The objects like ``reference`` (WKT in the CRS of ``raster``, clicked at ``at``) in the map in view, for the
        « Similar objects » of the duo on ``raster``: SAM 2.1 in the background when it is here and the clicked object
        is not outlined by its colour, the colour at once else. What went wrong, "" else."""
        pictures = [(owner, row) for owner, row, layer in self.pictures(module_id) if layer.id() == raster.id()]
        cards = [(owner, row["id"]) for owner, row in pictures if row.get("kind") == SIMILAR_OBJECTS]
        if not cards or not reference:
            return ""
        from ...adapters.modules import raster_alike
        self._stop(self._alike, self._panels._duos.duo(module_id))  # the last object is the one wanted
        visible = self._visible(raster)
        engine = next((row.get("engine") for _owner, row in pictures if row.get("kind") == CLICKED_OBJECT), None)
        sam = raster_object.model() if engine != COLOUR else None
        if sam is not None:
            try:
                task = raster_alike.start(raster, reference, at, visible, self._visible_side(raster), sam,
                                          self._alike_found)
            except Exception:  # noqa: BLE001 - the raster cannot be read again, has no size of a pixel, or its provider
                logger.warning(f"SAM could not look for similar objects in '{raster.name()}'", exc_info=True)
                return QCoreApplication.translate("SegmentationController", "This raster cannot be segmented")
            task.cards, task.reference, task.raster_id = cards, reference, raster.id()
            self._alike[module_id] = task
            self._running.append(task)
            # What was found from another object goes: the cards never show the like of one the map no longer shows
            self._alike_rows(cards, raster.id(), lambda row: row if row.get("searched_from") == reference
                             else similar_objects.cleared(row))
            self.refresh()
            self._tell(module_id, _tr("Looking for similar objects in the map…"))
            return ""
        try:
            found = raster_alike.colour_search(raster, reference, at, visible)
        except Exception:  # noqa: BLE001 - what the provider of the raster raises: none found, and QGIS goes on
            logger.warning(f"No similar object was looked for in '{raster.name()}'", exc_info=True)
            found = []
        self._found_alike(cards, raster.id(), reference, found)
        return ""

    def _alike_found(self, task: Any, result: bool) -> None:
        """SAM found the objects like the one clicked, or failed: they go to the cards of the duo, or why not is said.
        Not for a search no longer awaited: another object since, its panels or its project gone."""
        self._release(task)
        module_id = next((key for key, held in self._alike.items() if held is task), "")
        if not module_id:
            return
        del self._alike[module_id]
        panels = self._panels
        try:
            if panels._closed or panels.tab(module_id) is None:
                return
            self._untell(module_id)
            if panels._loading or self._edited(module_id) or panels._project.mapLayer(task.raster_id) is None:
                return
            if not result:
                if not task.isCanceled() and not getattr(task, "stopped", False):
                    self._tell(module_id, QCoreApplication.translate(
                        "SegmentationController", "The segmentation of this area failed: {0}").format(
                        getattr(task, "failure", "") or "?"), True)
                return
            self._found_alike(task.cards, task.raster_id, task.reference, getattr(task, "found", []))
        except RuntimeError:  # a panel on its way out
            logger.debug("The similar objects found were not shown", exc_info=True)

    def _alike_rows(self, cards: List[Tuple[str, str]], raster_id: str, change: Any) -> None:
        """``change(row)`` saved for each of the « Similar objects » ``cards`` (their panel, their row) that still reads
        the raster ``raster_id``: not for one gone, nor for another widget that took its id, nor for a card edited to
        read another photo meanwhile."""
        panels = self._panels
        for owner, row_id in cards:
            tab = panels.tab(owner)
            row = next((item for item in tab.widgets() if item.get("id") == row_id), None) if tab is not None else None
            if row is None or row.get("kind") != SIMILAR_OBJECTS or row.get("layer_id") != raster_id:
                continue
            changed = change(row)
            if changed != row:
                panels._row_changed(panels._generation, tab, changed)

    def _found_alike(self, cards: List[Tuple[str, str]], raster_id: str, reference: str, found: List[dict]) -> None:
        """What a search from ``reference`` in the raster ``raster_id`` found goes to the « Similar objects » ``cards``
        (their panel, their row)."""
        self._alike_rows(cards, raster_id, lambda row: similar_objects.searched(row, reference, found))
        soon = getattr(self._panels._driver, "figures_soon", None)
        if callable(soon):
            soon()  # their pictures, drawn in the background
        self.refresh()

    def _near_layers(self, pictures: List[Tuple[str, Any, Any]], layers: List[QgsVectorLayer]) -> None:
        """Each « Similar objects » of the duo says in its box « Keep nearby » the layers of features it chooses in."""
        names = [layer.name() for layer in layers]
        for owner, row, _raster in pictures:
            tab = self._panels.tab(owner) if row.get("kind") == SIMILAR_OBJECTS else None
            try:
                control = tab.control(row["id"]) if tab is not None else None
            except KeyError:  # its card is being made again
                continue
            if hasattr(control, "set_near_layers"):
                control.set_near_layers(names)

    def near_soon(self, module_id: str, cleared: bool = False, hold: bool = False) -> None:
        """``near`` once the change of the card is saved and drawn, and once no operation runs: a change made during
        one is saved when it is over (``ModulesController._row_changed``), and ``near`` saves the choice of another
        row."""
        def later() -> None:
            try:
                if getattr(self._panels, "_feedback", None) is not None:
                    QTimer.singleShot(NEAR_WAIT_MS, later)
                    return
                self.near(module_id, cleared, hold)
            except Exception:  # noqa: BLE001 - a call of a timer: what is chosen stays as it was
                logger.warning("The features near the objects kept were not chosen", exc_info=True)
        QTimer.singleShot(0, later)

    def near(self, module_id: str, cleared: bool = False, hold: bool = False) -> None:
        """« Keep nearby » of the « Similar objects » of the duo of ``module_id``: the features of its layers of
        features within its distance of the objects kept, and of the one clicked, are selected on the map and are
        what the duo chooses there (``choose``), as with a zone drawn. Each layer is read without the filters of the
        panels: the choice Filter applied would else be all it could find again. One that refuses leaves the others
        chosen. Nothing is chosen, nor taken back, before an object is clicked.

        Args:
            cleared: The box was unticked, or its card went: what it chose goes.
            hold: Its distance was changed by a call of the agent: the passes these choices ask are the agent's.
        """
        from ...adapters.modules.near_features import within
        panels = self._panels
        tab = panels.tab(module_id)
        if panels._closed or panels._loading or tab is None or self._edited(module_id):
            return
        cards = [(row, raster) for _owner, row, raster in self.pictures(module_id)
                 if row.get("kind") == SIMILAR_OBJECTS and row.get("near")]
        distance = max((row["near"] for row, _raster in cards), default=0)
        if not distance and not cleared:
            return
        objects = {}  # raster id -> (its CRS, the objects: WKT in that CRS)
        for row, raster in cards:
            held = objects.setdefault(raster.id(), (raster.crs(), []))[1]
            reference = self._reference(module_id, raster)[0]  # the one clicked is one of them
            held.extend(wkt for wkt in [reference] + [item["wkt"] for item in similar_objects.kept(row)]
                        if wkt and wkt not in held)
        if distance and not any(wkts for _crs, wkts in objects.values()):
            return  # no object clicked yet: what is chosen stays
        before, context, none, refused = self._begin_gesture(), panels._project.transformContext(), [], []
        # What it selects is the choice of this duo: its charts keep their picks (``_claims``), but it is not taken
        # as a selection by hand (``_selected``)
        self._keeping, self._quiet = module_id, True
        try:
            for layer in self.layers(module_id):
                try:
                    reader = self._unfiltered(layer)
                    ids = sorted({fid for crs, wkts in objects.values()
                                  for fid in within(reader, wkts, crs, distance, context)}) if distance else []
                    keys = self.choose(self._chooser(module_id, layer), layer, (reader, ids), hold)
                    if distance and keys == []:
                        none.append(layer.name())
                except (model.ModuleError, ValueError) as exc:  # this one refused: the others are chosen
                    refused.append(str(exc))
                except Exception:  # noqa: BLE001 - QgsCsException, a layer on its way out: the others are chosen
                    logger.warning("The features of %s near the objects kept were not chosen", layer.id(),
                                   exc_info=True)
        finally:
            self._keeping, self._quiet = "", False
        self._one_step(module_id, before)
        said = self._near_said.pop(module_id, None)
        if refused:
            tab.set_status(refused[0], True)
        elif none:
            text = _tr("Nothing of {layers} is within {0} m of the objects kept.").format(
                distance, layers=", ".join(none))
            tab.set_status(text)
            self._near_said[module_id] = text
        elif said is not None and tab.status()[0] == said:  # what it said before, no longer true; not what others said
            tab.set_status("")
        self.refresh()

    def _chooser(self, module_id: str, layer: QgsVectorLayer) -> str:
        """The panel of the duo of ``module_id`` that holds the choice on the map of ``layer``: the one that has one,
        else the one where a spatial filter reads the list of that layer (``shared_choice``: it reads this choice
        with the list, in its own panel only), else the upper one (``_upper``), where the tools of the margin make
        theirs (``_kept``) wherever it stands: never two in a duo."""
        from ...core.modules.shared_choice import lists
        tabs = self._tabs(module_id)
        for tab in tabs:
            if any(row.get("kind") == MAP_CHOICE and row.get("layer_id") == layer.id() for row in tab.choices()):
                return tab.module_id()
        for tab in tabs:
            rows = tab.widgets()
            if any(row.get("layer_id") == layer.id() and lists(row, rows) for row in rows):
                return tab.module_id()
        return self._upper(module_id)

    def _unfiltered(self, layer: QgsVectorLayer) -> QgsVectorLayer:
        """Where « Keep nearby » reads ``layer``: the layer, or a copy of it under the filter it had before the panels
        while one of theirs is in its place (``_before_panels``), as a cloud is read (``_cloud_reader``). A layer in
        memory is read as it is: a copy of it would have no features."""
        current = layer.subsetString() or ""
        base = self._before_panels(layer, current)
        if base == current or layer.providerType() == "memory":
            return layer
        options = QgsVectorLayer.LayerOptions(self._panels._project.transformContext())
        options.loadDefaultStyle = False
        copy = QgsVectorLayer(layer.source(), layer.name(), layer.providerType(), options)
        if not copy.isValid() or not copy.setSubsetString(base):
            logger.warning("%s is read as filtered: its copy refused the filter it had before the panels", layer.id())
            return layer
        return copy

    def _outlined(self, task: Any, result: bool) -> None:
        """SAM saw the object clicked for a duo, or none: the zone of the duo, or why not. Not for a click no longer
        awaited: another click since, a zone drawn or cleared, its panels or its project gone."""
        self._release(task)
        module_id = next((key for key, held in self._outlining.items() if held is task), "")
        if not module_id:
            return
        del self._outlining[module_id]
        panels = self._panels
        try:
            if panels._closed or panels.tab(module_id) is None:
                return
            self._untell(module_id)  # "Preparing the segmentation…" goes, whatever comes
            raster, card = panels._project.mapLayer(task.layer_id), getattr(task, "card", None)
            reading = [layer for owner, row, layer in self.pictures(module_id) if (owner, row["id"]) == card] \
                if card is not None else self.zoned(module_id)
            if panels._loading or self._edited(module_id) or raster is None \
                    or all(layer.id() != raster.id() for layer in reading):
                return  # removed while SAM looked at it, or no longer read by the duo, or by its card
            if not result:
                if not task.isCanceled():
                    self._tell(module_id, QCoreApplication.translate(
                        "SegmentationController", "The segmentation of this area failed: {0}").format(
                        task.failure or _tr("No object under the click in {layers}.").format(layers=raster.name())),
                        True)
                return
            if panels._feedback is not None:
                self._tell(module_id, QCoreApplication.translate("Modules", "Wait for filtering to finish."), True)
                return
            said = self._take_card(module_id, card, raster, task.geometry, [task.x, task.y]) if card is not None \
                else self._take_object(module_id, raster, task.geometry)
            if said:
                self._tell(module_id, said, True)
            self.refresh()
        except Exception:  # noqa: BLE001 - a slot of a task of QGIS: the zone stays as it was, and QGIS goes on
            logger.warning("The object outlined by SAM was not made the zone of a panel", exc_info=True)

    def _release(self, task: Any) -> None:
        """Its callback runs: the task may go (QGIS 3.22 deletes one whose last Python reference goes while it runs)."""
        self._running = [held for held in self._running if held is not task]

    def _unmark(self) -> None:
        """The point clicked goes: the outline of the object is drawn where it was."""
        if self._drawer is not None:
            self._drawer.unmark()

    def _visible_side(self, layer: Any) -> float:
        """The shortest side of the map in view, in the units of ``layer``: the object seen must fit in what SAM sees;
        the extent of the layer when the map shows more than its CRS covers."""
        visible = self._visible(layer)
        return min(visible.width(), visible.height())

    def _visible(self, layer: Any) -> Any:
        """The map in view, in the CRS of ``layer``; its extent when the map shows more than its CRS covers."""
        from qgis.core import QgsCoordinateTransform
        try:
            return QgsCoordinateTransform(self._canvas.mapSettings().destinationCrs(), layer.crs(),
                                          self._panels._project.transformContext()).transformBoundingBox(
                self._canvas.mapSettings().visibleExtent())
        except Exception:  # noqa: BLE001 - QgsCsException is no RuntimeError
            return layer.extent()

    def _to_map(self, shape: Any, layer: Any) -> Any:
        """``shape``, given in the CRS of ``layer``, in that of the map; None when QGIS cannot take it there."""
        from qgis.core import QgsCoordinateTransform
        geometry, crs = QgsGeometry(shape), self._canvas.mapSettings().destinationCrs()
        if layer.crs() != crs:
            try:
                geometry.transform(QgsCoordinateTransform(layer.crs(), crs, self._panels._project.transformContext()))
            except Exception:  # noqa: BLE001 - QgsCsException: out of what the CRS of the map covers
                logger.debug("An object could not be taken to the CRS of the map", exc_info=True)
                return None
        return geometry

    def _cut_through(self, module_id: str, point: Any) -> str:
        """Each section of the duo whose cloud holds ``point`` passes through it: as near as the zone drawn for the
        cloud lets it, when the panels keep one (the zones its card reads, ``WidgetsDriver.boxes``). What went wrong,
        "" else."""
        panels, beside, moved = self._panels, [], False
        for layer, owner, row in self._cut_rows(module_id):
            here, box = self._in_layer(point, layer), cloud_cuts.box_of(layer)
            if here is None or not (box[0] <= here.x() <= box[2] and box[1] <= here.y() <= box[3]):
                beside.append(layer)
                continue
            box = cloud_cuts.crossed(layer, panels._driver.boxes(model.section_key(owner), layer))
            at, moved, tab = round(at_of(box, here.y()) * STEPS) / STEPS, True, panels.tab(owner)
            if at != row.get("at") and tab is not None:
                panels._row_changed(panels._generation, tab, dict(row, at=at))
        if self._drawer is not None:
            self._drawer.unmark()
        return "" if moved or not beside else _tr("The click is beside {layers}.").format(layers=self._names(beside))

    # --- the zone of a duo that reads a raster or a point cloud -------------------------

    def _zone_drawn(self, geometry: Any) -> None:
        """A zone drawn on the map, for the panel that holds the tool."""
        panels, module_id = self._panels, self._tool[0] if self._tool is not None else ""
        self._asked += 1  # the object of a cloud read meanwhile is no longer wanted: this zone is
        if not module_id or panels._closed or panels._loading or panels.tab(module_id) is None or self._edited(module_id):
            return
        if not self._seen(module_id):
            self.release()
            return
        if panels._feedback is not None:
            self._tell(module_id, QCoreApplication.translate("Modules", "Wait for filtering to finish."), True)
            return
        # A zone drawn after a click: the object SAM looks for is not wanted
        self._stop(self._outlining, self._panels._duos.duo(module_id))
        self._keep_drawn(module_id, geometry)

    def _keep_drawn(self, module_id: str, geometry: Any, before: Optional[frozenset] = None) -> set:
        """The zone ``geometry`` (CRS of the map) is a choice of the duo: of the pixels of its rasters, of the points of
        its clouds in the box around it, of the features it touches elsewhere. The ids of the rasters and clouds that
        keep it, those written before a layer refused it too; it says itself why one does not.

        Args:
            before: The panels that waited before the gesture began (``_begin_gesture``); None: it begins here.
        """
        panels, kept = self._panels, set()
        before = self._begin_gesture() if before is None else before
        self._hand = True  # the features selected below are the choice of the duo, as those of a tool of QGIS
        self._hand_timer.start()
        self._tell(module_id, "")
        crs, context, beside = self._canvas.mapSettings().destinationCrs(), panels._project.transformContext(), []
        # The features it touches are chosen for this duo, whatever tool is held now (an object SAM outlined in the
        # background): its charts keep their picks, no other duo takes them
        self._keeping = module_id
        try:
            cut = self.zoned(module_id)
            # Each one read before any is kept: a zone that cannot be read leaves those of before
            zones = [(layer,) + self._zone_for(geometry, crs, layer, context) for layer in cut]
            self._forget_zones(module_id, {layer.id() for layer in cut})
            for layer, wkt, area in zones:
                if not wkt:
                    beside.append(layer.name())
                self._keep_zone(module_id, layer, wkt, area)
                if wkt:
                    kept.add(layer.id())
            for layer in self.layers(module_id):
                self._touch(layer, geometry, crs, context)
                self.choose(module_id, layer)
            if beside:
                self._tell(module_id, _tr("The zone is beside {layers}.").format(layers=", ".join(beside)), True)
        except (model.ModuleError, ValueError) as exc:  # a layer refused it: those written before keep it
            self._tell(module_id, str(exc), True)
        finally:
            self._keeping = ""
        self._one_step(module_id, before)
        self.refresh()
        return kept

    @staticmethod
    def _zone_for(geometry: Any, crs: Any, layer: Any, context: Any) -> Tuple[str, Optional[float]]:
        """The zone as ``layer`` keeps it, the box around it for a point cloud; beside it when QGIS cannot take the
        zone to its CRS."""
        from ...adapters.qgis.coverage_layers.zoned_selection import box_text, zone_text
        try:
            return (box_text if is_point_cloud_layer(layer) else zone_text)(geometry, crs, layer, context)
        except (model.ModuleError, ValueError):
            raise
        except Exception:  # noqa: BLE001 - QgsCsException: drawn out of what the CRS of the layer covers
            logger.debug("A zone could not be taken to the CRS of a layer", exc_info=True)
            return "", None

    def _edited(self, module_id: str) -> bool:
        panels = self._panels
        return any(panels._panel_editing(model.section_key(name)) for name in panels._duos.duo(module_id))

    def _keep_zone(self, module_id: str, layer: Any, wkt: str, area: Optional[float]) -> None:
        """``wkt`` is the zone the duo of ``module_id`` keeps for ``layer``, "" for none."""
        from ...core.modules import kinds
        panels = self._panels
        owner, row = next((held for held in self._zone_rows(module_id) if held[1].get("layer_id") == layer.id()),
                          (self._upper(module_id), None))  # a new one: with the upper panel, as a choice on the map
        field = map_zone.BOX if is_point_cloud_layer(layer) else map_zone.FIELD
        if row is None:
            if not wkt:
                return
            module = next(module for module in panels.modules() if module["id"] == owner)
            row = kinds.get(MAP_ZONE).make(dict(
                id=model.new_row_id(module), kind=MAP_ZONE, layer_id=layer.id(), layer_name=layer.name(),
                title=_tr("Zone"), field=field))
            panels.save(model.with_row(panels.modules(), owner, row))  # without a zone: nothing waits for Filter yet
        # Of the sort of its layer now: kept by a version that wrote every zone as one of a raster, or drawn for
        # another layer of this name
        self._change(panels.tab(owner), dict(row, wkt=wkt, area=area, field=field))
        panels.refresh_status()

    def _zone_rows(self, module_id: str) -> List[Tuple[str, Any]]:
        """The zones the duo keeps, one for each raster and each point cloud, with their panel."""
        return [(tab.module_id(), row) for tab in self._tabs(module_id) for row in tab.choices()
                if row.get("kind") == MAP_ZONE]

    def _forget_zones(self, module_id: str, kept: Any = ()) -> None:
        """Not those of the layers ``kept``: a layer no widget reads any more has no part in a zone drawn now."""
        panels = self._panels
        for owner, row in self._zone_rows(module_id):
            if row["wkt"] and row.get("layer_id") not in kept:
                self._change(panels.tab(owner), dict(row, wkt="", area=None))

    def clear_zone(self, module_id: str) -> None:
        self._asked += 1  # the object of a cloud read meanwhile would draw it again
        self._stop(self._outlining, self._panels._duos.duo(module_id))
        self._forget_zones(module_id)
        self._panels.refresh_status()
        self.refresh()

    @staticmethod
    def _touch(layer: QgsVectorLayer, geometry: Any, crs: Any, context: Any) -> None:
        """Select the features of ``layer`` that ``geometry`` touches, as the tools of QGIS do."""
        from ...adapters.qgis.coverage_layers.geometry_tools import transform_geometry
        if crs != layer.crs():
            # A straight side on the map is not one in another CRS (as the zone a raster keeps, ``zone_text``)
            geometry = geometry.densifyByCount(max(1, min(20, 400 // max(1, sum(1 for _ in geometry.vertices())))))
        try:
            zone = transform_geometry(geometry, crs, layer.crs(), context)
        except Exception:  # noqa: BLE001 - QgsCsException: drawn out of what the CRS of the layer covers
            logger.debug("A zone could not be taken to the CRS of a layer", exc_info=True)
            layer.removeSelection()
            return
        engine = QgsGeometry.createGeometryEngine(zone.constGet())
        engine.prepareGeometry()
        request = QgsFeatureRequest().setFilterRect(zone.boundingBox()).setNoAttributes()
        touched = []
        for feature in layer.getFeatures(request):
            shape = feature.geometry()  # held: the engine reads what ``constGet`` points at
            if not shape.isNull() and engine.intersects(shape.constGet()):
                touched.append(feature.id())
        layer.selectByIds(touched)

    def _start_of(self, module_id: str, layer: QgsVectorLayer) -> Tuple[str, Any]:
        """The spatial filter of the duo that starts from ``layer``, with its panel. Not one that reads the list of
        its layer (``shared_choice``): what is chosen in the row itself is not what it starts from, and what is
        selected on the map is kept beside the list (``_kept``), which it reads too."""
        from ...core.modules.shared_choice import lists
        for tab in self._tabs(module_id):
            rows = tab.widgets()
            for row in rows:
                if (row.get("kind") == SPATIAL and row.get("on", True) and row.get("layer_id") == layer.id()
                        and row.get("mode") != CUSTOM and row.get("key") and not lists(row, rows)):
                    return tab.module_id(), row
        return "", None

    def _kept(self, module_id: str, layer: QgsVectorLayer) -> Tuple[str, Any]:
        """The choice on the map the duo of ``module_id`` keeps for ``layer``, with its panel (``_chooser``); a new
        one without features when it has none."""
        module_id = self._chooser(module_id, layer)
        tab = self._panels.tab(module_id)
        for row in tab.choices():
            if row.get("kind") == MAP_CHOICE and row.get("layer_id") == layer.id():
                return module_id, row
        from ...adapters.qgis.source_capability_probe import stable_key_for_layer
        from ...core.modules import kinds
        key = stable_key_for_layer(layer)
        if not key.is_field:
            raise ValueError(_tr("{layer} has no field that tells its features apart: what is selected there cannot "
                                 "filter.").format(layer=layer.name()))
        module = next(module for module in self._panels.modules() if module["id"] == module_id)
        base = dict(id=model.new_row_id(module), kind=MAP_CHOICE, layer_id=layer.id(), layer_name=layer.name(),
                    field=key.name, title=_tr("On the map"))
        return module_id, kinds.get(MAP_CHOICE).make(base)

    @staticmethod
    def _keys(layer: QgsVectorLayer, field: str, ids: Optional[List[int]] = None) -> List[Any]:
        """The keys in ``field`` of the features selected in ``layer``, or of those of ``ids``."""
        from ...adapters.agent.agent_widgets import _plain
        index = layer.fields().lookupField(field)
        if index < 0:
            raise ValueError(_tr("{layer} has no field that tells its features apart: what is selected there cannot "
                                 "filter.").format(layer=layer.name()))
        chosen = layer.selectedFeatureIds() if ids is None else ids
        if not chosen:
            return []
        request = QgsFeatureRequest().setFilterFids(chosen).setSubsetOfAttributes([index])
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        keys = [_plain(feature.attribute(index)) for feature in layer.getFeatures(request)]
        if None in keys:  # left out, Filter would hide a feature the user chose
            raise ValueError(_tr("{layer} has no field that tells its features apart: what is selected there cannot "
                                 "filter.").format(layer=layer.name()))
        return sorted(set(keys), key=lambda key: (isinstance(key, str), key))

    # --- follow -------------------------------------------------------------------------

    def _chosen(self, host_id: str, _layer_id: str) -> None:
        """Choices selected on the map: it goes there when the duo asks for it."""
        panels = self._panels
        module_id = next((module["id"] for module in panels.modules()
                          if model.section_key(module["id"]) == host_id), "")
        if module_id and self.follows(module_id):
            self._followed = module_id
            self._follow_timer.start()

    def follows(self, module_id: str) -> bool:
        names = self._panels._duos.duo(module_id)
        return any(module.get("zoom") for module in self._panels.modules() if module["id"] in names)

    def _go(self) -> None:
        if self._panels._closed or self._panels.tab(self._followed) is None:
            return
        try:
            self.zoom(self._followed, chosen=True)
        except RuntimeError:  # a layer left the project meanwhile
            logger.debug("The map did not follow the choice", exc_info=True)

    # --- a new layer --------------------------------------------------------------------

    def _written(self, module_id: str, layers: List[QgsVectorLayer]) -> List[QgsVectorLayer]:
        """The layers whose choice would be written: those with a selection, else those the duo filtered."""
        picked = self._picked(layers)
        if picked:
            return picked
        names = self._panels._duos.duo(module_id)
        applied = {layer_id for module in self._panels.modules() if module["id"] in names
                   for layer_id in module.get("applied") or ()}
        return [layer for layer in layers if layer.id() in applied and layer.subsetString()]

    def _pixels(self, module_id: str, shown: Optional[List[Any]] = None) -> List[Tuple[Any, Any]]:
        """The rasters of the duo whose pixels the panels choose, each with its choice (``RasterSelection``).

        Args:
            shown: Its layers, when the caller has them (``zoned``): its rasters are among them.
        """
        found, host = [], model.section_key(module_id)
        rasters = self.rasters(module_id) if shown is None else [layer for layer in shown if raster_rows.is_raster(layer)]
        for raster in rasters:
            chosen = self._panels._driver.raster_choice(host, raster)
            if chosen is None or chosen.is_empty or raster_filter.keeps_none(chosen):
                continue  # no choice, or one that keeps no pixel: the classes of none of them
            found.append((raster, chosen))
        return found

    def write(self, module_id: str) -> List[QgsVectorLayer]:
        """One layer in memory for each layer of the duo with a choice, drawn as it is, above it in the list. The
        pixels a raster keeps are read in the background: their layer comes once they are (``_pixels_read``)."""
        from ...adapters.qgis.feature_count import count_up_to
        from ...infrastructure.feedback import show_success, show_warning
        from ..widgets.row_controls import number_text
        for raster, chosen in self._pixels(module_id):
            reading = self._writing.get(raster.id())
            if reading is not None and reading.selection == chosen:
                continue  # asked twice: the layer is already on its way
            self._stop_writing([raster.id()])  # read for a choice that is no longer the one of the panels
            try:
                name = _tr("{layer}, choice").format(layer=raster.name())
                self._writing[raster.id()] = raster_choice.start(raster, chosen, name, self._pixels_read)
                self._running.append(self._writing[raster.id()])
            except Exception:  # noqa: BLE001 - a raster whose provider cannot be cloned: the others are still written
                logger.warning(f"The choice of the raster '{raster.name()}' could not be read", exc_info=True)
                show_warning(_tr("{layer}: the layer could not be written.").format(layer=raster.name()))
        made, objects = [], {}
        for _owner, row, raster in self.pictures(module_id):  # the object of each « Clicked object », those kept
            held = [(row["object_wkt"], row.get("object_area"))] if row.get("object_wkt") else \
                [(item["wkt"], item.get("area")) for item in similar_objects.kept(row)]
            bucket = objects.setdefault(raster.id(), (raster, []))[1] if held else []
            for pair in held:
                if pair not in bucket:  # an object clicked, then kept like itself
                    bucket.append(pair)
        for raster, held in objects.values():
            try:
                copy = raster_object.objects_layer(raster, held,
                                                   _tr("{layer}, objects outlined").format(layer=raster.name()))
            except Exception:  # noqa: BLE001 - a provider of memory layers that refuses: the others are still written
                logger.warning(f"The objects of '{raster.name()}' could not be written", exc_info=True)
                copy = None
            if copy is None:
                show_warning(_tr("{layer}: the layer could not be written.").format(layer=raster.name()))
                continue
            self._add(copy, raster)
            made.append(copy)
            show_success(_tr("New layer “{name}”: {count} features.").format(name=copy.name(), count=copy.featureCount()))
        for layer in self._written(module_id, self.layers(module_id)):
            picked = layer.selectedFeatureIds()
            count = len(picked) if picked else count_up_to(layer, MOST_WRITTEN)
            if count < 0:  # a service that does not say how many it holds
                show_warning(_tr("{layer}: the layer could not be written.").format(layer=layer.name()))
                continue
            if count > MOST_WRITTEN:
                most = number_text(MOST_WRITTEN)
                said = f">\u00a0{most}" if count == MOST_WRITTEN + 1 else number_text(count)  # counted no further
                show_warning(_tr("{layer}: {count} features are too many for a layer in memory, {most} at most. "
                                 "EXPORTING writes them to a file.").format(layer=layer.name(), count=said, most=most))
                continue
            request = QgsFeatureRequest()
            if picked:
                request.setFilterFids(picked)
            copy = layer.materialize(request)
            if copy is None or not copy.isValid():
                show_warning(_tr("{layer}: the layer could not be written.").format(layer=layer.name()))
                continue
            copy.setName(_tr("{layer}, choice").format(layer=layer.name()))
            if layer.renderer() is not None:
                copy.setRenderer(layer.renderer().clone())
            self._add(copy, layer)
            made.append(copy)
            show_success(_tr("New layer “{name}”: {count} features.").format(name=copy.name(), count=copy.featureCount()))
        return made

    def _pixels_read(self, task: Any, result: bool) -> None:
        """The pixels of the choice of a raster are read: their layer, above the raster. Not for a task no longer
        awaited: its project closed, its choice changed since."""
        self._release(task)
        if self._writing.get(task.layer_id) is not task:
            return
        del self._writing[task.layer_id]
        if self._panels._closed:
            return
        from ...infrastructure.feedback import show_success, show_warning
        from ..widgets.row_controls import number_text
        try:
            raster = self._panels._project.mapLayer(task.layer_id)
            if raster is None:  # removed while its pixels were read: no layer of a raster that is gone
                logger.debug(f"The raster of '{task.name}' left before its choice was written")
                return
            if not result:
                if not task.isCanceled():
                    logger.warning(f"The choice of the raster '{raster.name()}' was not written: {task.failure}")
                    show_warning(_tr("{layer}: the layer could not be written.").format(layer=raster.name()))
                return
            made, area = raster_choice.layer_of(task)
            if made is None:
                show_warning(_tr("{layer}: the choice keeps no pixel.").format(layer=raster.name()))
                return
            self._add(made, raster)
            size, unit = raster_filter.area_text(area)
            show_success(_tr("New layer “{name}”: {area}.").format(name=made.name(), area=f"{number_text(float(size))} {unit}")
                         if size else _tr("New layer “{name}”: {count} features.").format(name=made.name(), count=1))
        except Exception:  # noqa: BLE001 - the project, or the raster, on its way out: no layer, and QGIS goes on
            logger.warning("The layer of the choice of a raster was not added", exc_info=True)

    def _add(self, copy: QgsVectorLayer, source: Any) -> None:
        project = self._panels._project
        project.addMapLayer(copy, False)
        root = project.layerTreeRoot()
        node = root.findLayer(source.id()) if source is not None else None
        parent = node.parent() if node is not None and node.parent() is not None else root
        index = parent.children().index(node) if node is not None and node in parent.children() else 0
        parent.insertLayer(index, copy)
