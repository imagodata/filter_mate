# -*- coding: utf-8 -*-
"""What the margin of the upper panel of a duo does (ui/widgets/action_margin.py), on the layers its widgets read.

* Zoom: to what is selected in those layers, else to what their filter left.
* Follow: the map goes to the choice each time it changes (``zoom`` of the panel, as « Follow the choice » of its menu).
* Choose, or draw a zone: the selection tools of QGIS, on one layer of the duo. What the user selects with them is a
  choice of the duo, that its Filter applies: it goes to the spatial filter that starts from this layer when the duo
  has one, else it is kept as a choice of the panel (``core/modules/map_choice.py``). A selection made any other way
  stays what it was, a selection.
* Write to a layer: what is chosen becomes a layer of its own, in memory.
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional, Tuple

from qgis.core import QgsFeatureRequest, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QMenu

from ...adapters.modules import layer_filter, store
from ...adapters.qgis.point_cloud_capability import is_point_cloud_layer
from ...core.modules import model
from ...core.modules.cross import MAX_CHOSEN
from ...core.modules.map_choice import MAP_CHOICE, MAX_KEYS
from ...core.modules.spatial import CUSTOM, MULTIPLE, SINGLE, SPATIAL
from ..widgets.action_margin import FOLLOW, LAYER, PICK, ZONE, ZOOM

logger = logging.getLogger("FilterMate.Modules")

HAND_MS = 200  # after a click on the map, the time a tool of QGIS takes to select: it does in the same event
FOLLOW_MS = 250  # a list ticked twice moves the map once
MOST_WRITTEN = 100000  # features written to a layer in memory at once: more would hold QGIS for long
ZONE_TOOLS = ("actionSelectPolygon", "actionSelectFreehand", "actionSelectRadius")


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class PanelActions(QObject):
    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels = panels
        self._iface = getattr(panels._dock, "iface", None)
        self._canvas = self._iface.mapCanvas() if hasattr(self._iface, "mapCanvas") else None
        self._tool: Optional[Tuple[str, str, str]] = None  # (panel id, PICK or ZONE, name of the action of QGIS)
        self._zone = ZONE_TOOLS[0]
        self._hand = False  # the user just clicked on the map
        self._hand_timer, self._follow_timer = QTimer(self), QTimer(self)
        for timer, delay, run in ((self._hand_timer, HAND_MS, self._hand_over), (self._follow_timer, FOLLOW_MS,
                                                                                  self._go)):
            timer.setSingleShot(True)
            timer.setInterval(delay)
            timer.timeout.connect(run)
        self._followed = ""  # the panel whose choice the map goes to next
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

    def forget(self, module_id: Optional[str] = None) -> None:
        """The panel ``module_id`` is gone, or (None) all of them, with their project. A panel made later may take its
        id: what is selected then, with the tool still in hand, is not its choice."""
        if module_id is None or (self._tool is not None and self._tool[0] == module_id):
            self._tool = None
        if module_id in (None, self._followed):
            self._follow_timer.stop()
            self._followed = ""

    def teardown(self) -> None:
        self.forget()
        self._hand_timer.stop()
        driver = self._panels._driver
        driver.claims = None
        for run in (lambda: self._canvas.mapToolSet.disconnect(self._tool_set),
                    lambda: driver.user_selected.disconnect(self._selected),
                    lambda: driver.chosen.disconnect(self._chosen),
                    lambda: self._viewport.removeEventFilter(self)):
            try:
                run()
            except (AttributeError, RuntimeError, TypeError):  # gone, or never there
                pass

    def watch(self, tab: Any) -> None:
        """The margin of a panel just made."""
        tab.actions.asked.connect(lambda name, on, page=tab: self.act(page.module_id(), name, on))
        tab.actions.menu_asked.connect(lambda name, place: self._zone_menu(tab.module_id(), name, place))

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
        """The margins in view say what they would do now."""
        panels = self._panels
        for module in panels.modules():
            tab = panels.tab(module["id"])
            if tab is None or tab.actions.isHidden() or not tab.isVisible():
                continue
            try:
                self._say(tab, module)
            except RuntimeError:  # a layer on its way out of the project: said again at the next turn
                logger.debug("The margin of a panel was not said", exc_info=True)

    def _say(self, tab: Any, module: Any) -> None:
        margin, shown, layers = tab.actions, self.shown(module["id"]), self.layers(module["id"])
        layer, picked = self._layer(layers), self._picked(layers)
        held = self._tool is not None and self._tool[0] == module["id"] and self._is_on()
        name = layer.name() if layer is not None else ""
        if not shown:
            none = _tr("No widget of these panels reads a layer drawn on the map")
        elif any(map(is_point_cloud_layer, shown)):
            none = _tr("The points of a cloud are not chosen on the map: the widgets of the panel filter them")
        else:
            none = _tr("The pixels of a raster are not chosen on the map: the widgets of the panel filter them")
        margin.say(ZOOM, _tr("Zoom to what is chosen") if picked else _tr("Zoom to what is shown") if shown else none,
                   bool(shown))
        margin.say(FOLLOW, _tr("Follow the choice: the map goes to it each time it changes"), bool(layers),
                   self.follows(module["id"]))
        margin.say(PICK, _tr("Choose on the map: {layer}").format(layer=name) if layers else none, bool(layers),
                   held and self._tool[1] == PICK)
        margin.say(ZONE, _tr("Draw a zone: {layer}").format(layer=name) if layers else none, bool(layers),
                   held and self._tool[1] == ZONE)
        written = self._written(module["id"], layers)
        margin.say(LAYER, _tr("Write the choice to a new layer: {layer}").format(layer=written[0].name())
                   if written else _tr("Nothing is chosen to write to a layer"), bool(written))

    def _is_on(self) -> bool:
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
            if name == ZOOM:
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
            elif name in (PICK, ZONE):
                self._use(module_id, name, on)
            elif name == LAYER:
                self.write(module_id)
        except (model.ModuleError, RuntimeError) as exc:
            panels.tab(module_id).set_status(str(exc), True)
        self.refresh()

    def zoom(self, module_id: str, chosen: bool = False, clouds: bool = False) -> bool:
        """To what is selected in the layers of the duo, else to what they show (not when ``chosen``). Its ``clouds``
        and its rasters count when the user asks for it only: neither says where the points or the pixels its filter
        keeps are, and a map that follows the choice must not go back to the whole of it."""
        from ...adapters.modules.result_zoom import zoom_to_layers
        layers = self.layers(module_id)
        picked = self._picked(layers)
        if clouds and not picked:
            layers = self.shown(module_id)
        if not picked and chosen:
            return False
        filtered = [layer for layer in layers if layer_filter.read(layer)]
        return zoom_to_layers(picked or filtered or layers, bool(picked), self._panels._project, self._iface)

    def _use(self, module_id: str, name: str, on: bool) -> None:
        layer = self._layer(self.layers(module_id))
        if not on or layer is None:
            self._tool = None
            pan = self._action("actionPan")
            if pan is not None:
                pan.trigger()
            return
        wanted = "actionSelect" if name == PICK else self._zone
        action = self._action(wanted)
        if action is None:
            return
        self._iface.setActiveLayer(layer)
        self._tool = (module_id, name, wanted)
        if not action.isChecked():
            action.trigger()

    def _zone_menu(self, module_id: str, name: str, place: Any) -> None:
        """The other ways to draw a zone, in the words of QGIS."""
        tab = self._panels.tab(module_id)
        if name != ZONE or tab is None or not tab.actions.buttons[ZONE].isEnabled():
            return
        menu = QMenu(self._panels._dock)
        for tool in ZONE_TOOLS:
            found = self._action(tool)
            if found is None:
                continue
            entry = menu.addAction(found.icon(), found.text())
            entry.setCheckable(True)
            entry.setChecked(tool == self._zone)
            entry.triggered.connect(lambda _checked=False, wanted=tool: self._draw_with(module_id, wanted))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(place)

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
        if self._tool is None or not self._hand or panels._closed or panels._loading or panels._feedback is not None:
            return ""
        module_id = self._tool[0]
        # Either panel may hold what is chosen (``_start_of``): edited, it would take it as a part of its session
        if panels.tab(module_id) is None or not self._is_on() or any(
                panels._panel_editing(model.section_key(name)) for name in panels._duos.duo(module_id)):
            return ""
        return module_id if any(layer.id() == layer_id for layer in self.layers(module_id)) else ""

    def _claims(self, layer_id: str) -> Optional[str]:
        """The host a selection made by hand belongs to: the choices of its charts stay, crossed with it."""
        module_id = self._choosing(layer_id)
        return model.section_key(module_id) if module_id else None

    def _selected(self, layer_id: str) -> None:
        module_id = self._choosing(layer_id)
        if not module_id:
            return
        try:
            self.choose(module_id, next(layer for layer in self.layers(module_id) if layer.id() == layer_id))
        except (model.ModuleError, ValueError) as exc:
            self._panels.tab(module_id).set_status(str(exc), True)
        except Exception:  # a slot of the driver: what is selected stays, as a selection
            logger.warning("What was selected on the map is not a choice of the panel", exc_info=True)

    def choose(self, module_id: str, layer: QgsVectorLayer) -> None:
        """What is selected in ``layer`` is what the duo of ``module_id`` chooses there."""
        panels = self._panels
        owner, row = self._start_of(module_id, layer)
        if row is None:
            owner, row = self._kept(module_id, layer)
        most = MAX_CHOSEN if row["kind"] == SPATIAL else MAX_KEYS
        count = layer.selectedFeatureCount()
        if count > most:
            panels.tab(module_id).set_status(
                _tr("{count} features selected: a choice holds {most} at most.").format(count=count, most=most), True)
            return
        keys = self._keys(layer, row["key"] if row["kind"] == SPATIAL else row["field"])
        if keys == row.get("chosen"):
            return
        changed = dict(row, chosen=keys)
        if row["kind"] == SPATIAL and row.get("mode") == SINGLE and len(keys) > 1:
            changed["mode"] = MULTIPLE
        if not any(held["id"] == row["id"] for module in panels.modules() for held in module["rows"]):
            panels.save(model.with_row(panels.modules(), owner, row))  # without a choice: nothing waits for Filter yet
        panels._row_changed(panels._generation, panels.tab(owner), changed)
        panels.refresh_status()

    def _start_of(self, module_id: str, layer: QgsVectorLayer) -> Tuple[str, Any]:
        """The spatial filter of the duo that starts from ``layer``, with its panel."""
        for tab in self._tabs(module_id):
            for row in tab.widgets():
                if (row.get("kind") == SPATIAL and row.get("on", True) and row.get("layer_id") == layer.id()
                        and row.get("mode") != CUSTOM and row.get("key")):
                    return tab.module_id(), row
        return "", None

    def _kept(self, module_id: str, layer: QgsVectorLayer) -> Tuple[str, Any]:
        """The choice on the map the panel keeps for ``layer``, a new one without features when it has none."""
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
    def _keys(layer: QgsVectorLayer, field: str) -> List[Any]:
        from ...adapters.agent.agent_widgets import _plain
        index = layer.fields().lookupField(field)
        if index < 0:
            raise ValueError(_tr("{layer} has no field that tells its features apart: what is selected there cannot "
                                 "filter.").format(layer=layer.name()))
        request = QgsFeatureRequest().setFilterFids(layer.selectedFeatureIds()).setSubsetOfAttributes([index])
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

    def write(self, module_id: str) -> List[QgsVectorLayer]:
        """One layer in memory for each layer of the duo with a choice, drawn as it is, above it in the list."""
        from ...infrastructure.feedback import show_info, show_warning
        made = []
        for layer in self._written(module_id, self.layers(module_id)):
            picked = layer.selectedFeatureIds()
            count = len(picked) if picked else layer.featureCount()
            if count < 0:  # a service that does not say how many it holds
                show_warning(_tr("{layer}: the layer could not be written.").format(layer=layer.name()))
                continue
            if count > MOST_WRITTEN:
                show_warning(_tr("{layer}: {count} features are too many for a layer in memory, {most} at most. "
                                 "EXPORTING writes them to a file.").format(layer=layer.name(), count=count,
                                                                            most=MOST_WRITTEN))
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
            show_info(_tr("New layer “{name}”: {count} features.").format(name=copy.name(), count=copy.featureCount()))
        return made

    def _add(self, copy: QgsVectorLayer, source: QgsVectorLayer) -> None:
        project = self._panels._project
        project.addMapLayer(copy, False)
        root = project.layerTreeRoot()
        node = root.findLayer(source.id())
        parent = node.parent() if node is not None and node.parent() is not None else root
        index = parent.children().index(node) if node is not None and node in parent.children() else 0
        parent.insertLayer(index, copy)
