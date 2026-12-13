"""Read widget values for independent hosts, with one subscription per QGIS layer.

Hosts expose host_id/widgets/in_view/immediate and the strip's set_* methods.
Only immediate hosts opt into changed/remove_requested signals and save_widgets;
other hosts own their edits and apply them through their own Filter action.
"""
import logging
import time
from copy import deepcopy
from functools import partial

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer, pyqtSignal

from ...adapters.agent import agent_widgets
from ...core.agent.widgets import (
    CHART, RANGE, STAT, WidgetError, range_counts, range_reading_holds, reflected, replaced,
    unknown_bins, wide_open, without,
)
from ...core.modules.widget_types import EXTENT, HISTOGRAM, SELECTION, clean_chart_filter
from ..widgets.row_controls import number_text

logger = logging.getLogger("FilterMate.widgets")


class DashboardWidgetsHost:
    """The agent's existing project store and strip, independent of the chat controller."""

    def __init__(self, strip, in_view, report_error):
        self.strip, self._in_view, self.report_error = strip, in_view, report_error

    @property
    def changed(self):
        return self.strip.changed

    @property
    def remove_requested(self):
        return self.strip.remove_requested

    @property
    def destroyed(self):
        return self.strip.destroyed

    @property
    def picks_changed(self):
        return self.strip.picks_changed

    def picks(self):
        return self.strip.picks()

    def clear_picks(self, layer_id, *, scope=None):
        self.strip.clear_picks(layer_id, scope=scope)

    def set_selection(self, widget_id, counts=None, note=""):
        self.strip.set_selection(widget_id, counts, note)

    def host_id(self):
        return "agent"

    def widgets(self):
        return agent_widgets.read_widgets()

    def save_widgets(self, widgets):
        agent_widgets.write_widgets(widgets)

    def in_view(self):
        return self._in_view()

    def immediate(self):
        return True

    def set_widgets(self, widgets):
        self.strip.set_widgets(widgets)

    def set_error(self, widget_id, problem):
        self.strip.set_error(widget_id, problem)

    def set_value(self, widget_id, value):
        self.strip.set_value(widget_id, value)

    def set_bars(self, widget_id, bars):
        self.strip.set_bars(widget_id, bars)


def install_widgets_driver(dock, public_api=None):
    """Install before the optional agent panel; supply the API once the plugin is available."""
    driver = getattr(dock, "_fm_widgets_driver", None)
    if driver is None:
        driver = WidgetsDriver(dock, public_api or (lambda: None))
        dock._fm_widgets_driver = driver
    elif public_api is not None:
        driver._public_api = public_api
    return driver


