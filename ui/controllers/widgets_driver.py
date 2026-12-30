"""Read widget values for independent hosts, with one subscription per QGIS layer.

Hosts (the custom panels, ``ui/widgets/module_tab.py``) expose host_id/widgets/in_view and set_widgets, set_error,
set_value, set_bars; they own their edits and apply them through their own Filter action. A host with set_colors
is also told the colours the map draws the values of its charts and lists with (adapters/modules/symbology.py).
"""
import logging
import time
from contextlib import nullcontext
from copy import deepcopy
from functools import partial

from qgis.core import QgsFeatureRequest, QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer, pyqtSignal

from ...adapters.agent import agent_widgets
from ...adapters.modules import layer_filter
from ...adapters.modules.facets import evaluated_in, variables_of
from ...adapters.modules.long_reads import (
    Late, Unread, Waits, apart, count_filtered, file_count, filtered_file, geopackage, is_long, read_in, to_read,
)
from ...adapters.qgis.async_query import _watcher
from ...adapters.qgis.point_cloud_capability import is_point_cloud_layer, is_raster_layer
from ...core.agent.widgets import (
    CHART, RANGE, STAT, VALUES, range_counts, range_edges, range_reading_holds, unknown_bins, wide_open,
)
from ...core.modules import choosers, facet_rows, kinds, map_zone, raster_filter
from ...core.modules.clicked_object import CLICKED_OBJECT
from ...core.modules.ready_duos import MOST_PICKED
from ...core.modules.similar_objects import SIMILAR_OBJECTS
from ...core.modules.cloud_cut import CLOUD_CUT, WIDTH
from ...core.modules.widget_types import COMPARE, EXTENT, PER, SELECTION, SHARE, SUMMARY, ZONE_VALUES
from ..widgets.row_controls import number_text

logger = logging.getLogger("FilterMate.widgets")


def install_widgets_driver(dock):
    """Install once per dock: the custom panels share it, with AGENT turned off too."""
    driver = getattr(dock, "_fm_widgets_driver", None)
    if driver is None:
        driver = WidgetsDriver(dock)
        dock._fm_widgets_driver = driver
    return driver


def is_web_service(layer) -> bool:
    """Whether ``layer`` is served by a web service: a list does not search it (its panels do not read it)."""
    try:
        from ...filtermate_core.domain.source_capability import classify_layer
        return bool(classify_layer(layer).is_remote_service)
    except Exception:  # nosec B110 - a layer the capabilities do not know: not a web service
        return False


# Features of a selection read at once in a long layer: 0.2 s for a panel of four widgets, each of which reads them
MOST_SELECTED_AT_ONCE = 10_000
# Those of a selection asked for by their ids, in a layer that holds ten times as many; else it is read whole: asked for one
# by one, as many features take twice as long, and the text that names them is made on the thread of the interface
MOST_BY_ID = 50_000
PUT_OFF = 4  # an edit puts the figures off until the edits pause, for as many times the wait between two refreshes at most


class Ahead:
    """What has a long layer read for a widget that reads it by itself, for ``agent_widgets``: ``ahead(request, gather)``
    raises ``Waits`` until it is read, and gives what was read before the last edits meanwhile.

    Args:
        key: What the widget reads.
        state: The changes of the layer it is read with.
        made_of: ``facets.variables_of`` what the widget reads: None is read on the thread of the interface, a part at a
            time, else a task does.
        chosen: The ids of the features selected, for a widget that reads them alone, out of the layer read whole; None:
            they are asked for.
    """

    def __init__(self, reads, layer, key, state, made_of, chosen=None):
        self._reads, self._layer, self._key, self._state = reads, layer, key, state
        self.made_of, self.chosen, self.behind = made_of, chosen, False

    def __call__(self, request, gather):
        file, here = geopackage(self._layer), self.made_of is None
        try:
            return self._reads.read(self._key, self._layer, (
                lambda read: gather.steps(read.features(QgsFeatureRequest(request)))) if here else (
                lambda task: read_in(task, QgsFeatureRequest(request), gather, file)), state=self._state, in_slices=here)
        except Late as late:
            self.behind = True
            return late.found

    def context(self, fields):
        return evaluated_in(self._layer, self.made_of)(fields)


