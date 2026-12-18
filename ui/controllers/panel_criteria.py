# -*- coding: utf-8 -*-
"""What the band over the splitter says of the panels, and what its crosses take back (ui/layout/duo_view.py)."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Sequence

from qgis.PyQt.QtCore import QCoreApplication

from ...core.modules import model
from ...core.modules.apply_plan import settings
from ...core.modules.criteria import Criterion, criteria, without_choice
from ...core.modules.map_zone import MAP_ZONE
from ...core.modules.spatial import CUSTOM, SPATIAL
from ...adapters.qgis.point_cloud_capability import is_raster_layer

logger = logging.getLogger("FilterMate.Modules")


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


class PanelCriteria:
    """Reads the panels of a ``ModulesController`` as they show: their rows, with the bars their charts show."""

    def __init__(self, panels: Any) -> None:
        self._panels = panels

    def _shown(self) -> Dict[str, Dict[str, Any]]:
        panels = self._panels
        return {module["id"]: panels._picked(module, panels.tab(module["id"])) for module in panels.modules()
                if panels.tab(module["id"]) is not None}

    def every(self) -> Dict[str, List[Criterion]]:
        """``{section key: its criteria}``, for every panel."""
        from ...adapters.qgis.point_cloud_classes import class_name
        from ..widgets.period_control import said_period
        return {model.section_key(name): criteria(module, class_name, said_period)
                for name, module in self._shown().items()}

    def is_busy(self) -> bool:
        """An operation of a panel under way, or its question on large targets: a cross would be lost."""
        panels = self._panels
        return panels._feedback is not None or panels._duos.running or panels._confirming is not None

    def figures(self, keys: Sequence[str]) -> str:
        """What the criteria of the panels keep, those of ``keys`` first: the features they select while they wait for Filter, then
        those their layers still show, whoever filtered them. "" when no layer tells."""
        panels = self._panels
        shown = {model.section_key(name): module for name, module in self._shown().items()}
        modules = [shown[key] for key in dict.fromkeys((*keys, *shown)) if key in shown]  # one choice for all of them
        waiting = any(module.get("applied_settings", settings(dict(module, rows=[]))) != settings(module)
                      for module in modules)
        layers = {}
        for module in modules:
            for layer_id in module.get("applied") or ():
                layers.setdefault(layer_id, panels._project.mapLayer(layer_id))
        reading = next((found for found in map(panels._facets.known, keys) if found is not None), None)
        said = []
        if reading is not None:
            told = [panels._project.mapLayer(layer_id) for layer_id in reading.told]
            said = self._counted(told, "selectedFeatureCount", least=1) if waiting else []
            if said:
                return _tr("Selected: {layers}").format(layers=" · ".join(said))
            above = set(reading.layers) - set(reading.told)
            layers = {key: layers.get(key) for key in (*reading.told, *layers) if key in layers and key not in above}
            said = self._counted(layers.values() or self._filtered(told), "featureCount")
            return _tr("Shown: {layers}").format(layers=" · ".join(said)) if said else ""
        if waiting:
            for module in modules:
                held = {criterion.row_id for criterion in criteria(module)}
                for row in module["rows"]:
                    layer = panels._project.mapLayer(row.get("layer_id", "")) if row["id"] in held else None
                    if layer is not None:
                        layers.setdefault(layer.id(), layer)
            said = self._counted(layers.values(), "selectedFeatureCount", least=1)
            if said:
                return _tr("Selected: {layers}").format(layers=" · ".join(said))
        held = [layers[key] for module in modules for key in module.get("applied") or ()]
        said = self._counted(held or self._filtered(panels._project.mapLayer(row.get("layer_id", ""))
                                                    for module in modules for row in module["rows"]), "featureCount")
        return _tr("Shown: {layers}").format(layers=" · ".join(said)) if said else ""

    @staticmethod
    def _filtered(layers: Any) -> List[Any]:
        """Those that hold a filter: FILTERING under the panel, or another one, wrote it."""
        from ...adapters.modules import layer_filter
        return [layer for layer in layers if layer is not None and (hasattr(layer, "subsetString")
                                                                    or is_raster_layer(layer))
                and layer_filter.read(layer)]

    def _area(self, layer: Any) -> str:
        """The area the filter of a raster keeps; "" while its pixels are not read."""
        from ...adapters.modules import layer_filter
        held = layer_filter.read(layer)
        return self._panels._driver.rasters().kept(layer, held) if held else ""

    def _counted(self, layers: Any, how: str, least: int = 0) -> List[str]:
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        from ..widgets.row_controls import number_text
        said: Dict[str, str] = {}
        for layer in layers:
            try:
                if how == "featureCount" and is_raster_layer(layer):
                    area = self._area(layer)
                    if area:
                        said[layer.id()] = f"{area} {layer.name()}"
                    continue
                count = -1
                if (layer is not None and layer.isValid() and hasattr(layer, how)  # not a cloud: it has no features
                        and (how != "featureCount" or counts_cheaply(layer))):
                    count = getattr(layer, how)()  # twice a second: never by a request to a service
                if count >= least:  # a provider that does not know says -1
                    said[layer.id()] = f"{number_text(count)} {layer.name()}"
            except (AttributeError, RuntimeError, TypeError):
                logger.debug("A layer of a panel was not counted", exc_info=True)
        return list(said.values())

    def title(self, key: str) -> str:
        """The name of the panel ``key``, that the tooltip of a criterion chosen in another tab says."""
        return next((module["title"] for module in self._panels.modules() if model.section_key(module["id"]) == key), "")

    # --- taken back -----------------------------------------------------------------------

    def drop(self, key: str, row_id: str) -> None:
        """The cross of a criterion: its widget chooses nothing, as if the user had emptied it there. In a panel that
        waits for Filter, the selection follows; in one that applies by itself, its filter."""
        panels = self._panels
        if self.is_busy() or panels._closed:
            return
        name = next((module["id"] for module in panels.modules() if model.section_key(module["id"]) == key), None)
        tab = panels.tab(name) if name is not None else None
        if tab is None:
            return
        tab.flush()
        module = next((item for item in panels.modules() if item["id"] == name), None)
        row = without_choice(module, row_id) if module is not None else None
        if row is None:
            return
        if row.get("kind") == MAP_ZONE:
            panels._margin.clear_zone(name)  # one zone, kept for each raster
            return
        if row.get("kind") == SPATIAL and row.get("mode") == CUSTOM:
            row["on"] = False  # its expression is kept, as what defines it: its button turns it on again
        if row.get("kind") == "chart":
            control = tab.control(row_id)
            if getattr(control, "picked", None) is not None:
                control.clear_pick()
                control.picked_changed.emit(None)  # as a second click on its bar
        else:
            panels._row_changed(panels._generation, tab, row)
        panels.refresh_status()

    def clear(self, key: str) -> None:
        """« Clear »: « Reset all » of the panel and of its mate, then of the others that choose something: the band
        says their criteria too. One click, one step of Undo, however many panels it reset (2026-12-18: one for each
        duo)."""
        panels, choosing = self._panels, {name for name, found in self.every().items() if found}
        names = {model.section_key(module["id"]): module["id"] for module in panels.modules()}
        done: set = set()
        marks = panels._duos.marks()
        try:
            for other in dict.fromkeys((key, *names)):
                if other not in names or names[other] in done or other != key and other not in choosing:
                    continue
                if panels._closed or self.is_busy():
                    return
                done.update(panels._duos.acting(names[other]))
                panels.act(names[other], "reset")
        finally:
            if not panels._closed:
                try:
                    panels._duos.together_since(marks)
                except Exception:  # the panels are reset: Undo takes them one by one
                    logger.debug("Clear: steps not put together", exc_info=True)
