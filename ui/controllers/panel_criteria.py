# -*- coding: utf-8 -*-
"""What the band over the splitter says of the panels, and what its crosses take back (ui/layout/duo_view.py)."""
from __future__ import annotations

import json
import logging
import math
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from ...core.agent.widgets import CHART
from ...core.modules import facet_rows, model
from ...infrastructure.wording import labelled
from ...core.modules.apply_plan import settings
from ...core.modules.band_words import CHOSEN, KEPT, Counted, Said, told
from ...core.modules.criteria import Criterion, criteria, without_choice
from ...core.modules.map_zone import MAP_ZONE
from ...core.modules.errors import WidgetError
from ...core.modules.shared_choice import as_read, lists
from ...core.modules.spatial import CUSTOM, SPATIAL, chooses as spatial_chooses
from ...core.modules.widget_types import EXTENT
from ...adapters.qgis.point_cloud_capability import is_raster_layer

logger = logging.getLogger("FilterMate.Modules")

DEFAULT_RELATION = "Intersect"

SHOWN_BUDGET = 0.3  # seconds, once for a filter: reading what a filtered GeoPackage shows (``_showing``)
SHOWN_LIFE = 30.0  # seconds a count read within that budget is kept for the same filter (``_showing``)

# After a reading nobody waited for that took one second, the next one is not made for 30 (``_turn``, ``ShownCounts``)
LATE_SHARE = 30
MEMORY_LATE = 600.0  # seconds a count of a file of ``/vsimem/`` read late, or that gave no number, is kept
LOOKED_AT = 5.0  # seconds after which a layer that waits for its turn, and is not looked at any more, is passed over


class _Late(NamedTuple):
    """What a filtered layer shows was not read in time under ``held``: with which ``state`` of its file (a GeoPackage:
    ``feature_count.file_state``), being ``edited`` or not, and ``when``. ``again``: it gave no number for the first time
    in that state, and is worth another try."""

    held: str
    state: Any
    edited: bool
    when: float
    again: bool = False


class _InMemory(NamedTuple):
    """The features a GeoPackage of ``/vsimem/`` keeps under ``held``, its edits left out; None: not counted. Kept
    ``until`` then, or until its edits, seen at the last look (``edited``), are saved or taken back, or until its
    provider says another number than ``told``, whatever that number is worth."""

    held: str
    told: int
    edited: bool
    until: float
    count: Optional[int]


# (the layers the panels of a band filtered, {layer id: (who, name) of each other panel that filtered it}): who is one
# block of the panels window, or one panel of the dock (PanelCriteria._owners)
Owners = Tuple[Set[str], Dict[str, List[Tuple[str, str]]]]


class Shared(NamedTuple):
    """A layer of a block of the panels window that the filter of another block, or of a panel of the dock, holds too
    (PanelCriteria.shared): what its « Unfilter » asks about first."""

    layer_id: str
    name: str  # of the layer
    others: Tuple[Tuple[str, str], ...]  # (who, name) of each other block that filters it, as the window names them
    mine: bool  # the block filters it too: its « Unfilter » has a filter of its own to take back there


def _picked(pick: Any) -> Dict[str, Any]:
    """What the choice a chart shows selects, {} for none: its bars, « the others » with the bars they are the others
    of, or its range. The bars named are no part of it without « the others »: the same bar clicked in a chart that
    shows fewer bars (its layer filtered) is the same choice (fourth review of 20/12/2026)."""
    if not isinstance(pick, dict):
        return {}
    if "low" in pick or "high" in pick:
        return {key: pick[key] for key in ("low", "high", "last")
                if pick.get(key) is not None and pick.get(key) is not False}
    values, others = pick.get("values") or [], pick.get("others") is True
    if not values and not others:
        return {}
    return dict(values=values, **({"others": True, "named": pick.get("named") or []} if others else {}))


def _order(item: Any) -> Tuple[int, Any, str]:
    if isinstance(item, bool):
        return 0, int(item), ""
    if isinstance(item, (int, float)):
        return 1, item if item == item else float("inf"), ""
    return 2, 0, str(item)


