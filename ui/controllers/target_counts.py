# -*- coding: utf-8 -*-
"""How many features of the layers to filter the choice of EXPLORING designates, said before Filter is clicked.

The numbers stand beside the layers to filter and in the band over the splitter (mockup of 16/12/2026). With « Select »
on, those features are selected on the map too, as what is chosen in EXPLORING is: the map shows the choice, on every
layer, and Filter filters by it. They are read in the background (adapters/qgis/target_matches.py), once the user stops
changing the choice.

The same reading says what each word of « With the filter already set » would leave, in the active layer and in the
layers to filter: « 36 → 12 ».
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import time
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

from qgis.core import QgsCoordinateTransform, QgsProject, QgsVectorLayer
from qgis.core import QgsExpression, QgsFeatureRequest, QgsVectorLayerFeatureSource
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer

try:
    from ...filtermate_core.filter.expression_combiner import closable
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.filter.expression_combiner import closable
from ...adapters.qgis import target_matches as reads
from ...adapters.qgis.main_thread_reads import worker_source
from ...adapters.qgis.whole_layer import among
from ..layout.native_filtering import TARGETS, TARGETS_KEY, number
from .whole_choices import choice_layer

logger = logging.getLogger("FilterMate")

PAUSE = 150  # ms after the last change
MOST_SELECTED = 5000  # features of one layer selected on the map
SELECT = "pushButton_checkable_exploring_selecting"


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


@dataclass
class Choice:
    """What is chosen in the active layer, and where it is read."""

    key: Any  # what tells it from another choice
    shapes: Any = None  # the geometries of the features chosen; None: ``request`` reads them
    request: Any = None
    read_from: Any = None  # what ``request`` reads: None for the layer as it is filtered
    ids: Any = None  # of the features chosen, when they are known here
    whole: Any = None  # the layer without its filter; None when it has none, or cannot be read
    without: Any = None  # the request of the features an expression taken away leaves (``NOT (…)``)
    all: bool = False  # nothing is chosen: every feature of the layer counts, and its filter does not change


@dataclass
class Chosen:
    """How many features the choice keeps in the active layer: among those it shows, and without its filter."""

    kept: Optional[int] = None
    everywhere: Optional[int] = None
    rest: Optional[int] = None  # those shown that « Exclude » leaves, for an expression: not all the others (NULL)


class _ShownCount(NamedTuple):
    """What a layer to filter shows in ``state``, None for no number, read at ``when`` for its ``file`` as it was
    (``feature_count.shown_state``; None: not counted in a file). ``again``: when a number missing in that state is asked
    again; None: when its file is written."""

    state: tuple
    number: Optional[int]
    file: Any
    when: float
    again: Optional[float]


class ShownCounts:
    """The features the layers show now, counted once for each filter a layer gets and each state of its file: a
    GeoPackage can answer the number of its whole table, and is then read (adapters/qgis/feature_count.py)."""

    # Seconds of the interface one look at all the layers may take. A whole table has a budget of its own: the last one
    # counted may go over by ``feature_count.TABLE_BUDGET``, rather than wait for the next look without a number
    BUDGET = 1.0
    # Seconds spent counting in one look after which no other layer is read again because its file was written
    WRITTEN_BUDGET = 0.3

    def __init__(self) -> None:
        self._known: Dict[str, _ShownCount] = {}
        self._next = -math.inf  # when layers may be read again because their file was written (``_written``)

    def of(self, layers: Iterable[Any]) -> Dict[str, Optional[int]]:
        """``{layer id: number}``; None for a layer that cannot be counted, or not within the budget. A number missing
        for a layer that QGIS counts is asked once more ``RETRY_AFTER`` seconds later, in the same state: a filter read
        on a cold disk ran out of its budget. That of a whole table of a GeoPackage is asked every ``TRIES_EVERY`` seconds:
        the band of the panels tries that table too, and ``feature_count.count_table`` says when it is tried again, or
        gives what the band counted. That of a table of PostgreSQL whose server did not answer is asked until it does
        (``feature_count.may_be_view``). A layer whose file was written since, by another layer of it or another
        program, is read again, whether it had a number or not (``_written``); one whose file is gone keeps its number,
        and one that no number is asked of (a service, a remote file) is not looked at. The number of a layer whose
        filter is not exactly what was asked is said « ≈ » (``feature_count.of_result``)."""
        from ...adapters.qgis.feature_count import edited_state, of_result, one_look, shown_state
        from ...adapters.qgis.source_capability_probe import feature_count_or_none
        layers = list(layers)
        start, found, written = time.monotonic(), {}, []
        counting: Optional[float] = None  # when the first layer of this look was counted
        with one_look():
            for layer in layers:
                told = feature_count_or_none(layer)
                state = (layer.source(), told, edited_state(layer))
                known = self._known.get(layer.id())
                same = known is not None and known.state == state
                again = same and known.again is not None and time.monotonic() >= known.again
                file = shown_state(layer) if same and told is not None else None
                if file is not None and file != known.file:
                    written.append((known.when, layer, state))
                elif not same or again:
                    left = start + self.BUDGET - time.monotonic()
                    if left <= 0:
                        found[layer.id()] = None  # at the next look
                        continue
                    counting = time.monotonic() if counting is None else counting
                    known = self._count(layer, state, left, again)
                found[layer.id()] = known.number
            self._written(written, counting, found)
        return {layer.id(): of_result(layer, found[layer.id()]) for layer in layers}

    def _count(self, layer: Any, state: tuple, left: float, again: bool) -> _ShownCount:
        """``layer`` counted within ``left`` seconds. ``again``: its number was missing in that state."""
        from ...adapters.qgis.feature_count import (RETRY_AFTER, TRIES_EVERY, counts_table, exact_feature_count,
                                                    may_be_view, may_try, shown_state)
        told, start = state[1], time.monotonic()
        file = shown_state(layer) if told is not None else None
        # Under 0 while edited: more features deleted than its filter keeps, some of them hidden by it
        counts = told is not None and (told >= 0 or bool(state[2]))
        number = exact_feature_count(layer, left, may_try()) if counts else None
        retry = None
        if number is None and counts:
            if counts_table(layer):
                retry = time.monotonic() + TRIES_EVERY
            elif not again or may_be_view(layer):
                retry = time.monotonic() + RETRY_AFTER
        known = self._known[layer.id()] = _ShownCount(state, number, file, start, retry)
        return known

    def _written(self, layers: List[Tuple[float, Any, tuple]], counting: Optional[float],
                 found: Dict[str, Optional[int]]) -> None:
        """The layers whose file was written since they were counted, counted again, the first one counted first. Nobody
        waits for them: none is begun once ``WRITTEN_BUDGET`` was spent counting in this look, since ``counting`` when it
        counted others, each having the time it was first counted in, and none in the looks of the ``LATE_SHARE`` times
        that time that follow. Until then their number of before is said: most often another table of the file was
        written. What the look took before it counted anything does not matter: many files on a slow disk took all of
        it, and none was ever read again."""
        from .panel_criteria import LATE_SHARE
        begun = time.monotonic()
        if not layers or begun < self._next:
            return
        for _when, layer, state in sorted(layers, key=lambda item: item[0]):
            if time.monotonic() - (begun if counting is None else counting) > self.WRITTEN_BUDGET:
                break
            found[layer.id()] = self._count(layer, state, self.BUDGET, False).number
        self._next = time.monotonic() + LATE_SHARE * (time.monotonic() - begun)

    def forget_layers(self, layer_ids: Any = None) -> None:
        """The layers ``layer_ids`` leave the project (still in it when QGIS says so), and those no longer there."""
        for layer_id in [layer_id for layer_id in self._known
                         if layer_id in (layer_ids or ()) or QgsProject.instance().mapLayer(layer_id) is None]:
            del self._known[layer_id]


class TargetCounts(QObject):
    """``native``: the duo of the dock (ui/layout/native_duo.py), whose cards hold the settings."""

    def __init__(self, dock: Any, native: Any) -> None:
        super().__init__(dock)
        self._dock, self._native = dock, native
        self.on_figures: Any = None  # called when the numbers changed
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PAUSE)
        self._timer.timeout.connect(self._read)
        self._key: Any = None  # what the numbers answer to, or are being read for
        self._found: Dict[str, reads.Match] = {}
        self._chosen_count: Optional[Chosen] = None
        self._about = ""  # why the distance the numbers were found with is not the one asked; "" when it is
        self._said_for: Any = None  # the active layer and the word the numbers are for
        self._answered: Any = None  # the question the numbers answer
        self._dropping = self._unsaid = False
        self._asked: Any = None  # the choice and the relation alone, without the state of the layers
        self._done: Any = None  # the one that has been filtered
        self._ours: Dict[str, frozenset] = {}  # {layer id: the features selected here}
        self._bare: Dict[str, Tuple[str, Any]] = {}  # {layer id: (its source, the same read without its filter)}
        self._watched: Dict[str, Any] = {}
        self._many: Any = None  # (what is ticked, whether it is uncounted): ``_uncounted``
        self._selecting = False

    # --- when it reads ------------------------------------------------------------------------

    def schedule(self) -> None:
        self._timer.start()

    def stop(self) -> bool:
        """The band went away: nothing is counted nor selected any more. True when it held numbers, to say again."""
        held = self._key is not None or bool(self._found)
        self._timer.stop()
        self._drop_read()
        self._key = self._asked = self._chosen_count = None
        self._found, self._bare = {}, {}
        self._clear_selections()
        return held

    def _drop_read(self) -> None:
        slot = getattr(self, "_read_slot", None)
        self._dropping = True
        try:
            if slot is not None:
                slot.cancel()
        finally:
            self._dropping = False

    def _loading(self, on: bool) -> None:
        """A read that ended without an answer (a layer changed meanwhile): the numbers of the question before it are
        not the ones of this one, and it is asked again."""
        if not on and not self._dropping and self._answered != self._key:
            self._key, self._found, self._chosen_count = None, {}, None
            self._unsaid = True  # said with the next read: a layer may be going away under this call
            self.schedule()

    def _read(self) -> None:
        try:
            if getattr(self._dock, "_filtering_in_progress", False) is True:
                self._timer.start(500)
                return
            self._timer.setInterval(PAUSE)
            if self._unsaid:
                self._unsaid = False
                self._say()
            self._start()
        except RuntimeError:  # the dock or a layer went away
            pass
        except Exception:  # numbers are not worth a message: the filter does not need them
            logger.debug("The layers to filter were not counted", exc_info=True)

    def _start(self) -> None:
        layer = getattr(self._dock, "current_layer", None)
        cards = self._native.filtering
        wanted = None
        # Joined to EXPLORING, or under a panel of widgets in its place: the relation is in a band (``holder``)
        if cards is not None and cards.holder() is not None and isinstance(layer, QgsVectorLayer) \
                and not self._native.choice._covered():
            wanted = self._question(layer, cards)
        if wanted is None:
            changed = bool(self._found) or self._key is not None
            self._drop_read()
            self._key = self._asked = self._chosen_count = None
            self._found = {}
            self._clear_selections()
            if changed:
                self._say()
            return
        key, asked, source, targets, relation, way, choice = wanted
        if key == self._key:
            return
        self._key, self._asked = key, asked
        if self._done is not None and self._done != asked:
            self._done = None
        layers = [source] + targets
        snapshots, place = self._snapshots(source, targets, relation) if targets else ([], None)
        filtered = bool(source.subsetString())

        def count(task: Any, request: Any, read: Any) -> Optional[int]:
            request = QgsFeatureRequest(request).setLimit(reads.MOST_CHOSEN + 1)
            number_read = sum(1 for _feature in task.features(request, read))
            return number_read if number_read <= reads.MOST_CHOSEN else None

        def chosen(task: Any) -> Optional[Chosen]:
            if choice.all:
                return None
            if choice.ids is not None:
                # Counted among those shown as soon as the layer is filtered: a selection of the map, a favourite or
                # an « Add » may hold features its filter hides, whatever the lists read
                number_chosen = len(choice.ids)
                return Chosen(count(task, among(choice.ids), None) if filtered else number_chosen, number_chosen)
            kept = count(task, choice.request, None)
            return Chosen(kept, count(task, choice.request, choice.whole) if choice.whole is not None
                          else None if filtered else kept,
                          count(task, choice.without, None) if choice.without is not None else None)

        def compute(task: Any) -> Tuple[Dict[str, reads.Match], Optional[Chosen], str]:
            counted = None
            try:
                counted = chosen(task)
                if not snapshots:
                    return {}, counted, ""
                shapes = choice.shapes
                if shapes is None:
                    shapes = []
                    for feature in task.features(QgsFeatureRequest(choice.request), choice.read_from):
                        if len(shapes) >= reads.MOST_CHOSEN:
                            return {}, counted, ""
                        if feature.hasGeometry():
                            shapes.append(feature.geometry())
                to_metric, about = place(shapes, choice.all)
                return reads.match_all(task, shapes, snapshots, relation, to_metric), counted, about
            except Exception as error:  # an expression that cannot be read in a worker, a provider that failed
                logger.debug("The layers to filter were not counted: %s", error)
                return {}, counted, ""

        def deliver(read: Tuple[Dict[str, reads.Match], Optional[Chosen], str]) -> None:
            if self._key == key:
                self._answered = key
                self._found, self._chosen_count, self._about = read
                self._said_for = source.id(), way
                self._select()
                self._say()

        from ...adapters.qgis.async_query import submit_query
        submit_query(self, "_read_slot", source, _tr("Counting the features to filter…"), compute, deliver, self._loading,
                     layers)

    # --- what it reads ------------------------------------------------------------------------

    def _question(self, layer: Any, cards: Any) -> Optional[tuple]:
        """Everything the numbers depend on, read again at each look of the dock: nothing is opened nor copied here.
        None when there is nothing to count: nothing chosen, two sides combined in two ways, or a source read over the
        network. Without a layer to filter, or without a relation, the active layer alone is counted."""
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        targets, way = self._targets(), cards.way()
        self._watch(targets)
        if not way or not counts_cheaply(layer) or not layer.isValid() or layer.isModified():
            return None
        relation = cards.relation() if targets else None
        if relation is None:
            targets = []
        choice = self._chosen(layer, way)
        if choice is None or (choice.all and not targets):
            return None
        asked = (layer.id(), choice.key, relation or way, tuple(sorted(target.id() for target in targets)))
        key = (asked, self._states(targets), layer.source(), layer.featureCount())
        return key, asked, layer, targets, relation, way, choice

    def _states(self, targets: List[Any]) -> tuple:
        centroids = set(getattr(self._dock, TARGETS).centroid_layer_ids())
        return tuple((target.id(), target.source(), target.featureCount(), target.id() in centroids)
                     for target in targets)

    def _snapshots(self, layer: Any, targets: List[Any], relation: Any) -> Tuple[List[Any], Callable]:
        """``(what the worker reads of each target, place)``. ``place(shapes, all)``, called by the worker once the
        features chosen are read, sets where each target compares them, and returns their transform before their buffer
        (None: they stay in the CRS of ``layer``) and why their distance is approximate ("" when it is not)."""
        try:
            from ...filtermate_core.domain.filter_options import reads_rectangles_by_box
            from ...filtermate_core.domain.layer_facts import provider_key_of
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.filter_options import reads_rectangles_by_box
            from filtermate_core.domain.layer_facts import provider_key_of
        try:
            from ...core.geometry.crs_utils import approximate_ground, extent_of, is_metric_crs, metric_crs_for
        except ImportError:  # loaded outside the plugin package (unit tests)
            from core.geometry.crs_utils import approximate_ground, extent_of, is_metric_crs, metric_crs_for
        from ...adapters.qgis.result_notes import approximate_distance_text
        crs, context = layer.crs(), QgsProject.instance().transformContext()
        centroids = set(getattr(self._dock, TARGETS).centroid_layer_ids())
        snapshots, crs_of = [], {target.id(): target.crs() for target in targets}
        for target in targets:
            provider = provider_key_of(target)
            snapshots.append(reads.Target(
                target.id(), worker_source(QgsVectorLayerFeatureSource(target), target), self._unfiltered(target),
                None, target.id() in centroids, reads_rectangles_by_box(provider), provider == "postgres"))
        # What ``metric_crs_for`` asks of the layer, that is not for a worker
        extent, kind = None if is_metric_crs(crs) or not relation.distance else layer.extent(), layer.geometryType()
        whole = SimpleNamespace(extent=lambda: extent, geometryType=lambda: kind)

        def place(shapes: List[Any], every: bool) -> Tuple[Any, str]:
            # A distance around features in degrees or feet is drawn where the engines draw it (configure_metric_crs):
            # the UTM zone of the source layer, or of the features chosen in a wide one. EPSG:3857 said 73 features of
            # a layer where Filter kept 105 (La Valette, 150 m).
            drawn_in, metric, about = crs, None, ""
            if relation.distance:
                chosen = metric_crs_for(crs, whole, None if every else shapes, relation.distance)
                if chosen is not None and chosen.isValid():
                    drawn_in, metric = chosen, QgsCoordinateTransform(crs, chosen, context)
                ground = approximate_ground(drawn_in, extent_of(shapes), crs)
                about = approximate_distance_text(drawn_in, ground) if ground is not None else ""
            for snapshot in snapshots:
                if crs_of[snapshot.layer_id] != drawn_in:
                    snapshot.to_target = QgsCoordinateTransform(drawn_in, crs_of[snapshot.layer_id], context)
            return metric, about
        return snapshots, place

    def _unfiltered(self, layer: Any) -> Any:
        """``layer`` read without its filter; None when it has none, or cannot be opened twice (the engines read it
        through its filter too). Opened once for each filter it gets; a memory layer at each look: its source says
        nothing of its features, and they are handed over, not read."""
        from ...adapters.backends.source_refusal import unfiltered_copy
        try:
            from ...filtermate_core.domain.layer_facts import provider_key_of
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.layer_facts import provider_key_of
        if not layer.subsetString():
            self._bare.pop(layer.id(), None)
            return None
        known = self._bare.get(layer.id()) if provider_key_of(layer) != "memory" else None
        if known is None or known[0] != layer.source():
            copy = unfiltered_copy(layer)
            known = self._bare[layer.id()] = (
                layer.source(), worker_source(QgsVectorLayerFeatureSource(copy), copy) if copy is not None else None)
        return known[1]

    def _targets(self) -> List[Any]:
        """The vector layers checked in FILTERING, its key on, that are read without the network. Not one being
        edited: the engines read what is saved."""
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not getattr(self._dock, TARGETS_KEY).isChecked():
            return []
        project = QgsProject.instance()
        layers = [project.mapLayer(layer_id) for layer_id in self._dock.get_layers_to_filter()]
        return [layer for layer in layers if isinstance(layer, QgsVectorLayer) and layer.isValid()
                and layer.isSpatial() and counts_cheaply(layer) and not layer.isModified()]

    def _chosen(self, layer: Any, way: str) -> Optional[Choice]:
        group = getattr(self._dock, "current_exploring_groupbox", "") or ""
        if group == "custom_selection":
            widget = self._dock.widgets["EXPLORING"]["CUSTOM_SELECTION_EXPRESSION"]["WIDGET"]
            text = (widget.expression() or "").strip()
            try:
                from ...filtermate_core.domain.expression_kind import is_filter_expression
            except ImportError:  # loaded outside the plugin package (unit tests)
                from filtermate_core.domain.expression_kind import is_filter_expression
            if is_filter_expression(text):
                request = reads.read_request(layer, text)
                if request is None:
                    return None
                whole, everywhere = self._unfiltered(layer), choice_layer(self._dock, layer) is not layer
                if layer.subsetString() and (not self._of_the_source(layer, text) or everywhere and whole is None):
                    # The layer read without its filter is its bare source: neither its joins nor its virtual fields.
                    return None
                # The features that filter the other layers are read where the dock reads them: in the whole layer
                # for « Add », and « Replace » while each choice filters (``WholeChoices.of``); else what is shown.
                return Choice(("custom", text, everywhere), request=request, whole=whole,
                              read_from=whole if everywhere else None,
                              without=reads.read_request(layer, f"NOT ({closable(text)})"))
        else:
            if group == "multiple_selection" and self._uncounted(layer):
                return None
            features, _expression = self._dock.get_current_features()
            features = [feature for feature in features if hasattr(feature, "geometry")]
            shapes = [feature.geometry() for feature in features if feature.hasGeometry()]
            if len(features) > reads.MOST_CHOSEN:
                return None
            if shapes:
                ids = sorted(feature.id() for feature in features)
                return Choice((group, tuple(ids)), shapes, ids=ids)
            # One or Several with nothing chosen: Filter stops (« No valid selection », FilteringOrchestrator), it does
            # not take the whole layer; the numbers say nothing either.
            return None
        if not 0 <= layer.featureCount() <= reads.MOST_CHOSEN or layer.selectedFeatureCount():
            return None  # the engines take what is selected in QGIS first
        if self._native.under_panel():
            return None  # what the panel above FILTERING chooses is the source: nothing chosen, nothing to say
        # Expression empty, or a field alone: Filter reads every feature of the source layer (skip_source_filter)
        return Choice(("whole",), request=QgsFeatureRequest().setNoAttributes(), all=True)

    def _uncounted(self, layer: Any) -> bool:
        """Whether « Several » holds more features than the numbers are said of: they are not read whole to learn it, 0.6 s
        for the 75,000 of a click in a chart (2026-12-28). Or many of which none is shown, or is still to be told which:
        asked again as they come. The few that are shown of many are kept as the dock reads them."""
        several = self._dock.widgets["EXPLORING"]["MULTIPLE_SELECTION_FEATURES"]["WIDGET"]
        if several.awaitsTicks():
            return True
        keys = several.getCheckedFeatureIds()
        if len(keys) <= reads.MOST_CHOSEN:
            return False
        if several.showsTicks():
            return True
        from ...adapters.native_filter.choice import features_let_through
        read_from, infos = choice_layer(self._dock, layer), self._dock.PROJECT_LAYERS[layer.id()]["infos"]
        asked = layer.id(), layer.source(), layer.subsetString(), read_from is layer, keys
        if self._many is None or self._many[0] != asked or layer.isModified():
            # Its filter hides the others
            expression, shown = features_let_through(read_from, infos, keys, at_most=reads.MOST_CHOSEN)
            if shown:
                self._dock._exploring_cache.put(layer.id(), "multiple_selection", shown, expression)
            self._many = asked, not shown
        return self._many[1]

    @staticmethod
    def _of_the_source(layer: Any, text: str) -> bool:
        """Whether every field ``text`` reads is one of the source of ``layer``: not a join, not a virtual field."""
        fields, names = layer.fields(), QgsExpression(text).referencedColumns()
        if QgsFeatureRequest.ALL_ATTRIBUTES in names:
            return False
        origins = [fields.fieldOrigin(fields.lookupField(name)) for name in names if fields.lookupField(name) >= 0]
        return all(int(getattr(origin, "value", origin)) == 1 for origin in origins)  # OriginProvider

    def _watch(self, targets: List[Any]) -> None:
        """A filter set or taken off a target."""
        for target in targets:
            if target.id() not in self._watched:
                self._watched[target.id()] = True
                target.subsetStringChanged.connect(self._filtered)

    def _filtered(self) -> None:
        target = self.sender()
        try:
            self._done = self._asked if target is None or target.subsetString() else None
        except RuntimeError:
            return
        self._clear_selections()
        self.schedule()

    def forget_layers(self, layer_ids: Any = None) -> None:
        """The layers ``layer_ids`` leave the project (still in it when QGIS says so), and those no longer there."""
        def gone(layer_id: str) -> bool:
            return layer_id in (layer_ids or ()) or QgsProject.instance().mapLayer(layer_id) is None

        self._watched = {layer_id: True for layer_id in self._watched if not gone(layer_id)}
        self._native.shown.forget_layers(layer_ids)
        for kept in (self._ours, self._bare):
            for layer_id in [layer_id for layer_id in kept if gone(layer_id)]:
                del kept[layer_id]

    # --- on the map ---------------------------------------------------------------------------

    def _selects(self) -> bool:
        return self._follows_choice() and (self._done is None or self._done != self._asked)

    def _follows_choice(self) -> bool:
        """« Select » is on, and the choice of EXPLORING is the one of the user (``NativeDuo.selects``)."""
        button = getattr(self._dock, SELECT, None)
        return button is not None and button.isChecked() and self._native.selects()

    def _select(self) -> None:
        wanted = {layer_id: frozenset(match.ids) for layer_id, match in self._found.items()
                  if match.ids and len(match.ids) <= MOST_SELECTED} if self._selects() else {}
        for layer_id in [layer_id for layer_id in self._ours if layer_id not in wanted]:
            self._clear_selection(layer_id)
        for layer_id, ids in wanted.items():
            layer = QgsProject.instance().mapLayer(layer_id)
            if layer is None:
                continue
            now = frozenset(layer.selectedFeatureIds())
            if now and now != self._ours.get(layer_id):
                continue  # selected by the user: not ours to change
            self._ours[layer_id] = ids
            if now != ids:
                layer.selectByIds(list(ids))

    def _clear_selection(self, layer_id: str) -> None:
        ids, layer = self._ours.pop(layer_id, None), QgsProject.instance().mapLayer(layer_id)
        if layer is not None and ids and frozenset(layer.selectedFeatureIds()) == ids:
            layer.removeSelection()

    def _clear_selections(self) -> None:
        for layer_id in list(self._ours):
            self._clear_selection(layer_id)

    def follow_select(self) -> None:
        """« Select » clicked, or a choice made here or elsewhere: what it designates is selected, or not any more. A
        selection the user took off since is not made again."""
        on = self._follows_choice()
        if on != self._selecting:
            self._selecting = on
            self._select()

    # --- what it says -------------------------------------------------------------------------

    def _say(self) -> None:
        if self.on_figures is not None:
            self.on_figures()

    def pending(self) -> bool:
        """The choice waits for Filter."""
        return self._key is not None and self._done != self._asked

    def _why(self, layer: Any, word: Optional[str] = None) -> str:
        """Why the numbers found for ``layer`` are not exact, the choice combined with its filter by ``word`` (the one
        chosen when not given): the distance of the question, and, but for « Replace », what was noted of the features
        the layer shows now."""
        from ...adapters.qgis.result_notes import result_note
        word = word or self._said_for[1]
        kept = "" if word == reads.REPLACE else result_note(layer)
        return "\n".join(dict.fromkeys(line for why in (self._about, kept) for line in why.split("\n") if line))

    def reasons(self) -> Dict[str, str]:
        """``{layer id: why its number is not exact}``, of the layers ``figures`` and ``total`` say « ≈ » of. A count
        PostgreSQL estimates has none."""
        from ...adapters.qgis.result_notes import result_note
        combo = getattr(self._dock, TARGETS)
        said = {}
        for layer_id in [combo._item_layer_id(item) or "" for item in combo._items()]:
            layer, match = QgsProject.instance().mapLayer(layer_id), self._found.get(layer_id)
            if isinstance(layer, QgsVectorLayer):
                waits = self.pending() and match is not None and match.count is not None
                said[layer_id] = self._why(layer) if waits else result_note(layer)
        return {layer_id: why for layer_id, why in said.items() if why}

    def why(self) -> str:
        """Those of the layers the total counts, each once: under the mouse on the band."""
        return "\n".join(dict.fromkeys(why for layer_id, why in self.reasons().items() if layer_id in self._found))

    def figures(self) -> Dict[str, str]:
        """What the list of the layers to filter says at the right of each vector layer."""
        from ...adapters.qgis.feature_count import Approximate
        combo = getattr(self._dock, TARGETS)
        said, others = {}, []
        for item in combo._items():
            layer = QgsProject.instance().mapLayer(combo._item_layer_id(item) or "")
            if not isinstance(layer, QgsVectorLayer):
                continue
            match = self._found.get(layer.id())
            if self.pending() and match is not None and match.count is not None:
                count = Approximate(match.count) if self._why(layer) else match.count
                said[layer.id()] = _tr("{count} matching").format(count=number(count))
            else:
                others.append(layer)
        for layer_id, count in self._native.shown.of(others).items():
            said[layer_id] = _tr("{count} shown").format(count=number(count)) if count is not None else ""
        return said

    def total(self, kept: Optional[bool] = None) -> str:
        """« 33 matching » (what Filter keeps, adds or takes away), for all the layers to filter, then « 33 kept » once
        they are filtered by it (the verbs of the band of the panels, 18/12/2026); "" while one of them has no number.
        Not « chosen »: the band says the features chosen next to it. ``kept``: the band knows the layers hold the
        filter of the choice (``NativeDuo.state``); None: while the choice waits, as the numbers read it."""
        if self._key is None or not self._found:
            return ""
        counts = [match.count for match in self._found.values()]
        layers = [QgsProject.instance().mapLayer(layer_id) for layer_id in self._found]
        layers = [layer for layer in layers if layer is not None]
        from ...adapters.qgis.feature_count import Approximate, Estimate
        if (self.pending() if kept is None else not kept):
            if None in counts:
                return ""
            matching = Approximate(sum(counts)) if any(map(self._why, layers)) else sum(counts)
            return _tr("{count} matching").format(count=number(matching))
        shown = list(self._native.shown.of(layers).values())
        if not shown or None in shown:
            return ""
        kept = sum(shown)  # an estimate of one of them makes the sum an estimate
        return _tr("{count} kept").format(count=number(Estimate(kept) if any(
            isinstance(count, Estimate) for count in shown) else kept))

    def none(self) -> bool:
        """The choice waits for Filter and keeps nothing in the layers to filter: each of them counted, none matching.
        Filter would leave them empty (seen on 20/12/2026: points chosen, buildings and roads to filter, at 0 m)."""
        if self._key is None or self._answered != self._key or not self._found or not self.pending():
            return False  # the numbers of a choice of before answer nothing of this one
        counts = [match.count for match in self._found.values()]
        return None not in counts and sum(counts) == 0

    def outcomes(self) -> Dict[str, List[Tuple[str, int, int]]]:
        """``{word: [(name of a layer, the features it shows, those it would show)]}``, the active layer first.

        The word chosen, and the others when they would filter by the same features: « Refine » and « Exclude » look for
        an expression, or for features the filter hides, in what is shown only."""
        if self._key is None or self._answered != self._key or self._said_for is None:
            return {}
        from ...adapters.qgis.feature_count import Approximate
        project = QgsProject.instance()
        source, way = project.mapLayer(self._said_for[0]), self._said_for[1]
        targets = [project.mapLayer(layer_id) for layer_id in self._found]
        if source is None or None in targets or self._key[2] != source.source() \
                or {state[:2] for state in self._key[1]} != {(target.id(), target.source()) for target in targets}:
            return {}  # a layer changed: the numbers are being read again
        counted = self._chosen_count
        numbers = [] if counted is None else [(source, counted.kept, counted.everywhere, counted.rest)]
        for target in targets:
            match = self._found[target.id()]
            numbers.append((target, None if match.ids is None else len(match.ids), match.everywhere, None))
        same = counted is None or (counted.kept is not None and counted.kept == counted.everywhere)
        shown = self._native.shown.of([layer for layer, *_numbers in numbers])
        said: Dict[str, List[Tuple[str, int, int]]] = {}
        for word in reads.WAYS if same else (way,):
            for layer, kept, everywhere, rest in numbers:
                before = shown.get(layer.id())
                after = reads.left(word, before, kept, everywhere, bool(layer.subsetString()), rest)
                if before is not None and after is not None:
                    if layer is not source and self._why(layer, word):
                        after = Approximate(after)
                    said.setdefault(word, []).append((layer.name(), before, after))
        return said