class WidgetsDriver(QObject):
    layer_changed = pyqtSignal(str)
    # dataChanged also fires on subset changes: it must not invalidate wide-open range readings.
    CHANGES = ("featureAdded", "featuresDeleted", "attributeValueChanged", "afterRollBack", "afterCommitChanges",
               "dataSourceChanged")
    # These can change a statistic without editing a stored attribute (reloads, virtual fields, field renames).
    # dataChanged also fires on subset changes; keep it separate from the wide-open range readings.
    SUMMARY_CHANGES = ("dataChanged", "updatedFields", "geometryChanged", "crsChanged")

    def __init__(self, dock, public_api):
        super().__init__(dock)
        self._dock = dock
        self._public_api = public_api
        self._hosts, self._host_slots = {}, {}
        self._layers, self._layer_slots, self._layer_changes = {}, {}, {}
        self._readings, self._opened = {}, {}
        self._summaries, self._summary_changes = {}, {}
        # Changes of the data of a layer that leave its filter as it is (a reload, its fields): dataChanged also comes
        # with a new filter, before subsetStringChanged, and is not counted then (``_on_data_changed``).
        self._data_changes, self._data_subsets = {}, {}
        self._selection_summaries, self._selection_changes = {}, {}
        self._last_selected, self._selecting, self._selection_writes = {}, {}, {}
        self._writing, self._waiting = set(), set()
        self._dashboard_undo = None
        self._dashboard_editor = None
        self._closed = False
        self._stat_timer = QTimer(self)
        self._stat_timer.setSingleShot(True)
        self._stat_timer.setInterval(300)
        self._stat_timer.timeout.connect(self.refresh_stats)
        self._selection_timer = QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(150)
        self._selection_timer.timeout.connect(self.refresh_stats)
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
        if host.immediate():
            for name, slot in (("changed", lambda row: self._change(host_id, row)),
                               ("remove_requested", lambda row_id: self._remove_widget(host_id, row_id))):
                signal = getattr(host, name)
                signal.connect(slot)
                connections.append((host, name, slot))
        strip = getattr(host, "strip", None)
        if strip is not None:
            def action(command, row_id):
                self._dashboard_action(host_id, command, row_id)
            strip.action_requested.connect(action)
            connections.append((strip, "action_requested", action))
        signal = getattr(host, "destroyed", None)
        if signal is not None:
            def host_destroyed(*_args):
                self.remove_host(host_id, host)
            signal.connect(host_destroyed)
            connections.append((host, "destroyed", host_destroyed))
        self.refresh(host_id)

    def _picks_changed(self, host_id, row_id):
        """Cross one host's live chart choices on the clicked source and write only its QGIS selection."""
        if self._closed:
            return
        host = self._hosts.get(host_id)
        if host is None:
            return
        rows = self._rows(host)
        row = next((row for row in rows if row.get("id") == row_id and row.get("kind") == CHART), None)
        if row is None:
            return
        from ...adapters.modules import chart_selection
        from ...core.modules.chart_picks import selection_expression
        try:
            picks = host.picks()
            chosen = [other for other in rows if other.get("kind") == CHART
                      and other.get("layer_id") == row.get("layer_id") and other["id"] in picks]
            charts = [(f"({other['data_expression']})" if other.get("data_expression")
                       else chart_selection.quote_field(other["field"]), picks[other["id"]]) for other in chosen]
            expression = selection_expression(charts, lambda expression: expression, chart_selection.quote_value)
            layer = agent_widgets.widget_layer(row)
            select = chart_selection.select
            if expression and any(other.get("scope") == EXTENT for other in chosen):
                extent = agent_widgets.canvas_extent(layer, self._canvas)
                if extent is None:
                    return

                select = partial(select, extent=extent)
            self._select_chart(layer, expression, host_id, select)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            logger.debug("Chart choices could not be selected", exc_info=True)

    @staticmethod
    def _selected_ids(layer):
        try:
            return frozenset(layer.selectedFeatureIds())
        except (RuntimeError, AttributeError, TypeError):
            return None

    def _same_selection(self, layer, ids):
        try:
            return layer.selectedFeatureCount() == len(ids) and self._selected_ids(layer) == ids
        except (RuntimeError, AttributeError, TypeError):
            return False

    def _clear_picks(self, layer_id, origin=None, *, scope=None):
        options = {} if scope is None else {"scope": scope}
        for key, host in list(self._hosts.items()):
            clear = getattr(host, "clear_picks", None)
            if key != origin and callable(clear):
                try:
                    clear(layer_id, **options)
                except RuntimeError:
                    logger.debug("Chart host went away while clearing its choices", exc_info=True)

    def _select_chart(self, layer, expression, host_id, select):
        if layer is None:
            return select(layer, expression)
        layer_id = layer.id()
        serial = self._selection_writes.get(layer_id, 0) + 1
        self._selection_writes[layer_id] = serial
        token = dict(host=host_id, ids=None)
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
        ids = self._selected_ids(layer)
        origin = token["host"] if token["ids"] is None or token["ids"] == ids else None
        if origin is not None and ids is not None:
            self._last_selected[layer_id] = (origin, ids)
        else:
            self._last_selected.pop(layer_id, None)
        self._clear_picks(layer_id, origin)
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
                token["ids"] = self._selected_ids(layer)
            elif not self._same_selection(layer, token["ids"]):
                token["host"] = None  # a different selection nested inside the original write
            origin = token["host"]
        elif previous is not None:
            if self._same_selection(layer, previous[1]):
                origin = previous[0]
            else:
                self._last_selected.pop(layer_id, None)
        self._clear_picks(layer_id, origin)
        self._selection_summaries = {key: value for key, value in self._selection_summaries.items() if key[0] != layer_id}
        self._selection_changes[layer_id] = self._selection_changes.get(layer_id, 0) + 1
        self._selection_timer.start(150)
        for host in self._hosts.values():
            self._dashboard_state(host)

    def remove_host(self, host_id, host=None):
        if host is not None and self._hosts.get(host_id) is not host:
            return  # an older panel is being destroyed after its replacement was registered
        self._hosts.pop(host_id, None)
        if host_id == "agent":
            self._close_dashboard_editor()
            self._dashboard_undo = None
        self._last_selected = {key: value for key, value in self._last_selected.items() if value[0] != host_id}
        self._disconnect(self._host_slots.pop(host_id, []))
        self._waiting.discard(host_id)
        self._sync_layers()

    def refresh(self, host_id=None, prompt=False):
        if self._closed:
            return
        for key, host in list(self._hosts.items()):
            if host_id is None or key == host_id:
                rows = self._rows(host)
                host.set_widgets(rows)
                self._dashboard_state(host)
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
        if any(getattr(host, "strip", None) is not None for host in self._hosts.values()):
            active = self._active_layer()
            if callable(getattr(active, "selectedFeatureCount", None)):
                wanted[active.id()] = active
        for layer_id, layer in list(self._layers.items()):
            if wanted.get(layer_id) is not layer:
                self._disconnect(self._layer_slots.pop(layer_id))
                del self._layers[layer_id]
                self._layer_changes.pop(layer_id, None)
                self._forget_summaries(layer_id)
                self._summary_changes.pop(layer_id, None)
                for mapping in (self._selection_changes, self._last_selected, self._selecting, self._selection_writes,
                                self._data_changes, self._data_subsets):
                    mapping.pop(layer_id, None)
                self._readings = {key: value for key, value in self._readings.items() if key[0] != layer_id}
                self._opened = {key: value for key, value in self._opened.items() if value[0][0] != layer_id}
        for layer_id, layer in wanted.items():
            if layer_id in self._layers:
                continue
            self._layers[layer_id] = layer
            self._data_subsets[layer_id] = self._subset_of(layer)
            slots = self._layer_slots[layer_id] = []

            def changed(*_args, key=layer_id):
                self._on_layer_changed(key)

            def subset(*_args, key=layer_id):
                self._on_subset_changed(key)

            def summary(*_args, key=layer_id):
                self._forget_summaries(key)
                self._stat_timer.start()

            def data(*_args, key=layer_id):
                self._on_data_changed(key)
                summary()

            def fields(*_args, key=layer_id):
                self._data_changes[key] = self._data_changes.get(key, 0) + 1
                summary()

            def selection(*_args, key=layer_id):
                self._on_selection_changed(key)
            for name in ("subsetStringChanged",) + self.CHANGES + self.SUMMARY_CHANGES:
                signal = getattr(layer, name, None)
                if signal is not None:
                    slot = {"subsetStringChanged": subset, "dataChanged": data, "updatedFields": fields}.get(
                        name, summary if name in self.SUMMARY_CHANGES else changed)
                    signal.connect(slot)
                    slots.append((layer, name, slot))
            signal = getattr(layer, "selectionChanged", None)
            if signal is not None:
                signal.connect(selection)
                slots.append((layer, "selectionChanged", selection))
        self._opened = {key: value for key, value in self._opened.items() if key in ids}
        if not self._hosts:
            self._stat_timer.stop()
            self._selection_timer.stop()

    def _layers_changed(self, *_args):
        self.refresh()

    def _on_extent_changed(self, *_args):
        if self._uses_extent and not self._closed:
            self._clear_picks(None, scope=EXTENT)
            self._selection_timer.start(150)

    def _project_reset(self, *_args):
        self._close_dashboard_editor()
        self._dashboard_undo = None
        editor = getattr(getattr(self, "_dock", None), "_fm_layout_editor", None)
        if editor is not None:
            editor.before_project_change()
        for layer_id in self._layers:
            self._clear_picks(layer_id)
        for mapping in (self._selection_summaries, self._selection_changes, self._last_selected,
                        self._selecting, self._selection_writes):
            mapping.clear()
        self._readings.clear()
        self._opened.clear()
        self._layer_changes.clear()
        self._summaries.clear()
        self._summary_changes.clear()
        self._data_changes.clear()
        self._data_subsets.clear()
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
        if layer_id not in self._writing:
            layer = self._layers.get(layer_id)
            for host_id, host in list(self._hosts.items()):
                if layer is None or not host.immediate():
                    continue
                try:
                    before = self._rows(host)
                    after = reflected(before, layer_id, agent_widgets.filter_of(layer),
                                      agent_widgets.quote_field, agent_widgets.value_quoter(layer))
                    if before != after:
                        host.save_widgets(after)
                        self.refresh(host_id)
                except Exception:
                    logger.debug("Widgets not read back from filter", exc_info=True)
        self.layer_changed.emit(layer_id)
        self._stat_timer.start()

    def _on_layer_changed(self, layer_id):
        self._forget_summaries(layer_id)
        self._layer_changes[layer_id] = self._layer_changes.get(layer_id, 0) + 1
        self.layer_changed.emit(layer_id)
        self._stat_timer.start()

    def host_shown(self, host_id):
        if host_id in self._waiting:
            self._stat_timer.start(300)

    def refresh_stats(self):
        if self._closed:
            return
        started, used, summaries, selections = time.monotonic(), set(), set(), set()
        for host_id, host in list(self._hosts.items()):
            if self._hosts.get(host_id) is not host:
                continue
            if not host.in_view():
                self._waiting.add(host_id)
                continue
            self._waiting.discard(host_id)
            for row in self._rows(host):
                if self._hosts.get(host_id) is not host:
                    break
                if row["kind"] in (STAT, CHART):
                    scope = row.get("scope", SELECTION)
                    extent = (agent_widgets.canvas_extent(agent_widgets.widget_layer(row), self._canvas)
                              if scope == EXTENT else None)
                    total = self._summary(row, summaries, extent) if scope != EXTENT or extent is not None else None
                    if self._hosts.get(host_id) is not host:
                        break
                    if row["kind"] == CHART and scope != EXTENT and not host.immediate():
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
                    set_selection = getattr(host, "set_selection", None)
                    if callable(set_selection):
                        note = QCoreApplication.translate("AgentWidgets", "Selection is too large to display.") \
                            if selected is not None and selected["limited"] else ""
                        if scope == EXTENT and total is None:
                            note = QCoreApplication.translate("AgentWidgets", "Map extent data is unavailable.")
                        elif hasattr(host, "strip") and row["kind"] == CHART:
                            if total is None:
                                note = QCoreApplication.translate("AgentWidgets", "Chart data is unavailable.")
                            elif not total:
                                note = QCoreApplication.translate("AgentWidgets", "No data in this scope.")
                        set_selection(row["id"], selected["counts"] if selected is not None else None, note)
                elif row["kind"] == RANGE:
                    host.set_bars(row["id"], self._range_bars(host_id, row, used))
        self._readings = {key: value for key, value in self._readings.items() if key in used}
        self._summaries = {key: value for key, value in self._summaries.items() if key in summaries}
        self._selection_summaries = {key: value for key, value in self._selection_summaries.items() if key in selections}
        if not self._stat_timer.isActive():
            self._stat_timer.setInterval(min(10_000, max(300, int((time.monotonic() - started) * 3000))))

    def _forget_summaries(self, layer_id):
        self._summaries = {key: value for key, value in self._summaries.items() if key[0] != layer_id}
        self._summary_changes[layer_id] = self._summary_changes.get(layer_id, 0) + 1
        self._selection_summaries = {key: value for key, value in self._selection_summaries.items() if key[0] != layer_id}

    @staticmethod
    def _cacheable_summary(layer, row, labels=True):
        if row["kind"] == STAT and row.get("aggregate") == "count":
            return True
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
        return (layer_id, row["kind"], row.get("field", ""), row.get("aggregate", ""), row.get("mode", ""),
                layer.subsetString() or "", self._summary_changes.get(layer_id, 0),
                self._selection_changes.get(layer_id, 0), layout)

    def _selected_summary(self, row, total, used):
        from ...adapters.modules import selection_summary
        layer = agent_widgets.widget_layer(row)
        try:
            if layer is None or not callable(getattr(layer, "selectedFeatureCount", None)) or not layer.selectedFeatureCount():
                return None
            key = self._selection_key(layer, row, total)
            cacheable = self._cacheable_summary(layer, row, labels=False)
            if cacheable:
                used.add(key)
                if key in self._selection_summaries:
                    return deepcopy(self._selection_summaries[key])
            value = selection_summary.read(row, total if row["kind"] == CHART else None)
            if self._layers.get(layer.id()) is not layer or key != self._selection_key(layer, row, total):
                return None  # a selection/subset/data notification while reading retired this snapshot
            if cacheable and value is not None:
                self._selection_summaries[key] = value
            return deepcopy(value)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            logger.debug("Selected widget summary went away during refresh", exc_info=True)
            return None

    def _summary(self, row, used, extent=None):
        """Share visible stats and charts until their layer view or data changes, independent of pending criteria.

        Only small results are kept (a number or chart bins), never the features read. Missing results are retried;
        a notification during a read prevents its result from being reused on the next refresh.
        """
        layer = agent_widgets.widget_layer(row)
        if layer is None:
            return None
        try:
            layer_id, subset = layer.id(), layer.subsetString() or ""
        except RuntimeError:
            return None  # a queued refresh may meet a layer whose C++ object has already gone
        read = agent_widgets.stat_value if row["kind"] == STAT else agent_widgets.chart_bars
        options = {} if extent is None else {"extent": extent}
        # Joined/virtual values may change through another layer or expression context without a signal here.
        if not self._cacheable_summary(layer, row):
            return read(row, **options)
        key = (layer_id, row["kind"], row.get("field", ""), row.get("aggregate", ""), row.get("mode", ""),
               row.get("label_expression", ""), subset, self._summary_changes.get(layer_id, 0))
        if extent is not None:
            key += (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
        used.add(key)
        if key not in self._summaries:
            value = read(row, **options)
            if value is not None:
                self._summaries[key] = value
        return deepcopy(self._summaries.get(key))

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
        if layer is None:
            return None
        changes = self._layer_changes.get(widget["layer_id"], 0)
        subset = layer.subsetString() or ""
        read_key = (widget["layer_id"], widget["field"], widget["minimum"], widget["maximum"], subset, changes)
        if read_key not in self._readings:
            self._readings[read_key] = agent_widgets.range_reading(widget)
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

    def _apply(self, before, after, layer_id):
        self._writing.add(layer_id)
        try:
            return agent_widgets.apply_layer(before, after, layer_id, self._public_api())
        finally:
            self._writing.discard(layer_id)

    def _change(self, host_id, row):
        host = self._hosts.get(host_id)
        if host is None or not host.immediate():
            return
        before = host.widgets()
        if row["kind"] == CHART and row.get("mode") == HISTOGRAM:
            layer = agent_widgets.widget_layer(row)
            if layer is not None:
                index = layer.fields().lookupField(row["field"])
                if index >= 0 and not layer.fields().at(index).isNumeric():
                    host.set_error(row["id"], QCoreApplication.translate("AgentWidgets", "A histogram needs a numeric field."))
                    return
        after = replaced(before, row)
        layer_id = "" if row["kind"] in (CHART, STAT) else row["layer_id"]
        problem = (QCoreApplication.translate("AgentChat", "Its layer is no longer in the project.")
                   if layer_id and self._project.mapLayer(layer_id) is None
                   else self._commit_dashboard(host, before, after, layer_id))
        self.refresh(host_id)
        host.set_error(row["id"], problem)

    def _commit_dashboard(self, host, before, after, layer_id="", *, remember=True):
        """Store only accepted changes, and restore the old condition if saving the project entry fails."""
        if before == after:
            return ""
        layer = self._project.mapLayer(layer_id) if layer_id else None
        previous = layer.subsetString() if layer is not None else None
        if layer is not None:
            problem = self._apply(before, after, layer_id)
            if problem:
                return problem
        try:
            host.save_widgets(after)
        except (WidgetError, RuntimeError) as exc:
            if layer is not None and layer.subsetString() != previous and self._apply(after, before, layer_id):
                return QCoreApplication.translate("AgentWidgets", "The dashboard could not be saved or its filter restored.")
            return str(exc)
        if remember:
            self._dashboard_undo = (host.host_id(), deepcopy(before), deepcopy(after), layer_id)
        return ""

    def _remove_widget(self, host_id, widget_id):
        host = self._hosts.get(host_id)
        if host is None or not host.immediate():
            return
        before = host.widgets()
        try:
            after = without(before, widget_id)
        except WidgetError:
            self.refresh(host_id)
            return
        self.remove_dashboard_widget(host, before, after, widget_id)

    def remove_dashboard_widget(self, host, before, after, widget_id, *, remember=True):
        layer_id = next((row["layer_id"] for row in before if row["id"] == widget_id), "")
        problem = self._commit_dashboard(host, before, after, layer_id, remember=remember)
        self.refresh(host.host_id())
        if problem:
            host.set_error(widget_id, problem)
            if remember:
                host.report_error(problem)
        return problem

    def _active_layer(self):
        iface = getattr(self._dock, "iface", None)
        active = getattr(iface, "activeLayer", None)
        return active() if callable(active) else getattr(self._dock, "current_layer", None)

    def _dashboard_state(self, host):
        strip = getattr(host, "strip", None)
        if strip is None:
            return
        rows = host.widgets()
        undo = self._dashboard_undo
        can_undo = undo is not None and undo[0] == host.host_id() and undo[2] == rows
        layers = [self._active_layer()]
        layers.extend(self._project.mapLayer(key) for key in dict.fromkeys(row["layer_id"] for row in rows))
        for layer in layers:
            try:
                count = layer.selectedFeatureCount() if callable(getattr(layer, "selectedFeatureCount", None)) else 0
                if count:
                    strip.set_dashboard_state(can_undo, layer.id(), layer.name(), count,
                                              self._canvas is not None and layer.isSpatial())
                    return
            except RuntimeError:
                continue  # a layer can be deleted while the project emits its signals
        strip.set_dashboard_state(can_undo, "", "", 0, False)

    def _dashboard_action(self, host_id, action, row_id):
        host = self._hosts.get(host_id)
        if host is None:
            return
        if action in ("clear", "zoom"):
            layer = self._project.mapLayer(row_id)
            if layer is not None and layer.selectedFeatureCount():
                if action == "clear":
                    layer.removeSelection()
                elif self._canvas is not None and layer.isSpatial():
                    self._canvas.zoomToSelected(layer)
            return
        if action == "undo":
            self.undo_dashboard(host_id)
            return
        strip = getattr(host, "strip", None)
        if action in ("edit", "domain") and strip is not None and row_id in strip.cards:
            strip.cards[row_id].flush()
        before = host.widgets()
        row = next((item for item in before if item["id"] == row_id), None)
        if row is None:
            return
        if action == "edit":
            self._edit_dashboard_widget(host, row)
            return
        try:
            after = self._dashboard_filters(action, host, before, row)
        except WidgetError as exc:
            host.set_error(row_id, str(exc))
            return
        problem = self._commit_dashboard(host, before, after, row["layer_id"])
        self.refresh(host_id)
        host.set_error(row_id, problem)
        if action == "filter" and not problem and before != after:
            host.clear_picks(row["layer_id"])

    def _dashboard_filters(self, action, host, before, row):
        if action == "filter":
            picks = host.picks()
            if row["id"] not in picks:
                return before
            chosen = [item for item in before if item["kind"] == CHART
                      and item["layer_id"] == row["layer_id"] and item["id"] in picks]
            if any(item.get("scope") == EXTENT or item.get("data_expression") for item in chosen):
                raise WidgetError(QCoreApplication.translate(
                    "AgentWidgets", "Direct filtering is available for field charts outside the map extent scope."))
            layer = agent_widgets.widget_layer(row)
            if layer is None or any(layer.fields().lookupField(item["field"]) < 0 for item in chosen):
                raise WidgetError(QCoreApplication.translate("AgentWidgets", "The chart field is no longer available."))
            criteria = {item["id"]: clean_chart_filter(picks[item["id"]]) for item in chosen}
            if any(pick is None for pick in criteria.values()):
                raise WidgetError(QCoreApplication.translate("AgentWidgets", "This chart choice cannot be saved as a filter."))
            return [dict(item, applied_pick=criteria[item["id"]]) if item["id"] in criteria else item for item in before]
        if action == "reset":
            update = wide_open(row) if row["kind"] == RANGE else dict(row)
            if "chosen" in update and "values" in update:
                update["chosen"] = list(update["values"])
            update.pop("applied_pick", None)
            return replaced(before, update)
        if action == "domain":
            return replaced(before, agent_widgets.refresh_widget_domain(row))
        return before

    def _edit_dashboard_widget(self, host, row):
        from ..dialogs.module_editor import WidgetEditor

        self._close_dashboard_editor()
        editor = WidgetEditor(row, host.strip, project=self._project, dashboard=True, fixed_source=True)
        self._dashboard_editor = editor

        def closed():
            if self._dashboard_editor is editor:
                self._dashboard_editor = None

        def save():
            before = host.widgets()
            try:
                current = next((item for item in before if item["id"] == row["id"]), None)
                if current != row:
                    raise WidgetError(QCoreApplication.translate("AgentWidgets", "This widget changed. Open its settings again."))
                description = editor.description()
                description.pop("show_title", None)
                after = replaced(before, agent_widgets.edit_widget(before, current, description))
                problem = self._commit_dashboard(host, before, after, row["layer_id"])
                if problem:
                    raise WidgetError(problem)
            except (WidgetError, RuntimeError) as exc:
                if self._dashboard_editor is editor:
                    editor.show_error(str(exc))
                return
            if self._dashboard_editor is editor:
                editor.close()
            self.refresh(host.host_id())

        editor.finished.connect(closed)
        editor.submitted.connect(save)
        editor.show()

    def _close_dashboard_editor(self):
        if self._dashboard_editor is not None:
            editor, self._dashboard_editor = self._dashboard_editor, None
            editor.close()

    def undo_dashboard(self, host_id):
        host = self._hosts.get(host_id)
        if host is None or self._dashboard_undo is None:
            return
        owner, before, after, layer_id = self._dashboard_undo
        if owner != host_id or host.widgets() != after:
            return
        problem = self._commit_dashboard(host, after, before, layer_id, remember=False)
        if problem:
            host.report_error(problem)
        else:
            self._dashboard_undo = None
        self.refresh(host_id)

    def teardown(self, *_args):
        if self._closed:
            return
        self._closed = True
        for host_id in list(self._hosts):
            self.remove_host(host_id)
        self._disconnect(self._project_slots)
        self._project_slots.clear()
        self._disconnect(self._dock_connections)
        self._dock_connections.clear()
        self._disconnect(self._canvas_slots)
        self._canvas_slots.clear()
        self._stat_timer.stop()
        self._selection_timer.stop()
        self._readings.clear()
        self._opened.clear()
        self._summaries.clear()
        self._summary_changes.clear()
        for mapping in (self._selection_summaries, self._selection_changes, self._last_selected,
                        self._selecting, self._selection_writes, self._data_changes, self._data_subsets):
            mapping.clear()