class WidgetsDriver(QObject):
    layer_changed = pyqtSignal(str)
    user_selected = pyqtSignal(str)  # the id of a layer whose selection no choice of a host made
    worked = pyqtSignal(str, str)  # (host id, layer id): the user clicked in a chart of a host
    chosen = pyqtSignal(str, str)  # (host id, layer id): the choices of a host select features there
    cut_moved = pyqtSignal()  # the section of a cloud is read at another place: its line on the map follows
    # dataChanged also fires on subset changes: it must not invalidate wide-open range readings.
    CHANGES = ("featureAdded", "featuresDeleted", "attributeValueChanged", "afterRollBack", "afterCommitChanges",
               "dataSourceChanged")
    # These can change a statistic without editing a stored attribute (reloads, virtual fields, field renames).
    # dataChanged also fires on subset changes; keep it separate from the wide-open range readings.
    SUMMARY_CHANGES = ("dataChanged", "updatedFields", "geometryChanged", "crsChanged")
    # The symbols of a layer changed (its renderer, a symbol, a category unticked in the legend): the colours its
    # charts and lists take from the map are read again (``refresh_colors``); no figure is.
    STYLE_CHANGES = ("rendererChanged", "styleChanged")

    def __init__(self, dock):
        super().__init__(dock)
        self._dock = dock
        self._hosts, self._host_slots = {}, {}
        self._layers, self._layer_slots, self._layer_changes = {}, {}, {}
        self._statistics = {}  # id of a point cloud -> StatisticsWatch: its classes and points once QGIS read them
        self._readings, self._opened = {}, {}
        self._summaries, self._summary_changes = {}, {}
        # (layer id, field or expression) -> (what the colours were read under, {value: (colour, filter read)}):
        # the colour the map gives each value (``_value_colors``), kept until the symbols or the data change.
        self._colors, self._style_changes = {}, {}
        # (host id, row id) -> the bars a chart shows: what a change of symbols colours again, without a read.
        self._bars_shown = {}
        # Changes of the data of a layer that leave its filter as it is (a reload, its fields): dataChanged also comes
        # with a new filter, before subsetStringChanged, and is not counted then (``_on_data_changed``).
        self._data_changes, self._data_subsets = {}, {}
        self._selection_summaries, self._selection_changes = {}, {}
        self._ids_kept = {}  # layer id -> the ids of what is selected in it, until that changes: ``_ahead``
        self._last_selected, self._selecting, self._selection_writes = {}, {}, {}
        # layer id -> the filter it held when a host selected there; the layers where that selection lived through a
        # new filter (``_on_selection_changed``): QGIS empties a selection with each new filter, and no one chose then
        self._under, self._through = {}, set()
        self.claims = None  # layer id -> the host the user is choosing for on the map, None for none (PanelActions)
        self.facets = None  # what the choices of the panels leave (PanelFacets); None: each widget reads its layer
        self._epochs, self._epoch = {}, 0  # layer id -> when it was first seen here: an id may come back, reloaded
        self.shares = lambda host_id: False  # a panel: what is chosen in one counts in all of them
        self._mates = {}  # host id -> the host it makes a duo with: their choices select together (``set_mates``)
        self._waiting = set()
        self._loading = set()  # the hosts that show their last figures while a task reads their layers (``loads``)
        self._owed = {}  # (host id, layer id) -> what a choice made meanwhile selects, done once they are read
        self._others_owed = False  # the same, of ``_select_others``
        self._at_once = False  # whether they are read on this thread (``select_now``)
        self._counted = {}  # layer id -> (its filter, how many features reading it goes through): ``_ahead``
        self._behind = False  # whether what a widget is about to show was read before the last edits of its layer
        self._all_changes = 0  # those of all the layers (``changes``)
        self._put_off = 0.0  # when the figures were first asked for since they were last read (``_edited``)
        self._quiet = False  # a selection written for no panel in particular: none follows it (``_select_others``)
        self._closed = False
        self._stat_timer = QTimer(self)
        self._stat_timer.setSingleShot(True)
        self._stat_timer.setInterval(300)
        self._stat_timer.timeout.connect(self.refresh_stats)
        self._color_timer = QTimer(self)
        self._color_timer.setSingleShot(True)
        self._color_timer.setInterval(300)
        self._color_timer.timeout.connect(self.refresh_colors)
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(150)
        self._selection_timer.timeout.connect(self.refresh_stats)
        self._rasters = self._pointer = self._cuts = None
        self._cut_lines = {}  # (host id, row id) -> (the line of its section, the id of its cloud, half its width)
        self._pictures = {}  # what makes the picture of a clicked object (``raster_object.picture_key``) -> the picture
        self._drawing = {}  # the same, for a picture being drawn -> its job (kept until it is done)
        self._cancelled = []  # the jobs of another project, kept until they end
        self._last_pictures = {}  # (layer id, object) -> its last picture, shown while it is drawn again
        self._pictures_seen = set()  # the keys of the pictures the last turn showed: not let go
        self._picture_round = 0  # pictures asked for another project are not kept
        self._others_timer = QTimer(self)
        self._others_timer.setSingleShot(True)
        self._others_timer.setInterval(0)
        self._others_timer.timeout.connect(self._select_others)
        iface = getattr(dock, "iface", None)
        self._canvas = iface.mapCanvas() if iface is not None else None
        self._canvas_slots = []
        self._uses_extent = False
        current_layer_changed = getattr(iface, "currentLayerChanged", None)
        if current_layer_changed is not None:
            current_layer_changed.connect(self._layers_changed)
            self._canvas_slots.append((iface, "currentLayerChanged", self._layers_changed))
        if self._canvas is not None:
            for name in ("extentsChanged", "destinationCrsChanged", "transformContextChanged"):
                signal = getattr(self._canvas, name, None)
                if signal is not None:
                    signal.connect(self._on_extent_changed)
                    self._canvas_slots.append((self._canvas, name, self._on_extent_changed))
        self._project = QgsProject.instance()
        self._project_slots = []
        for name, slot in (("cleared", self._project_reset), ("readProject", self._project_reset),
                           ("layersAdded", self._layers_changed), ("layersRemoved", self._layers_changed)):
            signal = getattr(self._project, name)
            signal.connect(slot)
            self._project_slots.append((self._project, name, slot))
        self._dock_connections = []
        if getattr(dock, "destroyed", None) is not None:
            dock.destroyed.connect(self.teardown)
            self._dock_connections.append((dock, "destroyed", self.teardown))

    @staticmethod
    def _disconnect(connections):
        for owner, name, slot in connections:
            try:
                # Reacquire through the owner: a cached pyqtBoundSignal.disconnect on a deleted QGIS layer can
                # segfault, while getattr on its sip wrapper safely raises RuntimeError.
                getattr(owner, name).disconnect(slot)
            except (RuntimeError, TypeError):
                pass  # the owner may already have been deleted

    def _rows(self, host):
        try:
            return host.widgets()
        except Exception:
            logger.debug("Widgets not read for %s", host.host_id(), exc_info=True)
            return []

    def add_host(self, host):
        if self._closed:
            return
        host_id = host.host_id()
        self.remove_host(host_id)
        self._hosts[host_id] = host
        connections = self._host_slots[host_id] = []
        signal = getattr(host, "picks_changed", None)
        if signal is not None:
            def slot(row_id):
                self._picks_changed(host_id, row_id)
            signal.connect(slot)
            connections.append((host, "picks_changed", slot))
        signal = getattr(host, "destroyed", None)
        if signal is not None:
            def host_destroyed(*_args):
                self.remove_host(host_id, host)
            signal.connect(host_destroyed)
            connections.append((host, "destroyed", host_destroyed))
        self.refresh(host_id)

    def set_mates(self, mates):
        """The hosts that share their choices, ``{host id: host id}`` both ways: the two panels of a duo."""
        self._mates = dict(mates)

    def stamp(self, layer_id):
        """What tells two states of the data of a layer apart, whatever filters it."""
        return (self._epochs.get(layer_id, 0), self._layer_changes.get(layer_id, 0),
                self._data_changes.get(layer_id, 0))

    def changes(self, layer_id):
        """How many changes a layer told of: its data, its filter, its geometries; "": how many all of them did."""
        return self._summary_changes.get(layer_id, 0) if layer_id else self._all_changes

    def _together(self, host_id):
        """``host_id``, the host it makes a duo with, then the others that share their choices with it."""
        others = [name for name in self._hosts if self.shares(name)] if self.shares(host_id) else []
        return [name for name in dict.fromkeys((host_id, self._mates.get(host_id), *others)) if name in self._hosts]

    def _picks_changed(self, host_id, row_id):
        """A bar was clicked in a chart of a host: its choices select on the layer of the chart."""
        host = None if self._closed else self._hosts.get(host_id)
        if host is None:
            return
        row = next((row for row in self._rows(host) if row.get("id") == row_id and row.get("kind") == CHART), None)
        if row is not None:
            layer_id = row.get("layer_id")

            def select(late):
                self._free(host_id, layer_id)
                self._select_choices(host_id, agent_widgets.widget_layer(row), layer_id, own=late)
                self.worked.emit(host_id, layer_id or "")
            self._once_read(host_id, layer_id, select)

    def _once_read(self, host_id, layer_id, select, late=False):
        """``select`` what a choice of a host on ``layer_id`` leaves: now, or once the long layers it is read with are
        (``late``, ``_select_owed``); the last choice made there alone."""
        self._owed.pop((host_id, layer_id), None)
        try:
            select(late)
        except Waits:
            self._owed[host_id, layer_id] = select

    def _select_owed(self):
        """The choices made while their layers were being read are selected, on the layers as they are now."""
        owed, self._owed = self._owed, {}
        for (host_id, layer_id), select in owed.items():
            if host_id in self._hosts and layer_id in self._layers:
                self._once_read(host_id, layer_id, select, late=True)

    def select_now(self):
        """Filter of FILTERING is clicked: what was chosen while a task reads its layers is read at once, and selected.
        Filter started from the choice of before until the task was over."""
        if self._owed and not self._closed:
            self._at_once = True
            try:
                self._select_owed()
            finally:
                self._at_once = False

    def _left_by(self, host_id, shown=False):
        """What the choices of the panels leave (``PanelFacets.of``), None without them; ``Waits`` while a task reads
        their long layers. ``shown``: to show it, as it was before their last edits meanwhile (``Reading.behind``)."""
        if self.facets is None:
            return None
        with self._in_tasks(shown):
            return self.facets.of(host_id)

    def _in_tasks(self, shown=False):
        return nullcontext() if self._at_once else getattr(self.facets, "in_tasks", nullcontext)(shown)

    def read_over(self):
        """A task that read a long layer of the panels is over: what waited for it is done, in the next turn."""
        if not self._closed:
            self._selection_timer.start(0)

    def owes(self, host_id):
        """Whether what a host chose waits for its layers to be read: nothing is selected for it yet."""
        return any(owed_to == host_id for owed_to, _layer_id in self._owed)

    def loads(self, host_id):
        """Whether a task reads the layers of a host: it shows the figures of before meanwhile."""
        return host_id in self._loading

    def _free(self, host_id, layer_id):
        """The choice of a host changes on ``layer_id``, while a layer holds the filter Filter of FILTERING made from
        its choice of before (``NativeDuo.made_by``): that filter is taken back first, in one step of Undo, so that
        what is chosen now is selected, and filtered in its turn (decided by the user on 20/12/2026: the chart keeps
        all its bars after Filter, to choose another one without unfiltering).

        The filter of that layer, or of one the choice leads to by a link (a table of visits, the places a list of
        districts keeps), with the layers Filter filtered with it: not the one made from a choice on another layer
        of the panel, which still holds (review of 20/12/2026). The panels that choose with the host count as it.
        Nothing is taken back while the host still chooses what the filter was made from (a widget folded, a field
        changed: nothing new is chosen), nor when choices were only taken back (the cross of a criterion in the
        band, a bar clicked again, a range set back to the whole field), whatever the other widgets still choose:
        a choice taken back leaves its filter, as before the panel kept its bars (« its cross takes the choice back,
        the filter stays », ``check_choice_follow``; ``NativeDuo.chosen_anew``). The panel then reads its layer as
        it is filtered, and « Unfilter » of the band gives its features back.

        The layers lose their filter and QGIS their selection: neither is a choice taken back by the user, the
        charts of the host keep theirs (``_on_subset_changed``, ``_on_selection_changed``). A layer whose filter was
        not given back keeps what was known of its selection."""
        native = getattr(self._dock, "_fm_native", None)
        made_by, anew, taken_back, give_back = (getattr(native, name, None) for name in (
            "made_by", "chosen_anew", "taken_back", "give_back"))
        if self._closed or not layer_id or not all(map(callable, (made_by, anew, taken_back, give_back))):
            return
        try:
            hosts = self._together(host_id) or [host_id]
            made = made_by(hosts)
            if not isinstance(made, dict) or not made:
                return
            joined = getattr(self._left_by(host_id), "joined", None)
            sources = [source for source in made
                       if (source == layer_id or (callable(joined) and joined(layer_id, source)))
                       and anew(source) is True]
            back = taken_back(hosts, sources) if sources else {}
            if not isinstance(back, dict) or not back:
                return
        except Waits:
            raise  # nothing is taken back yet
        except Exception:  # noqa: BLE001 - a dock half made: the choice is selected as it can be
            logger.debug("What Filter left under a panel was not read", exc_info=True)
            return
        known = {}
        for name in back:
            token, layer = dict(host=host_id, ids=None), self._layers.get(name)
            known[name] = (token, self._selecting.get(name), self._last_selected.get(name), self._under.get(name),
                           name in self._through, self._subset_of(layer) if layer is not None else None)
            self._forget_selected(name)
            self._selecting[name] = token
        done = ()
        try:
            done = tuple(give_back(back) or ())
        except Exception:  # noqa: BLE001 - the layers keep their filter: the choice waits under it
            logger.warning("The filter of the choice of before was not taken back", exc_info=True)
        finally:
            for name, (token, previous, last, under, through, subset) in known.items():
                if self._selecting.get(name) is token:
                    if previous is None:
                        self._selecting.pop(name, None)
                    else:
                        self._selecting[name] = previous
                layer = self._layers.get(name)
                if name not in done and last is not None and name not in self._last_selected \
                        and (layer is None or self._subset_of(layer) == subset):
                    # Refused (FilterMate busy, FILTERING being rearranged), its filter as it was: its selection is
                    # still the one known
                    self._last_selected[name] = last
                    if under is not None:
                        self._under[name] = under
                    if through:
                        self._through.add(name)
        if done:
            self.reselect()  # what the other panels still wait for on the layers given back is selected again

    def select_waiting(self, host_id, layer, quiet=False):
        """A list, a range or a zone of a host changed, and waits for its Filter: what it asks of ``layer`` selects
        there. With nothing asked, only a selection made by the panels is taken back, never that of the user. The
        points of a cloud, the pixels of a raster are not selected: their choices wait for Filter without a word on
        the map.

        Args:
            quiet: Nobody chose just now (the choices wait again after an operation): no panel follows the choice.
        """
        if not self._closed and layer is not None and host_id in self._hosts and layer_filter.has_features(layer):
            layer_id, still = layer.id(), self._quiet or quiet

            def select(_late):
                was, self._quiet = self._quiet, still
                try:
                    if not quiet:
                        self._free(host_id, layer_id)
                    # One put back under the same id meanwhile is another layer
                    self._select_choices(host_id, self._layers.get(layer_id, layer), layer_id, own=True)
                finally:
                    self._quiet = was
            self._once_read(host_id, layer_id, select)

    def _select_choices(self, host_id, layer, layer_id, own=False):
        """Cross what a host and its mate choose on a layer, and write only the QGIS selection of that layer: the bars
        their charts show, and what their lists, ranges and spatial filters ask and no Filter has applied yet.

        Args:
            own: Leave the layer alone when nothing is chosen and its selection is not one of theirs.
        """
        from ...adapters.modules import chart_selection
        from ...core.modules.chart_picks import selection_expression
        if self.facets is not None:
            self.facets.turn()
            reading = self._left_by(host_id)
            self._count_first(layer, *map(self._layers.get, getattr(reading, "layers", ())))
            if reading is not None:
                # The figures follow the choice, whether it selects something new or not
                self._selection_timer.start(150)
                if reading.covers(layer_id):
                    self._select_left(host_id, reading, layer_id, own)
                    # A panel that is not counted there waits on this layer: its expressions are crossed below
                    if not self._too_many(layer) and layer_id not in getattr(reading, "apart", ()):
                        return
        try:
            chosen, charts, asked, pointed = [], [], [], []
            for name in self._together(host_id):
                host = self._hosts[name]
                picks = host.picks()
                for row in self._rows(host):
                    if row.get("kind") != CHART or row.get("layer_id") != layer_id or row["id"] not in picks:
                        continue
                    if picks[row["id"]] == row.get("applied_pick") and agent_widgets.filters_now(row):
                        continue  # the layer holds it: it would select everything left there
                    chosen.append(row)
                    charts.append((f"({row['data_expression']})" if row.get("data_expression")
                                   else chart_selection.quote_field(row["field"]), picks[row["id"]]))
                waiting = getattr(host, "waiting", None)
                if callable(waiting) and layer is not None:
                    asked += waiting(layer)
                    pointed += waiting(layer, pointed=True)
            if not asked and not charts:
                asked = pointed
            if asked and self._too_many(layer):
                asked = []  # the bars clicked select alone, as before; without any, no selection of other choices stays
            expression = " AND ".join(part for part in (
                selection_expression(charts, lambda expression: expression, chart_selection.quote_value),
                *(f"({condition})" for condition in asked)) if part)
            if not expression and own and not self._selected_by(layer, self._together(host_id)):
                return
            select = chart_selection.select
            if expression and any(row.get("scope") == EXTENT for row in chosen):
                extent = agent_widgets.canvas_extent(layer, self._canvas)
                if extent is None:
                    return

                select = partial(select, extent=extent)
            self._select_chart(layer, expression, host_id, select)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            logger.debug("Choices could not be selected", exc_info=True)

    def _select_left(self, host_id, reading, chosen_in, own=False, skip=()):
        """Select what the choices that wait for Filter leave, in each layer read with those of ``host_id``: the places
        chosen, and the visits of those places.

        Args:
            chosen_in: The layer of the widget just used: what it asks takes the place of any selection there. In the
                others, one made by hand stays.
            own: Without a choice left in ``chosen_in``, its selection goes only when the panels made it.
            skip: The layers left as they are.
        """
        from ...adapters.modules import chart_selection
        apart = getattr(reading, "apart", ())  # what is selected there belongs to a panel this reading does not count
        for layer_id in reading.layers:
            layer = self._layers.get(layer_id)
            if layer is None or layer_id in skip or layer_id in apart or self._too_many(layer):
                continue
            try:
                ids = reading.chosen(layer_id)
                ours = self._selected_by(layer, self._together(host_id))
                if ours and ids == self._last_selected[layer_id][1]:
                    continue
                if not ours and (layer_id != chosen_in and (ids is None or layer.selectedFeatureCount())
                                 or ids is None and own):
                    continue
                ids = ids or frozenset()
                self._select_chart(layer, "", host_id, partial(chart_selection.select_ids, ids=ids), ids)
            except (RuntimeError, AttributeError, TypeError, ValueError):
                logger.debug("Choices could not be selected", exc_info=True)

    def _too_many(self, layer):
        """``too_many``; of a layer in memory that holds a filter, by the count kept for its widgets (``goes_through``)."""
        from ...adapters.modules.choice_selection import MAX_FEATURES, too_many
        if layer.subsetString() and layer.providerType() == "memory":
            return not 0 <= self.goes_through(layer) <= MAX_FEATURES
        return too_many(layer)

    def _selected_by(self, layer, hosts):
        """Whether the selection of ``layer`` is the one the choices of ``hosts`` made."""
        last = self._last_selected.get(layer.id())
        return last is not None and last[0] in hosts and self._same_selection(layer, last[1])

    def drop_selection(self, host_id):
        """The choices of a host were taken back at once (« Reset all »), or go with it: so is the selection they made.
        What the other panels still choose is selected again, once the panels are as they will be."""
        from ...adapters.modules import chart_selection
        self._owed = {key: select for key, select in self._owed.items() if key[0] != host_id}
        for layer_id in list(self._last_selected):
            layer = self._layers.get(layer_id)
            if layer is not None and self._selected_by(layer, self._together(host_id)):
                self._select_chart(layer, "", host_id, chart_selection.select)
                self._others_timer.start()

    def reselect(self):
        """A panel that filters by itself chose, or an operation changed what the layers show: what the other panels
        still wait for is selected again, once the panels are as they will be."""
        if not self._closed and self.facets is not None and any(self.shares(name) for name in self._hosts):
            self._others_timer.start()

    def _select_others(self):
        """Select again what the panels still choose, for none of them in particular: each reading once (two panels
        that work together have one), the first one that speaks for a layer says what is kept there, and no panel
        follows the choice, which nobody made just now. A panel whose widgets read their layers by themselves is
        passed, and so is a layer a reading leaves to a panel it does not count."""
        if self._closed or self.facets is None:
            return
        self.facets.turn()
        seen, done = [], set()
        quiet, self._quiet = self._quiet, True
        try:
            for host_id in [name for name in self._hosts if self.shares(name)]:
                try:
                    reading = self._left_by(host_id)
                    self._count_first(*map(self._layers.get, getattr(reading, "layers", ())))
                except Waits:
                    self._others_owed = True
                    continue
                if reading is None or any(reading is other for other in seen):
                    continue
                seen.append(reading)
                self._select_left(host_id, reading, None, skip=done)
                done.update(layer_id for layer_id in reading.layers if layer_id not in getattr(reading, "apart", ()))
        finally:
            self._quiet = quiet

    @staticmethod
    def _selected_ids(layer):
        try:
            return frozenset(layer.selectedFeatureIds())
        except (RuntimeError, AttributeError, TypeError):
            return None

    def _ids_told(self, layer, asked):
        """``_selected_ids``, as QGIS was ``asked`` to select them, when it was: 75,000 take 0.01 s to come back, in one go
        with all that a choice made in a chart does (2026-12-28)."""
        try:
            return asked if asked is not None and layer.selectedFeatureCount() == len(asked) else self._selected_ids(layer)
        except (RuntimeError, AttributeError, TypeError):
            return None

    def _same_selection(self, layer, ids):
        try:
            return layer.selectedFeatureCount() == len(ids) and self._selected_ids(layer) == ids
        except (RuntimeError, AttributeError, TypeError):
            return False

    def _clear_picks(self, layer_id, origin=None, *, scope=None):
        options = {} if scope is None else {"scope": scope}
        kept = {origin, *(self._together(origin) if origin is not None else ())}  # they choose together
        if scope is None:  # what the others chose there and is not selected yet came before what is selected now
            self._owed = {key: select for key, select in self._owed.items() if key[1] != layer_id or key[0] in kept}
        for key, host in list(self._hosts.items()):
            clear = getattr(host, "clear_picks", None)
            if key not in kept and callable(clear):
                try:
                    clear(layer_id, **options)
                except RuntimeError:
                    logger.debug("Chart host went away while clearing its choices", exc_info=True)

    def _select_chart(self, layer, expression, host_id, select, asked=None):
        """``select(layer, expression)`` for a host. ``asked``: the ids it selects, when they are known."""
        if layer is None:
            return select(layer, expression)
        layer_id = layer.id()
        serial = self._selection_writes.get(layer_id, 0) + 1
        self._selection_writes[layer_id] = serial
        token = dict(host=host_id, ids=None, asked=asked)
        previous = self._selecting.get(layer_id)
        self._selecting[layer_id] = token
        try:
            done = select(layer, expression)
        finally:
            if self._selecting.get(layer_id) is token:
                if previous is None:
                    self._selecting.pop(layer_id, None)
                else:
                    self._selecting[layer_id] = previous
        if not done or self._selection_writes.get(layer_id) != serial or self._layers.get(layer_id) is not layer:
            return done  # a nested chart write or project change superseded this one
        # Read as QGIS told of it (``_on_selection_changed``), which lets go of the host when another selection comes over it
        ids, origin = self._ids_told(layer, asked) if token["ids"] is None else token["ids"], token["host"]
        if origin is not None and ids is not None:
            before = self._last_selected.get(layer_id)
            self._last_selected[layer_id] = (origin, ids)
            if before is None or before[1] != ids:  # another choice, made under the filter of now: it waits
                self._under[layer_id] = self._subset_of(layer)
                self._through.discard(layer_id)
        else:
            self._forget_selected(layer_id)
        self._clear_picks(layer_id, origin)
        if origin is not None and ids and not self._quiet:
            self.chosen.emit(host_id, layer_id)
        if token["ids"] is None:
            # QGIS need not emit when the feature IDs were already selected, but the other host's picks retire.
            self._selection_timer.start(150)
        return done

    def _on_selection_changed(self, layer_id):
        if self._closed:
            return
        layer = self._layers.get(layer_id)
        token = self._selecting.get(layer_id)
        previous = self._last_selected.get(layer_id)
        origin = None
        if token is not None:
            if token["ids"] is None:
                token["ids"] = self._ids_told(layer, token.get("asked"))
            elif not self._same_selection(layer, token["ids"]):
                token["host"] = None  # a different selection nested inside the original write
            origin = token["host"]
        elif previous is not None:
            if self._same_selection(layer, previous[1]):
                origin = previous[0]
                if self._filter_moved(layer_id, layer):  # given back by Filter: the filter was made from it
                    self._through.add(layer_id)
                else:
                    self._through.discard(layer_id)
            elif self._emptied_now(layer) and self._filter_moved(layer_id, layer):
                # QGIS empties the selection with each new filter, before it says the filter changed: nobody chose
                # there, the choices that made it stay (chosen by the user on 18/12/2026: they stay after Filter)
                origin = previous[0]
            else:
                self._forget_selected(layer_id)
        by_hand = token is None and origin is None
        if by_hand:
            self._owed = {key: select for key, select in self._owed.items() if key[1] != layer_id}
        if by_hand and callable(self.claims):
            origin = self.claims(layer_id)
        self._clear_picks(layer_id, origin)
        self._selection_summaries = {key: value for key, value in self._selection_summaries.items() if key[0] != layer_id}
        self._selection_changes[layer_id] = self._selection_changes.get(layer_id, 0) + 1
        self._ids_kept.pop(layer_id, None)
        self._selection_timer.start(150)
        if by_hand:
            self.user_selected.emit(layer_id)

    def _filter_moved(self, layer_id, layer):
        """``layer`` holds a filter it did not hold when its selection was chosen. Not once it lost its filter, nor back
        to the one it was chosen under: a bar clicked in a chart goes with its filter, as with Unfilter."""
        return (layer is not None and layer_id in self._under
                and self._subset_of(layer) not in (None, "", self._under[layer_id]))

    @staticmethod
    def _emptied_now(layer):
        try:
            return layer is not None and layer.selectedFeatureCount() == 0
        except (RuntimeError, AttributeError, TypeError):
            return False

    def _forget_selected(self, layer_id):
        self._last_selected.pop(layer_id, None)
        self._under.pop(layer_id, None)
        self._through.discard(layer_id)

    def went_through(self, layer_id):
        """The choices of a panel selected ``layer_id``, then it was filtered and Filter gave their selection back: the
        filter was made from them (FILTERING under the panel), they wait for nothing more there."""
        return layer_id in self._through and layer_id in self._last_selected

    def remove_host(self, host_id, host=None):
        if host is not None and self._hosts.get(host_id) is not host:
            return  # an older panel is being destroyed after its replacement was registered
        self._hosts.pop(host_id, None)
        self._last_selected = {key: value for key, value in self._last_selected.items() if value[0] != host_id}
        self._under = {key: value for key, value in self._under.items() if key in self._last_selected}
        self._through &= set(self._last_selected)
        self._disconnect(self._host_slots.pop(host_id, []))
        self._waiting.discard(host_id)
        self._loading.discard(host_id)
        self._sync_layers()

    def refresh(self, host_id=None, prompt=False):
        if self._closed:
            return
        for key, host in list(self._hosts.items()):
            if host_id is None or key == host_id:
                rows = self._rows(host)
                host.set_widgets(rows)
                for row in rows:
                    if row.get("layer_id") and agent_widgets.widget_layer(row) is None:
                        host.set_error(row["id"], QCoreApplication.translate(
                            "AgentChat", "Its layer is no longer in the project."))
        self._sync_layers()
        self._stat_timer.start(300) if prompt else self._stat_timer.start()

    def _sync_layers(self):
        wanted, ids = {}, set()
        self._uses_extent = False
        for host_id, host in self._hosts.items():
            for row in self._rows(host):
                ids.add((host_id, row["id"]))
                self._uses_extent |= row.get("scope") == EXTENT
                if row.get("layer_id"):
                    layer = agent_widgets.widget_layer(row)
                    if layer is not None:
                        wanted[layer.id()] = layer
                # The layer it counts by, or tells the linked features of: its figures change with that one too
                other = (row.get("per") or row.get("related") or {}).get("layer_id")
                layer = agent_widgets.widget_layer({"layer_id": other}) if other else None
                if layer is not None:
                    wanted.setdefault(layer.id(), layer)
        for layer_id, layer in list(self._layers.items()):
            if wanted.get(layer_id) is not layer:
                self._disconnect(self._layer_slots.pop(layer_id))
                if layer_id in self._statistics:
                    self._statistics.pop(layer_id).stop()
                del self._layers[layer_id]
                self._layer_changes.pop(layer_id, None)
                self._forget_summaries(layer_id)
                self._summary_changes.pop(layer_id, None)
                for mapping in (self._selection_changes, self._ids_kept, self._last_selected, self._selecting,
                                self._selection_writes, self._under, self._data_changes, self._data_subsets,
                                self._style_changes, self._epochs):
                    mapping.pop(layer_id, None)
                self._through.discard(layer_id)
                self._colors = {key: value for key, value in self._colors.items() if key[0] != layer_id}
                self._readings = {key: value for key, value in self._readings.items() if key[0] != layer_id}
                self._opened = {key: value for key, value in self._opened.items() if value[0][0] != layer_id}
        for layer_id, layer in wanted.items():
            if layer_id in self._layers:
                continue
            self._layers[layer_id] = layer
            self._epoch += 1
            self._epochs[layer_id] = self._epoch
            self._data_subsets[layer_id] = self._subset_of(layer)
            slots = self._layer_slots[layer_id] = []

            def changed(*_args, key=layer_id):
                self._on_layer_changed(key)

            def subset(*_args, key=layer_id):
                self._on_subset_changed(key)

            def summary(*_args, key=layer_id):
                self._forget_summaries(key)
                self._edited()

            def data(*_args, key=layer_id):
                self._on_data_changed(key)
                summary()

            def fields(*_args, key=layer_id):
                self._data_changes[key] = self._data_changes.get(key, 0) + 1
                summary()

            def selection(key=layer_id):
                self._on_selection_changed(key)

            def style(*_args, key=layer_id):
                self._style_changes[key] = self._style_changes.get(key, 0) + 1
                self._color_timer.start()

            def geometry(*_args, key=layer_id):
                # A rule may draw by the geometry ($area): the colours are read again with the figures.
                self._style_changes[key] = self._style_changes.get(key, 0) + 1
                summary()
            for name in ("subsetStringChanged",) + self.CHANGES + self.SUMMARY_CHANGES + self.STYLE_CHANGES:
                signal = getattr(layer, name, None)
                if signal is not None:
                    slot = {"subsetStringChanged": subset, "dataChanged": data, "updatedFields": fields,
                            "geometryChanged": geometry}.get(
                        name, style if name in self.STYLE_CHANGES
                        else summary if name in self.SUMMARY_CHANGES else changed)
                    signal.connect(slot)
                    slots.append((layer, name, slot))
            signal = getattr(layer, "selectionChanged", None)
            if signal is not None:
                # Told without the features: Python took 0.03 s to make sets of the 75,000 of a click in a chart, for
                # each of those told (2026-12-28)
                told = _watcher(selection).changed
                signal.connect(told)
                slots.append((layer, "selectionChanged", told))
            if is_point_cloud_layer(layer):
                from ...adapters.qgis.point_cloud_layer_adapter import StatisticsWatch
                self._statistics[layer_id] = StatisticsWatch(layer, self._stat_timer.start, self)
        self._opened = {key: value for key, value in self._opened.items() if key in ids}
        if not self._hosts:
            self._stat_timer.stop()
            self._color_timer.stop()
            self._selection_timer.stop()
            self._others_timer.stop()
            self._stop_reading()

    def _stop_reading(self):
        """No panel shows any more what a task reads."""
        self._owed.clear()
        reads = getattr(self.facets, "reads", None)
        if reads is not None:
            reads.forget()

    def _layers_changed(self, *_args):
        if self._pointer is not None:
            self._pointer.forget()
        self.refresh()

    def _on_extent_changed(self, *_args):
        if self._uses_extent and not self._closed:
            self._clear_picks(None, scope=EXTENT)
            self._selection_timer.start(150)

    def _project_reset(self, *_args):
        self._forget_pictures()
        editor = getattr(getattr(self, "_dock", None), "_fm_layout_editor", None)
        if editor is not None:
            editor.before_project_change()
        for layer_id in self._layers:
            self._clear_picks(layer_id)
        for mapping in (self._selection_summaries, self._selection_changes, self._ids_kept, self._last_selected,
                        self._selecting, self._selection_writes, self._under, self._through):
            mapping.clear()
        self._readings.clear()
        self._opened.clear()
        self._layer_changes.clear()
        self._summaries.clear()
        self._counted.clear()
        self._summary_changes.clear()
        self._colors.clear()
        self._bars_shown.clear()
        self._style_changes.clear()
        self._data_changes.clear()
        self._data_subsets.clear()
        if self._rasters is not None:
            self._rasters.forget()
        if self._cuts is not None:
            self._cuts.forget()
        self._cut_lines.clear()
        if self._pointer is not None:
            self._pointer.forget()
        self._owed.clear()
        if self.facets is not None:
            self.facets.forget()
        self.refresh()

    @staticmethod
    def _subset_of(layer):
        try:
            return layer.subsetString() or ""
        except (RuntimeError, AttributeError):
            return None

    def _on_data_changed(self, layer_id):
        """dataChanged of a layer: counted as a change of its data when its filter is the one last seen (a reload),
        not when QGIS emits it for a new filter, before subsetStringChanged (``_chart_shown``)."""
        layer = self._layers.get(layer_id)
        subset = self._subset_of(layer) if layer is not None else None
        if subset is None or subset == self._data_subsets.get(layer_id):
            self._data_changes[layer_id] = self._data_changes.get(layer_id, 0) + 1
        self._data_subsets[layer_id] = subset

    def _on_subset_changed(self, layer_id):
        self._forget_summaries(layer_id)
        layer = self._layers.get(layer_id)
        if layer is not None:
            self._data_subsets[layer_id] = self._subset_of(layer)
        previous = self._last_selected.get(layer_id)
        if layer is not None and previous is not None and not self._closed and not self._filter_moved(layer_id, layer):
            self._through.discard(layer_id)
            if previous[1] and self._emptied_now(layer):
                # Unfiltered, or back to the filter it was chosen under, its selection not given back (QGIS says
                # nothing when it empties an empty selection): a bar goes with its filter, as with Unfilter
                self._forget_selected(layer_id)
                self._clear_picks(layer_id, self.claims(layer_id) if callable(self.claims) else None)
        self.layer_changed.emit(layer_id)
        self._stat_timer.start()

    def _on_layer_changed(self, layer_id):
        self._forget_summaries(layer_id)
        self._layer_changes[layer_id] = self._layer_changes.get(layer_id, 0) + 1
        self.layer_changed.emit(layer_id)
        self._edited()

    def _edited(self):
        """The figures are read again once the edits pause, or go on for too long: a layer edited without a pause showed
        the figures of before without a word."""
        now = time.monotonic()
        if not self._stat_timer.isActive():
            self._put_off = now
        if now - self._put_off < PUT_OFF * self._stat_timer.interval() / 1000:
            self._stat_timer.start()

    def host_shown(self, host_id):
        if host_id in self._waiting:
            self._stat_timer.start(300)

    def hosts_scrolled(self):
        """What is in view moved (the sections listed one above the other, ui/layout/stacked_headers.py): the panels
        that waited and are seen now are read."""
        if any(host.in_view() for host_id, host in list(self._hosts.items()) if host_id in self._waiting):
            self._stat_timer.start(300)

    def refresh_stats(self):
        if self._closed:
            return
        waited = self._owed or self._others_owed
        self._select_owed()
        if self._others_owed:
            self._others_owed = False
            self._select_others()
        if waited and not (self._owed or self._others_owed):
            self._selection_timer.start(0)  # QGIS answers between what a long layer selects and its figures
            return
        self._selection_timer.stop()  # started by what was just selected, for the figures read below
        started, used, summaries, selections, loading = time.monotonic(), set(), set(), set(), set()
        sam, self._pictures_seen = None, set()
        if self.facets is not None:
            self.facets.turn()
        for host_id, host in list(self._hosts.items()):
            if self._hosts.get(host_id) is not host:
                continue
            if not host.in_view():
                self._waiting.add(host_id)
                continue
            self._waiting.discard(host_id)
            set_colors = getattr(host, "set_colors", None)
            reading, waits = None, False
            try:
                reading = self._left_by(host_id, shown=True)
            except Waits:
                waits = True
                loading.add(host_id)
            for row in self._rows(host):
                if self._hosts.get(host_id) is not host:
                    break
                if waits and facet_rows.counted(row) and layer_filter.has_features(agent_widgets.widget_layer(row)):
                    continue  # it keeps what it shows until its layers are read
                try:
                    self._behind = reading is not None and getattr(reading, "behind", False) and reading.counts(row)
                    if row["kind"] in choosers.CHOOSERS:
                        self._show_chooser(host, row, reading)
                    elif reading is not None and reading.counts(row):
                        try:
                            self._show_left(host_id, host, row, reading, selections)
                        except (AttributeError, IndexError, KeyError, RuntimeError, TypeError, ValueError):
                            logger.warning("The figures of a widget were not shown", exc_info=True)  # the others are
                    elif row["kind"] in (STAT, CHART):
                        scope = row.get("scope", SELECTION)
                        extent = (agent_widgets.canvas_extent(agent_widgets.widget_layer(row), self._canvas)
                                  if scope == EXTENT else None)
                        total = self._summary(row, summaries, extent) if scope != EXTENT or extent is not None else None
                        if self._hosts.get(host_id) is not host:
                            break
                        if row["kind"] == CHART and scope != EXTENT:
                            total = self._chart_shown(host_id, row, total)
                        selected = self._selected_summary(row, total, selections) if scope == SELECTION else None
                        if self._hosts.get(host_id) is not host:
                            break  # a provider callback may have closed/replaced the panel during the read
                        if row["kind"] == STAT:
                            text = number_text(total)
                            if selected is not None and not selected["limited"]:
                                text = number_text(selected["value"]) + " / " + text
                            host.set_value(row["id"], text)
                        else:
                            host.set_bars(row["id"], total)
                            self._bars_shown[(host_id, row["id"])] = total
                            if callable(set_colors):
                                colors = self._bar_colors(row, total)
                                if self._hosts.get(host_id) is not host:
                                    break  # as above: the read of a colour may have closed the panel
                                set_colors(row["id"], colors)
                        set_selection = getattr(host, "set_selection", None)
                        if callable(set_selection):
                            note = QCoreApplication.translate("AgentWidgets", "Selection is too large to display.") \
                                if selected is not None and selected["limited"] else ""
                            if scope == EXTENT and total is None:
                                note = QCoreApplication.translate("AgentWidgets", "Map extent data is unavailable.")
                            set_selection(row["id"], selected["counts"] if selected is not None else None, note)
                    elif row["kind"] == RANGE:
                        host.set_bars(row["id"], self._range_bars(host_id, row, used))
                        if callable(set_colors):
                            colors = self._range_colors(row)
                            if self._hosts.get(host_id) is not host:
                                break  # the read of a colour may have closed the panel
                            set_colors(row["id"], colors)
                    elif row["kind"] == VALUES:
                        if row.get("coding"):
                            host.set_bars(row["id"], self._class_points(host_id, row))
                        if callable(set_colors):
                            known = self._value_colors(row, row.get("values") or [])
                            if self._hosts.get(host_id) is not host:
                                break
                            set_colors(row["id"], [known.get(value) for value in row.get("values") or []])
                    elif row["kind"] == ZONE_VALUES:
                        self._show_zone(host_id, host, row)
                    elif row["kind"] == CLOUD_CUT:
                        self._show_cut(host_id, host, row)
                    elif row["kind"] == CLICKED_OBJECT:
                        if sam is None:  # once a turn: whether the files of the model are there
                            from ...adapters.modules import raster_object
                            sam = raster_object.ready()
                        self._show_object(host, row, sam)
                    elif row["kind"] == SIMILAR_OBJECTS:
                        self._show_alike(host, row)
                    elif row["kind"] == SUMMARY:
                        shown = self._statistics_shown(row, summaries, selections)
                        if self._hosts.get(host_id) is not host:
                            break  # a provider callback may have closed/replaced the panel during the read
                        set_statistics = getattr(host, "set_statistics", None)
                        if callable(set_statistics):
                            set_statistics(row["id"], shown)
                    if self._behind:
                        loading.add(host_id)
                except Waits:
                    loading.add(host_id)
        self._loading = loading
        reads = getattr(self.facets, "reads", None)
        if reads is not None:
            reads.settle()
        self._bars_shown = {key: value for key, value in self._bars_shown.items() if key[0] in self._hosts}
        if not loading:  # what the widgets that wait read before is still theirs
            self._readings = {key: value for key, value in self._readings.items() if key in used}
            self._summaries = {key: value for key, value in self._summaries.items() if key in summaries}
            self._selection_summaries = {key: value for key, value in self._selection_summaries.items()
                                         if key in selections}
        if not self._stat_timer.isActive():
            self._stat_timer.setInterval(min(10_000, max(300, int((time.monotonic() - started) * 3000))))

    def _show_left(self, host_id, host, row, reading, selections):
        """A widget as the choices of its duo leave it: its figures count what every choice but its own keeps, and
        stay the same once Filter applied them. What the user selected by hand is shown within them."""
        panel, kind = host.module_id(), row["kind"]
        colors = None
        if kind == STAT and (row.get("look") == COMPARE or row.get("aggregate") in (SHARE, PER)):
            host.set_figure(row["id"], reading.figure(panel, row, self._picked(host_id, row)))
            host.set_selection(row["id"], None, "")
        elif kind in (STAT, CHART):
            if kind == CHART:
                shown = reading.bars(panel, row)
            else:
                figure = reading.figure(panel, row)
                shown = figure.value
            layer = self._layers.get(row["layer_id"])
            by_hand = layer is not None and not self._selected_by(layer, self._together(host_id))
            selected = self._selected_summary(row, shown if kind == CHART else None, selections) if by_hand else None
            if self._hosts.get(host_id) is not host:
                return  # a provider callback may have closed/replaced the panel during the read
            if kind == CHART:
                host.set_bars(row["id"], shown)
                self._bars_shown[(host_id, row["id"])] = shown
                colors = self._bar_colors(row, shown)
            elif selected is not None and not selected["limited"] and selected["value"] is not None:
                host.set_value(row["id"], number_text(selected["value"]) + " / " + number_text(shown))
            else:
                host.set_figure(row["id"], figure)
            host.set_selection(row["id"], selected["counts"] if selected is not None else None,
                               QCoreApplication.translate("AgentWidgets", "Selection is too large to display.")
                               if selected is not None and selected["limited"] else "")
        elif kind == RANGE:
            host.set_bars(row["id"], self._range_shown(row, reading.numbers(panel, row)))
            colors = self._range_colors(row)
        elif kind == VALUES:
            values = row.get("values") or []
            host.set_counts(row["id"], reading.value_counts(panel, row, values))
            known = self._value_colors(row, values)
            colors = [known.get(value) for value in values]
        if kind != STAT and self._hosts.get(host_id) is host:  # the read of a colour may have closed the panel
            host.set_colors(row["id"], colors)

    def _picked(self, host_id, row):
        """``{layer id: the features selected there by hand}``: what a comparison is about. What the choices of the
        panels select is not: every panel counts it already (``_together``)."""
        from ...adapters.public_api.introspection import MAX_STAT_FEATURES
        found = {}
        for layer_id in (row["layer_id"], (row.get("per") or {}).get("layer_id")):
            layer = agent_widgets.widget_layer({"layer_id": layer_id}) if layer_id else None
            try:
                if (layer is not None and 0 < layer.selectedFeatureCount() <= MAX_STAT_FEATURES
                        and not self._selected_by(layer, self._together(host_id))):
                    found[layer_id] = self._selected_ids(layer)
            except (RuntimeError, AttributeError, TypeError):
                logger.debug("A selection was not read", exc_info=True)
        return found

    def _show_chooser(self, host, row, reading):
        """What a widget that chooses one feature, or shows it, can give: as the choices of its duo leave its layer,
        else as the layer shows now (a panel with a spatial filter)."""
        layer, show = agent_widgets.widget_layer(row), getattr(host, "show_read", None)
        if layer is None or not callable(show):
            return
        panel = host.module_id()
        if reading is None or not reading.counts(row):
            with self._in_tasks(shown=True):
                reading, panel = self.facets.alone(row) if self.facets is not None else None, ""
            self._behind = getattr(reading, "behind", False)
        searched = (row["kind"] == choosers.PICK and choosers.mode_of(row) == choosers.SINGLE
                    and not is_web_service(layer))
        too_many = QCoreApplication.translate("AgentWidgets", "This layer has too many features to list them.")
        if reading is None:
            if searched:
                self._search(host, row, layer, show)
                return
            show(row["id"], "set_unread", too_many)
            return
        if row["kind"] == choosers.PICK:
            options = reading.options(panel, row)
            if len(options) > MOST_PICKED:  # more than a list holds: the last ones could not be chosen
                if searched:
                    self._search(host, row, layer, show)
                else:
                    show(row["id"], "set_unread", too_many)
                return
            show(row["id"], "set_options", options)
            return
        if row["kind"] == choosers.PERIOD:
            show(row["id"], "set_dates", reading.dates(panel, row))
            self._color_period(host, row)
            return
        from ...adapters.modules.chooser_rows import field_words
        words = field_words(layer, (row["field"], *row["fields"]))
        if row["kind"] == choosers.RESULTS:
            show(row["id"], "set_results", reading.results(panel, row), words, reading.shown(panel, row))
            return
        related = row.get("related")
        other = agent_widgets.widget_layer({"layer_id": related["layer_id"]}) if related else None
        show(row["id"], "set_record", reading.record(panel, row), words,
             field_words(other, related["fields"]) if other is not None else {})

    def _search(self, host, row, layer, show):
        """Too many features to list: searched as EXPLORING does, by QGIS (``PickControl.set_searched``), in the layer
        without what its panel wrote on it: its own choice does not hide the others."""
        unwritten = getattr(self.facets, "unwritten", None)
        try:
            base = unwritten(host.module_id(), layer, row) if callable(unwritten) else None
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("The filter of a layer searched was not read", exc_info=True)
            base = None
        show(row["id"], "set_searched", base)

    @staticmethod
    def _color_period(host, row):
        """The bars of a period in the colour of its layer, as those of the histograms beside it."""
        from ...adapters.modules import symbology
        layer, set_colors = agent_widgets.widget_layer(row), getattr(host, "set_colors", None)
        if layer is not None and callable(set_colors):
            set_colors(row["id"], symbology.bin_colors(layer, row["field"], [(0, 0)]))

    def refresh_colors(self):
        """The colours alone, after a change of the symbols of a layer: those of the bars its charts already show
        and of the values of its lists, without a figure read again (a chart of an expression is not cached)."""
        if self._closed:
            return
        for host_id, host in list(self._hosts.items()):
            set_colors = getattr(host, "set_colors", None)
            if self._hosts.get(host_id) is not host or not callable(set_colors):
                continue
            if not host.in_view():
                self._waiting.add(host_id)  # coloured with its figures once it is seen (refresh_stats)
                continue
            for row in self._rows(host):
                if self._hosts.get(host_id) is not host:
                    break
                if row["kind"] == CHART:
                    bars = self._bars_shown.get((host_id, row["id"]))
                    if bars is None:
                        continue  # not read yet: refresh_stats colours it with its first bars
                    colors = self._bar_colors(row, bars)
                elif row["kind"] == VALUES:
                    known = self._value_colors(row, row.get("values") or [])
                    colors = [known.get(value) for value in row.get("values") or []]
                elif row["kind"] == RANGE:
                    colors = self._range_colors(row)
                elif row["kind"] == choosers.PERIOD:
                    self._color_period(host, row)
                    continue
                else:
                    continue
                if self._hosts.get(host_id) is not host:
                    break  # the read of a colour may have closed the panel
                set_colors(row["id"], colors)

    def _value_colors(self, row, values):
        """``{value: colour}`` the map draws ``values`` of the field of ``row`` with (None: no clear colour).

        Kept for the layer and the field until its symbols, its data or its geometries change. When the features
        had to be asked (rules), a value without a feature under the filter of the layer keeps the colour it was last
        seen with, and is asked again only once the filter changed: a value unticked in a list keeps its dot. A
        colour read under a filter is read once more when the layer shows all its features: the colour of a value
        is that of most of its features, not of those a filter left.
        """
        from ...adapters.modules import symbology
        layer = agent_widgets.widget_layer(row)
        values = [value for value in values if value == value]  # NaN is no key
        if layer is None or not values:
            return {}
        if is_point_cloud_layer(layer):
            from ...adapters.modules import cloud_rows
            return cloud_rows.value_colors(layer, row.get("field") or "", values)  # a reading of its legend: not kept
        if is_raster_layer(layer):
            from ...adapters.modules import raster_rows
            return raster_rows.value_colors(layer, values)
        try:
            layer_id, subset = layer.id(), layer.subsetString() or ""
        except RuntimeError:
            return {}
        field, expression = row.get("field") or "", row.get("data_expression") or ""
        key = (layer_id, field or expression)
        stamp = (self._style_changes.get(layer_id, 0), self._layer_changes.get(layer_id, 0),
                 self._data_changes.get(layer_id, 0))
        held = self._colors.get(key)
        # {value: (colour, the filter it was read under; None: read from the symbols, whatever the filter)}
        known = held[1] if held is not None and held[0] == stamp else {}

        def stale(value):
            if value not in known:
                return True
            color, read_under = known[value]
            if read_under is None or read_under == subset:
                return False
            return color is None or not subset

        asked = [value for value in values if stale(value)]
        if asked:
            found, whole = symbology.value_colors(layer, field, asked, expression)
            if self._layers.get(layer_id) is not layer:
                return {}  # the read let the project change
            for value in asked:
                if value in found:
                    known[value] = (found[value], None if whole else subset)
                elif value not in known or known[value][0] is None:
                    # no feature under this filter: asked again under another one
                    known[value] = (None, None if whole else subset)
                else:
                    # seen before, no feature left under this filter: its colour stays, this filter is not asked again
                    known[value] = (known[value][0], subset)
            self._colors[key] = (stamp, known)
        return {value: known[value][0] for value in values if value in known}

    def rasters(self):
        """The figures of the rasters, made for the first widget that shows one (``raster_figures``)."""
        if self._rasters is None:
            from .raster_figures import RasterFigures
            self._rasters = RasterFigures(self._stat_timer.start, self)
        return self._rasters

    def _asked(self, host_id, layer):
        """What the panels of a duo choose of a raster now, before Filter as after it (a ``RasterSelection``); None for
        no choice."""
        return raster_filter.selection(raster_filter.joined(self._conditions(host_id, layer)))

    def raster_choice(self, host_id, layer):
        """What the panels choose of the raster ``layer`` with ``host_id``: the pixels its card shows, and that a layer
        of the choice is drawn from (``RasterSelection``); None for no choice."""
        return self._asked(host_id, layer)

    def _zones(self, host_id, layer):
        """The zones drawn for a raster in the panels of a duo."""
        chosen = self._asked(host_id, layer)
        return chosen.zones if chosen is not None else ()

    def boxes(self, host_id, layer, chosen=None):
        """The zones drawn for a point cloud in the panels whose choices count with those of ``host_id``: what its
        sections go across (``cloud_cuts.crossed``), whether their handle or a click on the map places them."""
        return map_zone.zones_of([row for _kind, row in (self._chosen(host_id, layer) if chosen is None else chosen)],
                                 layer.id())

    def _show_zone(self, host_id, host, row):
        """The figures of a raster where the choices of its duo keep it, and from then on its value under the pointer."""
        layer, show = agent_widgets.widget_layer(row), getattr(host, "show_read", None)
        if layer is None or not callable(show):
            return
        show(row["id"], "set_zone", self.rasters().zone(row, layer, self._asked(host_id, layer)))
        if self._pointer is None and self._canvas is not None:
            from .zone_pointer import ZonePointer
            self._pointer = ZonePointer(lambda: list(self._hosts.values()), agent_widgets.widget_layer, self._canvas, self)

    PICTURE = 192  # pixels of the side of the picture of a clicked object: its card shows 96, on a screen of 2x too

    def _show_object(self, host, row, sam):
        """The object clicked in an orthophoto, in the square of the picture around it (drawn in the background, shown
        at the next turn); whether SAM can outline (``sam``)."""
        from ...adapters.modules import raster_object
        show = getattr(host, "show_read", None)
        if not callable(show):
            return
        show(row["id"], "set_engines", sam)
        layer, wkt = agent_widgets.widget_layer(row), row.get("object_wkt") or ""
        show(row["id"], "set_picture", self._picture(raster_object, layer, wkt, self.PICTURE))

    TILE = 144  # pixels of the side of the picture of a similar object: its tile shows 72, on a screen of 2x too
    TILES = 12  # the tiles of a card « Similar objects » (``similar_objects_control.SHOWN_AT_MOST``)

    def _show_alike(self, host, row):
        """The objects found like the one clicked, each in the square of the picture around it (drawn in the
        background, shown at the next turn), by their print."""
        from ...adapters.modules import raster_object
        from ...core.modules.similar_objects import print_of, shown
        show = getattr(host, "show_read", None)
        if not callable(show):
            return
        layer = agent_widgets.widget_layer(row)
        show(row["id"], "set_pictures", {print_of(item["wkt"]): self._picture(raster_object, layer, item["wkt"], self.TILE)
                                         for _index, item in shown(row)[:self.TILES]})

    def _picture(self, raster_object, layer, wkt, side):
        """The square of ``layer`` around the object ``wkt``, ``side`` pixels wide; None while it is drawn the first
        time, or when it cannot be."""
        if layer is None or not wkt:
            return None
        try:
            key = raster_object.picture_key(layer, wkt, side)
            self._pictures_seen.add(key)
            held = self._pictures.pop(key, None)
            if held is not None:
                self._pictures[key] = held  # the last shown are the last to go
            elif key not in self._drawing:
                self._draw_picture(raster_object, key, layer, wkt, side)
            # False: it could not be drawn. None: being drawn again (its style changed), the one before stays
            return held or (self._last_pictures.get((layer.id(), wkt, side)) if held is None else None)
        except Exception:  # noqa: BLE001 - its layer leaves the project, its provider fails: no picture
            logger.debug("The picture of an object was not asked", exc_info=True)
            return None

    PICTURES = 16  # pictures kept beside those in view: a picture is 150 kB

    def _draw_picture(self, raster_object, key, layer, wkt, side):
        """The picture of ``key`` drawn in the background, kept (False when it cannot be), then shown."""
        round_, held, shown = self._picture_round, [], (layer.id(), wkt, side)

        def done(image):
            job = held[0] if held else None  # None: done within ``start``
            QTimer.singleShot(0, lambda: self._let_go(key, job))  # not within the signal of the job itself
            if self._closed or round_ != self._picture_round:
                return
            while len(self._pictures) >= self.PICTURES:  # the oldest not in view go; those in view all stay
                old = next((name for name in self._pictures if name not in self._pictures_seen), None)
                if old is None:
                    break
                self._pictures.pop(old)
            self._pictures[key] = image if image is not None else False
            if image is not None:
                self._last_pictures.pop(shown, None)
                self._last_pictures[shown] = image
                while len(self._last_pictures) > self.PICTURES:
                    self._last_pictures.pop(next(iter(self._last_pictures)))
            self._stat_timer.start(0)
        job = raster_object.draw_picture(layer, wkt, side, done)
        if job is not None:
            held.append(job)
            self._drawing[key] = job

    def _let_go(self, key, job):
        """A job of a picture, ended: no longer kept."""
        if job is None or self._drawing.get(key) is job:
            self._drawing.pop(key, None)
        self._cancelled = [other for other in self._cancelled if other is not job]

    def figures_soon(self):
        """The figures of the panels in view are read again at once (a clicked object: its picture is asked)."""
        if not self._closed:
            self._stat_timer.start(0)

    def _forget_pictures(self):
        """The pictures of the objects of another project go; those being drawn are not awaited."""
        self._picture_round += 1
        self._pictures.clear()
        self._last_pictures.clear()
        for job in list(self._drawing.values()):
            self._cancelled.append(job)  # until it ends: a picture of the same key is asked again at once
            try:
                job.cancelWithoutBlocking()
            except RuntimeError:  # done already
                pass
        self._drawing.clear()

    def cuts(self):
        """The sections of the clouds, made for the first widget that shows one (``cloud_cuts``)."""
        if self._cuts is None:
            from ...adapters.modules.cloud_cuts import CloudCuts
            self._cuts = CloudCuts(self)
            self._cuts.ready.connect(self._cuts_read)
        return self._cuts

    def _chosen(self, host_id, layer):
        """The choices of ``layer`` in the panels whose choices count with those of ``host_id`` (``_together``):
        ``(their kind, the row)``."""
        found = []
        for name in self._together(host_id):
            rows = getattr(self._hosts[name], "choices", None)
            for row in rows() if callable(rows) else ():
                kind = kinds.get(row.get("kind"))
                if (kind is not None and kind.role in kinds.FILTERS and kind.condition is not None
                        and row.get("on", True) and row.get("layer_id") == layer.id()):
                    found.append((kind, row))
        return found

    def _conditions(self, host_id, layer, chosen=None):
        """What the panels of a duo choose of ``layer`` now, before Filter as after it: the text of each choice."""
        parts = [kind.condition(row, agent_widgets.quote_field, agent_widgets.quote_value)
                 for kind, row in (self._chosen(host_id, layer) if chosen is None else chosen)]
        return [part for part in parts if part]

    def _show_cut(self, host_id, host, row):
        """The section of a cloud: its card reads it where its handle is, as it moves."""
        show = getattr(host, "show_read", None)
        if callable(show):
            show(row["id"], "set_reader", partial(self._cut, host_id, row["id"]))

    def _cut(self, host_id, row_id, at):
        """What the card of a section shows at ``at`` (``CutControl.set_reader``); None once its cloud is gone."""
        key = (host_id, row_id)
        before = self._cut_lines.pop(key, None)
        try:
            return self._cut_at(key, at)
        except RuntimeError:  # its layer leaves the project
            self._cut_lines.pop(key, None)
            return None
        finally:
            if self._cut_lines.get(key) != before:
                self.cut_moved.emit()

    def _cut_at(self, key, at):
        from ...adapters.modules import cloud_cuts
        host = None if self._closed else self._hosts.get(key[0])
        row = next((row for row in self._rows(host) if row.get("id") == key[1]), None) if host is not None else None
        layer = agent_widgets.widget_layer(row) if row is not None and row.get("kind") == CLOUD_CUT else None
        if layer is None or not is_point_cloud_layer(layer):
            return None
        refusal = cloud_cuts.refusal(layer)
        if refusal:
            return {"refusal": refusal}
        chosen = self._chosen(key[0], layer)
        # Across the zone drawn for the cloud, when the panels keep one
        where = cloud_cuts.CloudCuts.where(layer, at, cloud_cuts.crossed(layer, self.boxes(key[0], layer, chosen)))
        if where is None:
            return {"cut": None}
        # Its filter too: the points the map hides are not those the panel keeps
        asked = " AND ".join(f"({part})" for part in dict.fromkeys(
            [self._subset_of(layer)] + self._conditions(key[0], layer, chosen)) if part)
        width, cuts = row.get("width") or WIDTH, self.cuts()
        self._cut_lines[key] = (where, layer.id(), width * cloud_cuts.units(layer) / 2)
        return {"cut": cuts.of(layer, where, width, asked, key), "width": width,
                "reading": cuts.reading(layer, where, width, asked), "colors": cloud_cuts.colors(layer)}

    def cut_lines(self):
        """``[(line, its cloud, half the width of its strip)]`` of the sections the panels in view show."""
        found = []
        for (host_id, row_id), (where, layer_id, half) in list(self._cut_lines.items()):
            host, layer = self._hosts.get(host_id), QgsProject.instance().mapLayer(layer_id)
            if host is None or layer is None or not any(
                    row.get("id") == row_id and row.get("kind") == CLOUD_CUT for row in self._rows(host)):
                del self._cut_lines[(host_id, row_id)]  # its panel, its cloud or its widget is gone
            elif host.in_view():
                found.append((where, layer, half))
        return found

    def _cuts_read(self):
        """A section was read: the cards that wait for one ask again."""
        for host_id, host in list(self._hosts.items()):
            show = getattr(host, "show_read", None)
            if not callable(show) or not host.in_view():
                continue
            for row in self._rows(host):
                if row.get("kind") == CLOUD_CUT and self._hosts.get(host_id) is host:
                    show(row["id"], "read")

    def _class_points(self, host_id, row):
        """The points of each class of the list of a cloud (``cloud_rows.points``), or the area of each class of a
        raster: the length of its bars."""
        from ...adapters.modules import cloud_rows
        layer = agent_widgets.widget_layer(row)
        if layer is not None and is_raster_layer(layer):
            return self.rasters().class_areas(row, layer, self._zones(host_id, layer))
        return cloud_rows.points(layer, row.get("field") or "") if layer is not None else None

    def _bar_colors(self, row, bars):
        """The colours of the bars of a chart, in their order (None: the colour of the chart itself): by value for
        categories, by class for a histogram; the bar of the other values has none."""
        if not bars:
            return None
        if any("low" in bar for bar in bars):
            from ...adapters.modules import symbology
            layer = agent_widgets.widget_layer(row)
            if layer is None:
                return None
            return symbology.bin_colors(layer, row.get("field") or "", [(bar["low"], bar["high"]) for bar in bars],
                                        row.get("data_expression") or "")
        known = self._value_colors(row, [bar.get("value") for bar in bars if not bar.get("others")])
        return [None if bar.get("others") else known.get(bar.get("value")) for bar in bars]

    def _range_colors(self, row):
        """The colours of the bins of the histogram of a range, as those of a chart histogram (``_bar_colors``):
        the class of a graduated style on its field, the colour of a single symbol; None without a colour."""
        if not row.get("maximum", 0) > row.get("minimum", 0):
            return None
        layer = agent_widgets.widget_layer(row)
        if layer is None or is_point_cloud_layer(layer):  # a cloud shows no histogram: its points are not read
            return None
        if is_raster_layer(layer):
            return self.rasters().range_colors(row, layer)
        from ...adapters.modules import symbology
        edges = range_edges(row["minimum"], row["maximum"])
        return symbology.bin_colors(layer, row.get("field") or "", list(zip(edges, edges[1:])),
                                    row.get("data_expression") or "")

    def _statistics_shown(self, row, summaries, selections):
        """What a summary widget shows (``SummaryControl.set_statistics``): the statistics of the selection of its
        layer, and how many features it holds of those shown, when it follows the selection and there is one; else
        those of its layer as filtered now, or of the map extent. Read and kept as a stat is (``_summary``)."""
        scope = row.get("scope", SELECTION)
        extent = (agent_widgets.canvas_extent(agent_widgets.widget_layer(row), self._canvas)
                  if scope == EXTENT else None)
        if scope == EXTENT and extent is None:
            return dict(reading=None,
                        note=QCoreApplication.translate("AgentWidgets", "Map extent data is unavailable."))
        total = self._summary(row, summaries, extent)
        selected = self._selected_summary(row, None, selections) if scope == SELECTION else None
        if selected is not None and selected["limited"]:
            return dict(reading=total, note=QCoreApplication.translate(
                "AgentWidgets", "Selection is too large to display."))
        reading = selected["value"] if selected is not None else None
        if reading is None or reading.get("reason"):
            return dict(reading=total, note="")
        whole = total.get("features") if total is not None else None
        return dict(reading=reading, note=QCoreApplication.translate("AgentWidgets", "{} selected of {}").format(
            number_text(reading["features"]), number_text(whole)))

    def _forget_summaries(self, layer_id):
        self._summaries = {key: value for key, value in self._summaries.items() if key[0] != layer_id}
        self._counted.pop(layer_id, None)
        self._summary_changes[layer_id] = self._summary_changes.get(layer_id, 0) + 1
        self._all_changes += 1
        self._selection_summaries = {key: value for key, value in self._selection_summaries.items() if key[0] != layer_id}

    @staticmethod
    def _cacheable_summary(layer, row, labels=True):
        if row["kind"] == STAT and row.get("aggregate") in ("count", PER):
            return row["aggregate"] == "count"  # the other layer of a ratio changes without a word of this one
        if row.get("data_expression"):
            return False
        try:
            fields = layer.fields()
            names = [row.get("field", "")]
            if labels and row.get("label_expression"):
                from qgis.core import QgsExpression
                label = QgsExpression(row["label_expression"])
                if not label.isField():
                    return False
                names.extend(label.referencedColumns())
            for name in names:
                index = fields.lookupField(name)
                origin = fields.fieldOrigin(index) if index >= 0 else None
                if origin is None or int(getattr(origin, "value", origin)) not in (1, 3):
                    return False
            return True
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return False

    def _selection_key(self, layer, row, total):
        layout = tuple((bar.get("value"), bool(bar.get("others")), bar.get("low"), bar.get("high"), bar["count"])
                       for bar in total) if row["kind"] == CHART and total is not None else None
        layer_id = layer.id()
        return (layer_id, row["kind"], row.get("field", ""), row.get("aggregate", ""), tuple(row.get("among") or ()),
                row.get("mode", ""), layer.subsetString() or "", self._summary_changes.get(layer_id, 0),
                self._selection_changes.get(layer_id, 0), layout)

    def _selected_summary(self, row, total, used):
        from ...adapters.modules import selection_summary
        layer = agent_widgets.widget_layer(row)
        try:
            if layer is None or not callable(getattr(layer, "selectedFeatureCount", None)) or not layer.selectedFeatureCount():
                return None
            key, ahead = self._selection_key(layer, row, total), None
            if layer.selectedFeatureCount() > MOST_SELECTED_AT_ONCE:
                bars = tuple((bar.get("value"), bool(bar.get("others")), bar.get("low"), bar.get("high"))
                             for bar in total) if row["kind"] == CHART and total is not None else None
                ahead = self._ahead(layer, ("selected", *key[:7], row.get("data_expression", ""), bars), row,
                                    self._selection_changes.get(layer.id(), 0))
            made_of = () if self._cacheable_summary(layer, row, labels=False) else ahead and ahead.made_of
            kept = key if made_of == () else (*key, row.get("data_expression", ""), made_of)
            if made_of is not None:
                used.add(kept)
                if kept in self._selection_summaries:
                    return deepcopy(self._selection_summaries[kept])
            bars = total if row["kind"] == CHART else None
            value = selection_summary.read(row, bars) if ahead is None else selection_summary.read(row, bars, ahead)
            if self._layers.get(layer.id()) is not layer or key != self._selection_key(layer, row, total):
                return None  # a selection/subset/data notification while reading retired this snapshot
            if ahead is not None and ahead.behind:
                self._behind = True
            elif made_of is not None and value is not None:
                self._selection_summaries[kept] = value
            return deepcopy(value)
        except Unread:
            return None
        except (RuntimeError, AttributeError, TypeError, ValueError):
            logger.debug("Selected widget summary went away during refresh", exc_info=True)
            return None

    def _made_of(self, layer, row, labels=True):
        """What the values a widget reads change with (``facets.variables_of``); None when nothing tells it."""
        columns = [] if row["kind"] == STAT and row.get("aggregate") == "count" else [
            (True, row["data_expression"]) if row.get("data_expression") else (False, row.get("field", ""))]
        if labels and row.get("label_expression"):
            columns.append((True, row["label_expression"]))
        found = [variables_of(layer, column, self.changes(layer.id())) for column in columns]
        return None if None in found else tuple(pair for made_of in found for pair in made_of)

    def _ahead(self, layer, key, row, selected=None, extent=None):
        """What has the values of a widget that reads ``layer`` by itself read without holding the interface (``Ahead``);
        None for a layer short enough to be read at once.

        Args:
            key: What the widget reads.
            selected: The changes of the selection it reads; None: it reads all the features.
            extent: The part of the map it reads; None: the whole layer, which it does not read past its limit.
        """
        from ...adapters.public_api.introspection import MAX_STAT_FEATURES
        reads = getattr(self.facets, "reads", None)
        if reads is None:
            return None
        count = self.goes_through(layer)
        if not is_long(count) or extent is None and selected is None and count > MAX_STAT_FEATURES:
            return None
        try:
            made_of = self._made_of(layer, row, labels=selected is None)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("What a widget reads was not told", exc_info=True)
            made_of = None
        state = (self.changes(layer.id()), selected, self._all_changes if made_of is None else made_of)
        chosen = None
        if selected is not None and not (layer.selectedFeatureCount() <= min(MOST_BY_ID, count / 10)):
            if layer.id() not in self._ids_kept:  # once for all its widgets, and for the turns they wait
                self._ids_kept[layer.id()] = self._selected_ids(layer) or frozenset()
            chosen = self._ids_kept[layer.id()]
        return Ahead(reads, layer, key, state, made_of, chosen)

    def goes_through(self, layer):
        """How many features reading ``layer`` goes through (``to_read``), counted once until it tells of a change: for all
        its widgets, the turns they wait and the band. QGIS goes through a layer in memory that holds a filter each time
        it is asked, 0.15 s for 300,000 features."""
        told = self._layers.get(layer.id()) is layer  # nothing tells of the changes of one no widget reads yet
        subset, known = layer.subsetString() or "", self._counted.get(layer.id()) if told else None
        if known is None or known[0] != subset:
            known = subset, to_read(layer)
            if told:
                self._counted[layer.id()] = known
        return known[1]

    def _count_first(self, *layers):
        """The long files of ``layers`` that hold a filter are counted in a task, for who asks how many features they
        show: ``Waits`` until then, for QGIS would go through them on this thread."""
        reads = None if self._at_once else getattr(self.facets, "reads", None)
        for layer in layers:
            file = filtered_file(layer) if reads is not None and layer is not None else None
            if file is not None and file_count(file, layer) == -1:
                reads.read(("count", file), layer,
                           lambda task, file=file, alone=apart(layer): count_filtered(task, file, alone))

    def _summary(self, row, used, extent=None):
        """Share visible stats and charts until their layer view or data changes, independent of pending criteria.

        Only small results are kept (a number or chart bins), never the features read. Missing results are retried,
        but those of a task: a field without a value or a part of the map without a feature says nothing more as long as
        its key stays, and two such widgets had each other read again for ever. ``LongReads`` says when one that failed
        is read again.
        A notification during a read prevents its result from being reused on the next refresh.
        """
        layer = agent_widgets.widget_layer(row)
        if layer is None:
            return None
        try:
            layer_id, subset = layer.id(), layer.subsetString() or ""
        except RuntimeError:
            return None  # a queued refresh may meet a layer whose C++ object has already gone
        read = (agent_widgets.stat_value if row["kind"] == STAT else agent_widgets.summary_statistics
                if row["kind"] == SUMMARY else agent_widgets.chart_bars)
        options = {} if extent is None else {"extent": extent}
        what = (layer_id, row["kind"], row.get("field", ""), row.get("aggregate", ""), tuple(row.get("among") or ()),
                row.get("mode", ""), row.get("label_expression", ""), subset)
        if extent is not None:
            what += (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        key, ahead, made_of = (*what, self._summary_changes.get(layer_id, 0)), None, ()
        cacheable = self._cacheable_summary(layer, row)
        if cacheable:
            used.add(key)
            if key in self._summaries:
                return deepcopy(self._summaries[key])
        if (row["kind"], row.get("aggregate")) in ((STAT, "count"), (STAT, PER)) and extent is None:
            # It is counted, not read
            self._count_first(layer, agent_widgets.widget_layer(dict(row["per"], kind=STAT)) if row.get("per") else None)
        elif (row["kind"], row.get("aggregate")) != (STAT, PER):
            ahead = self._ahead(layer, (*what, row.get("data_expression", "")), row, extent=extent)
        if not cacheable:
            # Joined/virtual values may change through another layer or expression context without a signal here.
            made_of = ahead and ahead.made_of
            key += (row.get("data_expression", ""), made_of)
            if made_of is not None:
                used.add(key)
                if key in self._summaries:
                    return deepcopy(self._summaries[key])
        try:
            value = read(row, **options) if ahead is None else read(row, ahead=ahead, **options)
        except Unread:
            return None
        if ahead is not None and ahead.behind:
            self._behind = True
        elif made_of is not None and (value is not None or ahead is not None):
            self._summaries[key] = value
        return deepcopy(value)

    def _range_bars(self, host_id, widget, used):
        """The bars of a range widget: its field on its layer filtered by everything but itself, so that the bars
        outside its bounds stay, greyed, to widen it again; None when they cannot be read.

        Its layer filtered by itself holds nothing outside its bounds, and it is never filtered otherwise nor copied
        to be read. So the numbers read while the range is wide open, with the layer filtered as its widgets say, are
        kept here (not in the project, 8 bytes each), for the same layer, field, bounds, filter of the layer with the
        range wide open and changes of its features or source seen (else forgotten at once). While the range is
        narrower, their bars are shown as long as what its condition keeps of them falls in each bar as the features
        read now (range_reading_holds); else they are forgotten, and the features read now are shown, the bars not
        whole within the bounds hatched as unknown, until the range is wide open again. Left unseen: what changes the
        data of the layer without a signal of this layer (another layer of the same source, a program writing to it).

        A reading is kept for its layer, field, bounds, filter and changes: a refresh with nothing changed reads
        nothing. ``used`` collects the readings this refresh needs.
        """
        layer = agent_widgets.widget_layer(widget)
        if layer is None or is_point_cloud_layer(layer):
            return None
        if is_raster_layer(layer):
            return self.rasters().range_bars(widget, layer, self._zones(host_id, layer))
        changes = self._layer_changes.get(widget["layer_id"], 0)
        subset = layer.subsetString() or ""
        read_key = (widget["layer_id"], widget["field"], widget["minimum"], widget["maximum"], subset, changes)
        if read_key not in self._readings:
            ahead = self._ahead(layer, (RANGE, *read_key[:-1]), widget)
            try:
                now = agent_widgets.range_reading(widget) if ahead is None \
                    else agent_widgets.range_reading(widget, ahead=ahead)
            except Unread:
                return None
            if ahead is not None and ahead.behind:
                self._behind = True
                return None if now is None else self._range_shown(widget, now)
            self._readings[read_key] = now
        used.add(read_key)
        now = self._readings[read_key]
        if now is None:
            return None
        key = read_key[:4] + (agent_widgets.other_filters(widget), changes)
        opened_id = (host_id, widget["id"])
        kept = self._opened.get(opened_id)
        if kept is not None and kept[0] != key:
            del self._opened[opened_id]
            kept = None
        if widget == wide_open(widget):
            self._opened[opened_id] = (key, now)  # read with the layer filtered by all but this widget: its key
            return self._range_shown(widget, now)
        if kept is not None:
            if range_reading_holds(kept[1].values, now.values, widget):
                return self._range_shown(widget, kept[1])
            del self._opened[opened_id]  # edited since: read again once wide open
        return self._range_shown(widget, now, unknown_bins(widget))

    def _chart_shown(self, host_id, widget, bars):
        """The bars of a chart of a panel, ``bars`` read on its layer as filtered now: filtered by everything but the
        chart while the choice it applied filters the layer (spec § 3 bis), so that the categories or the classes
        it leaves out stay, pale, to widen or change it without unfiltering.

        As for a range (``_range_bars``), its layer is never filtered otherwise nor copied to be read: the bars read
        while the chart does not filter it are kept here (not in the project, ten bars at most), with the filter they
        were read with and the changes of the features, the data and the fields of the layer seen. While its choice
        filters the layer, they are shown as long as the rest of that filter (``other_filters``) is the rest of the
        filter now and what the choice keeps of them is what the layer holds now; else, or before any reading
        without the choice (a project opened again, another condition of the same pass), the bars read now.

        A chart without a choice applied reads no filter (each refresh of every chart goes through here): the rest
        of the filter its bars were read with is worked out once it filters, once for its choice. Left unseen: the
        same condition written by someone else (``other_filters``), what changes the data without a signal.
        """
        layer = agent_widgets.widget_layer(widget)
        if layer is None or bars is None or not widget.get("field"):
            return bars
        from ...core.modules.chart_picks import picked_count
        layer_id = layer.id()
        key = (layer_id, widget["field"], widget.get("mode", ""), widget.get("label_expression", ""),
               self._layer_changes.get(layer_id, 0), self._data_changes.get(layer_id, 0))
        opened_id = (host_id, widget["id"])
        kept = self._opened.get(opened_id)
        if kept is not None and kept[0] != key:
            del self._opened[opened_id]
            kept = None
        if not widget.get("applied_pick") or not agent_widgets.filters_now(widget):
            # read with the layer filtered by all but the chart: [key, its filter, bars, (choice, rest) once worked out]
            self._opened[opened_id] = [key, agent_widgets.filter_of(layer), deepcopy(bars), None]
            return bars
        if kept is not None:
            if kept[3] is None or kept[3][0] != widget["applied_pick"]:
                kept[3] = (deepcopy(widget["applied_pick"]), agent_widgets.other_filters(widget, kept[1]))
            if (kept[3][1] == agent_widgets.other_filters(widget)
                    and picked_count(kept[2], widget["applied_pick"]) == sum(bar["count"] for bar in bars)):
                return deepcopy(kept[2])
        self._opened.pop(opened_id, None)  # none, or its features changed without a signal of the layer
        return bars

    @staticmethod
    def _range_shown(widget, reading, unknown=None) -> dict:
        """What the card of a range draws: its bars, those it cannot tell, the features left out of them."""
        return {"counts": range_counts(reading.values, widget["minimum"], widget["maximum"]),
                "unknown": unknown or [], "outside": reading.outside, "empty": reading.empty}

    def teardown(self, *_args):
        if self._closed:
            return
        self._closed = True
        self._forget_pictures()
        for host_id in list(self._hosts):
            self.remove_host(host_id)
        self._disconnect(self._project_slots)
        self._project_slots.clear()
        self._disconnect(self._dock_connections)
        self._dock_connections.clear()
        self._disconnect(self._canvas_slots)
        self._canvas_slots.clear()
        if self._pointer is not None:
            self._pointer.teardown()
        if self._rasters is not None:
            self._rasters.forget()  # a reading that ends later finds nobody
        if self._cuts is not None:
            self._cuts.forget()
        self._cut_lines.clear()
        self._stat_timer.stop()
        self._color_timer.stop()
        self._selection_timer.stop()
        self._others_timer.stop()
        self._bars_shown.clear()
        self._readings.clear()
        self._opened.clear()
        self._summaries.clear()
        self._counted.clear()
        self._summary_changes.clear()
        for mapping in (self._selection_summaries, self._selection_changes, self._ids_kept, self._last_selected,
                        self._selecting, self._selection_writes, self._under, self._through, self._data_changes,
                        self._data_subsets):
            mapping.clear()