def _plain(value: Any) -> Any:
    """``value`` with its lists of plain values in one order, each value once, a whole number written one way:
    ticked or clicked in another order, read as 1 or as 1.0, they choose the same (``condition_values`` compares
    them as sets)."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (list, tuple)):
        items = [_plain(item) for item in value]
        if all(item is None or isinstance(item, (str, int, float, bool)) for item in items):
            ordered = sorted(items, key=_order)
            return [item for at, item in enumerate(ordered) if not at or _order(item) != _order(ordered[at - 1])]
        return items
    return value


def _now() -> float:
    return time.monotonic()


def _virtual(layer: Any) -> bool:
    """Whether ``layer`` is in a file GDAL holds in memory, whose state is not told (``feature_count._cache_key``)."""
    return (layer.source() or "").startswith("/vsimem/")


ABOUT = "≈\u00a0"  # before an estimate of PostgreSQL: never cut from its number


def _number(count: int, about: bool = False) -> str:
    """``count`` as a panel writes it, « ≈ 1 200 » for an estimate of PostgreSQL (``PanelCriteria._shows``), as the
    area of a raster an estimate gives (ui/widgets/raster_controls.py ``area_words``)."""
    from ..widgets.row_controls import number_text
    return f"{ABOUT if about else ''}{number_text(count)}"


class PanelCriteria:
    """Reads the panels of a ``ModulesController`` as they show: their rows, with the bars their charts show."""

    def __init__(self, panels: Any) -> None:
        self._panels = panels
        # (layer, source): (the filter it had when counted, its features without one)
        self._wholes: Dict[Tuple[str, str], Tuple[str, Optional[int]]] = {}
        self._files: Dict[tuple, Any] = {}  # {a long file as it is: its ``total``, and what counts it} (``_count_beside``)
        self._counts: Dict[Tuple[str, str], Any] = {}  # {(layer, source): what counts it in a task} (``_counting``)
        # {(layer, source): its last reading, when it was late or gave no number}
        self._unread: Dict[Tuple[str, str], _Late] = {}
        self._in_memory: Dict[Tuple[str, str], _InMemory] = {}  # {(layer, source): what it keeps} (``_memory_count``)
        # The GeoPackages to read again that nobody waits for: {(layer, source): (since when, when last looked at)}, and
        # when the next one may be read, the one whose turn it is (``_turn``)
        self._due: Dict[Tuple[str, str], Tuple[float, float]] = {}
        self._next = -math.inf
        self._reading: Optional[Tuple[str, str]] = None
        # (layer, source): (the filter, until when it is said without another reading, what it showed, what QGIS counted
        # of a GeoPackage then: its edits saved between two turns change it)
        self._shown_counts: Dict[Tuple[str, str], Tuple[str, float, int, Optional[int]]] = {}
        # (layer, source with its filter): when PostgreSQL could not estimate its features (``_provider_count``)
        self._no_estimate: Dict[Tuple[str, str], float] = {}
        self._generation: Any = None
        self._proposals: Dict[str, Dict[str, Any]] = {}  # {panel: the spatial filter the band proposes it}
        self._near: Dict[str, Tuple[str, float]] = {}  # {layer: (its source, the distance proposed around it)}

    def _shown(self, keys: Optional[Sequence[str]] = None) -> Dict[str, Dict[str, Any]]:
        """``{id: the panel as it shows}``, of every panel, or of those of ``keys``."""
        panels, wanted = self._panels, None if keys is None else set(keys)
        return {module["id"]: panels._picked(module, panels.tab(module["id"])) for module in panels.modules()
                if (wanted is None or model.section_key(module["id"]) in wanted)
                and panels.tab(module["id"]) is not None}

    def every(self) -> Dict[str, List[Criterion]]:
        """``{section key: its criteria}``, for every panel."""
        from ...adapters.qgis.point_cloud_classes import class_name
        from ..widgets.period_control import said_period
        return {model.section_key(name): criteria(module, class_name, said_period, labelled)
                for name, module in self._shown().items()}

    def chosen(self, keys: Sequence[str]) -> Dict[Tuple[str, str], Tuple[str, str, bool]]:
        """``{(section key, row id): (its layer, what it chooses, whether that choice passes)}`` for the widgets of
        the panels ``keys``, what each one chooses as it is stored ("" for nothing): what tells a choice from
        another one, where the words of the band say both the same (« Types: 3 », review of 20/12/2026).

        The bars of a chart are those it shows (``ModuleTab.picks``), whether a condition can say them or not: a
        chart over an expression, of more values than a filter lists selects all the same, and Filter of FILTERING
        filters by that selection (third review of 20/12/2026: such a choice was told from no other one). The
        choice of a chart over the extent of the map passes: it goes when the map moves, as it does when Filter
        zooms on what it kept (``WidgetsDriver._on_extent_changed``), and nobody took it back. The values ticked,
        the bars clicked are the same in any order; a custom spatial filter chooses by its expression, which its
        row keeps when it chooses nothing."""
        found: Dict[Tuple[str, str], Tuple[str, str, bool]] = {}
        panels, wanted = self._panels, set(keys)
        for module in panels.modules():
            name, tab = module["id"], panels.tab(module["id"])
            if tab is None or model.section_key(name) not in wanted:
                continue
            picks = tab.picks()
            # A spatial filter that reads the list of its layer says what the list chooses, as its pass reads it
            for row, still in zip(as_read(module["rows"]), as_read(model.neutral(module)["rows"])):
                said: Dict[str, Any] = {}
                if not row.get("on", True):
                    pass
                elif row.get("kind") == CHART:
                    said = _picked(picks.get(row["id"]))
                elif row.get("kind") == SPATIAL and row.get("mode") == CUSTOM:
                    said = {"expression": row.get("expression")} if spatial_chooses(row) else {}
                else:
                    said = {key: value for key, value in row.items() if _plain(still.get(key)) != _plain(value)}
                words = json.dumps(_plain(said), sort_keys=True, default=str) if said else ""
                found[(model.section_key(name), row["id"])] = (
                    str(row.get("layer_id") or ""), words, row.get("kind") == CHART and row.get("scope") == EXTENT)
        return found

    def is_busy(self) -> bool:
        """An operation of a panel under way, or its question on large targets: a cross would be lost."""
        panels = self._panels
        return panels._feedback is not None or panels._duos.running or panels._confirming is not None

    def figures(self, keys: Sequence[str], only: bool = False) -> Said:
        """What the criteria of the panels keep, those of ``keys`` first: the features they select while they wait for
        Filter (``CHOSEN``), then those their layers still show, whoever filtered them (``KEPT``), each with the
        features it is taken from; and whether a layer of the panels holds a filter, counted or not (a point cloud, a
        web service). Empty when no layer tells. ``only``: the panels of ``keys`` alone, and their layers (the band
        of a block of the panels window); else every panel, as the band of the dock says them."""
        return self._read(keys, only)[0]

    def counted(self, layers: Sequence[Any]) -> List[Counted]:
        """The features each of ``layers`` shows, with those it has without its filter when they are known (« 12 of
        48 »): the layers of the map of the relations (ui/layout/relations_view.py), counted as the band counts them,
        never by a request to a service (``_showing``), the whole of those that hold no filter noted for the day they
        hold one. A layer whose features are not known is not in it."""
        from ...adapters.qgis.feature_count import one_look
        self._fresh()
        layers = list(layers)
        with one_look():
            self._note_wholes(layer for layer in layers if not self._filtered([layer]))
            return self._counted(layers, "featureCount", guess=False)

    def filtered(self, keys: Sequence[str], only: bool = False) -> List[str]:
        """The layers of the panels that hold a filter, that the link of the band removes: those they filter, the
        layer a choice is made on with them, and those of their rows that someone else filtered. ``only``: those of
        the panels of ``keys`` alone (``figures``)."""
        return self._read(keys, only)[1]

    def _read(self, keys: Sequence[str], only: bool = False,
              owned: bool = False) -> Tuple[Said, List[str], Optional[Owners]]:
        """``(figures, filtered, owners)``: who filtered the layers of a block of the panels window (``only``), read
        when its band could be blue (not while a choice waits: ``CHOSEN``) or when asked (``owned``, ``shared``);
        None otherwise."""
        from ...adapters.qgis.feature_count import one_look
        with one_look():
            return self._read_all(keys, only, owned)

    def _read_all(self, keys: Sequence[str], only: bool, owned: bool) -> Tuple[Said, List[str], Optional[Owners]]:
        """``_read``, in one look at the files of the layers."""
        self._fresh()
        shown = {model.section_key(name): module for name, module in self._shown(keys if only else None).items()}
        # The band of the dock: one choice for all of them. That of a block: its panels, never those of the others
        modules = [shown[key] for key in (keys if only else dict.fromkeys((*keys, *shown))) if key in shown]
        own = self._own_layers(modules) if only else None
        about = self._about(keys, modules, own)
        held = [key for key, layer in about.items() if self._filtered([layer])]
        self._note_wholes(layer for key, layer in about.items() if key not in held)
        state, counted, spent = self._count(keys, modules, own)
        if state == KEPT and not {layer.layer_id for layer in counted} & set(held):
            state = ""  # their filter was removed elsewhere: they are counted, and kept from nothing
        if not state and not only:
            # The layers of the panels hold no filter, those FILTERING filtered under the panel still do (Unfilter
            # frees the active layer alone): they are said, not « everything is shown » (seen on 20/12/2026). In the
            # band of the dock: a block of the panels window says its own layers
            below = self._counted([layer for layer in self._below(keys) if layer.id() in held], "featureCount")
            if below:
                state, counted = KEPT, below
        # The band of a block of the panels window: who filtered its layers, whatever it says (``theirs``): grey when
        # the other blocks alone did, counted or not (a web service, a point cloud, a filter that keeps nothing)
        waiting = self._waiting(modules) and not self._all_spent(modules, spent)
        owners = (self._read_owners(keys, held, True)
                  if only and held and (owned or state != CHOSEN and not waiting) else None)
        if state == KEPT:
            counted = self._by(keys, counted, held, owners)
            counted = sorted(counted, key=lambda layer: layer.layer_id not in held)  # a filtered one written in full
        counted = [layer._replace(held=True) if layer.layer_id in held else layer for layer in counted]
        theirs = owners is not None and not owners[0] and all(owners[1].get(key) for key in held)
        return told(state, counted, bool(held), waiting, theirs), held, owners

    def _by(self, keys: Sequence[str], counted: List[Counted], held: Sequence[str],
            owners: Optional[Owners] = None) -> List[Counted]:
        """Each layer other panels filtered, with their names: the band is about those of ``keys`` and their mates,
        never named. A panel is named while the layer still holds the conditions it wrote there (``runner.carried``);
        in the band of the dock, when the panels of the band filter the layer too, it is theirs; in that of a block of
        the panels window, the others are named all the same, « also » (``owners``, read by ``_read``). Twice a
        second: nothing is read when no other panel holds a layer counted."""
        wanted = {layer.layer_id for layer in counted} & set(held)
        if not wanted:
            return counted
        mine, holders = owners if owners is not None else self._read_owners(keys, wanted)
        return [layer._replace(by=tuple(name for _who, name in holders[layer.layer_id]),
                               also=layer.layer_id in mine)
                if holders.get(layer.layer_id) else layer for layer in counted]

    def _read_owners(self, keys: Sequence[str], wanted: Any, only: bool = False) -> Owners:
        try:
            return self._owners(keys, wanted, only)
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):  # a layer removed meanwhile
            logger.debug("The panels that filtered a layer were not read", exc_info=True)
            return set(), {}

    def _owners(self, keys: Sequence[str], wanted: Any, only: bool = False) -> Owners:
        """``(the layers of wanted the panels of keys and their mates filtered, {layer id: (who, name) of each other
        panel that filtered it})``; neither is read when no other panel filtered one of them. The band of the dock
        names the others by their titles, on the layers its own panels did not filter, while they hold what they wrote
        (``runner.carried``); that of a block of the panels window (``only``) names them on every layer, as the window
        names their blocks, a block once whichever of its panels filtered (``_namer``), while what they wrote stands
        there, under what another one added since too (``runner.standing``: a spatial filter, 20/12/2026)."""
        from ...adapters.modules import runner
        modules = self._panels.modules()
        own = {module["id"] for module in modules if model.section_key(module["id"]) in set(keys)}
        own |= {module["duo"] for module in modules if module["id"] in own and module.get("duo")}  # an upper mate
        own |= {module["id"] for module in modules if module.get("duo") in own}  # the lower mate of an upper one
        project = self._panels._project
        read = runner.standing if only else runner.carried

        def stamps(module):
            return {key: entry for key, entry in (module.get("applied") or {}).items() if key in wanted}
        others = [module for module in modules if module["id"] not in own and stamps(module)]
        if not others:
            return set(), {}
        mine = {key for module in modules if module["id"] in own and stamps(module)
                for key in read(dict(module, applied=stamps(module)), project)}
        named = self._namer() if only else (lambda module: (module["id"], module.get("title") or ""))
        holders: Dict[str, List[Tuple[str, str]]] = {}
        for module in others:
            who, name = named(module)
            for key in read(dict(module, applied=stamps(module)), project) - (set() if only else mine):
                if name and not (only and any(other == who for other, _name in holders.get(key, ()))):
                    holders.setdefault(key, []).append((who, name))
        return mine, holders

    def _namer(self) -> Callable[[Dict[str, Any]], Tuple[str, str]]:
        """How the band of a block names another panel: ``(who, name)``, its block as the panels window names it
        (PanelsWindow.named: the panel above of a duo, the same for both), else the panel by its title."""
        window = getattr(getattr(getattr(self._panels, "_dock", None), "_fm_panels", None), "_panels_window", None)
        named = getattr(window, "named", None)

        def name(module: Dict[str, Any]) -> Tuple[str, str]:
            title = module.get("title") or ""
            if callable(named):
                return named(model.section_key(module["id"]), title)
            return module["id"], title
        return name

    @staticmethod
    def _waiting(modules: Sequence[Dict[str, Any]]) -> bool:
        """A choice of these panels waits for Filter. Not one of a panel that applies by itself: its pass is on the
        way, nothing is selected meanwhile."""
        return any(not module.get("auto") and module.get("applied_settings", settings(dict(module, rows=[])))
                   != settings(module) for module in modules)

    def _fresh(self) -> None:
        """Another project: what was counted in the one before is forgotten (its layers may come back by the same
        ids, on files that changed)."""
        generation = getattr(self._panels, "_generation", None)
        if generation != self._generation:
            self._generation = generation
            self._wholes.clear()
            self.forget_files()
            self._unread.clear()
            self._in_memory.clear()
            self._due.clear()
            self._next = -math.inf
            self._reading = None
            self._shown_counts.clear()
            self._no_estimate.clear()

    @staticmethod
    def _own_layers(modules: Sequence[Dict[str, Any]]) -> Set[str]:
        """The ids of the layers of the panels ``modules`` alone: those they filtered, those of their rows, and those
        their widgets count or tell something of. Not those of the panels whose choices are read with theirs (the
        choice the panels of a project share, PanelFacets.of): a block of the panels window says its own."""
        found = {layer_id for module in modules for layer_id in module.get("applied") or ()}
        for row in (row for module in modules for row in module["rows"]):
            found.add(row.get("layer_id", ""))
            other = facet_rows.linked_to(row)
            if other is not None:
                found.add(other[0])
        found.discard("")
        return found

    def _about(self, keys: Sequence[str], modules: Sequence[Dict[str, Any]],
               own: Optional[Set[str]] = None) -> Dict[str, Any]:
        """``{id: layer}`` of the layers the panels are about: those they filter, those of their rows, and those their
        choices lead to (a district chosen above its places). ``own``: of those layers alone (``_own_layers``)."""
        panels, found = self._panels, {}
        names = [layer_id for module in modules for layer_id in module.get("applied") or ()]
        names += [row.get("layer_id", "") for module in modules for row in module["rows"]]
        for reading in map(panels._facets.known, keys):
            names += [layer_id for layer_id in getattr(reading, "layers", None) or ()
                      if own is None or layer_id in own]
        if own is None:  # a block of the panels window says its own layers: FILTERING is not under it
            names += [layer.id() for layer in self._below(keys)]
        for layer_id in names:
            if layer_id and layer_id not in found:
                layer = panels._project.mapLayer(layer_id)
                if layer is not None:
                    found[layer_id] = layer
        return found

    def _below(self, keys: Sequence[str]) -> List[Any]:
        """The layers FILTERING filtered from what a panel of ``keys`` chose, while that panel stands above it in the
        place of EXPLORING (``NativeDuo.under_panel``) and one of its layers is the source: those that still hold the
        filter Filter left on them (``NativeDuo.left_filtered``). The band counts them among the layers that hold a
        filter, and its link frees them with the layer of the panel. Never a filter set otherwise (the user in QGIS,
        another panel, the agent), which is not the band's to remove, nor those of a layer made the source since.
        None otherwise."""
        panels = self._panels
        native = getattr(panels._dock, "_fm_native", None)
        try:
            if native is None or not native.under_panel():
                return []
            explorer = native._sections.view.explorer()
            if explorer not in set(keys):
                return []
            read = {row.get("layer_id") for module in panels.modules() if model.section_key(module["id"]) == explorer
                    for row in module["rows"]}
            reading = panels._facets.known(explorer)  # a table leads to the layer of the map linked to it
            read.update(getattr(reading, "layers", None) or ())
            if panels._dock.current_layer.id() not in read:
                return []
            project = panels._project
            return [layer for layer in map(project.mapLayer, native.left_filtered()) if layer is not None]
        except (AttributeError, RuntimeError, TypeError):  # the dock or a layer went away
            return []

    def _count(self, keys: Sequence[str], modules: Sequence[Dict[str, Any]],
               own: Optional[Set[str]] = None) -> Tuple[str, List[Counted], Set[str]]:
        """``(CHOSEN or KEPT, the layers counted, the ids of those a filter was made from)``: a layer a choice
        selected before FILTERING under the panel filtered from it is kept, its choice waits no more. ``own``: of
        those layers alone (``_own_layers``)."""
        panels = self._panels
        waiting = self._waiting(modules)
        layers = {}
        for module in modules:
            for layer_id in module.get("applied") or ():
                layers.setdefault(layer_id, panels._project.mapLayer(layer_id))
        reading = next((found for found in map(panels._facets.known, keys) if found is not None), None)
        if reading is not None:
            told_ids = [layer_id for layer_id in reading.told if own is None or layer_id in own]
            about = [panels._project.mapLayer(layer_id) for layer_id in told_ids]
            spent = self._spent(about) if waiting else []
            said = self._counted(about, "selectedFeatureCount", least=1) if waiting else []
            if self._waits(said, spent):
                return CHOSEN, said, set()
            above = set(reading.layers) - set(reading.told)
            layers = {key: layers.get(key) for key in (*told_ids, *layers) if key in layers and key not in above}
            return KEPT, self._counted(layers.values() or self._filtered(about), "featureCount"), self._ids(spent)
        spent = []
        if waiting:
            for module in modules:
                held = {criterion.row_id for criterion in criteria(module)}
                for row in module["rows"]:
                    layer = panels._project.mapLayer(row.get("layer_id", "")) if row["id"] in held else None
                    if layer is not None:
                        layers.setdefault(layer.id(), layer)
            spent = self._spent(layers.values())
            said = self._counted(layers.values(), "selectedFeatureCount", least=1)
            if self._waits(said, spent):
                return CHOSEN, said, set()
        held = [layers[key] for module in modules for key in module.get("applied") or ()]
        return KEPT, self._counted(held or self._filtered(
            panels._project.mapLayer(row.get("layer_id", "")) for module in modules for row in module["rows"]),
            "featureCount"), self._ids(spent)

    @staticmethod
    def _ids(layers: Sequence[Any]) -> Set[str]:
        return {layer.id() for layer in layers}

    @staticmethod
    def _all_spent(modules: Sequence[Dict[str, Any]], spent: Set[str]) -> bool:
        """Every choice of the panels is on a layer a filter was made from: none waits for Filter."""
        if not spent:
            return False
        chosen = []
        for module in modules:
            rows = {criterion.row_id for criterion in criteria(module)}
            chosen += [row.get("layer_id", "") for row in module["rows"] if row["id"] in rows]
        return bool(chosen) and all(layer_id in spent for layer_id in chosen)

    def _spent(self, layers: Any) -> List[Any]:
        """Those that hold a filter made from a choice of the panels (``WidgetsDriver.went_through``)."""
        went = getattr(getattr(self._panels, "_driver", None), "went_through", None)
        if not callable(went):
            return []
        return [layer for layer in self._filtered(layers) if went(layer.id()) is True]

    @staticmethod
    def _waits(said: List[Counted], spent: List[Any]) -> bool:
        """A choice selects a layer that no filter followed: what is selected is said, every layer of it."""
        gone = {layer.id() for layer in spent}
        return any(layer.layer_id not in gone for layer in said)

    @staticmethod
    def _filtered(layers: Any) -> List[Any]:
        """Those that hold a filter: FILTERING under the panel, or another one, wrote it."""
        from ...adapters.modules import layer_filter
        found = []
        for layer in layers:
            try:
                if layer is not None and (hasattr(layer, "subsetString") or is_raster_layer(layer)) \
                        and layer_filter.read(layer):
                    found.append(layer)
            except (AttributeError, RuntimeError, TypeError):  # removed since: it holds nothing
                logger.debug("The filter of a layer of a panel was not read", exc_info=True)
        return found

    def _area(self, layer: Any) -> str:
        """The area the filter of a raster keeps; "" while its pixels are not read."""
        from ...adapters.modules import layer_filter
        held = layer_filter.read(layer)
        return self._panels._driver.rasters().kept(layer, held) if held else ""

    def _counted(self, layers: Any, how: str, least: int = 0, guess: bool = True) -> List[Counted]:
        """``guess``: what ``_shows`` says of a layer not read in time."""
        from ...adapters.qgis.result_notes import result_note
        said: Dict[str, Counted] = {}
        for layer in layers:
            try:
                if how == "featureCount" and is_raster_layer(layer):
                    area = self._area(layer)
                    if area:
                        said[layer.id()] = Counted(layer.id(), layer.name(), area)
                    continue
                count, about = -1, False
                if layer is not None and layer.isValid() and hasattr(layer, how):  # not a cloud: it has no features
                    count, about = self._shows(layer, guess) if how == "featureCount" else (getattr(layer, how)(), False)
                    about = about or how == "featureCount" and bool(result_note(layer))
                if count >= least:  # a provider that does not know says -1
                    total = self._of(layer, how, count)
                    said[layer.id()] = Counted(layer.id(), layer.name(), _number(count, about),
                                               "" if total is None else _number(*total))
            except (AttributeError, RuntimeError, TypeError):
                logger.debug("A layer of a panel was not counted", exc_info=True)
        return list(said.values())

    def _showing(self, layer: Any, guess: bool = True) -> int:
        """The features ``layer`` shows, -1 when it is not known (``_shows``)."""
        return self._shows(layer, guess)[0]

    def _shows(self, layer: Any, guess: bool = True) -> Tuple[int, bool]:
        """``(the features layer shows, -1 when it is not known; whether that is an estimate of PostgreSQL)``: the
        count of a table opened with estimated metadata, ``reltuples`` without a filter, the guess of the planner for
        a filter not read (``feature_count.estimated_count``), said « ≈ » (decision of Simon of 23/12/2026). Not that
        of a view without a filter, the guess of the planner too: no number (``feature_count.may_be_view``).

        Twice a second: never by a request to a service. The own count of a filtered GeoPackage may ignore its filter,
        that of a filtered PostgreSQL layer with estimated metadata is the guess of the planner
        (adapters/qgis/feature_count.py): it is read there, within ``SHOWN_BUDGET``. A reading that takes longer is not
        asked again for that filter: the number it ended with is kept for it (not the guess of the planner, #130); one
        that gave none says the count of the provider instead, or with ``guess`` False, nothing for a PostgreSQL layer
        whose count is the guess of the planner (the map of the relations, ``counted``). A filtered GeoPackage never
        says its own count: after such a reading, what was counted for its file as it is
        (``feature_count.counted_before``: by that reading, or by the layers to filter), else no number; being edited,
        its edits are added to it, and it is read again once saved, or a while after another program or another layer
        wrote its file (``_left``). But a layer of one geometry type out of a mixed table, which QGIS counts by reading
        (``feature_count.read_by_qgis``). What a PostgreSQL layer shows is read on the server, at each turn without
        this: it is kept ``SHOWN_LIFE`` seconds for its filter, but while it is edited (its edits change what it shows);
        a GeoPackage has the cache of its file, but one of ``/vsimem/`` (``_memory_count``). A file written all the time
        had it read at each turn, up to ``SHOWN_BUDGET`` of each half second: the number is kept ``LATE_SHARE`` times what
        reading it took (9 seconds at most, none that is seen for a quick one). A long table of a GeoPackage is counted in
        a task (``_counting``), no number until then, but for the map of the relations, which does not ask twice. So is
        a long file that holds a filter, for that map too: it reads again once it is (``_file_count``). A layer in memory
        that holds one is counted once until it changes (``WidgetsDriver.goes_through``)."""
        from ...adapters.modules.long_reads import MOST_AT_ONCE
        from ...adapters.qgis import feature_count
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(layer):
            return -1, False
        held, key = self._held(layer), self._key(layer)
        if held:
            count = self._file_count(layer, key, guess)
            if count is not None:
                return count, False
            goes_through = getattr(getattr(self._panels, "_driver", None), "goes_through", None)
            if layer.providerType() == "memory" and callable(goes_through):
                return goes_through(layer), False
            served = feature_count._estimated_postgres(layer)
            geopackage = feature_count._is_geopackage(layer) and not feature_count.read_by_qgis(layer)
            if geopackage and _virtual(layer):
                return self._memory_count(layer, key, held), False
            edited = bool(layer.isModified())
            kept = (served or geopackage) and not edited
            if not kept:  # what it showed before its edits is not said after them, saved or not
                self._shown_counts.pop(key, None)
            known = self._shown_counts.get(key)
            if known is not None and known[0] == held and _now() < known[1] \
                    and (known[3] is None or known[3] == layer.featureCount()):
                return known[2], False
            state = feature_count.file_state(layer) if geopackage else None
            if not self._left(key, held, layer, state, edited, geopackage):
                budget = SHOWN_BUDGET
                if guess and state is not None and not edited and layer.featureCount() > MOST_AT_ONCE \
                        and feature_count.counted_before(layer) is None:
                    if self._counting(layer, key, (held, state), lambda _task, alone: feature_count.count_in_file(
                            alone, feature_count.COUNT_BUDGET)):
                        return -1, False
                    budget = 0  # the task had no number in time either
                start = _now()
                count = feature_count.exact_feature_count(layer, budget)
                took = self._timed(key, start)
                if isinstance(count, int) and not isinstance(count, bool):
                    late = took > SHOWN_BUDGET  # a filter that keeps nothing reads the whole table
                    if served and kept:  # read in time: SHOWN_LIFE seconds; late: for that filter, not read again
                        self._shown_counts[key] = (held, math.inf if late else start + SHOWN_LIFE, count, None)
                    elif kept and not late:
                        self._shown_counts[key] = (held, start + LATE_SHARE * took, count, layer.featureCount())
                    if late:
                        self._unread[key] = _Late(held, state, edited, start)  # not read again at each turn
                    else:  # a late reading before its edits is not that of its file once they are saved
                        self._unread.pop(key, None)
                    return count, False
                last = self._unread.get(key)
                # Read again in that state for its edits begun or over: nothing was read before (``_left``)
                first = last is None or (last.held, last.state, last.edited) != (held, state, edited)
                self._unread[key] = _Late(held, state, edited, start, first)
            if not guess and served and feature_count.estimated_count(layer):
                return -1, False  # a layer of a query counts itself by count(*): said on the map too
            if geopackage:  # its own count may leave its filter out: what was counted for its file as it is, or none
                count = feature_count.counted_before(layer)
                return (-1 if count is None else count), False
        count = self._provider_count(layer)
        about = count >= 0 and feature_count.estimated_count(layer)
        if about and count == 0:  # reltuples 0: a table never analysed (PostgreSQL 13 and before), not an empty one
            return -1, False  # the planner never guesses 0 rows
        return count, about

    def _file_count(self, layer: Any, key: Tuple[str, str], guess: bool) -> Optional[int]:
        """The features a long file that holds a filter shows, -1 while a task counts them: QGIS goes through all of it
        (``long_reads.filtered_file``). None for any other layer, and when no task can say them: QGIS does."""
        from ...adapters.modules.long_reads import count_filtered, file_count, filtered_file
        file = filtered_file(layer)
        count = None if file is None else file_count(file, layer)
        if count == -1:
            self._counting(layer, key, file, lambda task, alone: count_filtered(task, file, alone),
                           None if guess else lambda: self._panels._tell_window("follow_panels"), dependencies=())
        return count

    def _counting(self, layer: Any, key: Tuple[str, str], of: tuple, count: Callable[[Any, Any], Any],
                  told: Optional[Callable[[], Any]] = None, **options: Any) -> bool:
        """Whether a task counts what a long layer keeps under its filter, its file as it is (``of``); False once, for
        the look that follows its end. That of a panel that reads the layer counts it first (``long_reads.read_in``).

        Args:
            count: ``count(task, the layer apart from the project)``, run in the task.
            told: Called once it is over.
            options: Those of ``submit_query``. With them nothing gives a count up, for GDAL goes on opening its file: that
                of the filter of now is asked for once the one before is over.

        2026-12-28: on this thread, each feature read let the task of a panel go first: 0.66 s for a budget of 0.3 (QGIS
        4.4 with GDAL 3.10, which reads them one by one)."""
        from qgis.PyQt.QtCore import QCoreApplication
        from ...adapters.modules.long_reads import apart
        from ...adapters.qgis.async_query import submit_query
        if self._panels._facets.reads.is_reading(layer):
            if told is not None:
                self._panels._facets.reads.then(told)  # it asks again: that reading may not have counted it
            return True
        counted = self._counts.get(key)
        if counted is not None and (counted.of == of or options):
            if counted.over and counted.of == of:
                del self._counts[key]
                return False
            if counted._slot.task is not None:  # else given up: the data of the layer changed
                return True
        counted, alone = SimpleNamespace(of=of, over=False), apart(layer)
        submit_query(counted, "_slot", layer, QCoreApplication.translate("FilterMateDockWidget", "Loading values…"),
                     lambda task: count(task, alone), lambda _count: setattr(counted, "over", True) or told and told(),
                     quiet=True, **options)
        self._counts[key] = counted
        return True

    def _left(self, key: Tuple[str, str], held: str, layer: Any, state: Any, edited: bool, geopackage: bool) -> bool:
        """Whether what a layer shows under ``held`` is left as its last reading said, late or without a number.

        That of a GeoPackage is for a ``state`` of its file. Edits begun or taken back leave the file as it is: nothing
        is read again, but when nothing was (a transaction). A reading that gave no number, on a cold disk or in a file
        locked by another program, is made once more a minute later, as that of a whole table, unless someone counted it
        meanwhile; not while it is edited, when nothing is read. Its edits seen then saved, it is read at once. Written
        otherwise (another layer of the file saved, another program, edits begun and saved between two looks), its
        number was lost for the whole session: it is read again a minute later, or as soon as it is edited, at its turn
        (``_turn``). A layer read on a server is read once more when its edits are over: they changed what it shows."""
        from ...adapters.qgis import feature_count
        last = self._unread.get(key)
        if last is None or last.held != held:
            return False
        if not geopackage:
            if edited and not last.edited:
                self._unread[key] = last._replace(edited=True)
            return edited or not last.edited
        if last.state == state:
            if last.edited != edited:
                if not feature_count.was_read(layer, SHOWN_BUDGET):
                    return False
                last = self._unread[key] = last._replace(edited=edited)  # once saved, its file is another one: read then
            if edited or not last.again or _now() - last.when < feature_count.RETRY_AFTER:
                return True
            return feature_count.counted_before(layer) is not None or not self._turn(key)
        if last.edited and not edited:
            return False
        if edited and not last.edited:
            self._unread[key] = last._replace(edited=True)  # saved before its turn comes: read then
        due = edited or _now() - last.when >= feature_count.RETRY_AFTER
        return not (due and self._turn(key))

    def _turn(self, key: Tuple[str, str]) -> bool:
        """Whether a layer to read again, that nobody waits for, is read now: one at a time, the one that has waited the
        longest, and ``LATE_SHARE`` times what the last one took after it (``_timed``). The layers of one file written
        once were all read in one turn; without an order, the first ones took the turn of the others again and again
        (reviews of the follow-ups of #187)."""
        now = _now()
        self._due[key] = (self._due.get(key, (now, now))[0], now)
        first = min((since, other) for other, (since, seen) in self._due.items() if now - seen <= LOOKED_AT)[1]
        if now < self._next or first != key:
            return False
        self._reading = key
        return True

    def _timed(self, key: Tuple[str, str], start: float) -> float:
        """The seconds the reading of ``key`` begun at ``start`` took. Only one made at its turn has the next ones wait:
        a layer read for its new filter, for its saved edits or on a server holds nobody back."""
        now = _now()
        self._due.pop(key, None)
        if self._reading == key:
            self._reading, self._next = None, now + LATE_SHARE * (now - start)
        return now - start

    def _memory_count(self, layer: Any, key: Tuple[str, str], held: str) -> int:
        """The features a GeoPackage of ``/vsimem/`` shows under ``held``, -1 when they are not known. No state of its
        file is told: what was counted is kept ``SHOWN_LIFE`` seconds, ``MEMORY_LATE`` when it was long to read or gave
        no number, then until its turn (``_turn``); its edits are added to it. Counted again once they are saved or taken
        back (``_InMemory``)."""
        from ...adapters.qgis import feature_count
        edited, edits = bool(layer.isModified()), feature_count._buffered(layer)
        if edits is None:  # a transaction: what they add is not known, nor what its file keeps once they are saved
            self._in_memory.pop(key, None)
            return -1
        known, start, told = self._in_memory.get(key), _now(), layer.featureCount() - edits
        if known is None or (known.held, known.told) != (held, told) or (known.edited and not edited) \
                or start >= known.until and self._turn(key):
            if held:
                count = feature_count.count_in_file(layer, SHOWN_BUDGET)
            else:
                count = feature_count.exact_feature_count(layer, SHOWN_BUDGET)
                count = None if count is None else count - edits
            late = self._timed(key, start) > SHOWN_BUDGET or count is None
            known = _InMemory(held, told, edited, start + (MEMORY_LATE if late else SHOWN_LIFE), count)
        self._in_memory[key] = known._replace(edited=edited)
        shown = None if known.count is None else feature_count.shown_count(layer, known.count, edits)
        return -1 if shown is None else shown

    def _provider_count(self, layer: Any) -> int:
        """``layer.featureCount()``, -1 when it is not known. A table opened with estimated metadata that PostgreSQL
        cannot estimate (``reltuples`` -1, PostgreSQL 14 and after: never analysed, emptied by TRUNCATE, or partitioned,
        whose parent autovacuum never analyses; an ``EXPLAIN`` not read) says -1, which QGIS does not keep: it would
        ask the server again at each turn of the band. It is not asked again for ``SHOWN_LIFE`` seconds under the same
        filter. Being edited, the layer adds its edits to that -1 (« 2 » for 3 features added), or to the ``reltuples`` 0
        of a table never analysed (PostgreSQL 13 and before): not known either. A GeoPackage table of ``APPROX_FROM``
        rows or more without its row in ``gpkg_ogr_contents`` says ``MAX(fid) - MIN(fid) + 1``: it is counted, once for
        its file as it is, or says no number (as the layers to filter, ``ShownCounts``); being edited, its edits are
        added to the count of its file (``feature_count._whole_table``); one of ``/vsimem/`` is kept a while
        (``_memory_count``). A view of PostgreSQL without a filter says -1, its count a guess, as a table its server did
        not tell from one (``feature_count.may_be_view``): neither is asked for it."""
        from ...adapters.qgis import feature_count
        from ...adapters.qgis.feature_count import estimated_count
        key = (layer.id(), layer.source() or "")
        unknown = self._no_estimate.get(key)
        if unknown is not None and _now() - unknown < SHOWN_LIFE:
            return -1
        if feature_count.may_be_view(layer):
            return -1
        count = layer.featureCount()
        table = isinstance(count, int) and not (layer.subsetString() or "").strip() \
            and feature_count._is_geopackage(layer)
        if table and _virtual(layer):
            told = layer.dataProvider().featureCount() if layer.isModified() else count
            if told >= feature_count.APPROX_FROM:
                return self._memory_count(layer, self._key(layer), "")
            self._in_memory.pop(self._key(layer), None)  # its edits meanwhile are not seen by what a filter kept
            return count
        if table and (count >= feature_count.APPROX_FROM or layer.isModified()):
            whole = feature_count.exact_feature_count(layer, again=feature_count.may_try())
            return -1 if whole is None else whole
        if isinstance(count, int) and estimated_count(layer):
            provider = layer.dataProvider() if count >= 0 and layer.isModified() else None
            told = provider.featureCount() if provider is not None else count
            if isinstance(told, int) and told < 0:
                self._no_estimate[key] = _now()
                return -1
            if provider is not None and told == 0:  # reltuples 0, never analysed (PostgreSQL 13 and before)
                return -1  # QGIS keeps the 0, and counts the features added in once they are saved
        self._no_estimate.pop(key, None)
        return count

    def _of(self, layer: Any, how: str, count: int) -> Optional[Tuple[int, bool]]:
        """``(what count is taken from, whether that is an estimate of PostgreSQL)``: the features the layer shows for
        a selection (``_shows``), those it has without its filter for what it shows, noted while it had none: for a
        table opened with estimated metadata, its ``reltuples`` then (« of ≈ 48 », 23/12/2026). None when it is not
        known, or less than the count (read before an edit)."""
        from ...adapters.qgis.feature_count import estimated_count
        try:
            if how == "selectedFeatureCount":
                total, about = self._shows(layer)
            else:
                total = self._whole(layer, self._held(layer), count)
                about = total is not None and estimated_count(layer)
        except (AttributeError, RuntimeError, TypeError):
            logger.debug("The whole of a layer of a panel was not counted", exc_info=True)
            return None
        return (total, about) if isinstance(total, int) and not isinstance(total, bool) and total >= count else None

    @staticmethod
    def _held(layer: Any) -> str:
        from ...adapters.modules import layer_filter
        return layer_filter.read(layer) if hasattr(layer, "subsetString") else ""

    @staticmethod
    def _key(layer: Any) -> Tuple[str, str]:
        """(its id, its source without its filter): another file under the same layer is another count."""
        source, held = layer.source() or "", layer.subsetString() or ""
        if held:
            source = source.replace(held, "")
        for end in ("|subset=", " sql="):  # OGR, then the databases: what names the filter goes with it
            if source.endswith(end):
                source = source[:-len(end)]
        return layer.id(), source

    def _note_wholes(self, layers: Any) -> None:
        """The features of the layers that hold no filter, for the day they hold one: a table or a layer in memory
        is not counted again then. A number noted before is forgotten once the layer is not counted any more (a large
        GeoPackage written since, whose new count ran out of its budget): exact, or no number, even when what was
        written is another table of the file. Not a ``reltuples``, said « ≈ »."""
        from ...adapters.qgis.feature_count import estimated_count
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        for layer in layers:
            try:
                if not hasattr(layer, "featureCount") or not hasattr(layer, "subsetString") or is_raster_layer(layer):
                    continue
                shown = self._shown_counts.pop(self._key(layer), None)  # it may be edited, then have its filter again
                if shown is not None and shown[1] == math.inf:  # a long reading: made once more then (``_left``)
                    self._unread.pop(self._key(layer), None)
                count = self._provider_count(layer) if counts_cheaply(layer) else None
                if count == 0 and estimated_count(layer):  # not known: ``_shows``
                    continue
                if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                    self._wholes[self._key(layer)] = ("", count)
                elif count is not None and not estimated_count(layer):
                    self._wholes.pop(self._key(layer), None)
            except (AttributeError, RuntimeError, TypeError):
                logger.debug("The whole of a layer of a panel was not noted", exc_info=True)

    def _whole(self, layer: Any, held: str, shown: int) -> Optional[int]:
        """The features ``layer`` has without its filter ``held``: those counted while it had none, else those of its
        file read without it, once for the layer, and once more for a filter under which it shows more than was
        counted; a table of a GeoPackage that ran out of its budget is asked again (``_total``). None for a layer that
        holds no filter, for one being edited (its file does not hold the edits), and for one that is no local file
        (``_copied``). The ``reltuples`` noted of a table opened with estimated metadata is kept when a filter shows more
        (statistics older than its rows): none for that filter, and still said for those that show fewer, until it holds
        none again; its edits do not change it either, saved or not."""
        from ...adapters.modules.long_reads import long_file
        from ...adapters.qgis.feature_count import estimated_count
        key = self._key(layer)
        if not held:
            return None
        if layer.isModified():
            if not estimated_count(layer):
                self._wholes.pop(key, None)
            return None
        known = self._wholes.get(key)
        if known is not None and known[1] is not None and known[1] >= shown:
            return known[1]
        if known is not None and not known[0] and estimated_count(layer):
            return None
        file = long_file(layer)
        if file is not None:
            return self._count_beside(layer, file)
        self._wholes[key] = (held, self._total(layer, known if known is not None and known[0] == held else None))
        return self._wholes[key][1]

    def _total(self, layer: Any, asked: Optional[Tuple[str, Optional[int]]]) -> Optional[int]:
        """The features of the file of ``layer`` without its filter. Those of a table of a GeoPackage are counted in the
        file (``feature_count.count_table``), read only, without a second layer opened on it to be written (review of
        the follow-ups of #185). It says when a count that failed is made again.
        ``asked``: what was noted for this filter already: any other file is not opened again at each turn."""
        from ...adapters.qgis import feature_count
        table = feature_count.table_of(layer)
        if table is not None:
            count = feature_count.count_table(table, feature_count.may_try())
            return None if count is None else int(count)
        return self._copied(layer) if asked is None else asked[1]

    def _count_beside(self, layer: Any, file: tuple) -> Optional[int]:
        """``_copied`` in a task, once for a ``file`` as it is (``long_file``), whatever filters its layer meanwhile: no
        number until it is there, nor when it gives none, then the one a later turn says."""
        if file not in self._files:
            from qgis.PyQt.QtCore import QCoreApplication
            from ...adapters.modules.long_reads import apart, opening
            from ...adapters.qgis.async_query import submit_query
            counted, alone = SimpleNamespace(total=None), apart(layer)

            def compute(task):
                with opening(task):
                    return self._copied(alone)
            submit_query(counted, "_slot", layer, QCoreApplication.translate("FilterMateDockWidget", "Loading values…"),
                         compute, lambda total: setattr(counted, "total", total), dependencies=())
            self._files[file] = counted
        return self._files[file].total

    def forget_files(self) -> None:
        """Another project, or the plugin unloads: what is being counted is given up, once GDAL has opened its file."""
        for counted in (*self._files.values(), *self._counts.values()):
            counted._slot.cancel()
        self._files.clear()
        self._counts.clear()

    @staticmethod
    def _copied(layer: Any) -> Optional[int]:
        """The features of the file of ``layer``, read without its filter by a second layer out of the project; None
        when it is no local file. Not a table of a GeoPackage (``_total``). A database would count its table again on the
        thread of the interface, a layer in memory would be held twice, a service is never asked."""
        if layer.providerType() != "ogr":
            return None
        from ...adapters.qgis.feature_count import exact_feature_count, source_parts
        if source_parts(layer.source())[0] is None:  # a database or a distant file read by OGR
            return None
        from ...adapters.backends.source_refusal import unfiltered_copy
        copy = unfiltered_copy(layer)
        count = exact_feature_count(copy) if copy is not None else None
        return count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None

    def title(self, key: str) -> str:
        """The name of the panel ``key``, that the tooltip of a criterion chosen in another tab says."""
        return next((module["title"] for module in self._panels.modules() if model.section_key(module["id"]) == key), "")

    # --- the relation of the duo (asked by the user on 18/12/2026) ------------------------------

    def relation(self, keys: Sequence[str], propose: bool = True) -> Optional[Tuple[str, Dict[str, Any]]]:
        """``(panel, its spatial filter)`` the band shows and sets, its relation and its distance: the first one of the
        lower panel of the duo, on or off (the same one, turned off or on), else of the upper one (``keys``: those of
        the band, the upper one first). Without one and with ``propose``, the one a duo could have: its lower panel
        around what is kept above, an id ``""`` (« Intersecte + tampon » proposed, asked by the user on 18/12/2026).
        None without either, or with one whose distance an expression gives (it is set in its editor then)."""
        keys = list(keys)[:2]
        shown = {model.section_key(module["id"]): module for module in self._panels.modules()}
        lower = shown.get(keys[-1]) if keys else None
        if lower is not None:
            self._proposals.pop(lower["id"], None)  # what was proposed is read again, or no longer
        for key in reversed(keys):
            row = next((row for row in (shown.get(key) or {}).get("rows", ()) if row.get("kind") == SPATIAL), None)
            if row is not None:
                found = row.get("settings") or {}
                return None if found.get("buffer_value_expression") else (shown[key]["id"], row)
        if not propose or len(keys) < 2:
            return None
        try:
            return self._proposed(shown.get(keys[0]), lower)
        except Exception:  # a layer half loaded: no proposal, the band says the rest
            logger.debug("The spatial filter of the duo was not proposed", exc_info=True)
            return None

    def _proposed(self, upper: Optional[Dict[str, Any]],
                  lower: Optional[Dict[str, Any]]) -> Optional[Tuple[str, Dict[str, Any]]]:
        """The spatial filter of ``lower`` around what ``upper`` keeps (as the ready duo « nearby »): from the first
        layer of ``upper`` that has geometry, on the others of ``lower``; none for a web service source."""
        if upper is None or lower is None:
            return None
        from qgis.core import QgsExpression, QgsVectorLayer
        from qgis.PyQt.QtCore import QCoreApplication
        from ...adapters.qgis.source_capability_probe import is_remote_layer, stable_key_for_layer
        from ...core.modules.cross import MAX_TARGETS
        from ...core.modules.ready_duos import NAME_NEAR, NEAR_METRES, NEARBY
        try:
            from ...filtermate_core.domain.source_capability import classify_layer
        except ImportError:
            from filtermate_core.domain.source_capability import classify_layer
        project = self._panels._project

        def located(row: Dict[str, Any]) -> Any:
            layer = project.mapLayer(row.get("layer_id") or "") if project is not None else None
            return layer if isinstance(layer, QgsVectorLayer) and layer.isValid() and layer.isSpatial() else None
        source = next((layer for layer in map(located, upper.get("rows", ())) if layer is not None), None)
        if source is None or is_remote_layer(source) or classify_layer(source).is_remote_service:
            return None  # what the panel would refuse (adapters/modules/rows.py)
        targets = list({layer.id(): layer for layer in map(located, lower.get("rows", ()))
                        if layer is not None and layer.id() != source.id()}.values())[:MAX_TARGETS]
        if not targets:
            return None
        key = stable_key_for_layer(source, scan=False)
        expression = QgsExpression.quotedColumnRef(key.name) + " IS NOT NULL" if key.is_field else "1 = 1"
        kind = source.geometryType()  # an int enum before QGIS 3.30, a Python enum under Qt 6
        polygons = getattr(kind, "name", "") in ("Polygon", "PolygonGeometry") or kind == 2
        names = ", ".join(layer.name() for layer in targets)

        def said(text: str) -> str:
            return QCoreApplication.translate("ReadyDuos", text)
        # As the ready duo « around » (core/modules/ready_duos.py): the distance its features are apart, AND the filter
        # the layers around already hold
        proposed = dict(geometric_predicates=[DEFAULT_RELATION],
                        buffer_value=0.0 if polygons else self._near_metres(source, NEAR_METRES),
                        other_layers_combine_operator="AND")
        self._proposals[lower["id"]] = dict(
            kind=SPATIAL, layer=source.id(), title=said(NEARBY).format(targets[0].name()), mode=CUSTOM,
            expression=expression, targets=[layer.id() for layer in targets], filter_source=False, settings=proposed)
        return lower["id"], dict(id="", kind=SPATIAL, on=False, tip=said(NAME_NEAR).format(names, source.name()),
                                 settings=dict(proposed))

    def _near_metres(self, source: Any, default: int) -> float:
        """The distance proposed around ``source``: twice the distance between its features (``ready_duos.near_metres``,
        150 m for the 272 amenities of La Valette), read once for each source of the layer: a filter set on it since
        does not change what the band proposes. ``default`` when its size cannot be told."""
        try:
            known = self._near.get(source.id())
            if known is None or known[0] != source.source():
                from ...adapters.modules.project_profile import layer_span
                from ...core.modules.ready_duos import near_metres
                count = source.featureCount()
                known = self._near[source.id()] = (source.source(), float(near_metres(
                    layer_span(source, self._panels._project), count if count >= 0 else None)))
            return known[1]
        except Exception:  # an extent that cannot be read: the distance of before
            logger.debug("The distance around the layer was not read", exc_info=True)
            return float(default)

    def set_relation(self, module_id: str, row_id: str, predicate: Optional[str] = None,
                     distance: Optional[float] = None, on: bool = True) -> bool:
        """The relation and the distance set in the band, turned on or off: those of the spatial filter of the panel,
        saved as when they are set in its editor, the other settings as they were. Only what was set is written
        (``predicate`` or ``distance`` None: as it was; a relation chosen alone replaces several). ``row_id`` ``""``:
        the one proposed, made first in the panel when it is turned on. False when nothing was written."""
        panels = self._panels
        if self.is_busy() or panels._closed:
            return False
        tab = panels.tab(module_id)
        if tab is None:
            return False
        tab.flush()  # what its rows hold first, as « drop »
        chosen = {} if predicate is None else dict(geometric_predicates=[predicate])
        if distance is not None:
            chosen["buffer_value"] = float(distance)
        if not row_id:
            proposed = self._proposals.get(module_id)
            if not on or proposed is None:
                return False
            settings_made = dict(geometric_predicates=[DEFAULT_RELATION], buffer_value=0.0)
            settings_made.update(proposed.get("settings") or {}, **chosen)
            try:
                modules, row = panels._prepared_widget(module_id, dict(proposed, settings=settings_made))
                panels.save(model.with_row(modules, module_id, row, 0))  # first: it takes its targets over
            except (model.ModuleError, WidgetError) as exc:
                tab.set_status(str(exc), error=True)
                return False
            panels.refresh_status()
            return True
        module = next((item for item in panels.modules() if item["id"] == module_id), None)
        row = next((item for item in (module or {}).get("rows", ()) if item.get("id") == row_id), None)
        if row is None or row.get("kind") != SPATIAL:
            return False
        before = dict(row.get("settings") or {})
        after = dict(before, **chosen)
        if after == before and bool(row.get("on", True)) == on:
            return False
        panels._row_changed(panels._generation, tab, dict(row, settings=after, on=on))
        panels.refresh_status()
        return True

    # --- taken back -----------------------------------------------------------------------

    def unfilter_layer(self, keys: Sequence[str], layer_id: str, only: bool = False) -> None:
        """The cross of a layer in the list of the band: that layer alone loses its filter, one step of Undo. ``only``:
        a layer of the panels of ``keys`` alone (``figures``)."""
        panels = self._panels
        if self.is_busy() or panels._closed or layer_id not in self.filtered(keys, only):
            return
        menu = getattr(panels._dock, "_unfilter_menu", None)
        if menu is not None:
            menu.unfilter([layer_id])

    def unfilter(self, keys: Sequence[str], only: bool = False) -> None:
        """« Unfilter » of the band: the layers of the panels lose their filter, as when they are chosen in the menu
        of the Unfilter button (one click, one step of Undo). What a list or a range chose stays, selected on the map
        again; a bar clicked in a chart goes with its filter, as with that button. ``only``: the layers of the panels
        of ``keys`` alone (``figures``)."""
        panels = self._panels
        if self.is_busy() or panels._closed:
            return
        layer_ids = self.filtered(keys, only)
        menu = getattr(panels._dock, "_unfilter_menu", None)
        if layer_ids and menu is not None:
            menu.unfilter(layer_ids)

    def shared(self, keys: Sequence[str], layer_id: Optional[str] = None) -> Tuple[List[str], List[Shared], bool]:
        """What « Unfilter » of a block of the panels window (the panels of ``keys`` alone) takes (PanelsWindow
        .unfilter_block, ``take``): the layers of the block that hold a filter (``filtered``; ``layer_id``: that one
        alone, the cross of its line); those of them the filter of another block, or of a panel of the dock, holds too
        (``Shared``), with their names as the window says them; and whether the block filtered one of them itself."""
        _said, held, owners = self._read(keys, True, True)
        layer_ids = [key for key in held if layer_id is None or key == layer_id]
        mine, holders = owners if owners is not None else (set(), {})
        project, found = self._panels._project, []
        for key in layer_ids:
            if holders.get(key):
                layer = project.mapLayer(key)
                found.append(Shared(key, layer.name() if layer is not None else key, tuple(holders[key]), key in mine))
        return layer_ids, found, bool(mine & set(layer_ids))

    def take(self, keys: Sequence[str], layer_ids: Sequence[str], kept: Sequence[str] = ()) -> None:
        """« Unfilter » of a block of the panels window, its question answered (PanelsWindow.unfilter_block): its
        layers ``layer_ids`` (``shared``) lose their filter, as when they are chosen in the menu of the Unfilter
        button, one step of Undo; but ``kept``, where the panels of ``keys`` take back what they wrote and nothing
        else: the filter of the other blocks stays there (UnfilterMenuController.unfilter)."""
        panels = self._panels
        menu = getattr(panels._dock, "_unfilter_menu", None)
        if self.is_busy() or panels._closed or not layer_ids or menu is None:
            return
        if not kept:
            menu.unfilter(list(layer_ids))
            return
        names = [module["id"] for module in panels.modules() if model.section_key(module["id"]) in set(keys)]
        menu.unfilter(list(layer_ids), kept=list(kept), panels=names)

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
        if row.get("kind") == SPATIAL and (row.get("mode") == CUSTOM or lists(row, module["rows"])):
            # Its expression is kept, as what defines it; so is the choice of the list it reads, which is the
            # list's own to clear, and what the row chose by itself (``shared_choice.neutral``): its button turns it
            # on again
            row["on"] = False
        if row.get("kind") == "chart":
            control = tab.control(row_id)
            if getattr(control, "picked", None) is not None:
                control.clear_pick()
                control.picked_changed.emit(None)  # as a second click on its bar
        else:
            panels._row_changed(panels._generation, tab, row)
        panels.refresh_status()

    def clear(self, key: str, among: Optional[Sequence[str]] = None) -> None:
        """« Clear »: « Reset all » of the panel and of its mate, then of the others that choose something: the band
        says their criteria too. One click, one step of Undo, however many panels it reset (2026-12-18: one for each
        duo). ``among``: the others are those panels alone, and a mate that is not among them is left as it is (a
        block of the panels window says no other, nor the half of its duo left in the dock)."""
        panels, choosing = self._panels, {name for name, found in self.every().items() if found}
        names = {model.section_key(module["id"]): module["id"] for module in panels.modules()}
        done: set = set()
        marks = panels._duos.marks()
        try:
            for other in dict.fromkeys((key, *(names if among is None else among))):
                if other not in names or names[other] in done or other != key and other not in choosing:
                    continue
                if panels._closed or self.is_busy():
                    return
                acting = panels._duos.acting(names[other])
                if among is not None and any(model.section_key(name) not in among for name in acting):
                    acting = [names[other]]
                    panels.run(names[other], "reset")  # its mate in the dock: the panel of the block alone
                else:
                    panels.act(names[other], "reset")
                done.update(acting)
        finally:
            if not panels._closed:
                try:
                    panels._duos.together_since(marks)
                except Exception:  # the panels are reset: Undo takes them one by one
                    logger.debug("Clear: steps not put together", exc_info=True)
