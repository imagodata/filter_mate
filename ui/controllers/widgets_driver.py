"""Read widget values for independent hosts, with one subscription per QGIS layer.

Hosts expose host_id/widgets/in_view/immediate and the strip's set_* methods.
Only immediate hosts opt into changed/remove_requested signals and save_widgets;
other hosts own their edits and apply them through their own Filter action.
"""
import logging
import time
from copy import deepcopy

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer, pyqtSignal

from ...adapters.agent import agent_widgets
from ...core.agent.widgets import (
    CHART, RANGE, STAT, WidgetError, range_counts, range_reading_holds, reflected, replaced,
    unknown_bins, wide_open, without,
)
from ..widgets.row_controls import number_text

logger = logging.getLogger("FilterMate.widgets")


class DashboardWidgetsHost:
    """The agent's existing project store and strip, independent of the chat controller."""

    def __init__(self, strip, in_view, report_error):
        self._strip, self._in_view, self.report_error = strip, in_view, report_error

    @property
    def changed(self):
        return self._strip.changed

    @property
    def remove_requested(self):
        return self._strip.remove_requested

    @property
    def destroyed(self):
        return self._strip.destroyed

    @property
    def picks_changed(self):
        return self._strip.picks_changed

    def picks(self):
        return self._strip.picks()

    def clear_picks(self, layer_id):
        self._strip.clear_picks(layer_id)

    def set_selection(self, widget_id, counts=None, note=""):
        self._strip.set_selection(widget_id, counts, note)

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
        self._strip.set_widgets(widgets)

    def set_error(self, widget_id, problem):
        self._strip.set_error(widget_id, problem)

    def set_value(self, widget_id, value):
        self._strip.set_value(widget_id, value)

    def set_bars(self, widget_id, bars):
        self._strip.set_bars(widget_id, bars)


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
    SUMMARY_CHANGES = ("dataChanged", "updatedFields", "geometryChanged")

    def __init__(self, dock, public_api):
        super().__init__(dock)
        self._dock = dock
        self._public_api = public_api
        self._hosts, self._host_slots = {}, {}
        self._layers, self._layer_slots, self._layer_changes = {}, {}, {}
        self._readings, self._opened = {}, {}
        self._summaries, self._summary_changes = {}, {}
        self._writing, self._waiting = set(), set()
        self._closed = False
        self._stat_timer = QTimer(self)
        self._stat_timer.setSingleShot(True)
        self._stat_timer.setInterval(300)
        self._stat_timer.timeout.connect(self.refresh_stats)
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
            charts = [(other["field"], picks.get(other["id"])) for other in rows
                      if other.get("kind") == CHART and other.get("layer_id") == row.get("layer_id")]
            expression = selection_expression(charts, chart_selection.quote_field, chart_selection.quote_value)
            chart_selection.select(agent_widgets.widget_layer(row), expression)
        except (RuntimeError, AttributeError, TypeError, ValueError):
            logger.debug("Chart choices could not be selected", exc_info=True)

    def remove_host(self, host_id, host=None):
        if host is not None and self._hosts.get(host_id) is not host:
            return  # an older panel is being destroyed after its replacement was registered
        self._hosts.pop(host_id, None)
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
                for row in rows:
                    if row.get("layer_id") and agent_widgets.widget_layer(row) is None:
                        host.set_error(row["id"], QCoreApplication.translate(
                            "AgentChat", "Its layer is no longer in the project."))
        self._sync_layers()
        self._stat_timer.start(300) if prompt else self._stat_timer.start()

    def _sync_layers(self):
        wanted, ids = {}, set()
        for host_id, host in self._hosts.items():
            for row in self._rows(host):
                ids.add((host_id, row["id"]))
                if row.get("layer_id"):
                    layer = agent_widgets.widget_layer(row)
                    if layer is not None:
                        wanted[layer.id()] = layer
        for layer_id, layer in list(self._layers.items()):
            if wanted.get(layer_id) is not layer:
                self._disconnect(self._layer_slots.pop(layer_id))
                del self._layers[layer_id]
                self._layer_changes.pop(layer_id, None)
                self._forget_summaries(layer_id)
                self._summary_changes.pop(layer_id, None)
                self._readings = {key: value for key, value in self._readings.items() if key[0] != layer_id}
                self._opened = {key: value for key, value in self._opened.items() if value[0][0] != layer_id}
        for layer_id, layer in wanted.items():
            if layer_id in self._layers:
                continue
            self._layers[layer_id] = layer
            slots = self._layer_slots[layer_id] = []

            def changed(*_args, key=layer_id):
                self._on_layer_changed(key)

            def subset(*_args, key=layer_id):
                self._on_subset_changed(key)

            def summary(*_args, key=layer_id):
                self._forget_summaries(key)
                self._stat_timer.start()
            for name in ("subsetStringChanged",) + self.CHANGES + self.SUMMARY_CHANGES:
                signal = getattr(layer, name, None)
                if signal is not None:
                    slot = subset if name == "subsetStringChanged" else summary if name in self.SUMMARY_CHANGES else changed
                    signal.connect(slot)
                    slots.append((layer, name, slot))
        self._opened = {key: value for key, value in self._opened.items() if key in ids}
        if not self._hosts:
            self._stat_timer.stop()

    def _layers_changed(self, *_args):
        self.refresh()

    def _project_reset(self, *_args):
        editor = getattr(getattr(self, "_dock", None), "_fm_layout_editor", None)
        if editor is not None:
            editor.before_project_change()
        self._readings.clear()
        self._opened.clear()
        self._layer_changes.clear()
        self._summaries.clear()
        self._summary_changes.clear()
        self.refresh()

    def _on_subset_changed(self, layer_id):
        self._forget_summaries(layer_id)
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
        started, used, summaries = time.monotonic(), set(), set()
        for host_id, host in list(self._hosts.items()):
            if not host.in_view():
                self._waiting.add(host_id)
                continue
            self._waiting.discard(host_id)
            for row in self._rows(host):
                if row["kind"] == STAT:
                    host.set_value(row["id"], number_text(self._summary(row, summaries)))
                elif row["kind"] == CHART:
                    host.set_bars(row["id"], self._summary(row, summaries))
                elif row["kind"] == RANGE:
                    host.set_bars(row["id"], self._range_bars(host_id, row, used))
        self._readings = {key: value for key, value in self._readings.items() if key in used}
        self._summaries = {key: value for key, value in self._summaries.items() if key in summaries}
        if not self._stat_timer.isActive():
            self._stat_timer.setInterval(min(10_000, max(300, int((time.monotonic() - started) * 3000))))

    def _forget_summaries(self, layer_id):
        self._summaries = {key: value for key, value in self._summaries.items() if key[0] != layer_id}
        self._summary_changes[layer_id] = self._summary_changes.get(layer_id, 0) + 1

    def _summary(self, row, used):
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
        if not (row["kind"] == STAT and row.get("aggregate") == "count"):
            try:
                fields = layer.fields()
                index = fields.lookupField(row.get("field", ""))
                origin = fields.fieldOrigin(index) if index >= 0 else None
                # Provider (1) or edit-buffer (3) fields have the layer's change signals. Joined and virtual
                # values can change through another layer or expression context without a signal here.
                stored = origin is not None and int(getattr(origin, "value", origin)) in (1, 3)
            except (AttributeError, RuntimeError, TypeError, ValueError):
                stored = False
            if not stored:
                return read(row)
        key = (layer_id, row["kind"], row.get("field", ""), row.get("aggregate", ""), row.get("mode", ""),
               subset, self._summary_changes.get(layer_id, 0))
        used.add(key)
        if key not in self._summaries:
            value = read(row)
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

    def release_filter(self, before, after, widget_id):
        layer_id = next((row["layer_id"] for row in before if row["id"] == widget_id), "")
        if not layer_id or self._project.mapLayer(layer_id) is None:
            return ""
        try:
            return self._apply(before, after, layer_id)
        except Exception:
            logger.exception("The filter of a widget taken away could not be released")
            return "its conditions could not be taken out."

    def _change(self, host_id, row):
        host = self._hosts.get(host_id)
        if host is None or not host.immediate():
            return
        before = host.widgets()
        after = replaced(before, row)
        host.save_widgets(after)
        problem = self._apply(before, after, row["layer_id"])
        host.set_error(row["id"], problem)
        self._stat_timer.start()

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
        host.save_widgets(after)
        problem = self.release_filter(before, after, widget_id)
        self.refresh(host_id)
        if problem:
            host.report_error(problem)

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
        self._stat_timer.stop()
        self._readings.clear()
        self._opened.clear()
        self._summaries.clear()
        self._summary_changes.clear()
