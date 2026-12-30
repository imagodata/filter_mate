# -*- coding: utf-8 -*-
"""What the choices of the panels leave, for their widgets, the map and Filter (``adapters/modules/facets.py``).

The panels of a project share one choice: the two that work together are read as one (``DuoActions.of``), and what the
others choose counts in them too, whether their tab is open or not. The widgets driver asks
for the figures (``WidgetsDriver.facets``), the pass of a panel for what it adds to the layers linked to its own.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from ...adapters.agent import agent_widgets
from ...adapters.modules import links
from ...adapters.modules.facets import Panel, Reading, Tables, cut, read
from ...adapters.modules.long_reads import LongReads
from ...adapters.modules.rows import pick_field_refusal
from ...adapters.modules.panel_pass import LINKED_EDITED, TOO_MANY_KEYS
from ...core.modules import kinds, model
from ...core.modules.apply_plan import FieldStep
from ...core.modules.map_choice import CHUNK
from ...core.modules.widget_types import NOTHING, clean_chart_filter, pick_refusal

logger = logging.getLogger("FilterMate.Modules")

# The keys of a link are written in the filter of a layer. A database looks them up; elsewhere QGIS compares each
# feature with every one of them.
MOST_KEYS, MOST_KEYS_COMPARED = 20_000, 2_000
_DATABASES = ("postgres", "spatialite")
_FILES = ("GPKG", "SQLITE")


def most_keys(layer: Any) -> int:
    """How many keys the filter of ``layer`` can hold."""
    if layer.providerType() in _DATABASES or layer.providerType() == "ogr" and layer.storageType().upper() in _FILES:
        return MOST_KEYS
    return MOST_KEYS_COMPARED


def condition(layer: Any, field: str, values: Tuple[Any, ...]) -> str:
    """The features of ``layer`` whose ``field`` is one of ``values``; no feature without a value."""
    if not values:
        return NOTHING
    name, quoted = agent_widgets.quote_field(field), agent_widgets.value_quoter(layer)
    parts = [f"{name} IN ({', '.join(quoted(value) for value in values[start:start + CHUNK])})"
             for start in range(0, len(values), CHUNK)]
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"


def either(layer: Any, sides: Sequence[Tuple[str, Tuple[Any, ...]]]) -> str:
    """The features of ``layer`` with one of the fields of ``sides`` among its values: the cables that start or that end
    at one of the structures kept, when two links join the same two layers."""
    parts = [condition(layer, field, values) for field, values in sides if values]
    if not parts:
        return NOTHING
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"


class PanelFacets:
    def __init__(self, panels: Any) -> None:
        self._panels = panels
        self.reads = LongReads(self._read_over)
        self._tables = Tables(self.reads, lambda layer_id: panels._driver.changes(layer_id))
        self._held: Dict[Tuple[str, ...], Optional[Reading]] = {}
        self._last: Dict[Tuple[str, ...], Optional[Reading]] = {}  # as ``_held`` before the last turn

    @contextmanager
    def in_tasks(self, shown: bool = False) -> Iterator[None]:
        """What is asked for inside raises ``Waits`` while a task reads its long layers, for who can ask again once they
        are read (``WidgetsDriver.read_over``). Elsewhere they are read at once: Filter writes what they say now.
        ``shown``: to show them: as they were before their last edits, meanwhile (``Reading.behind``)."""
        self._tables.in_tasks, self._tables.of_before = True, shown
        try:
            yield
        finally:
            self._tables.in_tasks = self._tables.of_before = False

    def _read_over(self) -> None:
        driver = getattr(self._panels, "_driver", None)
        if driver is not None:
            driver.read_over()

    def turn(self) -> None:
        """Another refresh, or another choice: what was worked out for the last one is done again, the layers read
        stay."""
        for names, reading in self._held.items():
            # A panel read with another mate since: its older reading is no longer what it shows
            for stale in [other for other in self._last if set(other) & set(names)]:
                del self._last[stale]
            self._last[names] = reading
        self._held.clear()
        self._tables.turn()

    def forget(self) -> None:
        """Another project."""
        from ...adapters.modules import ready_duos
        self._held.clear()
        self._last.clear()
        self.reads.forget()
        self._tables.forget()
        links.forget()
        ready_duos.forget()  # the links guessed between its layers, for the map of the relations

    def of(self, host_id: str) -> Optional[Reading]:
        """What the choices of the panel shown as ``host_id``, and of the one it works with, leave; None when its
        widgets read their layers by themselves."""
        panels = self._panels
        modules = {module["id"]: module for module in panels.modules()}
        name = next((key for key in modules if model.section_key(key) == host_id), None)
        if name is None or panels.tab(name) is None:
            return None
        names = tuple(panels._duos.of(name, list(modules.values())))
        held = self._held.get(names)
        if names not in self._held or held is not None and held.behind and not self._tables.of_before:
            self._held[names] = self._read([modules[key] for key in names if key in modules],
                                           [module for key, module in modules.items() if key not in names])
        return self._held[names]

    def alone(self, row: dict) -> Optional[Reading]:
        """The layers of one widget as they show now, whatever the panels choose: for a widget that lists features, where
        ``of`` says nothing (a spatial filter). None when its layer cannot be read."""
        panels = self._panels
        try:
            found = read([Panel("", [row], {}, {})], lambda key: agent_widgets.widget_layer({"layer_id": key}),
                         lambda layers: links.between(layers, panels._project), self._tables, panels._driver.stamp,
                         self._written, lambda _row, _pick: False)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("A layer was not read for its widget", exc_info=True)
            return None
        return found if found is not None and found.counts(row) else None

    def unwritten(self, module_id: str, layer: Any, row: Optional[dict] = None) -> Optional[str]:
        """The filter of ``layer`` a list too large to read searches: without its own condition (``row``), the other
        choices of the panel kept, or without all the panel ``module_id`` and those it works with wrote on it while
        its choice waits for Filter (``choosers.search_base``). None to search the layer as it is filtered: they wrote
        nothing there, or the layer is being edited."""
        from ...core.modules.choosers import search_base
        panels = self._panels
        modules = {module["id"]: module for module in panels.modules()}
        if module_id not in modules or layer.isEditable():
            return None
        names = {module_id, *panels._duos.of(module_id, list(modules.values()))}
        written = tuple(part for name in names if name in modules
                        for condition in (self._applied(modules[name]).get(layer.id()) or {}).get("conditions") or ()
                        for part in cut(condition))
        kind = kinds.get(row.get("kind")) if row else None
        own = cut(kind.condition(row, agent_widgets.quote_field, agent_widgets.value_quoter(layer))) \
            if kind is not None and kind.condition is not None else ()
        text = agent_widgets.filter_of(layer)
        base = search_base(text, own, written)
        return None if base == text else base

    def known(self, host_id: str) -> Optional[Reading]:
        """What ``of`` found last for the panel shown as ``host_id``, without reading anything; None for nothing."""
        return next((reading for kept in (self._held, self._last) for names, reading in kept.items()
                     if any(model.section_key(name) == host_id for name in names)), None)

    def _shown(self, modules: List[dict]) -> List[Panel]:
        panels = self._panels
        every = panels.modules()
        tabs = [(module, panels.tab(module["id"])) for module in modules]
        return [Panel(module["id"], tab.choices(), tab.picks(), self._applied(module), bool(module.get("auto")),
                      tuple(panels._duos.of(module["id"], every)))
                for module, tab in tabs if tab is not None]

    def _applied(self, module: dict) -> Dict[str, Any]:
        """What a panel has on each layer: the conditions its own Filter wrote, and those Filter of FILTERING under it
        added to the layer of its choice (``NativeDuo.left_by``). Its widgets are read without both: its charts keep
        all their bars once its choice filters, whichever Filter applied it (decided on 20/12/2026)."""
        applied = module.get("applied") or {}
        native = getattr(self._panels._dock, "_fm_native", None)
        left_by = getattr(native, "left_by", None)
        try:
            left = left_by(model.section_key(module["id"])) if callable(left_by) else {}
        except Exception:  # noqa: BLE001 - the panel reads its layers as they are filtered
            logger.debug("What Filter left under a panel was not read", exc_info=True)
            left = {}
        if not isinstance(left, dict) or not left:
            return applied
        applied = dict(applied)
        for layer_id, parts in left.items():
            state = dict(applied.get(layer_id) or {})
            state["conditions"] = [*(state.get("conditions") or ()), *parts]
            applied[layer_id] = state
        return applied

    def _read(self, modules: List[dict], beside: List[dict]) -> Optional[Reading]:
        panels, shown = self._panels, self._shown(modules)
        try:
            return read(shown, lambda key: agent_widgets.widget_layer({"layer_id": key}),
                        lambda layers: links.between(layers, panels._project), self._tables, panels._driver.stamp,
                        self._written, lambda row, pick: clean_chart_filter(pick) is None or bool(pick_refusal(
                            row, lambda item: pick_field_refusal(item, panels._project))), self._shown(beside))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("The panels were not read together", exc_info=True)
            return None

    @staticmethod
    def _written(row: dict) -> bool:
        """Whether the filter of its layer holds what a widget asks (its applied choice, for a chart)."""
        layer, kind = agent_widgets.widget_layer(row), kinds.get(row.get("kind"))
        if layer is None or kind is None or kind.condition is None:
            return False
        own = cut(kind.condition(row, agent_widgets.quote_field, agent_widgets.value_quoter(layer)))
        held = cut(agent_widgets.filter_of(layer)) if own else ()
        return bool(own) and all(part in held for part in own)

    def links_of(self, module_id: str) -> Tuple[List[FieldStep], Dict[str, str]]:
        """What Filter of a panel writes on the layers linked to those of its choices: the steps, and the layers left as
        they are, ``{name: why}``. One being edited holds the pass back only when the panel filters it already."""
        self.turn()
        reading = self.of(model.section_key(module_id))
        applied = next((module.get("applied") or {} for module in self._panels.modules() if module["id"] == module_id), {})
        steps: List[FieldStep] = []
        left: Dict[str, str] = {}
        for follow in reading.links(module_id) if reading is not None else ():
            layer = agent_widgets.widget_layer({"layer_id": follow.layer_id})
            if layer is None:
                continue
            sides = ((follow.field, follow.values), *follow.others)
            if layer.isEditable() and follow.layer_id not in applied:
                left[layer.name()] = LINKED_EDITED
            elif sum(len(values) for _field, values in sides) > most_keys(layer):
                left[layer.name()] = TOO_MANY_KEYS
            else:
                steps.append(FieldStep(follow.layer_id, either(layer, sides)))
        return steps, left
